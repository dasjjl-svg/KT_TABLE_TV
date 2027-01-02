// SPDX-License-Identifier: MIT

// Package lineageusb puts the writable half of LineageOS on a FAT32 stick, so that the TV can run it from there
// without installing anything. It expands the three packs of a release into ordinary files in the folder ct1105-usb
// of a mounted stick and never touches anything else there. system.img is used by the TV as it is.
//
//	state, err := lineageusb.Query(stick)                                // what is on the stick now
//	room := lineageusb.Needed(state, fresh, lineageusb.ReleaseBytes)     // bytes that have to be free
//	state, err = lineageusb.Prepare(ctx, lineageusb.Options{Stick: stick, Fresh: fresh})
//
// The files hold the person's accounts and settings as soon as the TV has run from them. Prepare leaves a complete
// set alone unless Fresh is set.
package lineageusb

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"

	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/direct"
)

const (
	// Folder is where everything lives on the stick.
	Folder = "ct1105-usb"
	// PartSize is the largest part: a whole number of 4 MiB blocks below the 4 GiB limit of FAT32.
	PartSize = 4290772992
	// ReleaseBytes is what the three images of a release take: userdata, metadata and cache.
	ReleaseBytes = 6017777664 + 83886080 + 268435456

	listFile   = "usb.txt"
	listHead   = "ct1105-usb 1"
	unfinished = listFile + ".ct1105-new" // stands for usb.txt while the set is being written
	slack      = 16 << 20

	packMagic = "CT1105PACK1\x00\x00\x00\x00\x00"
	packHead  = 32
	packBlock = 4 << 20
	maxImage  = 1 << 40
)

// The images of a set, in the order of usb.txt, and the packs they come from. Only userdata may have several parts.
var images = []struct{ name, pack string }{{"userdata", "userdata.pack"}, {"metadata", "tmpdata.pack"}, {"cache", "cache.pack"}}

var partName = regexp.MustCompile(`^(userdata|metadata|cache)\.([0-9]{3})$`)

// Step tells what Prepare is doing. The text is meant for the person.
type Step string

const (
	StepWrite  Step = "USB용 LineageOS 데이터 쓰기"
	StepVerify Step = "USB에서 다시 읽어 확인"
)

// Progress is one report; Done and Total are bytes within the step, over all images.
type Progress struct {
	Step        Step
	Done, Total int64
}

// Options for Prepare. Only Stick is required.
type Options struct {
	Stick    string // mount point of the stick
	Packs    string // folder with userdata.pack, tmpdata.pack and cache.pack; default ct1105 on the stick
	Free     int64  // free bytes on the stick now; 0 means unknown and is not checked
	Fresh    bool   // throw the person's LineageOS data on the stick away and start anew
	Progress func(Progress)

	// Check tells whether Stick is still the stick the person chose: writing takes long enough to plug another
	// one in at the same place. It is asked before anything is removed or written there.
	Check func() error
}

func (o Options) check() error {
	if o.Check == nil {
		return nil
	}
	return o.Check()
}

// File is one line of usb.txt.
type File struct {
	Name  string
	Bytes int64
}

// State is what the stick holds.
type State struct {
	Installed bool   // complete: usb.txt fits the files. This is the person's system.
	Damaged   bool   // files of a set that is not complete, and not left by an interrupted Prepare either
	Files     []File // of a complete set
	Bytes     int64  // what ct1105-usb takes now

	marked bool // an interrupted Prepare left its mark
}

// Query reads the stick without changing it. Sizes and file system marks are checked, not contents.
// A folder with files that are not ours, and links in it, are errors.
func Query(stick string) (State, error) {
	var s State
	dir := filepath.Join(stick, Folder)
	info, err := os.Lstat(dir)
	if os.IsNotExist(err) {
		return s, nil
	}
	if err != nil {
		return s, err
	}
	if !info.IsDir() {
		return s, fmt.Errorf("USB의 %s가 폴더가 아닙니다. 확인한 뒤 옮겨 주세요", Folder)
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return s, err
	}
	size := map[string]int64{}
	for _, e := range entries {
		// FAT ignores case. macOS keeps the extended attributes of X in ._X there.
		name, sidecar := strings.CutPrefix(strings.ToLower(e.Name()), "._")
		ours := name == listFile || name == unfinished || partName.MatchString(name)
		if name == ".ds_store" && e.Type().IsRegular() || sidecar && ours && e.Type().IsRegular() {
			continue
		}
		if sidecar || !ours || !e.Type().IsRegular() {
			return s, fmt.Errorf("USB의 %s 폴더에 이 도구가 만들지 않은 %q이 있습니다. 확인한 뒤 옮겨 주세요", Folder, e.Name())
		}
		info, err := e.Info()
		if err != nil {
			return s, err
		}
		size[name] = info.Size()
		s.Bytes += info.Size()
	}
	_, s.marked = size[unfinished]
	_, listed := size[listFile]
	delete(size, unfinished)
	delete(size, listFile)
	if listed {
		text, err := os.ReadFile(filepath.Join(dir, listFile))
		if err != nil {
			return s, err
		}
		files, err := parseList(string(text))
		if err == nil && len(files) == len(size) && !slices.ContainsFunc(files, func(f File) bool { return size[f.Name] != f.Bytes }) {
			s.Installed, s.Files = true, files
			for _, image := range images {
				if s.Installed, err = isExt4(filepath.Join(dir, image.name+".000")); err != nil {
					return s, err
				} else if !s.Installed {
					break
				}
			}
		}
	}
	if !s.Installed {
		s.Files = nil
		s.Damaged = listed || len(size) > 0 && !s.marked
	}
	return s, nil
}

// parseList takes exactly what Prepare writes; run-lineage on the TV is as strict.
func parseList(text string) ([]File, error) {
	lines := strings.Split(strings.TrimSuffix(text, "\n"), "\n")
	var files []File
	next := 0 // images seen so far
	for n, line := range lines[1:] {
		name, bytes, _ := strings.Cut(line, " ")
		size, err := strconv.ParseInt(bytes, 10, 64)
		if err != nil || size <= 0 || size >= 1<<32 || size%4096 != 0 || strconv.FormatInt(size, 10) != bytes {
			return nil, fmt.Errorf("%s: line %d", listFile, n+2)
		}
		if next < len(images) && name == images[next].name+".000" {
			next++
		} else if next != 1 || name != fmt.Sprintf("%s.%03d", images[0].name, len(files)) {
			return nil, fmt.Errorf("%s: line %d", listFile, n+2)
		}
		files = append(files, File{name, size})
	}
	if lines[0] != listHead || next != len(images) {
		return nil, errors.New(listFile + ": incomplete")
	}
	return files, nil
}

func isExt4(path string) (bool, error) {
	f, err := os.Open(path)
	if err != nil {
		return false, err
	}
	defer f.Close()
	var magic [2]byte
	if _, err = f.ReadAt(magic[:], 1024+56); err != nil && err != io.EOF {
		return false, err
	}
	return magic == [2]byte{0x53, 0xef}, nil
}

// Needed is the number of bytes that must be free on the stick before Prepare, 0 when it keeps what is there.
// image is the size of all images together: ReleaseBytes, or the sum of ImageBytes of the packs.
func Needed(s State, fresh bool, image int64) int64 {
	if s.Installed && !fresh {
		return 0
	}
	return max(image+slack-s.Bytes, 0) // the old files go first
}

// Prepare makes the set, or keeps a complete one. usb.txt is written last: a run that was interrupted leaves none,
// and the next one starts over. It needs the packs of a release that was already checked against its manifest.
func Prepare(ctx context.Context, o Options) (State, error) {
	s, err := Query(o.Stick)
	if err != nil {
		return s, err
	}
	dir := filepath.Join(o.Stick, Folder)
	if s.Installed && !o.Fresh {
		if s.marked {
			if err = o.check(); err != nil {
				return s, err
			}
			os.Remove(filepath.Join(dir, unfinished)) // a fresh start that stopped before it threw anything away
		}
		return s, nil
	}
	if s.Damaged && !o.Fresh {
		return s, errors.New("USB에 있는 LineageOS 데이터가 온전하지 않습니다. 필요한 것이 있으면 먼저 복사하고, 새로 만들려면 처음부터 만들기를 고르세요")
	}
	if o.Packs == "" {
		o.Packs = filepath.Join(o.Stick, "ct1105")
	}
	packs := make([]*pack, len(images))
	var total int64
	for i, image := range images {
		f, err := os.Open(filepath.Join(o.Packs, image.pack))
		if err != nil {
			return s, err
		}
		defer f.Close()
		info, err := f.Stat()
		if err != nil {
			return s, err
		}
		if packs[i], err = openPack(f, info.Size()); err != nil {
			return s, fmt.Errorf("%s: %w", image.pack, err)
		}
		if i > 0 && packs[i].bytes > PartSize {
			return s, fmt.Errorf("%s: %w", image.pack, errPack)
		}
		total += packs[i].bytes
	}
	if need := Needed(s, o.Fresh, total); o.Free > 0 && o.Free < need {
		return s, fmt.Errorf("USB 빈 공간이 부족합니다. %.1f GB가 필요한데 %.1f GB 남았습니다", float64(need)/1e9, float64(o.Free)/1e9)
	}

	// The mark comes first. With it, and without usb.txt, whatever else is in the folder can be thrown away.
	if err = o.check(); err != nil {
		return s, err
	}
	if err = os.Mkdir(dir, 0o755); err != nil && !os.IsExist(err) {
		return s, err
	}
	if err = put(filepath.Join(dir, unfinished), "unfinished\n"); err != nil {
		return s, err
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return s, err
	}
	for _, ours := range []func(string) bool{func(name string) bool { return name == listFile }, partName.MatchString} {
		for _, e := range entries { // usb.txt goes before the files it lists
			if ours(strings.ToLower(e.Name())) {
				if err = os.Remove(filepath.Join(dir, e.Name())); err != nil {
					return s, err
				}
			}
		}
	}

	var wrote, checked int64
	report := func(step Step, done *int64) func(int64) {
		return func(n int64) {
			*done += n
			if o.Progress != nil {
				o.Progress(Progress{step, *done, total})
			}
		}
	}
	list := listHead + "\n"
	for i, image := range images {
		files, err := expand(ctx, packs[i], dir, image.name, PartSize, o.check, report(StepWrite, &wrote), report(StepVerify, &checked))
		if err != nil {
			return s, err
		}
		for _, f := range files {
			list += fmt.Sprintf("%s %d\n", f.Name, f.Bytes)
		}
	}
	if err = o.check(); err != nil {
		return s, err
	}
	if err = put(filepath.Join(dir, unfinished), list); err != nil {
		return s, err
	}
	if err = os.Rename(filepath.Join(dir, unfinished), filepath.Join(dir, listFile)); err != nil {
		return s, err
	}
	if s, err = Query(o.Stick); err == nil && !s.Installed {
		err = errors.New("USB에 쓴 LineageOS 데이터를 확인하지 못했습니다. 다른 USB로 다시 해 보세요")
	}
	return s, err
}

// put writes a small file and waits until the stick has it.
func put(path, text string) error {
	f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o644)
	if err != nil {
		return err
	}
	_, err = f.WriteString(text)
	return errors.Join(err, f.Sync(), f.Close())
}

// Expand writes the partition image in a pack to dir/name.000, name.001, ... of at most partSize bytes each, zeros
// included, and compares what the disk gives back. The files must not exist yet; after an error none is left.
// progress gets the bytes done since its last call and counts every byte twice: once written, once read back.
func Expand(ctx context.Context, packed io.ReaderAt, packedBytes int64, dir, name string, partSize int64, progress func(int64)) ([]File, error) {
	p, err := openPack(packed, packedBytes)
	if err != nil {
		return nil, err
	}
	if progress == nil {
		progress = func(int64) {}
	}
	return expand(ctx, p, dir, name, partSize, Options{}.check, progress, progress)
}

func expand(ctx context.Context, p *pack, dir, name string, partSize int64, check func() error, wrote, checked func(int64)) (files []File, err error) {
	if partSize <= 0 || partSize%4096 != 0 || (p.bytes-1)/partSize > 999 {
		return nil, errors.New("bad part size")
	}
	defer func() {
		if err != nil {
			if len(files) > 0 && check() == nil {
				for _, f := range files {
					os.Remove(filepath.Join(dir, f.Name))
				}
			}
			files = nil
		}
	}()
	for at := int64(0); at < p.bytes; at += partSize {
		f := File{fmt.Sprintf("%s.%03d", name, len(files)), min(partSize, p.bytes-at)}
		path := filepath.Join(dir, f.Name)
		if err := check(); err != nil {
			return files, err
		}
		// O_EXCL: never follows a link and never writes into a file that is already there.
		out, err := os.OpenFile(path, os.O_RDWR|os.O_CREATE|os.O_EXCL, 0o644)
		if err != nil {
			return files, err
		}
		files = append(files, f)
		want := sha256.New()
		direct.Uncached(out)
		_, err = io.CopyBuffer(struct{ io.Writer }{out}, &counted{ctx, io.TeeReader(io.NewSectionReader(p, at, f.Bytes), want), wrote}, make([]byte, packBlock))
		if err = errors.Join(err, out.Sync()); err == nil {
			direct.DropCached(out)
		}
		if err = errors.Join(err, out.Close()); err != nil {
			return files, err
		}
		in, err := os.Open(path)
		if err != nil {
			return files, err
		}
		direct.Uncached(in)
		got := sha256.New()
		n, err := io.CopyBuffer(struct{ io.Writer }{got}, &counted{ctx, in, checked}, make([]byte, packBlock))
		in.Close()
		if err != nil {
			return files, err
		}
		if n != f.Bytes || !bytes.Equal(got.Sum(nil), want.Sum(nil)) {
			return files, fmt.Errorf("USB에 쓴 %s을 다시 읽으니 내용이 다릅니다. 다른 USB로 다시 해 보세요", f.Name)
		}
	}
	return files, nil
}

// counted reports what passes and stops when the context ends.
type counted struct {
	ctx  context.Context
	r    io.Reader
	done func(int64)
}

func (c *counted) Read(b []byte) (int, error) {
	if err := c.ctx.Err(); err != nil {
		return 0, err
	}
	n, err := c.r.Read(b)
	c.done(int64(n))
	return n, err
}

// A pack holds the 4 MiB blocks of a partition image that are not all zero:
//
//	16 bytes "CT1105PACK1", u64 image bytes, u32 block bytes, u32 block count,
//	one u32 block number per block, rising, then the blocks. Little-endian.
type pack struct {
	r       io.ReaderAt
	bytes   int64
	numbers []uint32
}

var errPack = errors.New("릴리스 파일이 손상됐습니다")

// ImageBytes is the size of the image in a pack of packedBytes bytes.
func ImageBytes(packed io.ReaderAt, packedBytes int64) (int64, error) {
	p, err := openPack(packed, packedBytes)
	if err != nil {
		return 0, err
	}
	return p.bytes, nil
}

func openPack(r io.ReaderAt, size int64) (*pack, error) {
	head := make([]byte, packHead)
	if _, err := r.ReadAt(head, 0); err != nil && err != io.EOF {
		return nil, err
	}
	le := binary.LittleEndian
	total, count := le.Uint64(head[16:]), le.Uint32(head[28:])
	if string(head[:16]) != packMagic || le.Uint32(head[24:]) != packBlock || total == 0 || total > maxImage || total%4096 != 0 ||
		uint64(count) > (total+packBlock-1)/packBlock {
		return nil, errPack
	}
	p := &pack{r: r, bytes: int64(total), numbers: make([]uint32, count)}
	table := make([]byte, 4*int(count))
	if _, err := r.ReadAt(table, packHead); err != nil && err != io.EOF {
		return nil, err
	}
	want := p.at(int(count))
	for i := range p.numbers {
		n := le.Uint32(table[4*i:])
		if int64(n)*packBlock >= p.bytes || i > 0 && n <= p.numbers[i-1] {
			return nil, errPack
		}
		p.numbers[i] = n
		want -= max((int64(n)+1)*packBlock-p.bytes, 0) // the last block of an image may be short
	}
	if want != size {
		return nil, errPack
	}
	return p, nil
}

// at is where block i of the pack starts in it.
func (p *pack) at(i int) int64 { return packHead + 4*int64(len(p.numbers)) + int64(i)*packBlock }

// ReadAt reads the image, zeros included.
func (p *pack) ReadAt(b []byte, off int64) (n int, err error) {
	for n < len(b) && off < p.bytes {
		number, in := off/packBlock, off%packBlock
		part := b[n:min(int64(len(b)), int64(n)+packBlock-in, int64(n)+p.bytes-off)]
		if i, found := slices.BinarySearch(p.numbers, uint32(number)); found {
			if got, err := p.r.ReadAt(part, p.at(i)+in); got < len(part) {
				return n + got, errors.Join(errPack, err)
			}
		} else {
			clear(part)
		}
		n += len(part)
		off += int64(len(part))
	}
	if n < len(b) {
		err = io.EOF
	}
	return n, err
}
