// SPDX-License-Identifier: MIT
package lineageusb

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"maps"
	"math/rand/v2"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

const mib = 1 << 20

// packOf makes a pack the way installer --pack does.
func packOf(image []byte) []byte {
	var numbers, blocks []byte
	for at := 0; at < len(image); at += packBlock {
		block := image[at:min(at+packBlock, len(image))]
		if len(bytes.Trim(block, "\x00")) > 0 {
			numbers = binary.LittleEndian.AppendUint32(numbers, uint32(at/packBlock))
			blocks = append(blocks, block...)
		}
	}
	head := []byte(packMagic)
	head = binary.LittleEndian.AppendUint64(head, uint64(len(image)))
	head = binary.LittleEndian.AppendUint32(head, packBlock)
	head = binary.LittleEndian.AppendUint32(head, uint32(len(numbers)/4))
	return append(append(head, numbers...), blocks...)
}

// sample has an ext4 mark, zero blocks in the middle and at the end, and noise around every edge.
func sample(size int, seed uint64) []byte {
	image := make([]byte, size)
	r := rand.New(rand.NewPCG(seed, 1))
	for _, at := range []int{0, packBlock - 5000, 3*packBlock - 100, size / 2, size - 3*mib} {
		for i := max(at, 0); i < min(at+9000, size); i++ {
			image[i] = byte(r.Uint32())
		}
	}
	image[1080], image[1081] = 0x53, 0xef
	return image
}

func write(t testing.TB, path string, data []byte) {
	t.Helper()
	if err := errors.Join(os.MkdirAll(filepath.Dir(path), 0o755), os.WriteFile(path, data, 0o644)); err != nil {
		t.Fatal(err)
	}
}

func read(t testing.TB, parts ...string) []byte {
	t.Helper()
	var all []byte
	for _, path := range parts {
		data, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		all = append(all, data...)
	}
	return all
}

// release is a stick with the three packs of a small release; it returns the images too.
func release(t testing.TB) (stick string, want map[string][]byte) {
	stick, want = t.TempDir(), map[string][]byte{}
	for i, image := range images {
		data := sample((8+4*i)*mib+4096*i, uint64(i))
		want[image.name] = data
		write(t, filepath.Join(stick, "ct1105", image.pack), packOf(data))
	}
	return stick, want
}

func prepare(t testing.TB, o Options) State {
	t.Helper()
	s, err := Prepare(context.Background(), o)
	if err != nil {
		t.Fatal(err)
	}
	if !s.Installed || s.Damaged {
		t.Fatalf("%+v", s)
	}
	return s
}

func inFolder(t testing.TB, stick string) (names []string) {
	t.Helper()
	entries, err := os.ReadDir(filepath.Join(stick, Folder))
	if err != nil && !os.IsNotExist(err) {
		t.Fatal(err)
	}
	for _, e := range entries {
		names = append(names, e.Name())
	}
	return names
}

func TestExpandParts(t *testing.T) {
	image := sample(21*mib+4096, 7)
	packed := packOf(image)
	if size, err := ImageBytes(bytes.NewReader(packed), int64(len(packed))); err != nil || size != int64(len(image)) {
		t.Fatal(size, err)
	}
	for _, c := range []struct {
		part  int64
		names string
	}{{64 * mib, "userdata.000"}, {8 * mib, "userdata.000 userdata.001 userdata.002"},
		{7*mib + 4096, "userdata.000 userdata.001 userdata.002"}, {int64(len(image)), "userdata.000"}} {
		dir := t.TempDir()
		var done int64
		files, err := Expand(context.Background(), bytes.NewReader(packed), int64(len(packed)), dir, "userdata", c.part, func(n int64) { done += n })
		if err != nil {
			t.Fatal(err)
		}
		var names, paths []string
		for i, f := range files {
			names, paths = append(names, f.Name), append(paths, filepath.Join(dir, f.Name))
			if i < len(files)-1 && f.Bytes != c.part {
				t.Errorf("%s has %d bytes", f.Name, f.Bytes)
			}
		}
		if strings.Join(names, " ") != c.names || !bytes.Equal(read(t, paths...), image) || done != 2*int64(len(image)) {
			t.Errorf("part size %d: %v, %d bytes reported", c.part, names, done)
		}
	}
}

func TestPrepare(t *testing.T) {
	stick, want := release(t)
	var total int64
	for _, data := range want {
		total += int64(len(data))
	}
	s, err := Query(stick)
	if err != nil || s.Installed || s.Damaged || Needed(s, false, total) != total+slack {
		t.Fatal(s, err)
	}
	last := map[Step]Progress{}
	s = prepare(t, Options{Stick: stick, Free: total + slack, Progress: func(p Progress) { last[p.Step] = p }})
	for _, step := range []Step{StepWrite, StepVerify} {
		if last[step].Done != total || last[step].Total != total {
			t.Error(last[step])
		}
	}
	if got := strings.Join(inFolder(t, stick), " "); got != "cache.000 metadata.000 usb.txt userdata.000" {
		t.Error(got)
	}
	if got := string(read(t, filepath.Join(stick, Folder, "usb.txt"))); got !=
		"ct1105-usb 1\nuserdata.000 8388608\nmetadata.000 12587008\ncache.000 16785408\n" {
		t.Errorf("%q", got)
	}
	for name, data := range want {
		if !bytes.Equal(read(t, filepath.Join(stick, Folder, name+".000")), data) {
			t.Error(name)
		}
	}

	// The TV has run from it. Another run keeps the data and needs no room; a fresh start replaces it.
	used := filepath.Join(stick, Folder, "userdata.000")
	data := read(t, used)
	data[5*mib] ^= 0xff
	write(t, used, data)
	if s, err = Query(stick); err != nil || !s.Installed || Needed(s, false, total) != 0 || Needed(s, true, total) != slack-int64(len("ct1105-usb 1\nuserdata.000 8388608\nmetadata.000 12587008\ncache.000 16785408\n")) {
		t.Fatal(s, err)
	}
	prepare(t, Options{Stick: stick, Free: 1})
	if !bytes.Equal(read(t, used), data) {
		t.Fatal("the person's data changed")
	}
	prepare(t, Options{Stick: stick, Fresh: true})
	if !bytes.Equal(read(t, used), want["userdata"]) {
		t.Fatal("not fresh")
	}
}

func TestNoRoom(t *testing.T) {
	stick, _ := release(t)
	if _, err := Prepare(context.Background(), Options{Stick: stick, Free: 20 * mib}); err == nil || len(inFolder(t, stick)) != 0 {
		t.Fatal(err, inFolder(t, stick))
	}
}

// Stops at many points, for the first set and for a fresh start over a used one. The next run must get through.
func TestInterrupted(t *testing.T) {
	stick, want := release(t)
	for _, fresh := range []bool{false, true} {
		for stop := 1; stop <= 24; stop += 4 {
			ctx, cancel := context.WithCancel(context.Background())
			calls := 0
			_, err := Prepare(ctx, Options{Stick: stick, Fresh: fresh, Progress: func(Progress) {
				if calls++; calls == stop {
					cancel()
				}
			}})
			cancel()
			if !errors.Is(err, context.Canceled) {
				t.Fatalf("stop %d: %v", stop, err)
			}
			s, err := Query(stick)
			if _, listed := os.Lstat(filepath.Join(stick, Folder, listFile)); err != nil || s.Installed || s.Damaged || listed == nil {
				t.Fatalf("stop %d: %+v %v", stop, s, err)
			}
		}
		prepare(t, Options{Stick: stick}) // no need to ask for a fresh start again
		if !bytes.Equal(read(t, filepath.Join(stick, Folder, "userdata.000")), want["userdata"]) {
			t.Fatal("wrong contents")
		}
	}

	// The plug was pulled: parts of any length, only the mark tells where they come from.
	for name, data := range map[string]string{"userdata.000": "half", "userdata.001": "", unfinished: "unfinished\n"} {
		write(t, filepath.Join(stick, Folder, name), []byte(data))
	}
	os.Remove(filepath.Join(stick, Folder, listFile))
	prepare(t, Options{Stick: stick})

	// Pulled before anything was thrown away: the old set is still whole and stays.
	used := filepath.Join(stick, Folder, "userdata.000")
	data := read(t, used)
	data[5*mib] ^= 0xff
	write(t, used, data)
	write(t, filepath.Join(stick, Folder, unfinished), []byte("unfinished\n"))
	prepare(t, Options{Stick: stick})
	if !bytes.Equal(read(t, used), data) || strings.Contains(strings.Join(inFolder(t, stick), " "), unfinished) {
		t.Fatal(inFolder(t, stick))
	}
}

// Pulls the stick at many points and plugs in one that somebody uses, which then has the same path. Nothing on
// that one may change.
func TestOtherStick(t *testing.T) {
	contents := func(stick string) map[string]string {
		all := map[string]string{}
		for _, name := range inFolder(t, stick) {
			all[name] = string(read(t, filepath.Join(stick, Folder, name)))
		}
		return all
	}
	other, _ := release(t)
	prepare(t, Options{Stick: other})
	used := filepath.Join(other, Folder, "userdata.000")
	data := read(t, used)
	data[5*mib] ^= 0xff
	write(t, used, data)
	before := contents(other)

	another := errors.New("another stick")
	if _, err := Prepare(context.Background(), Options{Stick: other, Fresh: true, Check: func() error { return another }}); !errors.Is(err, another) {
		t.Fatal(err)
	}
	if !maps.Equal(before, contents(other)) {
		t.Fatal("changed before it was asked for")
	}
	for stop := 1; ; stop += 2 {
		stick, _ := release(t)
		first, err := os.Stat(stick)
		if err != nil {
			t.Fatal(err)
		}
		calls := 0
		_, err = Prepare(context.Background(), Options{Stick: stick, Check: func() error {
			if now, err := os.Stat(stick); err != nil || !os.SameFile(first, now) {
				return another
			}
			return nil
		}, Progress: func(Progress) {
			if calls++; calls == stop {
				if err := errors.Join(os.Rename(stick, stick+" pulled"), os.Rename(other, stick)); err != nil {
					t.Skip("this system does not rename a folder in use", err)
				}
			}
		}})
		if calls < stop {
			if err != nil || stop < 10 {
				t.Fatal(stop, err)
			}
			return
		}
		if err == nil {
			t.Fatal("finished on another stick", stop)
		}
		if !maps.Equal(before, contents(stick)) {
			t.Fatal("the other stick changed", stop, err)
		}
		if err = os.Rename(stick, other); err != nil {
			t.Fatal(err)
		}
	}
}

// A set that lost a file or its list may still hold what the person wants. Only a fresh start removes it.
func TestDamaged(t *testing.T) {
	for what, harm := range map[string]func(dir string) error{
		"no list":    func(dir string) error { return os.Remove(filepath.Join(dir, listFile)) },
		"no cache":   func(dir string) error { return os.Remove(filepath.Join(dir, "cache.000")) },
		"short":      func(dir string) error { return os.Truncate(filepath.Join(dir, "userdata.000"), 4*mib) },
		"extra part": func(dir string) error { return os.WriteFile(filepath.Join(dir, "userdata.001"), []byte("x"), 0o644) },
		"bad list":   func(dir string) error { return os.WriteFile(filepath.Join(dir, listFile), []byte("x\n"), 0o644) },
		"empty list": func(dir string) error { return os.Truncate(filepath.Join(dir, listFile), 0) },
		"not ext4": func(dir string) error {
			return os.WriteFile(filepath.Join(dir, "metadata.000"), make([]byte, 12587008), 0o644)
		},
		"other format": func(dir string) error {
			return os.WriteFile(filepath.Join(dir, listFile), []byte("ct1105-usb 2\n"), 0o644)
		},
	} {
		stick, _ := release(t)
		prepare(t, Options{Stick: stick})
		if err := harm(filepath.Join(stick, Folder)); err != nil {
			t.Fatal(err)
		}
		before := inFolder(t, stick)
		s, err := Query(stick)
		if err != nil || s.Installed || !s.Damaged || s.Files != nil {
			t.Errorf("%s: %+v %v", what, s, err)
		}
		if _, err = Prepare(context.Background(), Options{Stick: stick}); err == nil {
			t.Errorf("%s: replaced without being asked", what)
		}
		if after := inFolder(t, stick); strings.Join(before, " ") != strings.Join(after, " ") {
			t.Errorf("%s: %v became %v", what, before, after)
		}
		prepare(t, Options{Stick: stick, Fresh: true})
	}
}

func TestForeignAndLinks(t *testing.T) {
	outside := filepath.Join(t.TempDir(), "outside")
	write(t, outside, []byte("keep me"))
	for what, add := range map[string]func(stick string) error{
		"foreign file":   func(stick string) error { return os.WriteFile(filepath.Join(stick, Folder, "photo.jpg"), nil, 0o644) },
		"foreign folder": func(stick string) error { return os.Mkdir(filepath.Join(stick, Folder, "userdata.000"), 0o755) },
		"link as part":   func(stick string) error { return os.Symlink(outside, filepath.Join(stick, Folder, "userdata.000")) },
		"link as mark":   func(stick string) error { return os.Symlink(outside, filepath.Join(stick, Folder, unfinished)) },
		"link as folder": func(stick string) error {
			return errors.Join(os.Remove(filepath.Join(stick, Folder)), os.Symlink(filepath.Dir(outside), filepath.Join(stick, Folder)))
		},
		"foreign sidecar": func(stick string) error { return os.WriteFile(filepath.Join(stick, Folder, "._photo.jpg"), nil, 0o644) },
	} {
		stick, _ := release(t)
		if err := errors.Join(os.Mkdir(filepath.Join(stick, Folder), 0o755), add(stick)); err != nil {
			t.Fatal(err)
		}
		before := inFolder(t, stick)
		for _, fresh := range []bool{false, true} {
			if _, err := Prepare(context.Background(), Options{Stick: stick, Fresh: fresh}); err == nil {
				t.Errorf("%s: accepted", what)
			}
		}
		if after := inFolder(t, stick); strings.Join(before, " ") != strings.Join(after, " ") || string(read(t, outside)) != "keep me" {
			t.Errorf("%s: %v became %v", what, before, after)
		}
	}
	// What macOS and FAT do to our own names is fine.
	stick, _ := release(t)
	prepare(t, Options{Stick: stick})
	dir := filepath.Join(stick, Folder)
	write(t, filepath.Join(dir, "._usb.txt"), nil)
	write(t, filepath.Join(dir, ".DS_Store"), nil)
	if err := os.Rename(filepath.Join(dir, "cache.000"), filepath.Join(dir, "CACHE.000")); err != nil {
		t.Fatal(err)
	}
	if s, err := Query(stick); err != nil || !s.Installed {
		t.Fatal(s, err)
	}
	prepare(t, Options{Stick: stick, Fresh: true})
}

func TestBadPacks(t *testing.T) {
	good := packOf(sample(12*mib, 3))
	edit := func(at int, value ...byte) []byte {
		b := bytes.Clone(good)
		copy(b[at:], value)
		return b
	}
	for what, b := range map[string][]byte{
		"empty":         nil,
		"magic":         edit(0, 'X'),
		"version":       edit(10, '2'),
		"no bytes":      edit(16, 0, 0, 0, 0, 0, 0, 0, 0),
		"huge":          edit(16, 0, 0, 0, 0, 0, 0, 0, 0xff),
		"odd size":      edit(16, 1),
		"block size":    edit(24, 1),
		"count":         edit(28, 0xff, 0xff, 0xff, 0xff),
		"fewer blocks":  edit(28, 2),
		"block twice":   edit(36, 0),
		"block outside": edit(40, 3),
		"short":         good[:len(good)-1],
		"long":          append(bytes.Clone(good), 0),
	} {
		dir := t.TempDir()
		if _, err := Expand(context.Background(), bytes.NewReader(b), int64(len(b)), dir, "userdata", PartSize, nil); !errors.Is(err, errPack) {
			t.Errorf("%s: %v", what, err)
		}
		if left, _ := os.ReadDir(dir); len(left) != 0 {
			t.Errorf("%s left %v", what, left)
		}
	}
	// A bad pack is noticed before the old set is thrown away.
	stick, _ := release(t)
	prepare(t, Options{Stick: stick})
	write(t, filepath.Join(stick, "ct1105", "cache.pack"), good[:len(good)-1])
	if _, err := Prepare(context.Background(), Options{Stick: stick, Fresh: true}); !errors.Is(err, errPack) {
		t.Fatal(err)
	}
	if s, err := Query(stick); err != nil || !s.Installed {
		t.Fatal(s, err)
	}
}

func TestExpandKeepsExistingFile(t *testing.T) {
	packed, dir := packOf(sample(8*mib, 1)), t.TempDir()
	write(t, filepath.Join(dir, "cache.001"), []byte("mine"))
	if _, err := Expand(context.Background(), bytes.NewReader(packed), int64(len(packed)), dir, "cache", 4*mib, nil); !os.IsExist(err) {
		t.Fatal(err)
	}
	if left, _ := os.ReadDir(dir); len(left) != 1 || string(read(t, filepath.Join(dir, "cache.001"))) != "mine" {
		t.Fatal(left)
	}
}

// A real ext4 file system must come out of the parts as it went into the pack.
func TestExt4(t *testing.T) {
	tool := func(name string) string {
		for _, dir := range []string{"/opt/homebrew/opt/e2fsprogs/sbin/", "/sbin/", "/usr/sbin/"} {
			if _, err := os.Stat(dir + name); err == nil {
				return dir + name
			}
		}
		t.Skip(name + " is not installed")
		return ""
	}
	run := func(name string, args ...string) string {
		t.Helper()
		out, err := exec.Command(tool(name), args...).CombinedOutput()
		if err != nil {
			t.Fatalf("%s: %v\n%s", name, err, out)
		}
		return string(out)
	}
	dir, text := t.TempDir(), strings.Repeat("LineageOS from a stick\n", 100000)
	write(t, filepath.Join(dir, "tree", "data", "file.txt"), []byte(text))
	source := filepath.Join(dir, "source.img")
	run("mke2fs", "-q", "-F", "-t", "ext4", "-b", "4096", "-L", "CT1105_DATA", "-d", filepath.Join(dir, "tree"), source, "96M")
	image := read(t, source)
	packed := packOf(image)
	if len(packed) >= len(image) {
		t.Fatal("nothing was left out of the pack")
	}
	files, err := Expand(context.Background(), bytes.NewReader(packed), int64(len(packed)), dir, "userdata", 40*mib, nil)
	if err != nil || len(files) != 3 {
		t.Fatal(files, err)
	}
	joined := filepath.Join(dir, "joined.img")
	write(t, joined, read(t, filepath.Join(dir, files[0].Name), filepath.Join(dir, files[1].Name), filepath.Join(dir, files[2].Name)))
	run("e2fsck", "-f", "-n", joined)
	if got := run("debugfs", "-R", "cat /data/file.txt", joined); !strings.HasSuffix(got, text) {
		t.Fatal("the file in it changed")
	}
}

// CT1105_RELEASE=<folder ct1105 of a release> CT1105_OUT=<folder on a disk with 7 GB free>: expands the real packs.
func TestRelease(t *testing.T) {
	packs, out := os.Getenv("CT1105_RELEASE"), os.Getenv("CT1105_OUT")
	if packs == "" || out == "" {
		t.Skip("CT1105_RELEASE and CT1105_OUT are not set")
	}
	s := prepare(t, Options{Stick: out, Packs: packs})
	var total int64
	for _, f := range s.Files {
		t.Log(f.Name, f.Bytes)
		total += f.Bytes
	}
	if total != ReleaseBytes || len(s.Files) != 4 || s.Files[0].Bytes != PartSize {
		t.Fatalf("%+v", s)
	}
}
