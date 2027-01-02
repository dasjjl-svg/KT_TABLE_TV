// SPDX-License-Identifier: MIT
// KT_TABLE_TV USB preparation. Works only on existing, mounted filesystems.
package main

import (
	"archive/zip"
	"bufio"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"hash"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/direct"
)

//go:embed payload.json
var embedded []byte

//go:embed changes-ko.txt
var changes string

type spec struct {
	Bytes  int64
	SHA256 string
}
type payload struct {
	Version, Archive string
	Models           []string
	spec
	Files map[string]spec
}
type drive struct {
	Path, ID   string
	Size, Free int64
}

const version = "1.1.8"
const repo = "https://github.com/dasjjl-svg/KT_TABLE_TV"
const base = repo + "/releases/download/v" + version + "/"
const manual = repo + "/blob/v" + version + "/docs/USB_INSTALL_KO.md"

var in = bufio.NewReader(os.Stdin)

func ask(q string) string {
	fmt.Print(q)
	l, err := in.ReadString('\n')
	if err != nil {
		return ""
	}
	return strings.TrimSpace(l)
}
func validSpec(s spec) bool {
	raw, e := hex.DecodeString(s.SHA256)
	return e == nil && len(raw) == sha256.Size && s.Bytes > 0 && s.Bytes < 1<<31
}
func load() (payload, error) {
	var p payload
	if err := json.Unmarshal(embedded, &p); err != nil {
		return p, err
	}
	// The BW images are optional, but only together, and only then does the release serve BW and BB.
	models, count := []string{"CT1105-SB", "CT1105-LW", "CT1105"}, len(order)-len(bwFiles)
	if p.bw() {
		models, count = append(models, "CT1105-BW", "CT1105-BB"), len(order)
	}
	if p.Version != version || p.Archive != "CT1105-USB-Installer-v"+version+".zip" ||
		!slices.Equal(p.Models, models) || !validSpec(p.spec) || len(p.Files) != count {
		return p, errors.New("내장 파일 목록 오류")
	}
	for _, name := range order {
		bw := slices.Contains(bwFiles, name)
		if bw && !p.bw() {
			continue
		}
		if s := p.Files[name]; !validSpec(s) || bw && s.Bytes < bl31At+bl31Bytes {
			return p, fmt.Errorf("내장 파일 정보 오류 %s", name)
		}
	}
	return p, nil
}
func checked(dst io.Writer, src io.Reader, s spec) error {
	return checkedBy(sha256.New(), dst, src, s)
}
func checkedBy(h hash.Hash, dst io.Writer, src io.Reader, s spec) error {
	n, e := io.Copy(io.MultiWriter(dst, h), io.LimitReader(src, s.Bytes+1))
	if e != nil {
		return e
	}
	if n != s.Bytes || hex.EncodeToString(h.Sum(nil)) != s.SHA256 {
		return errors.New("크기 또는 SHA-256 불일치")
	}
	return nil
}

// verifyFile also tells whether the BL31 of a CT1105-BW image is filled in.
func verifyFile(path string, s spec, bw bool) (bool, error) {
	info, e := os.Lstat(path)
	if e != nil {
		return false, e
	}
	if !info.Mode().IsRegular() || info.Size() != s.Bytes {
		return false, fmt.Errorf("일반 파일 또는 크기 확인 실패 %s", path)
	}
	f, e := os.Open(path)
	if e != nil {
		return false, e
	}
	defer f.Close()
	direct.Uncached(f)
	if !bw {
		return false, checked(io.Discard, f, s)
	}
	m := &masked{Hash: sha256.New()}
	if e = checkedBy(m, io.Discard, f, s); e != nil {
		return false, e
	}
	return m.filled()
}

type progress struct{ n, total, percent int64 }

func (p *progress) Write(b []byte) (int, error) {
	p.n += int64(len(b))
	v := p.n * 100 / p.total
	if v >= p.percent+5 || v == 100 {
		fmt.Printf("\r    %3d%%   %.1f / %.1f MB", v, float64(p.n)/1e6, float64(p.total)/1e6)
		p.percent = v
	}
	return len(b), nil
}

// A local ZIP is never overwritten or executed. The downloaded bytes are pinned
// inside the binary, independently of release metadata or archive paths.
func (p payload) locate() (string, func(), error) {
	none := func() {}
	exe, err := os.Executable()
	if err != nil {
		return "", none, err
	}
	local := filepath.Join(filepath.Dir(exe), p.Archive)
	if _, e := os.Lstat(local); e == nil {
		return local, none, nil
	} else if !os.IsNotExist(e) {
		return "", none, e
	}
	tmp, err := os.CreateTemp("", "KT-TV-*.zip")
	if err != nil {
		return "", none, err
	}
	clean := func() { os.Remove(tmp.Name()) }
	defer tmp.Close()
	fmt.Println("    GitHub에서 설치 ZIP을 받습니다.")
	client := http.Client{Timeout: 45 * time.Minute, CheckRedirect: func(r *http.Request, via []*http.Request) error {
		if r.URL.Scheme != "https" || len(via) > 5 {
			return errors.New("다운로드 주소 오류")
		}
		return nil
	}}
	resp, err := client.Get(base + p.Archive)
	if err != nil {
		return "", clean, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK || resp.ContentLength > 0 && resp.ContentLength != p.Bytes {
		return "", clean, fmt.Errorf("다운로드 응답 오류 %s", resp.Status)
	}
	err = checked(io.MultiWriter(tmp, &progress{total: p.Bytes}), resp.Body, p.spec)
	fmt.Println()
	if err == nil {
		err = tmp.Sync()
	}
	return tmp.Name(), clean, err
}
func (p payload) walk(path string, visit func(string, io.Reader, spec) error) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return err
	}
	if !info.Mode().IsRegular() || info.Size() != p.Bytes {
		return errors.New("설치 ZIP 파일 크기가 다릅니다")
	}
	if err = checked(io.Discard, f, p.spec); err != nil {
		return fmt.Errorf("ZIP 검증 실패 %w", err)
	}
	zr, err := zip.NewReader(f, p.Bytes)
	if err != nil {
		return err
	}
	seen := map[string]*zip.File{}
	for _, item := range zr.File {
		n := item.Name
		if seen[n] != nil {
			return fmt.Errorf("중복 항목 %q", n)
		}
		seen[n] = item
		if n == "ct1105/" && item.FileInfo().IsDir() && item.UncompressedSize64 == 0 {
			continue
		}
		s, ok := p.Files[n]
		if !ok || !item.Mode().IsRegular() || item.UncompressedSize64 != uint64(s.Bytes) {
			return fmt.Errorf("허용되지 않은 항목 %q", n)
		}
	}
	for n := range p.Files {
		if seen[n] == nil {
			return fmt.Errorf("누락된 파일 %s", n)
		}
	}
	for _, n := range order {
		item := seen[n]
		if item == nil {
			continue
		}
		r, e := item.Open()
		if e != nil {
			return e
		}
		e = visit(item.Name, r, p.Files[item.Name])
		r.Close()
		if e != nil {
			return fmt.Errorf("%s 검증 실패 %w", item.Name, e)
		}
	}
	return nil
}
func (p payload) verifyArchive(path string) error {
	return p.walk(path, func(_ string, r io.Reader, s spec) error { return checked(io.Discard, r, s) })
}
func (p payload) verifyDir(path string) error {
	st, e := os.Lstat(filepath.Join(path, "ct1105"))
	if e != nil || !st.IsDir() {
		return errors.New("ct1105 폴더가 없거나 올바르지 않습니다")
	}
	for n, s := range p.Files {
		if _, e := verifyFile(filepath.Join(path, filepath.FromSlash(n)), s, slices.Contains(bwFiles, n)); e != nil {
			return fmt.Errorf("%s 확인 실패 %w", n, e)
		}
	}
	return nil
}

// put writes every file beside the old one, reads it back and only then renames it into place.
// An interruption leaves the old or the new file, and the owner's folders are not touched.
func (p payload) put(path, dir string, free int64, bl31 []byte, recheck func() error) (err error) {
	at := func(n string) string { return filepath.Join(dir, filepath.FromSlash(n)) }
	if e := recheck(); e != nil {
		return e
	}
	old, e := inspect(dir)
	if e != nil {
		return e
	}
	var waiting []string
	started, made := false, false
	defer func() {
		if err != nil && started && recheck() == nil {
			for _, n := range waiting {
				os.Remove(at(n + partial))
			}
			if made {
				os.Remove(at("ct1105")) // refused by the system unless it is empty
			}
		}
	}()
	publish := func() error {
		if e := recheck(); e != nil {
			return e
		}
		for _, n := range waiting {
			filled, e := verifyFile(at(n+partial), p.Files[n], slices.Contains(bwFiles, n))
			if e == nil && filled != (n == bwImage && bl31 != nil) {
				e = errors.New("BL31 상태가 예상과 다릅니다")
			}
			if e != nil {
				return fmt.Errorf("%s 확인 실패 %w", n, e)
			}
		}
		if e := recheck(); e != nil {
			return e
		}
		for len(waiting) > 0 {
			n := waiting[0]
			if e := os.Rename(at(n+partial), at(n)); e != nil {
				return e
			}
			free += old.have[n]
			waiting = waiting[1:]
		}
		return nil
	}
	e = p.walk(path, func(name string, r io.Reader, s spec) error {
		if !started {
			if err := recheck(); err != nil {
				return err
			}
			var err error
			if old, err = inspect(dir); err != nil {
				return err
			}
			for n := range old.have {
				if strings.HasSuffix(n, partial) {
					if err = os.Remove(at(n)); err != nil {
						return err
					}
				}
			}
			free += old.leftover()
			if err = os.Mkdir(at("ct1105"), 0755); err != nil && !os.IsExist(err) {
				return err
			}
			started, made = true, err == nil
		}
		// Keep the old set whole as long as both fit. Otherwise exchange what is ready to make room.
		if free < s.Bytes+slack {
			if err := publish(); err != nil {
				return err
			}
			if free < s.Bytes+slack {
				return errors.New("USB 여유 공간이 부족합니다")
			}
		}
		fmt.Printf("    %-33s %7.1f MB\n", name, float64(s.Bytes)/1e6)
		w, e := os.OpenFile(at(name+partial), os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0644)
		if e != nil {
			return e
		}
		waiting = append(waiting, name)
		free -= s.Bytes
		direct.Uncached(w)
		e = checked(w, r, s)
		if e == nil && name == bwImage && bl31 != nil {
			_, e = w.WriteAt(bl31, bl31At)
		}
		if e == nil {
			e = w.Sync()
		}
		direct.DropCached(w)
		if x := w.Close(); e == nil {
			e = x
		}
		return e
	})
	if e != nil {
		return e
	}
	fmt.Printf("[3] USB에서 %d개 파일을 다시 읽어 검사합니다.\n", len(p.Files))
	if e = publish(); e != nil {
		return e
	}
	return recheck()
}

// prepare checks the chosen stick before anything is written and says what will happen to it.
// It returns the BL31 for the CT1105-BW image, or nil to leave that range zero.
func (p payload) prepare(d drive, stock string, l plan) ([]byte, error) {
	now, err := inspect(d.Path)
	if err != nil {
		return nil, err
	}
	if need := p.room(now, l.room); d.Free+now.leftover() < need {
		hint := ""
		for _, m := range modes[1:] {
			if m.folder != modes[l.mode].folder && slices.Contains(now.kept, m.folder) {
				hint += fmt.Sprintf(". 쓰지 않는 %s 폴더를 PC로 옮기면 자리가 납니다", m.folder)
			}
		}
		return nil, fmt.Errorf("USB 여유 공간이 부족합니다. %.1f GB가 필요하고 %.1f GB 남았습니다%s", float64(need)/1e9, float64(d.Free+now.leftover())/1e9, hint)
	}
	var bl31 []byte
	var from string
	if p.bw() {
		// One source only: the folder the user named, otherwise the stick itself.
		source := stock
		if source == "" {
			source = d.Path
		}
		if bl31, from, err = stockBL31(source); err != nil {
			return nil, fmt.Errorf("%w. 다른 USB를 쓰거나 --stock으로 올바른 폴더를 지정하세요", err)
		}
		if bl31 == nil && stock != "" {
			return nil, fmt.Errorf("bl31.bin이 있는 ct1105-stock-… 폴더를 찾지 못했습니다 %s", stock)
		}
		if bl31 == nil { // an earlier run with --stock, or button 3 on the TV, has already filled this stick
			if bl31 = imageBL31(filepath.Join(d.Path, bwImage)); bl31 != nil {
				from = filepath.Join(d.Path, bwImage)
			}
		}
	}
	fmt.Println()
	// A drive sold as 16 GB has about 15.5 to 16 billion bytes.
	if d.Size < 15e9 {
		fmt.Println("주의  16 GB보다 작은 USB입니다. 순정 백업이 들어가지 않을 수 있습니다. CT1105-SB 한 대에서 약 4.5 GB였고 많으면 8 GB입니다. 설치 파일 자리는 따로 필요합니다.")
	}
	if len(now.have) > 0 {
		fmt.Println("이 USB의 기존 설치 파일을 새 파일로 바꿉니다.")
	}
	for _, name := range now.kept {
		if !strings.EqualFold(name, modes[l.mode].folder) {
			fmt.Printf("그대로 둡니다  %q\n", name)
		} else if l.fresh {
			fmt.Printf("지우고 새로 만듭니다  %q\n", name)
		} else {
			fmt.Printf("데이터를 그대로 씁니다  %q\n", name)
		}
	}
	if bl31 != nil {
		fmt.Printf("CT1105-BW용 BL31을 %q에서 가져와 %s에 채웁니다.\n", from, bwImage)
	} else if p.bw() {
		fmt.Println("CT1105-BW에만 해당합니다. " + bwImage + "의 BL31은 비워 둡니다. 순정 TV에서는 설치 도우미 ③이 그 TV의 순정 영역에서 채웁니다.")
		fmt.Println("이미 LineageOS를 설치한 CT1105-BW라면 예전 USB의 ct1105-stock-… 폴더가 필요합니다. 그 폴더를 이 USB 맨 위에 복사하고 다시 실행하거나 --stock으로 지정하세요.")
	}
	return bl31, nil
}

var listDrives = drives // replaced by the tests

// selectUSB asks for everything and writes nothing. The function it returns finds the same stick again.
func (p payload) selectUSB(stock string) (l plan, bl31 []byte, again func() (drive, error), err error) {
	titles := make([]string, len(modes))
	for i, m := range modes {
		titles[i] = m.title
	}
	mode, err := choose("USB를 어떻게 쓸까요?", titles)
	if err != nil {
		return l, nil, nil, err
	}
	fmt.Println()
	list, err := listDrives()
	if err != nil {
		return l, nil, nil, err
	}
	if len(list) == 0 {
		return l, nil, nil, errors.New("사용할 USB가 없습니다. MBR 방식의 FAT32 USB를 연결하거나 수동 설치 안내를 확인하세요")
	}
	sort.Slice(list, func(i, j int) bool { return list[i].Path < list[j].Path })
	for i, d := range list {
		fmt.Printf("  [%d]  %q   %.1f GB   남은 공간 %.1f GB\n", i+1, d.Path, float64(d.Size)/1e9, float64(d.Free)/1e9)
	}
	n, err := strconv.Atoi(ask("\nUSB 번호 선택 (Enter 취소)  "))
	if err != nil || n < 1 || n > len(list) {
		return l, nil, nil, errors.New("선택 취소")
	}
	d := list[n-1]
	if _, err = inspect(d.Path); err != nil {
		return l, nil, nil, err
	}
	if l, err = planFor(mode, d.Path); err != nil {
		return l, nil, nil, err
	}
	if bl31, err = p.prepare(d, stock, l); err != nil {
		return l, nil, nil, err
	}
	again = func() (drive, error) {
		list, err := listDrives()
		if err != nil {
			return drive{}, err
		}
		for _, x := range list {
			if x.ID == d.ID && x.Path == d.Path && x.Size == d.Size {
				return x, nil
			}
		}
		return drive{}, errors.New("USB가 바뀌었거나 분리됐습니다")
	}
	fmt.Printf("\n%q에 설치 파일 %.2f GB를 복사합니다. USB를 분리하지 마세요.\n", d.Path, float64(p.required(stick{})-slack)/1e9)
	if l.room > 0 {
		fmt.Printf("이어서 USB로 구동할 시스템을 최대 %.1f GB 씁니다. 느린 USB에서는 오래 걸립니다.\n", float64(l.room)/1e9)
	}
	if !strings.EqualFold(ask("진행하려면 Y 입력 후 Enter  "), "y") {
		return l, nil, nil, errors.New("복사 취소")
	}
	return l, bl31, again, nil
}
func run(args []string) error {
	p, e := load()
	if e != nil {
		return e
	}
	models := strings.NewReplacer("CT1105-BW", "CT1105-BW(실험)", "CT1105-BB", "CT1105-BB(기판 확인)").Replace(strings.Join(p.Models, "  /  "))
	fmt.Printf("\nKT 테이블TV  ·  USB 만들기  v%s\n%s   |   Android 16 TV\n\n", p.Version, models)
	if len(args) == 1 && args[0] == "--changes" {
		fmt.Print(changes)
		return nil
	}
	if len(args) == 1 && args[0] == "selftest" {
		fmt.Println("파일 목록 정상", p.Archive, p.SHA256)
		return nil
	}
	if len(args) == 2 && args[0] == "--verify" {
		info, e := os.Stat(args[1])
		if e != nil {
			return e
		}
		if info.IsDir() {
			e = p.verifyDir(args[1])
		} else {
			e = p.verifyArchive(args[1])
		}
		if e != nil {
			return e
		}
		fmt.Printf("검증 완료 · %d개 파일 SHA-256 일치\n", len(p.Files))
		if p.bw() && info.IsDir() {
			filled, e := verifyFile(filepath.Join(args[1], bwImage), p.Files[bwImage], true)
			if e != nil {
				return e
			}
			fmt.Printf("CT1105-BW용 BL31  %s\n", map[bool]string{true: "채워져 있습니다", false: "비어 있습니다. 순정 TV에서 설치 도우미 ③이 채웁니다"}[filled])
		}
		return nil
	}
	stock := ""
	if len(args) == 2 && args[0] == "--stock" && args[1] != "" && p.bw() {
		stock = args[1]
	} else if len(args) > 0 {
		usage := "사용법  --verify ZIP파일또는USB폴더  |  --changes  |  selftest  |  인수 없이 USB 만들기"
		if p.bw() {
			usage += "  |  --stock ct1105-stock-폴더 (이미 설치한 CT1105-BW용)"
		}
		return errors.New(usage)
	}
	fmt.Println("구형 KT 소프트웨어의 CT1105 단독 표기도 지원합니다. 본체 라벨을 확인하세요.")
	if p.bw() {
		fmt.Println("CT1105-BW는 별도 부트 이미지를 쓰는 실험적 지원입니다. CT1105-BB는 TV에서 읽은 값이 확인된 기판과 같을 때만 설치됩니다.")
	}
	fmt.Println("PC에서 USB 파일만 준비합니다. 포맷하지 않습니다. 이 도구로 만든 USB는 설치 파일만 새로 바꿉니다.")
	fmt.Println("순정 백업과 USB에 저장된 LineageOS·Home Assistant 데이터는 그대로 둡니다. 다른 자료가 있으면 중단합니다.")
	fmt.Println("순정에서 설치하거나 TV 초기화를 선택하면 계정과 앱, 설정이 지워집니다.")
	fmt.Println("시스템과 앱은 v1.1.7과 같습니다. 바뀐 내용은 --changes로 확인하세요.")
	fmt.Println("이 버전은 PC와 가상 TV에서 시험했습니다. 실제 TV에서는 아직 시험하지 않았습니다.\n ")
	l, bl31, again, e := p.selectUSB(stock)
	if e != nil {
		return e
	}
	guard := func() error { _, e := again(); return e }
	fmt.Println("[1] 설치 ZIP 준비")
	path, clean, e := p.locate()
	defer clean()
	if e != nil {
		return e
	}
	fmt.Println("[2] ZIP SHA-256 대조 및 USB 복사")
	if e = p.make(path, bl31, l, again, guard); errors.Is(e, errOldSystem) {
		return e
	} else if e != nil {
		return fmt.Errorf("완료되지 않았습니다. 이 USB를 TV에 꽂지 말고 같은 USB로 다시 실행하세요. 백업 폴더는 바꾸지 않았습니다. 다른 USB로 바꿀 때는 ct1105-stock-…, ct1105-backup-…, ct1105-usb, ct1105-ha 폴더도 옮기세요. %w", e)
	}
	fmt.Printf("\nUSB 준비 완료  ·  %d개 파일 검증 통과\n", len(p.Files))
	l.next()
	return nil
}

// errOldSystem: the new system did not get onto the stick, and the one that was there still starts.
var errOldSystem = errors.New("새로 바꾸지 못했습니다. USB에 있던 시스템과 데이터는 그대로이고 이 USB를 계속 쓸 수 있습니다. 나중에 다시 실행하세요")

// make writes the release files and then the system that runs from the stick. Until all of it is there the
// stick starts nothing by itself.
func (p payload) make(path string, bl31 []byte, l plan, again func() (drive, error), guard func() error) error {
	d, e := again()
	if e != nil {
		return e
	}
	if e = setRun(d.Path, ""); e != nil {
		return e
	}
	if e = p.put(path, d.Path, d.Free, bl31, guard); e != nil {
		return e
	}
	if modes[l.mode].word == "" {
		return nil
	}
	fmt.Println("[4] " + modes[l.mode].title)
	if d, e = again(); e != nil { // with the room that is left now
		return e
	}
	if e = l.fill(d, guard); e != nil {
		// A download that failed has not touched a system that was complete before. It keeps its start.
		if guard() == nil && l.complete(d.Path) && setRun(d.Path, modes[l.mode].word) == nil {
			return fmt.Errorf("%w. %w", errOldSystem, e)
		}
		return e
	}
	if e = guard(); e != nil {
		return e
	}
	return setRun(d.Path, modes[l.mode].word)
}
func main() {
	e := run(os.Args[1:])
	if e != nil {
		fmt.Fprintln(os.Stderr, "\n중단 ·", e)
	}
	if len(os.Args) == 1 {
		fmt.Println(manual)
		ask("Enter를 누르면 종료합니다. ")
	}
	if e != nil {
		os.Exit(1)
	}
}
