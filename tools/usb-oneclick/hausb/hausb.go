// SPDX-License-Identifier: MIT

// Package hausb puts Home Assistant on a FAT32 stick from which the TV runs it without installing
// anything. It downloads the official container image from its own registry, turns its layers into one
// read-only EROFS image and adds an empty ext4 image for the person's data. It writes ordinary files only,
// into the folder ct1105-ha of a mounted stick, and never touches anything else there.
//
//	rel, err := hausb.Latest(ctx, opts)     // which version, how large
//	state, err := hausb.Query(stick)        // what is on the stick now
//	need := hausb.Needed(rel, state, opts)  // room on the stick and on the PC
//	state, err = hausb.Prepare(ctx, rel, opts)
package hausb

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/direct"
)

const (
	// Folder is where everything lives on the stick.
	Folder = "ct1105-ha"

	infoFile   = "ha.txt"
	rootFile   = "rootfs.img"
	envFile    = "etc/ct1105-ha.env" // inside rootfs.img, read by run-ha
	unfinished = ".ct1105-new"
	slack      = 16 << 20
)

var dataFiles = []string{"data.000", "data.001"}

// Step tells what Prepare is doing. The text is meant for the person.
type Step string

const (
	StepCheck    Step = "기존 USB 파일 확인"
	StepDownload Step = "Home Assistant 내려받기"
	StepUnpack   Step = "이미지 풀기"
	StepWrite    Step = "USB에 쓰기"
	StepVerify   Step = "USB에서 다시 읽어 확인"
)

// Progress is one report; Done and Total are bytes within the step.
type Progress struct {
	Step        Step
	Done, Total int64
}

// Options for Latest, Needed and Prepare. The zero value of every field but Stick is usable.
type Options struct {
	Stick string // mount point of the stick
	Free  int64  // free bytes on the stick now; 0 means unknown and is not checked

	Tag    string // version to look up, default "stable"
	Digest string // "sha256:..." of an image index or manifest: take exactly this one instead

	Data  int64 // size for a new data image, one of DataSizes; default the smallest
	Fresh bool  // throw the person's Home Assistant data on the stick away and start anew

	Cache     string // folder on the PC for downloads, default in the user's cache folder
	KeepCache bool   // keep the downloads after success

	Progress func(Progress)

	// Check tells whether Stick is still the stick the person chose: a download takes long enough to plug
	// another one in at the same place. It is asked before anything is removed, written or renamed there.
	Check func() error

	Registry string       // other registry with the same repository, for tests; https only
	HTTP     *http.Client // for tests
	Now      func() time.Time
}

// State is what the stick holds.
type State struct {
	Installed bool      // complete: ha.txt fits the files
	Version   string    // of Home Assistant
	Image     string    // digest of the container image
	Made      time.Time // when this PC wrote it
	RootFS    int64     // size of rootfs.img
	Data      int64     // size of the person's data image, 0 if there is none
	// DataBroken means that data.* exists but is not complete. Prepare then refuses unless Fresh is set.
	DataBroken bool

	rootSum string
	left    int64 // bytes of unfinished files
}

// Query reads the stick without changing it. Sizes are compared, not contents.
func Query(stick string) (State, error) {
	var s State
	dir := filepath.Join(stick, Folder)
	entries, err := os.ReadDir(dir)
	if os.IsNotExist(err) {
		return s, nil
	}
	if err != nil {
		return s, err
	}
	size := map[string]int64{}
	for _, e := range entries {
		if info, err := e.Info(); err == nil && info.Mode().IsRegular() {
			name := strings.ToLower(e.Name())
			size[name] = info.Size()
			if strings.HasSuffix(name, unfinished) {
				s.left += info.Size()
			}
		}
	}
	s.RootFS = size[rootFile]
	if first, ok := size[dataFiles[0]]; ok {
		second, two := size[dataFiles[1]]
		known, good := dataSize(first + second)
		s.Data = first + second
		s.DataBroken = !good || len(known.split) != 1+btoi(two) || known.split[0] != first || !isExt4(filepath.Join(dir, dataFiles[0]))
	}
	text, err := os.ReadFile(filepath.Join(dir, infoFile))
	if os.IsNotExist(err) {
		return s, nil
	}
	if err != nil {
		return s, err
	}
	info, err := parseInfo(string(text))
	if err != nil {
		return s, nil // an unreadable ha.txt is an unfinished stick
	}
	s.Version, s.Image, s.Made, s.rootSum = info.version, info.image, time.Unix(info.made, 0), info.rootSum
	// Our own runs remove ha.txt before they touch the data. With it, a missing first part is a loss to report.
	if _, ok := size[dataFiles[0]]; !ok {
		s.Data, s.DataBroken = size[dataFiles[1]], true
	}
	var total int64
	for _, n := range info.data {
		total += n
	}
	s.Installed = size[rootFile] == info.rootSize && !s.DataBroken && s.Data == total && s.Data > 0
	return s, nil
}

func btoi(b bool) int {
	if b {
		return 1
	}
	return 0
}

func isExt4(path string) bool {
	f, err := os.Open(path)
	if err != nil {
		return false
	}
	defer f.Close()
	b := make([]byte, 2)
	_, err = f.ReadAt(b, 1024+56)
	return err == nil && b[0] == 0x53 && b[1] == 0xEF
}

// info is ha.txt. run-ha on the TV reads the same lines in the same order.
type info struct {
	version, image string
	made           int64
	rootSize       int64
	rootSum        string
	data           []int64
}

func (i info) String() string {
	var b strings.Builder
	fmt.Fprintf(&b, "ct1105-ha 1\nversion %s\nimage %s\nmade %d\n%s %d %s\n", i.version, i.image, i.made, rootFile, i.rootSize, i.rootSum)
	for n, size := range i.data {
		fmt.Fprintf(&b, "%s %d\n", dataFiles[n], size)
	}
	return b.String()
}

var infoForm = regexp.MustCompile(`^ct1105-ha 1\nversion ([A-Za-z0-9._+-]{1,40})\nimage (sha256:[0-9a-f]{64})\nmade ([0-9]{1,12})\n` +
	`rootfs\.img ([0-9]{1,12}) ([0-9a-f]{64})\ndata\.000 ([0-9]{1,12})\n(?:data\.001 ([0-9]{1,12})\n)?$`)

func parseInfo(text string) (info, error) {
	m := infoForm.FindStringSubmatch(text)
	if m == nil {
		return info{}, errors.New("ha.txt 형식 오류")
	}
	number := func(s string) int64 { n, _ := strconv.ParseInt(s, 10, 64); return n }
	i := info{version: m[1], image: m[2], made: number(m[3]), rootSize: number(m[4]), rootSum: m[5], data: []int64{number(m[6])}}
	if m[7] != "" {
		i.data = append(i.data, number(m[7]))
	}
	return i, nil
}

func (o Options) tag() (string, error) {
	tag := o.Tag
	if tag == "" {
		tag = "stable"
	}
	if !tagForm.MatchString(tag) || o.Digest != "" && !digestForm.MatchString(o.Digest) {
		return "", errors.New("Home Assistant 버전 지정이 올바르지 않습니다")
	}
	return tag, nil
}

func (o Options) dataSize() (DataSize, error) {
	if o.Data == 0 {
		return sizes[0], nil
	}
	if s, ok := dataSize(o.Data); ok {
		return s, nil
	}
	return DataSize{}, errors.New("데이터 공간의 크기가 올바르지 않습니다")
}

func (o Options) report(step Step, done, total int64) {
	if o.Progress != nil {
		o.Progress(Progress{step, done, total})
	}
}

func (o Options) check() error {
	if o.Check == nil {
		return nil
	}
	return o.Check()
}

// Latest asks the registry which version the tag or digest stands for. It downloads a few kilobytes.
func Latest(ctx context.Context, o Options) (*Release, error) {
	tag, err := o.tag()
	if err != nil {
		return nil, err
	}
	r, err := newRegistry(o.Registry, o.HTTP)
	if err != nil {
		return nil, err
	}
	return r.resolve(ctx, tag, o.Digest)
}

// Need is the room that Prepare wants.
type Need struct {
	Stick int64 // free bytes on the stick, after what Prepare itself clears away
	PC    int64 // in the cache folder
}

// Needed estimates before the download: a registry tells only the packed size. Prepare checks the exact
// size before it writes to the stick.
func Needed(rel *Release, s State, o Options) Need {
	root := min(rel.Download*4, maxImage)
	n := Need{PC: rel.Download + root, Stick: root - s.RootFS - s.left + slack}
	if s.Installed && s.Image == rel.Image {
		n = Need{}
	}
	switch size, err := o.dataSize(); {
	case err != nil:
	case s.Data == 0:
		n.Stick += size.Bytes
	case o.Fresh:
		n.Stick += size.Bytes - s.Data
	}
	n.Stick = max(n.Stick, 0)
	return n
}

// Prepare makes the stick run the given release; rel nil means Latest. Data of an earlier Home Assistant
// stays, unless o.Fresh is set. ha.txt is written last, so a stick that was interrupted at any point is
// not Installed, and running Prepare again finishes it. Downloads are continued, not repeated.
func Prepare(ctx context.Context, rel *Release, o Options) (State, error) {
	var none State
	size, err := o.dataSize()
	if err != nil {
		return none, err
	}
	if info, err := os.Stat(o.Stick); err != nil || !info.IsDir() {
		return none, errors.New("USB를 찾을 수 없습니다")
	}
	state, err := Query(o.Stick)
	if err != nil {
		return none, err
	}
	if state.DataBroken && !o.Fresh {
		return none, errors.New("USB에 있는 Home Assistant 데이터(data.000, data.001)가 온전하지 않습니다. 지우지 않고 중단합니다")
	}
	if rel == nil {
		if rel, err = Latest(ctx, o); err != nil {
			return none, err
		}
	}
	dir := filepath.Join(o.Stick, Folder)
	if err = o.check(); err != nil {
		return none, err
	}
	if err = os.MkdirAll(dir, 0o755); err != nil {
		return none, err
	}
	if err = clean(dir, unfinished); err != nil {
		return none, err
	}
	free := o.Free + state.left

	// The same release again: read it once and keep it if it is whole.
	rootOK := false
	if state.Image == rel.Image && state.RootFS > 0 && state.rootSum != "" {
		sum, err := hashStick(ctx, filepath.Join(dir, rootFile), func(n int64) { o.report(StepCheck, n, state.RootFS) })
		if err != nil {
			return none, err
		}
		rootOK = sum == state.rootSum
	}
	newData := state.Data == 0 || o.Fresh
	if rootOK && !newData && state.Installed {
		return state, o.check()
	}

	var img *image
	finish := func() {}
	if !rootOK {
		if img, finish, err = o.unpack(ctx, rel); err != nil {
			return none, err
		}
		defer func() { finish() }()
	}

	// That took minutes to hours. What was decided above has to fit the stick that is there now.
	now, err := Query(o.Stick)
	if e := o.check(); e != nil {
		return none, e
	}
	if err != nil {
		return none, err
	}
	if now.Data != state.Data || now.DataBroken != state.DataBroken || now.Image != state.Image || now.RootFS != state.RootFS {
		return none, errors.New("준비하는 동안 USB의 Home Assistant 파일이 달라졌습니다. 아무것도 지우지 않고 중단합니다. 처음에 고른 USB만 꽂고 다시 실행하세요")
	}

	// Room. The new image goes next to the old one if it fits, otherwise the old one goes first.
	need, give := int64(slack), int64(0)
	if img != nil {
		need += img.size()
	}
	if newData {
		need += size.Bytes
		give += state.Data
	}
	replace := img != nil && state.RootFS > 0 && free+give < need
	if replace {
		give += state.RootFS
	}
	if o.Free > 0 && free+give < need {
		return none, fmt.Errorf("USB 공간이 부족합니다 (필요 %.1f GB, 사용 가능 %.1f GB)", float64(need)/1e9, float64(free+give)/1e9)
	}

	next := info{version: rel.Version, image: rel.Image, made: o.now().Unix(), rootSize: state.RootFS, rootSum: state.rootSum}
	path := func(name string) string { return filepath.Join(dir, name) }
	total := int64(0)
	if img != nil {
		total += img.size()
	}
	if newData {
		total += size.Bytes
	}
	w := &writer{ctx: ctx, o: o, total: total}

	// From here on the stick is not a finished one until ha.txt is back.
	if replace || newData && state.Data > 0 {
		if err = remove(path(infoFile)); err != nil {
			return none, err
		}
	}
	if replace {
		if err = remove(path(rootFile)); err != nil {
			return none, err
		}
	}
	if newData {
		// data.000 last: without it data.001 counts for nothing.
		for _, name := range dataFiles {
			if err = remove(path(name)); err != nil {
				return none, err
			}
		}
		t, err := size.load()
		if err != nil {
			return none, err
		}
		from := int64(0)
		for i, n := range size.split {
			if _, err = w.file(path(dataFiles[i]), n, t.reader(from, n)); err != nil {
				return none, err
			}
			from += n
			next.data = append(next.data, n)
		}
	} else {
		known, _ := dataSize(state.Data)
		next.data = known.split
	}
	if img != nil {
		pr, pw := io.Pipe()
		go func() {
			pw.CloseWithError(img.write(ctx, pw, imageUUID(rel.Image), max(rel.Created.Unix(), 0), nil))
		}()
		next.rootSize = img.size()
		next.rootSum, err = w.file(path(rootFile), next.rootSize, pr)
		pr.Close()
		if err != nil {
			return none, err
		}
	}

	// Everything new is on the stick and was read back. Now the names, then ha.txt.
	if err = o.check(); err != nil {
		return none, err
	}
	if err = remove(path(infoFile)); err != nil {
		return none, err
	}
	if img != nil {
		if err = rename(path(rootFile)); err != nil {
			return none, err
		}
	}
	if newData {
		for i := len(size.split) - 1; i >= 0; i-- {
			if err = rename(path(dataFiles[i])); err != nil {
				return none, err
			}
		}
	}
	text := next.String()
	small := &writer{ctx: ctx, o: Options{Check: o.Check}}
	if _, err = small.file(path(infoFile), int64(len(text)), strings.NewReader(text)); err != nil {
		return none, err
	}
	if err = rename(path(infoFile)); err != nil {
		return none, err
	}
	if state, err = Query(o.Stick); err == nil && !state.Installed {
		err = errors.New("USB를 다시 읽은 결과가 쓴 내용과 다릅니다")
	}
	if err == nil && img != nil && !o.KeepCache {
		finish()
		finish = func() {}
		o.dropCache()
	}
	return state, err
}

func (o Options) now() time.Time {
	if o.Now != nil {
		return o.Now()
	}
	return time.Now()
}

func imageUUID(digest string) (id [16]byte) {
	sum := sha256.Sum256([]byte(Folder + " " + digest))
	copy(id[:], sum[:])
	id[6], id[8] = id[6]&0x0f|0x80, id[8]&0x3f|0x80 // an RFC 9562 version 8 UUID
	return id
}

func (o Options) cacheDir() (string, error) {
	if o.Cache != "" {
		return o.Cache, nil
	}
	base, err := os.UserCacheDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(base, "KT-TableTV-HomeAssistant"), nil
}

var cacheName = regexp.MustCompile(`^(sha256-[0-9a-f]{64}(\.part)?|spool-[0-9]+)$`)

// dropCache removes our own files and the folder if nothing else is in it.
func (o Options) dropCache() {
	dir, err := o.cacheDir()
	if err != nil {
		return
	}
	entries, _ := os.ReadDir(dir)
	for _, e := range entries {
		if cacheName.MatchString(e.Name()) {
			os.Remove(filepath.Join(dir, e.Name()))
		}
	}
	os.Remove(dir)
}

// unpack downloads the layers and lays the image out. finish removes the spool file.
func (o Options) unpack(ctx context.Context, rel *Release) (img *image, finish func(), err error) {
	dir, err := o.cacheDir()
	if err != nil {
		return nil, nil, err
	}
	if err = os.MkdirAll(dir, 0o700); err != nil {
		return nil, nil, err
	}
	reg, err := newRegistry(o.Registry, o.HTTP)
	if err != nil {
		return nil, nil, err
	}
	files := make([]string, len(rel.layers))
	before := int64(0)
	for i, l := range rel.layers {
		if files[i], err = reg.fetch(ctx, l, dir, func(n int64) { o.report(StepDownload, before+n, rel.Download) }); err != nil {
			return nil, nil, err
		}
		before += l.Size
	}
	if old, _ := filepath.Glob(filepath.Join(dir, "spool-*")); len(old) > 0 {
		for _, name := range old { // of an interrupted run
			if cacheName.MatchString(filepath.Base(name)) {
				os.Remove(name)
			}
		}
	}
	spool, err := os.CreateTemp(dir, "spool-")
	if err != nil {
		return nil, nil, err
	}
	drop := func() { spool.Close(); os.Remove(spool.Name()) }
	defer func() {
		if err != nil {
			drop()
		}
	}()
	t := newTree(spool)
	before = 0
	for i, l := range rel.layers {
		if err = t.applyFile(ctx, files[i], l.MediaType, rel.config.RootFS.DiffIDs[i], i, func(n int64) {
			o.report(StepUnpack, min(before+n, rel.Download), rel.Download)
		}); err != nil {
			return nil, nil, fmt.Errorf("이미지 풀기 (%d/%d): %w", i+1, len(rel.layers), err)
		}
		before += l.Size
	}
	if err = t.prepare(rel.config.Config.Env, rel.Created); err != nil {
		return nil, nil, err
	}
	img, err = t.layout()
	return img, drop, err
}

// clean removes our unfinished files.
func clean(dir, suffix string) error {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return err
	}
	for _, e := range entries {
		if strings.HasSuffix(strings.ToLower(e.Name()), suffix) && e.Type().IsRegular() {
			if err = os.Remove(filepath.Join(dir, e.Name())); err != nil {
				return err
			}
		}
	}
	return nil
}

func remove(path string) error {
	if err := os.Remove(path); err != nil && !os.IsNotExist(err) {
		return err
	}
	return nil
}

func rename(path string) error { return os.Rename(path+unfinished, path) }

// writer puts files on the stick under an unfinished name and reads each back.
type writer struct {
	ctx         context.Context
	o           Options
	total       int64
	wrote, read int64
}

func (w *writer) file(path string, size int64, src io.Reader) (sum string, err error) {
	if err = w.o.check(); err != nil {
		return "", err
	}
	name := path + unfinished
	f, err := os.OpenFile(name, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o644)
	if err != nil {
		return "", err
	}
	defer func() {
		if err != nil {
			f.Close()
			if w.o.check() == nil {
				os.Remove(name)
			}
		}
	}()
	direct.Uncached(f)
	h := sha256.New()
	n, err := copyContext(w.ctx, io.MultiWriter(f, h), src, func(n int64) { w.o.report(StepWrite, w.wrote+n, w.total) })
	if err != nil {
		return "", fmt.Errorf("USB 쓰기 오류: %w", err)
	}
	if n != size {
		return "", errors.New("USB에 쓴 크기가 다릅니다")
	}
	if err = f.Sync(); err != nil {
		return "", fmt.Errorf("USB 쓰기 오류: %w", err)
	}
	direct.DropCached(f)
	if err = f.Close(); err != nil {
		return "", fmt.Errorf("USB 쓰기 오류: %w", err)
	}
	sum = hex.EncodeToString(h.Sum(nil))
	got, err := hashStick(w.ctx, name, func(n int64) { w.o.report(StepVerify, w.read+n, w.total) })
	if err != nil {
		return "", fmt.Errorf("USB 읽기 오류: %w", err)
	}
	if got != sum {
		return "", errors.New("USB에서 다시 읽은 내용이 쓴 내용과 다릅니다. 다른 USB를 사용하세요")
	}
	w.wrote += size
	w.read += size
	return sum, nil
}

func hashStick(ctx context.Context, path string, progress func(int64)) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	direct.Uncached(f)
	h := sha256.New()
	_, err = copyContext(ctx, h, f, progress)
	return hex.EncodeToString(h.Sum(nil)), err
}
