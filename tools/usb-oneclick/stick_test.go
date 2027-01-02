// SPDX-License-Identifier: MIT
package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"maps"
	"math/rand"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func write(t *testing.T, root, name string, value []byte) {
	t.Helper()
	path := filepath.Join(root, filepath.FromSlash(name))
	if e := os.MkdirAll(filepath.Dir(path), 0755); e != nil {
		t.Fatal(e)
	}
	if e := os.WriteFile(path, value, 0644); e != nil {
		t.Fatal(e)
	}
}

// snapshot records content and time of everything below root whose path has one of the prefixes.
func snapshot(t *testing.T, root string, prefixes ...string) map[string]string {
	t.Helper()
	got := map[string]string{}
	e := filepath.WalkDir(root, func(path string, d fs.DirEntry, e error) error {
		if e != nil {
			return e
		}
		name, _ := filepath.Rel(root, path)
		if name == "." || len(prefixes) > 0 && !slices.ContainsFunc(prefixes, func(p string) bool {
			return strings.HasPrefix(strings.ToLower(name), p)
		}) {
			return nil
		}
		info, e := d.Info()
		if e != nil {
			return e
		}
		value := ""
		if info.Mode().IsRegular() {
			b, e := os.ReadFile(path)
			if e != nil {
				return e
			}
			value = fmt.Sprintf("%x %v", sha256.Sum256(b), info.ModTime())
		}
		got[filepath.ToSlash(name)] = info.Mode().String() + value
		return nil
	})
	if e != nil {
		t.Fatal(e)
	}
	return got
}

var ownerPrefixes = []string{"ct1105-stock-", "ct1105-backup-", "ct1105-diag-"}

// usedStick is a stick after use: an older release without BW images and what the TV wrote.
func usedStick(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	for _, name := range order {
		if !slices.Contains(bwFiles, name) {
			write(t, dir, name, sample(name, "older release "))
		}
	}
	for _, name := range []string{"ct1105-stock-0123456789ab/stock.txt", "ct1105-stock-0123456789ab/emmc.000",
		"CT1105-STOCK-AAAAAAAAAAAA/misc.bin", "ct1105-stock-bootargs/misc-first-64.bin",
		"ct1105-backup-1234abcd/manifest.txt", "Ct1105-Diag-1/log.txt"} {
		write(t, dir, name, []byte("only copy of "+name))
	}
	write(t, dir, "System Volume Information/IndexerVolumeGuid", []byte("windows"))
	return dir
}
func noPartials(t *testing.T, dir string) {
	t.Helper()
	for name := range snapshot(t, dir) {
		if strings.HasSuffix(name, partial) {
			t.Fatal("unfinished copy left", name)
		}
	}
}
func testBL31(t *testing.T) []byte {
	t.Helper()
	b := make([]byte, bl31Bytes)
	rand.New(rand.NewSource(1)).Read(b)
	old := bl31SHA256
	t.Cleanup(func() { bl31SHA256 = old })
	bl31SHA256 = hashOf(b).SHA256
	return b
}

// said returns what f prints.
func said(t *testing.T, f func()) string {
	t.Helper()
	r, w, e := os.Pipe()
	if e != nil {
		t.Fatal(e)
	}
	old := os.Stdout
	os.Stdout = w
	done := make(chan string)
	go func() { b, _ := io.ReadAll(r); done <- string(b) }()
	f()
	os.Stdout = old
	w.Close()
	return <-done
}

func TestPayloadOptionalBW(t *testing.T) {
	original := embedded
	defer func() { embedded = original }()
	p, e := load()
	if e != nil || p.bw() != slices.Contains(p.Models, "CT1105-BW") {
		t.Fatal("embedded payload", p.Models, e)
	}
	base := []string{"CT1105-SB", "CT1105-LW", "CT1105"}
	all := append(slices.Clone(base), "CT1105-BW", "CT1105-BB")
	good := spec{32 << 20, strings.Repeat("a", 64)}
	files := maps.Clone(p.Files)
	for _, n := range bwFiles {
		delete(files, n)
	}
	for _, c := range []struct {
		name          string
		models        []string
		kttvboot, box *spec
		ok            bool
	}{
		{"old release", base, nil, nil, true},
		{"both images", all, &good, &good, true},
		{"models without images", all, nil, nil, false},
		{"images without models", base, &good, &good, false},
		{"only the installer image", all, &good, nil, false},
		{"only the system image", all, nil, &good, false},
		{"no room for BL31", all, &spec{bl31At + bl31Bytes - 1, good.SHA256}, &good, false},
		{"BW sold as equal", append(slices.Clone(base), "CT1105-BW"), &good, &good, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			m := maps.Clone(files)
			if c.kttvboot != nil {
				m[bwImage] = *c.kttvboot
			}
			if c.box != nil {
				m["ct1105/boot-bw.img"] = *c.box
			}
			embedded, e = json.Marshal(map[string]any{"version": version, "archive": p.Archive, "models": c.models,
				"bytes": p.Bytes, "sha256": p.SHA256, "files": m})
			if e != nil {
				t.Fatal(e)
			}
			if _, e := load(); (e == nil) != c.ok {
				t.Fatal(e)
			}
		})
	}
}

func TestUpdateKeepsBackups(t *testing.T) {
	for _, kind := range []string{"", "bw"} {
		p, src := fixture(t, kind)
		dir := usedStick(t)
		before := snapshot(t, dir, ownerPrefixes...)
		out := said(t, func() {
			if _, e := p.prepare(drive{Path: dir, Size: 32e9, Free: plenty}, "", plan{}); e != nil {
				t.Error(e)
			}
		})
		for _, name := range []string{"ct1105-stock-0123456789ab", "CT1105-STOCK-AAAAAAAAAAAA", "ct1105-stock-bootargs", "ct1105-backup-1234abcd", "Ct1105-Diag-1"} {
			if !strings.Contains(out, name) {
				t.Error("not listed as kept", name)
			}
		}
		if e := p.put(src, dir, plenty, nil, ok); e != nil {
			t.Fatal(e)
		}
		if e := p.verifyDir(dir); e != nil {
			t.Fatal(e)
		}
		if after := snapshot(t, dir, ownerPrefixes...); len(before) < 11 || !maps.Equal(before, after) {
			t.Fatal("backup changed", before, after)
		}
		noPartials(t, dir)
	}
}

// Stop at every point where the stick can vanish. Nothing is cleaned up then, as after a power cut.
func TestInterruptedUpdate(t *testing.T) {
	p, src := fixture(t, "bw")
	old := map[string][]byte{}
	dir := usedStick(t)
	for _, n := range order {
		if !slices.Contains(bwFiles, n) {
			old[n] = sample(n, "older release ")
		}
	}
	now, e := inspect(dir)
	if e != nil {
		t.Fatal(e)
	}
	for _, free := range []int64{plenty, p.required(now)} {
		finished, mixed := false, false
		for stop := 1; !finished; stop++ {
			dir := usedStick(t)
			before := snapshot(t, dir, ownerPrefixes...)
			calls := 0
			e := p.put(src, dir, free, nil, func() error {
				if calls++; calls >= stop {
					return errors.New("removed")
				}
				return nil
			})
			finished = e == nil
			replaced := 0
			for _, n := range order {
				got, e := os.ReadFile(filepath.Join(dir, filepath.FromSlash(n)))
				switch {
				case e == nil && hashOf(got) == p.Files[n]:
					replaced++
				case e == nil && bytes.Equal(got, old[n]):
				case os.IsNotExist(e) && old[n] == nil:
				default:
					t.Fatal("neither old nor new", stop, n, e)
				}
			}
			if replaced > 0 && replaced < len(order) {
				mixed = true
				// A mixed set must be refused by the TV, which pins the manifest of its own release.
				if got, _ := os.ReadFile(filepath.Join(dir, manifestName)); hashOf(got) != p.Files[manifestName] {
					t.Fatal("manifest not first", stop)
				}
			}
			if !maps.Equal(before, snapshot(t, dir, ownerPrefixes...)) {
				t.Fatal("backup changed", stop)
			}
			if e := p.put(src, dir, free, nil, ok); e != nil {
				t.Fatal("cannot be finished", stop, e)
			}
			if e := p.verifyDir(dir); e != nil {
				t.Fatal(stop, e)
			}
			noPartials(t, dir)
		}
		if mixed != (free != plenty) {
			t.Fatal("the old set must stay whole while there is room, and only then", free, mixed)
		}
	}
}

func TestRenameFailure(t *testing.T) {
	p, src := fixture(t, "")
	dir := usedStick(t)
	before := snapshot(t, dir, ownerPrefixes...)
	blocked := filepath.Join(dir, "ct1105", "env.bin") // the second file to be renamed
	calls := 0
	e := p.put(src, dir, plenty, nil, func() error {
		if calls++; calls == 4 { // after the last check of the copies, before the first rename
			if e := os.Remove(blocked); e != nil {
				return e
			}
			return os.MkdirAll(filepath.Join(blocked, "x"), 0755)
		}
		return nil
	})
	if e == nil {
		t.Fatal("expected stop")
	}
	if _, e := verifyFile(filepath.Join(dir, manifestName), p.Files[manifestName], false); e != nil {
		t.Fatal(e)
	}
	got, e := os.ReadFile(filepath.Join(dir, "ct1105.img"))
	if e != nil || !bytes.Equal(got, sample("ct1105.img", "older release ")) {
		t.Fatal("start file replaced before the rest", e)
	}
	noPartials(t, dir)
	if !maps.Equal(before, snapshot(t, dir, ownerPrefixes...)) {
		t.Fatal("backup changed")
	}
}

func TestDamagedArchiveKeepsOldSet(t *testing.T) {
	p, src := fixture(t, "bad")
	dir := usedStick(t)
	before := snapshot(t, dir)
	if e := p.put(src, dir, plenty, nil, ok); e == nil {
		t.Fatal("expected stop")
	}
	if !maps.Equal(files(before), files(snapshot(t, dir))) {
		t.Fatal("old set changed")
	}
}

// files drops folders, whose time changes when a copy is made and removed in them.
func files(all map[string]string) map[string]string {
	maps.DeleteFunc(all, func(_, v string) bool { return strings.HasPrefix(v, "d") })
	return all
}

func TestSpace(t *testing.T) {
	p, src := fixture(t, "")
	total := int64(0)
	for _, s := range p.Files {
		total += s.Bytes
	}
	if got := p.required(stick{}); got != total+slack {
		t.Fatal("empty stick", got)
	}
	// The same sizes again: only the largest file has to fit beside the old one.
	same := stick{have: map[string]int64{}}
	largest := int64(0)
	for n, s := range p.Files {
		same.have[n] = s.Bytes
		largest = max(largest, s.Bytes)
	}
	if got := p.required(same); got != largest+slack {
		t.Fatal("replaced files not counted", got)
	}
	dir := usedStick(t)
	write(t, dir, "ct1105/system.img"+partial, make([]byte, 5000))
	now, e := inspect(dir)
	if e != nil || now.leftover() != 5000 {
		t.Fatal(now, e)
	}
	need := p.required(now)
	before := snapshot(t, dir)
	if _, e := p.prepare(drive{Path: dir, Size: 32e9, Free: need - 5001}, "", plan{}); e == nil {
		t.Fatal("too small a stick accepted")
	}
	if !maps.Equal(before, snapshot(t, dir)) {
		t.Fatal("prepare wrote to the stick")
	}
	if _, e := p.prepare(drive{Path: dir, Size: 32e9, Free: need - 5000}, "", plan{}); e != nil {
		t.Fatal(e)
	}
	if e := p.put(src, dir, need-5000, nil, ok); e != nil {
		t.Fatal(e)
	}
	if e := p.verifyDir(dir); e != nil {
		t.Fatal(e)
	}
}

func TestSmallStickWarning(t *testing.T) {
	p, _ := fixture(t, "")
	dir := t.TempDir()
	for size, warn := range map[int64]bool{7.8e9: true, 15.5e9: false, 31e9: false} {
		out := said(t, func() {
			if _, e := p.prepare(drive{Path: dir, Size: size, Free: size}, "", plan{}); e != nil {
				t.Error("blocked", size, e)
			}
		})
		if strings.Contains(out, "16 GB보다 작은") != warn {
			t.Fatal(size, out)
		}
	}
}

func TestForeignItems(t *testing.T) {
	p, src := fixture(t, "bw")
	outside := t.TempDir()
	write(t, outside, "bl31.bin", []byte("outside"))
	link := func(to, name string) func(*testing.T, string) {
		return func(t *testing.T, dir string) {
			path := filepath.Join(dir, filepath.FromSlash(name))
			if e := os.RemoveAll(path); e != nil {
				t.Fatal(e)
			}
			if e := os.Symlink(to, path); e != nil {
				t.Skip("no symbolic links here", e)
			}
		}
	}
	file := func(name string) func(*testing.T, string) {
		return func(t *testing.T, dir string) { write(t, dir, name, []byte("someone's")) }
	}
	for name, change := range map[string]func(*testing.T, string){
		"photo":                     file("holiday.jpg"),
		"folder":                    file("Documents/a.txt"),
		"file in ct1105":            file("ct1105/notes.txt"),
		"folder in ct1105":          file("ct1105/more/notes.txt"),
		"backup inside ct1105":      file("ct1105/ct1105-stock-0123456789ab/stock.txt"),
		"file named like a backup":  file("ct1105-backup-1"),
		"similar folder name":       file("ct1105-stocks/a.bin"),
		"hidden file":               file("._holiday.jpg"),
		"autorun":                   file("autorun.inf"),
		"almost a system name":      file("FOUND.OLD/FILE0000.CHK"),
		"system name in ct1105":     file("ct1105/Thumbs.db"),
		"linked backup folder":      link(outside, "ct1105-stock-ffffffffffff"),
		"linked folder, upper case": link(outside, "CT1105-STOCK-FFFFFFFFFFFF"),
		"linked ct1105":             link(outside, "ct1105"),
		"linked release file":       link(filepath.Join(outside, "bl31.bin"), "ct1105.img"),
		"linked file in ct1105":     link(filepath.Join(outside, "bl31.bin"), "ct1105/system.img"),
		"no manifest of ours":       file(manifestName),
	} {
		t.Run(name, func(t *testing.T) {
			dir := usedStick(t)
			change(t, dir)
			before := snapshot(t, dir)
			if _, e := p.prepare(drive{Path: dir, Size: 32e9, Free: plenty}, "", plan{}); e == nil {
				t.Fatal("accepted")
			}
			if e := p.put(src, dir, plenty, nil, ok); e == nil {
				t.Fatal("written")
			}
			if !maps.Equal(before, snapshot(t, dir)) {
				t.Fatal("changed")
			}
		})
	}
	if got, _ := os.ReadFile(filepath.Join(outside, "bl31.bin")); string(got) != "outside" {
		t.Fatal("followed a link")
	}
	dir := t.TempDir()
	write(t, dir, "README.txt", []byte("my own notes"))
	if e := p.put(src, dir, plenty, nil, ok); e == nil {
		t.Fatal("someone else's README.txt replaced")
	}
}

func TestRefusalText(t *testing.T) {
	reason := func(change func(dir string)) string {
		t.Helper()
		dir := usedStick(t)
		change(dir)
		_, e := inspect(dir)
		if e == nil {
			t.Fatal("accepted")
		}
		return e.Error()
	}
	// The name sorts before the backups, and the text must know about them all the same.
	for _, name := range []string{"Documents/a.txt", "zebra.jpg", "ct1105/notes.txt"} {
		got := reason(func(dir string) { write(t, dir, name, nil) })
		if item, _, _ := strings.Cut(name, "/a.txt"); !strings.Contains(got, "포맷하지 마세요") || !strings.Contains(got, `"`+item+`"만`) || strings.Contains(got, "빈 USB") {
			t.Error(got)
		}
	}
	// Without our manifest every release file is refused. They are named together.
	got := reason(func(dir string) { write(t, dir, manifestName, []byte("damaged")) })
	if !strings.Contains(got, "포맷하지 마세요") || !strings.Contains(got, manifestName+", ") || !strings.Contains(got, ", SmartFactory.apk\"만") {
		t.Error(got)
	}
	dir := t.TempDir()
	write(t, dir, "holiday.jpg", nil)
	if _, e := inspect(dir); e == nil || !strings.Contains(e.Error(), "빈 USB") {
		t.Error(e)
	}
}

// What PCs leave on a stick by themselves is neither refused nor touched.
func TestSystemLeftovers(t *testing.T) {
	p, src := fixture(t, "")
	dir := usedStick(t)
	for _, name := range []string{"FOUND.000/FILE0000.CHK", "found.012/dir0000.chk/x", ".Trash-1000/files/a", ".TemporaryItems/folders.501/b",
		".apdisk", "desktop.ini", "Thumbs.db", "$RECYCLE.BIN/desktop.ini", ".Trashes/501/c", "._.TemporaryItems"} {
		write(t, dir, name, []byte("left by a PC"))
	}
	left := []string{"found.", ".t", ".apdisk", "desktop.ini", "thumbs.db", "$recycle.bin", "._"}
	before := snapshot(t, dir, left...)
	if e := p.put(src, dir, plenty, nil, ok); e != nil {
		t.Fatal(e)
	}
	if e := p.verifyDir(dir); e != nil {
		t.Fatal(e)
	}
	if len(before) < 20 || !maps.Equal(before, snapshot(t, dir, left...)) {
		t.Fatal("changed", len(before))
	}
}

func TestNamesOnFAT(t *testing.T) {
	p, src := fixture(t, "")
	dir := usedStick(t)
	for _, n := range []string{"._ct1105.img", "._ct1105", "._ct1105-stock-0123456789ab", "._.Trashes", ".DS_Store", "ct1105/._boot.img", "ct1105/.DS_Store"} {
		write(t, dir, n, []byte("macOS"))
	}
	if _, e := os.Stat(filepath.Join(dir, "CT1105.IMG")); e == nil {
		// The file system ignores case, like FAT: another spelling is the same file.
		for _, pair := range [][2]string{{"ct1105.img", "CT1105.IMG"}, {"ct1105", "CT1105"}} {
			if e := os.Rename(filepath.Join(dir, pair[0]), filepath.Join(dir, pair[1])); e != nil {
				t.Fatal(e)
			}
		}
	}
	if e := p.put(src, dir, plenty, nil, ok); e != nil {
		t.Fatal(e)
	}
	if e := p.verifyDir(dir); e != nil {
		t.Fatal(e)
	}
}

func TestBL31Sources(t *testing.T) {
	good := testBL31(t)
	wrong := slices.Clone(good)
	wrong[100] ^= 1
	p, src := fixture(t, "bw")
	folder := "ct1105-stock-0123456789ab/"
	elsewhere := t.TempDir()
	write(t, elsewhere, folder+"bl31.bin", good)
	bad := t.TempDir()
	write(t, bad, folder+"bl31.bin", wrong)
	empty := t.TempDir()
	for _, c := range []struct {
		name   string
		files  map[string][]byte
		stock  string
		filled bool
		fails  bool
	}{
		{name: "none"},
		{name: "on the stick", files: map[string][]byte{folder + "bl31.bin": good}, filled: true},
		{name: "upper case", files: map[string][]byte{"CT1105-STOCK-BBBBBBBBBBBB/bl31.bin": good}, filled: true},
		{name: "two TVs", files: map[string][]byte{folder + "bl31.bin": good, "ct1105-stock-ffffffffffff/bl31.bin": good}, filled: true},
		{name: "wrong", files: map[string][]byte{folder + "bl31.bin": wrong}, fails: true},
		{name: "one of two wrong", files: map[string][]byte{folder + "bl31.bin": good, "ct1105-stock-ffffffffffff/bl31.bin": wrong}, fails: true},
		{name: "short", files: map[string][]byte{folder + "bl31.bin": good[:bl31Bytes-1]}, fails: true},
		{name: "all zero", files: map[string][]byte{folder + "bl31.bin": make([]byte, bl31Bytes)}, fails: true},
		{name: "not in a backup", files: map[string][]byte{"ct1105-backup-1/bl31.bin": good}},
		{name: "named folder", stock: filepath.Join(elsewhere, folder), filled: true},
		{name: "named parent", stock: elsewhere, filled: true},
		{name: "named folder only", stock: elsewhere, files: map[string][]byte{folder + "bl31.bin": wrong}, filled: true},
		{name: "named wrong", stock: bad, files: map[string][]byte{folder + "bl31.bin": good}, fails: true},
		{name: "named without bl31", stock: empty, files: map[string][]byte{folder + "bl31.bin": good}, fails: true},
		{name: "named missing", stock: filepath.Join(empty, "x"), fails: true},
	} {
		t.Run(c.name, func(t *testing.T) {
			dir := usedStick(t)
			for n, v := range c.files {
				write(t, dir, n, v)
			}
			before := snapshot(t, dir, ownerPrefixes...)
			var bl31 []byte
			var e error
			out := said(t, func() { bl31, e = p.prepare(drive{Path: dir, Size: 32e9, Free: plenty}, c.stock, plan{}) })
			if (e != nil) != c.fails {
				t.Fatal(e)
			}
			if c.fails {
				return
			}
			if c.filled != (bl31 != nil) || c.filled == strings.Contains(out, "비워 둡니다") {
				t.Fatal(c.filled, out)
			}
			if e := p.put(src, dir, plenty, bl31, ok); e != nil {
				t.Fatal(e)
			}
			if e := p.verifyDir(dir); e != nil {
				t.Fatal(e)
			}
			if !maps.Equal(before, snapshot(t, dir, ownerPrefixes...)) {
				t.Fatal("backup changed")
			}
			want := sample(bwImage, "sample-")
			if c.filled {
				copy(want[bl31At:], good)
			}
			got, e := os.ReadFile(filepath.Join(dir, bwImage))
			if e != nil || !bytes.Equal(got, want) {
				t.Fatal("installer image", e)
			}
			if got, e = os.ReadFile(filepath.Join(dir, "ct1105/boot-bw.img")); e != nil || !bytes.Equal(got, sample("ct1105/boot-bw.img", "sample-")) {
				t.Fatal("system image touched", e)
			}
			// Once the folder is gone, the filled image itself is the source.
			said(t, func() {
				os.Rename(filepath.Join(dir, "ct1105-stock-0123456789ab"), filepath.Join(t.TempDir(), "moved"))
				os.RemoveAll(filepath.Join(dir, "CT1105-STOCK-BBBBBBBBBBBB"))
				os.RemoveAll(filepath.Join(dir, "ct1105-stock-ffffffffffff"))
				bl31, e = p.prepare(drive{Path: dir, Size: 32e9, Free: plenty}, "", plan{})
			})
			if e != nil || c.filled != bytes.Equal(bl31, good) || !c.filled && bl31 != nil {
				t.Fatal("from the image", e, len(bl31))
			}
			// Updated without any source, the range goes back to zero and still verifies.
			if e := p.put(src, dir, plenty, nil, ok); e != nil {
				t.Fatal(e)
			}
			if filled, e := verifyFile(filepath.Join(dir, bwImage), p.Files[bwImage], true); filled || e != nil {
				t.Fatal(filled, e)
			}
		})
	}
	t.Run("linked file", func(t *testing.T) {
		dir := t.TempDir()
		write(t, dir, folder+"stock-boot.txt", []byte("x"))
		if e := os.Symlink(filepath.Join(elsewhere, folder, "bl31.bin"), filepath.Join(dir, folder, "bl31.bin")); e != nil {
			t.Skip(e)
		}
		if _, e := p.prepare(drive{Path: dir, Size: 32e9, Free: plenty}, "", plan{}); e == nil {
			t.Fatal("followed a link")
		}
	})
}

func TestZeroRangeRule(t *testing.T) {
	good := testBL31(t)
	zero := make([]byte, 70000)
	rand.New(rand.NewSource(2)).Read(zero)
	clear(zero[bl31At : bl31At+bl31Bytes])
	pin := hashOf(zero)
	full := slices.Clone(zero)
	copy(full[bl31At:], good)
	for name, c := range map[string]struct {
		change     func(b []byte)
		filled, ok bool
	}{
		"filled":              {func([]byte) {}, true, true},
		"zero":                {func(b []byte) { copy(b, zero) }, false, true},
		"wrong BL31":          {func(b []byte) { b[bl31At]++ }, false, false},
		"half a BL31":         {func(b []byte) { clear(b[bl31At+bl31Bytes/2 : bl31At+bl31Bytes]) }, false, false},
		"byte before":         {func(b []byte) { b[bl31At-1]++ }, false, false},
		"byte after":          {func(b []byte) { b[bl31At+bl31Bytes]++ }, false, false},
		"zero, rest modified": {func(b []byte) { copy(b, zero); b[0]++ }, false, false},
	} {
		b := slices.Clone(full)
		c.change(b)
		// Every chunk size has to cut the same range out.
		for _, step := range []int{1, 7, 4096, 32768, len(b)} {
			m := &masked{Hash: sha256.New()}
			for rest := b; len(rest) > 0; rest = rest[min(step, len(rest)):] {
				if _, e := m.Write(rest[:min(step, len(rest))]); e != nil {
					t.Fatal(e)
				}
			}
			filled, e := m.filled()
			same := fmt.Sprintf("%x", m.Sum(nil)) == pin.SHA256
			if (e == nil && same) != c.ok || c.ok && filled != c.filled {
				t.Fatal(name, step, filled, same, e)
			}
		}
		dir := t.TempDir()
		write(t, dir, "image", b)
		if filled, e := verifyFile(filepath.Join(dir, "image"), pin, true); (e == nil) != c.ok || filled != c.filled {
			t.Fatal(name, filled, e)
		}
		if name == "filled" {
			if _, e := verifyFile(filepath.Join(dir, "image"), pin, false); e == nil {
				t.Fatal("the rule is only for the BW images")
			}
		}
	}
}
