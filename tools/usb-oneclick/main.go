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
	"io"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strconv"
	"strings"
	"time"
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

const version = "1.1.7"
const repo = "https://github.com/dasjjl-svg/KT_TABLE_TV"
const base = repo + "/releases/download/v" + version + "/"
const manual = repo + "/blob/v" + version + "/docs/USB_INSTALL_KO.md"

var top = []string{"README.txt", "THIRD_PARTY_NOTICES.md", "ct1105", "ct1105.img", "SmartFactory.apk"}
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
	if p.Version != version || p.Archive != "CT1105-USB-Installer-v"+version+".zip" ||
		!slices.Equal(p.Models, []string{"CT1105-SB", "CT1105-LW", "CT1105"}) ||
		!validSpec(p.spec) || len(p.Files) != 11 {
		return p, errors.New("내장 파일 목록 오류")
	}
	for _, name := range []string{"SmartFactory.apk", "ct1105.img", "README.txt", "THIRD_PARTY_NOTICES.md", "ct1105/system.img", "ct1105/boot.img", "ct1105/cache.pack", "ct1105/env.bin", "ct1105/manifest.txt", "ct1105/tmpdata.pack", "ct1105/userdata.pack"} {
		if !validSpec(p.Files[name]) {
			return p, fmt.Errorf("내장 파일 정보 오류 %s", name)
		}
	}
	return p, nil
}
func (p payload) required() int64 {
	n := int64(16 << 20)
	for _, s := range p.Files {
		n += s.Bytes
	}
	return n
}
func checked(dst io.Writer, src io.Reader, s spec) error {
	h := sha256.New()
	n, e := io.Copy(io.MultiWriter(dst, h), io.LimitReader(src, s.Bytes+1))
	if e != nil {
		return e
	}
	if n != s.Bytes || hex.EncodeToString(h.Sum(nil)) != s.SHA256 {
		return errors.New("크기 또는 SHA-256 불일치")
	}
	return nil
}
func verifyFile(path string, s spec) error {
	info, e := os.Lstat(path)
	if e != nil {
		return e
	}
	if !info.Mode().IsRegular() || info.Size() != s.Bytes {
		return fmt.Errorf("일반 파일 또는 크기 확인 실패 %s", path)
	}
	f, e := os.Open(path)
	if e != nil {
		return e
	}
	defer f.Close()
	return checked(io.Discard, f, s)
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
	seen := map[string]bool{}
	for _, item := range zr.File {
		n := item.Name
		if seen[n] {
			return fmt.Errorf("중복 항목 %q", n)
		}
		seen[n] = true
		if n == "ct1105/" && item.FileInfo().IsDir() && item.UncompressedSize64 == 0 {
			continue
		}
		s, ok := p.Files[n]
		if !ok || !item.Mode().IsRegular() || item.UncompressedSize64 != uint64(s.Bytes) {
			return fmt.Errorf("허용되지 않은 항목 %q", n)
		}
	}
	for n := range p.Files {
		if !seen[n] {
			return fmt.Errorf("누락된 파일 %s", n)
		}
	}
	for _, item := range zr.File {
		if item.Name == "ct1105/" {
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
		if e := verifyFile(filepath.Join(path, filepath.FromSlash(n)), s); e != nil {
			return fmt.Errorf("%s 확인 실패 %w", n, e)
		}
	}
	return nil
}
func available(path string) error {
	entries, e := os.ReadDir(path)
	if e != nil {
		return e
	}
	for _, ent := range entries {
		switch strings.ToLower(ent.Name()) {
		case ".spotlight-v100", ".fseventsd", ".trashes", ".ds_store", "system volume information", "$recycle.bin", "lost+found":
			continue
		}
		return fmt.Errorf("빈 USB가 필요합니다. 기존 항목 %q을 확인하세요", ent.Name())
	}
	return nil
}
func (p payload) put(path, dir string, recheck func() error) error {
	if e := recheck(); e != nil {
		return e
	}
	if e := available(dir); e != nil {
		return e
	}
	var stage string
	e := p.walk(path, func(name string, r io.Reader, s spec) error {
		if stage == "" {
			if err := recheck(); err != nil {
				return err
			}
			if err := available(dir); err != nil {
				return err
			}
			var err error
			stage, err = os.MkdirTemp(dir, ".ct1105-")
			if err != nil {
				return err
			}
			if err = os.Mkdir(filepath.Join(stage, "ct1105"), 0755); err != nil {
				return err
			}
		}
		fmt.Printf("    %-33s %7.1f MB\n", name, float64(s.Bytes)/1e6)
		w, e := os.OpenFile(filepath.Join(stage, filepath.FromSlash(name)), os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0644)
		if e != nil {
			return e
		}
		e = checked(w, r, s)
		if e == nil {
			e = w.Sync()
		}
		if x := w.Close(); e == nil {
			e = x
		}
		return e
	})
	if e != nil {
		return e
	}
	fmt.Println("[3/3] USB에서 11개 파일을 다시 읽어 검사합니다.")
	if e = recheck(); e != nil {
		return e
	}
	if e = p.verifyDir(stage); e != nil {
		return e
	}
	if e = recheck(); e != nil {
		return e
	}
	// Publish the installer image and stock entry point last. Never replace an old set.
	for _, n := range top {
		to := filepath.Join(dir, n)
		if _, err := os.Lstat(to); !os.IsNotExist(err) {
			return fmt.Errorf("대상 경로가 이미 있거나 사용할 수 없습니다 %s", to)
		}
		if e = os.Rename(filepath.Join(stage, n), to); e != nil {
			return e
		}
	}
	if e = os.Remove(stage); e != nil {
		return e
	}
	return recheck()
}
func (p payload) selectUSB() (drive, func() error, error) {
	var zero drive
	list, err := drives()
	if err != nil {
		return zero, nil, err
	}
	if len(list) == 0 {
		return zero, nil, errors.New("사용할 USB가 없습니다. MBR 방식의 FAT32 USB를 연결하거나 수동 설치 안내를 확인하세요")
	}
	sort.Slice(list, func(i, j int) bool { return list[i].Path < list[j].Path })
	for i, d := range list {
		fmt.Printf("  [%d]  %q   %.1f GB   남은 공간 %.1f GB\n", i+1, d.Path, float64(d.Size)/1e9, float64(d.Free)/1e9)
	}
	n, err := strconv.Atoi(ask("\nUSB 번호 선택 (Enter 취소)  "))
	if err != nil || n < 1 || n > len(list) {
		return zero, nil, errors.New("선택 취소")
	}
	d := list[n-1]
	if d.Free < p.required() {
		return zero, nil, errors.New("USB 여유 공간이 부족합니다")
	}
	if err := available(d.Path); err != nil {
		return zero, nil, err
	}
	guard := func() error {
		again, err := drives()
		if err != nil {
			return err
		}
		for _, x := range again {
			if x.ID == d.ID && x.Path == d.Path && x.Size == d.Size {
				return nil
			}
		}
		return errors.New("USB가 바뀌었거나 분리됐습니다")
	}
	fmt.Printf("\n%q에 %.2f GB를 복사합니다. USB를 분리하지 마세요.\n", d.Path, float64(p.required()-(16<<20))/1e9)
	if !strings.EqualFold(ask("진행하려면 Y 입력 후 Enter  "), "y") {
		return zero, nil, errors.New("복사 취소")
	}
	return d, guard, nil
}
func run(args []string) error {
	p, e := load()
	if e != nil {
		return e
	}
	fmt.Printf("\nKT 테이블TV  ·  USB 만들기  v%s\n%s   |   Android 16 TV\n\n", p.Version, strings.Join(p.Models, "  /  "))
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
		fmt.Println("검증 완료 · 11개 파일 SHA-256 일치")
		return nil
	}
	if len(args) > 0 {
		return errors.New("사용법  --verify ZIP파일또는USB폴더  |  --changes  |  selftest  |  인수 없이 USB 만들기")
	}
	fmt.Println("구형 KT 소프트웨어의 CT1105 단독 표기도 지원합니다. 본체 라벨을 확인하세요.")
	fmt.Println("PC에서 USB 파일만 준비합니다. 포맷하지 않으며 기존 자료가 있는 USB는 제외합니다.")
	fmt.Println("순정에서 설치하거나 TV 초기화를 선택하면 계정과 앱, 설정이 지워집니다.")
	fmt.Println("사진·배경화면과 빠른 설정을 업데이트했습니다. 상세 내역은 --changes로 확인하세요.")
	fmt.Println("최종 USB 실기 설치, LW와 구형 KT 소프트웨어에서의 첫 부팅은 미검증입니다.\n ")
	target, guard, e := p.selectUSB()
	if e != nil {
		return e
	}
	fmt.Println("[1/3] 설치 ZIP 준비")
	path, clean, e := p.locate()
	defer clean()
	if e != nil {
		return e
	}
	fmt.Println("[2/3] ZIP SHA-256 대조 및 USB 복사")
	if e = p.put(path, target.Path, guard); e != nil {
		return fmt.Errorf("완료되지 않았습니다. 이 USB를 TV에 꽂지 말고 빈 USB로 다시 시도하세요. %w", e)
	}
	fmt.Println("\nUSB 준비 완료  ·  11개 파일 검증 통과")
	fmt.Println("USB를 안전하게 꺼내세요. TV에서 백업 후 설치할 방법을 선택하세요.")
	return nil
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
