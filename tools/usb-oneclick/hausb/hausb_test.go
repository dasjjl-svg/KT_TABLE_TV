// SPDX-License-Identifier: MIT
package hausb

import (
	"archive/tar"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"maps"
	"math/rand"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strconv"
	"strings"
	"testing"
	"testing/fstest"
	"time"

	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/hausb/internal/zstd"
)

// ---- a small EROFS reader, written from the kernel's description of the format ----

type stat struct {
	Mode  uint32 `json:"mode"`
	UID   uint32 `json:"uid"`
	GID   uint32 `json:"gid"`
	Size  int64  `json:"size"`
	Mtime int64  `json:"mtime"`
	Nlink uint32 `json:"nlink"`
	Data  string `json:"data"` // SHA-256 of a file, target of a link
	ino   uint64
	raw   string
}

func readErofs(t testing.TB, img []byte) map[string]stat {
	le := binary.LittleEndian
	s := img[1024:]
	if le.Uint32(s) != 0xE0F5E1E2 || s[12] != 12 || le.Uint32(s[80:]) != 0 {
		t.Fatal("superblock")
	}
	first := bytes.Clone(img[1024:4096])
	clear(first[4:8])
	if le.Uint32(s[4:]) != ^crc32.Checksum(first, crc32.MakeTable(crc32.Castagnoli)) {
		t.Fatal("superblock checksum")
	}
	if int(le.Uint32(s[36:]))*4096 != len(img) {
		t.Fatal("block count")
	}
	meta := uint64(le.Uint32(s[40:])) * 4096
	out := map[string]stat{}
	content := func(nid uint64) (stat, []byte) {
		at := meta + nid*32
		b := img[at : at+64]
		format := le.Uint16(b)
		if format&1 != 1 || le.Uint16(b[2:]) != 0 {
			t.Fatal("inode format")
		}
		st := stat{Mode: uint32(le.Uint16(b[4:])), Size: int64(le.Uint64(b[8:])), UID: le.Uint32(b[24:]), GID: le.Uint32(b[28:]),
			Mtime: int64(le.Uint64(b[32:])), Nlink: le.Uint32(b[44:]), ino: nid}
		start := uint64(le.Uint32(b[16:])) * 4096
		switch format >> 1 {
		case 0:
			return st, img[start : start+uint64(st.Size)]
		case 2:
			tail := uint64(st.Size) % 4096
			if tail == 0 || (at+64)%4096+tail > 4096 {
				t.Fatal("the inline end crosses a block")
			}
			whole := uint64(st.Size) - tail
			return st, append(bytes.Clone(img[start:start+whole]), img[at+64:at+64+tail]...)
		}
		t.Fatal("layout")
		return st, nil
	}
	var walk func(path string, nid, parent uint64)
	walk = func(path string, nid, parent uint64) {
		st, data := content(nid)
		switch st.Mode & modeType {
		case modeDir:
			last := ""
			for at := 0; at < len(data); at += 4096 {
				block := data[at:min(at+4096, len(data))]
				count := int(le.Uint16(block[8:])) / 12
				for i := 0; i < count; i++ {
					e := block[i*12:]
					from, to := int(le.Uint16(e[8:])), len(block)
					if i+1 < count {
						to = int(le.Uint16(block[(i+1)*12+8:]))
					}
					name := strings.TrimRight(string(block[from:to]), "\x00")
					if name <= last {
						t.Fatalf("%s: %q after %q", path, name, last)
					}
					last = name
					kid := le.Uint64(e)
					switch name {
					case ".":
						if kid != nid {
							t.Fatalf("%s: . is wrong", path)
						}
					case "..":
						if kid != parent {
							t.Fatalf("%s: .. is wrong", path)
						}
					default:
						walk(path+"/"+name, kid, nid)
						if kidStat := out[path+"/"+name]; e[10] != fileTypes[kidStat.Mode&modeType] {
							t.Fatalf("%s/%s: entry type", path, name)
						}
					}
				}
			}
			st.Size = 0
		case modeRegular:
			sum := sha256.Sum256(data)
			st.Data, st.raw = hex.EncodeToString(sum[:]), string(data)
		case modeSymlink:
			st.Data, st.raw = string(data), string(data)
		}
		out[path] = st
	}
	root := uint64(le.Uint16(s[14:]))
	walk("", root, root)
	return out
}

// ---- helpers ----

// smallData replaces the real data sizes, which would take gigabytes, by one-part and two-part ones.
func smallData(t testing.TB) {
	make := func(size int64) []byte {
		img := bytes.Repeat([]byte{0}, int(size))
		copy(img[1024:], bytes.Repeat([]byte{7}, 1000))
		img[1024+56], img[1024+57] = 0x53, 0xEF
		copy(img[size-4096:], "the last block")
		var raw bytes.Buffer
		sum := sha256.Sum256(img)
		binary.Write(&raw, binary.LittleEndian, uint64(size))
		binary.Write(&raw, binary.LittleEndian, uint32(2))
		raw.Write(sum[:])
		for _, n := range []uint32{0, uint32(size/4096) - 1} {
			binary.Write(&raw, binary.LittleEndian, n)
			raw.Write(img[int(n)*4096 : int(n+1)*4096])
		}
		return gz(raw.Bytes())
	}
	oldSizes, oldTemplates := sizes, templates
	sizes = []DataSize{{"one", 3 << 20, "one", []int64{3 << 20}}, {"two", 5 << 20, "two", []int64{4 << 20, 1 << 20}}}
	templates = fstest.MapFS{"one": {Data: make(3 << 20)}, "two": {Data: make(5 << 20)}}
	t.Cleanup(func() { sizes, templates = oldSizes, oldTemplates })
}

func quick(r *registry) *registry { r.pause = time.Millisecond; return r }

func mustPrepare(t testing.TB, o Options) State {
	t.Helper()
	s, err := Prepare(context.Background(), nil, o)
	if err != nil {
		t.Fatal(err)
	}
	if !s.Installed {
		t.Fatal("not installed")
	}
	return s
}

func onStick(t testing.TB, stick, name string) []byte {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(stick, Folder, name))
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func names(t testing.TB, dir string) []string {
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	var out []string
	for _, e := range entries {
		out = append(out, e.Name())
	}
	return out
}

func treeOf(t testing.TB, layers ...[]byte) (map[string]stat, *tree, error) {
	spool, err := os.CreateTemp(t.TempDir(), "")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { spool.Close() })
	tr := newTree(spool)
	for i, l := range layers {
		if err := tr.apply(context.Background(), bytes.NewReader(l), i); err != nil {
			return nil, tr, err
		}
	}
	if err := tr.out.Flush(); err != nil {
		t.Fatal(err)
	}
	img, err := tr.layout()
	if err != nil {
		return nil, tr, err
	}
	var b bytes.Buffer
	if err = img.write(context.Background(), &b, [16]byte{}, 0, nil); err != nil {
		t.Fatal(err)
	}
	if int64(b.Len()) != img.size() {
		t.Fatal("size")
	}
	return readErofs(t, b.Bytes()), tr, nil
}

func paths(m map[string]stat) []string {
	var out []string
	for p := range m {
		if p != "" {
			out = append(out, p)
		}
	}
	sort.Strings(out)
	return out
}

func expect(t *testing.T, m map[string]stat, want ...string) {
	t.Helper()
	if got := paths(m); !slices.Equal(got, want) {
		t.Fatalf("got  %v\nwant %v", got, want)
	}
}

// ---- layers ----

func TestWhiteouts(t *testing.T) {
	m, _, err := treeOf(t,
		tarOf(t, dir("a"), file("a/old", "1"), dir("a/sub"), file("a/sub/x", "2"), dir("b"), file("b/keep", "3"), file("gone", "4"), dir("same"), file("same/low", "5")),
		// The opaque mark comes after the new file of the same layer, which has to stay.
		tarOf(t, dir("a"), file("a/new", "6"), dir("a/sub"), file("a/sub/y", "7"), file("a/.wh..wh..opq", ""), file(".wh.gone", ""),
			file("same/low", "8"), file("same/.wh.low", ""), file("b/.wh.nothing", ""), file("c/.wh.nothing", ""), file(".wh..wh.plnk", "")))
	if err != nil {
		t.Fatal(err)
	}
	expect(t, m, "/a", "/a/new", "/a/sub", "/a/sub/y", "/b", "/b/keep", "/same", "/same/low")
	if m["/same/low"].raw != "8" {
		t.Fatal("a whiteout removed a file of its own layer")
	}
	// A later layer hides a whole folder and brings part of it back without naming the folder itself.
	m, _, err = treeOf(t, tarOf(t, dir("d"), dir("d/e"), file("d/e/old", "1")), tarOf(t, file("d/e/new", "2"), file("d/.wh..wh..opq", "")))
	if err != nil {
		t.Fatal(err)
	}
	expect(t, m, "/d", "/d/e", "/d/e/new")
	m, _, err = treeOf(t, tarOf(t, dir("d"), file("d/old", "1")), tarOf(t, file(".wh.d", ""), file("d/new", "2")))
	if err != nil {
		t.Fatal(err)
	}
	expect(t, m, "/d", "/d/new")
}

func TestLinksAcrossLayers(t *testing.T) {
	m, _, err := treeOf(t,
		tarOf(t, file("one", "first"), link("two", "one"), symlink("s", "one"), link("s2", "s"), dir("usr"), dir("usr/lib"), symlink("lib", "usr/lib")),
		tarOf(t, link("dir/three", "two"), file("one", "changed"), file("lib/mod", "through the link")))
	if err != nil {
		t.Fatal(err)
	}
	expect(t, m, "/dir", "/dir/three", "/lib", "/one", "/s", "/s2", "/two", "/usr", "/usr/lib", "/usr/lib/mod")
	if m["/two"].ino != m["/dir/three"].ino || m["/two"].Nlink != 2 || m["/two"].raw != "first" || m["/one"].raw != "changed" || m["/one"].Nlink != 1 {
		t.Fatalf("hard links %+v", m)
	}
	if m["/s"].ino != m["/s2"].ino || m["/s"].raw != "one" || m["/s"].Mode != modeSymlink|0o777 {
		t.Fatal("hard link to a symbolic link")
	}
	if m[""].Nlink != 4 || m["/usr"].Nlink != 3 {
		t.Fatal("link count of folders")
	}
}

func TestReplacedTypesAndDuplicates(t *testing.T) {
	m, tr, err := treeOf(t,
		tarOf(t, dir("x"), file("x/in", "1"), file("y", "2"), entry{name: "run", kind: tar.TypeSymlink, data: "/var"}),
		tarOf(t, file("x", "now a file"), dir("y"), file("y/in", "3"), file("twice", "a"), file("twice", "b"), file("./dot//name", "4"),
			entry{name: "fifo", kind: tar.TypeFifo, mode: 0o600}, entry{name: "null", kind: tar.TypeChar, mode: 0o666},
			entry{name: "su", kind: tar.TypeReg, data: "s", mode: 0o4755, uid: 1000, gid: 70000},
			entry{name: "./", kind: tar.TypeDir, mode: 0o711, uid: 5}))
	if err != nil {
		t.Fatal(err)
	}
	expect(t, m, "/dot", "/dot/name", "/fifo", "/run", "/su", "/twice", "/x", "/y", "/y/in")
	if m["/twice"].raw != "b" || m["/x"].raw != "now a file" || tr.skipped != 1 {
		t.Fatal("last entry wins")
	}
	if s := m["/su"]; s.Mode != modeRegular|0o4755 || s.UID != 1000 || s.GID != 70000 {
		t.Fatalf("owner and mode %+v", s)
	}
	if s := m[""]; s.Mode != modeDir|0o711 || s.UID != 5 {
		t.Fatalf("root %+v", s)
	}
}

func TestHostileNames(t *testing.T) {
	for name, entries := range map[string][]entry{
		"dots":            {file("../evil", "x")},
		"dots inside":     {file("a/../../evil", "x")},
		"absolute":        {file("/etc/passwd", "x")},
		"link dots":       {file("a", "x"), link("b", "../a")},
		"link absolute":   {file("a", "x"), link("b", "/a")},
		"link missing":    {link("b", "a")},
		"link to folder":  {dir("a"), link("b", "a")},
		"endless link":    {symlink("a", "b"), symlink("b", "a"), file("a/x", "x")},
		"through a file":  {file("a", "x"), file("a/b", "x")},
		"empty link":      {symlink("a", "")},
		"long name":       {file(strings.Repeat("n", 256), "x")},
		"root not folder": {file(".", "x")},
		"negative owner":  {entry{name: "a", kind: tar.TypeReg, uid: -1}},
	} {
		if _, _, err := treeOf(t, tarOf(t, entries...)); err == nil {
			t.Errorf("%s was accepted", name)
		}
	}
	// A link that points above the root ends at the root, as in a chroot.
	m, _, err := treeOf(t, tarOf(t, symlink("up", "../../../.."), file("up/x", "inside")))
	if err != nil {
		t.Fatal(err)
	}
	expect(t, m, "/up", "/x")
}

func TestManyFiles(t *testing.T) {
	r := rand.New(rand.NewSource(1))
	var entries []entry
	want := map[string]string{}
	for d := 0; d < 300; d++ {
		folder := fmt.Sprintf("usr/lib/python3.13/site-packages/p%03d", d)
		entries = append(entries, dir(folder))
		for i := 0; i < 200; i++ {
			size := []int{0, 1, 2047, 2048, 2049, 4032, 4095, 4096, 4097, 6000, 6144, 6145, 8192, 300}[r.Intn(14)]
			b := make([]byte, size)
			r.Read(b)
			name := fmt.Sprintf("%s/module_%d.py", folder, i)
			entries = append(entries, file(name, string(b)))
			want["/"+name] = string(b)
		}
	}
	for i := 0; i < 20000; i++ { // one folder whose entries fill many blocks
		name := fmt.Sprintf("big/%d-%s", i, strings.Repeat("x", i%200))
		entries = append(entries, entry{name: name, kind: tar.TypeReg, mode: 0o600})
		want["/"+name] = ""
	}
	// Names around "." and ".." in the order of bytes.
	for _, n := range []string{"-", "!", "...", ".a", "..a", "0", "~", "\xea\xb0\x80"} {
		entries = append(entries, file("odd/"+n, n))
		want["/odd/"+n] = n
	}
	m, _, err := treeOf(t, tarOf(t, entries...))
	if err != nil {
		t.Fatal(err)
	}
	files := 0
	for path, st := range m {
		if st.Mode&modeType == modeRegular {
			files++
			if data, ok := want[path]; !ok || data != st.raw {
				t.Fatalf("%s differs", path)
			}
		}
	}
	if files != len(want) {
		t.Fatalf("%d of %d files", files, len(want))
	}
}

func TestSizeLimit(t *testing.T) {
	tr := newTree(nil)
	tr.root.kids["big"] = &node{inode: &inode{mode: modeRegular, size: maxImage - blockSize}}
	if img, err := tr.layout(); err != nil || img.size() != maxImage {
		t.Fatal(img.size(), err)
	}
	tr.root.kids["more"] = &node{inode: &inode{mode: modeRegular, size: 4096}}
	if _, err := tr.layout(); err == nil {
		t.Fatal("an image above the FAT32 limit was accepted")
	}
}

// A sparse entry says how large it is without bringing the bytes.
func TestHugeSparseEntry(t *testing.T) {
	var b bytes.Buffer
	w := tar.NewWriter(&b)
	w.WriteHeader(&tar.Header{Typeflag: tar.TypeReg, Name: "GNUSparseFile.0/big", Size: 0, Mode: 0o644, Format: tar.FormatPAX,
		PAXRecords: map[string]string{"EXAMPLE.sparse": "x"}})
	w.Close()
	// archive/tar refuses to write GNU.sparse records, so they are put in place of another one.
	raw := b.Bytes()
	pax := paxRecord("GNU.sparse.major", "0") + paxRecord("GNU.sparse.minor", "1") + paxRecord("GNU.sparse.name", "big") +
		paxRecord("GNU.sparse.size", strconv.Itoa(9<<30)) + paxRecord("GNU.sparse.numblocks", "0") + paxRecord("GNU.sparse.map", "")
	archive := rewritePAX(t, raw, pax)
	out, err := os.Create(filepath.Join(t.TempDir(), "spool"))
	if err != nil {
		t.Fatal(err)
	}
	defer out.Close()
	if h, err := tar.NewReader(bytes.NewReader(archive)).Next(); err != nil || h.Size != 9<<30 {
		t.Fatal("not a sparse entry", h, err)
	}
	err = newTree(out).apply(context.Background(), bytes.NewReader(archive), 0)
	if err == nil || !strings.Contains(err.Error(), "너무 큽니다") {
		t.Fatal(err)
	}
	if info, _ := out.Stat(); info.Size() != 0 {
		t.Fatal(info.Size(), "bytes written")
	}
}

func paxRecord(k, v string) string {
	for n := len(k) + len(v) + 3; ; n++ {
		if s := fmt.Sprintf("%d %s=%s\n", n, k, v); len(s) == n {
			return s
		}
	}
}

// rewritePAX puts other records into the extended header that an archive begins with.
func rewritePAX(t *testing.T, raw []byte, records string) []byte {
	if raw[156] != 'x' {
		t.Fatal("no extended header")
	}
	head := slices.Clone(raw[:512])
	copy(head[124:136], fmt.Sprintf("%011o\x00", len(records)))
	copy(head[148:156], "        ")
	sum := 0
	for _, c := range head {
		sum += int(c)
	}
	copy(head[148:156], fmt.Sprintf("%06o\x00 ", sum))
	body := make([]byte, (len(records)+511)/512*512)
	copy(body, records)
	return slices.Concat(head, body, raw[1024:])
}

// ---- zstd ----

// TestZstd uses testdata/layer.tar.zst, made by testdata/make.py with the reference library.
func TestZstd(t *testing.T) {
	packed, err := os.ReadFile("testdata/layer.tar.zst")
	if err != nil {
		t.Fatal(err)
	}
	plain, err := io.ReadAll(zstd.NewReader(bytes.NewReader(packed)))
	if err != nil {
		t.Fatal(err)
	}
	smallData(t)
	f, stick := newFake(t), t.TempDir()
	f.publishLayers("2026.12.4", layer{"application/vnd.oci.image.layer.v1.tar+zstd", plain, packed})
	mustPrepare(t, f.options(stick, t.TempDir()))
	m := readErofs(t, onStick(t, stick, rootFile))
	if m["/usr/share/text"].raw != strings.Repeat("Home Assistant on a stick. ", 20000) || m["/usr/bin/tool"].Mode != modeRegular|0o755 {
		t.Fatal("zstd layer")
	}
	// Anything else is refused by name before a byte of it is downloaded.
	f.publishLayers("2026.12.4", layer{"application/vnd.oci.image.layer.v1.tar+lz4", plain, packed})
	before := len(f.log)
	if _, err = Latest(context.Background(), f.options(stick, t.TempDir())); err == nil || !strings.Contains(err.Error(), "tar+lz4") {
		t.Fatal(err)
	}
	if slices.ContainsFunc(f.log[before:], func(s string) bool { return strings.HasPrefix(s, "file") }) {
		t.Fatal("downloaded something")
	}
	// A frame that wants more memory than the limit. Window descriptor 0x98: 2^29 bytes.
	if _, err = io.ReadAll(zstd.NewReader(bytes.NewReader([]byte{0x28, 0xb5, 0x2f, 0xfd, 0, 0x98, 1, 0, 0}))); err == nil || !strings.Contains(err.Error(), "window") {
		t.Fatal(err)
	}
}

// TestZstdFarOffsets: what Go's own copy gets wrong, because it never allows windows above 8 MiB.
func TestZstdFarOffsets(t *testing.T) {
	f, err := os.Open("testdata/far.zst")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	h := sha256.New()
	n, err := io.Copy(h, zstd.NewReader(f))
	if err != nil || n != 115376656 || hex.EncodeToString(h.Sum(nil)) != "1d5a626c007d55a9bf45c54ab2cf22efa4c5b57902dc19f0172e6681493cf3f7" {
		t.Fatal(n, err)
	}
}

// TestZstdFile unpacks any file, to compare large ones with the zstd tool.
func TestZstdFile(t *testing.T) {
	name := os.Getenv("HAUSB_ZSTD")
	if name == "" {
		t.Skip("HAUSB_ZSTD=FILE.zst prints the SHA-256 of its contents")
	}
	f, err := os.Open(name)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	h := sha256.New()
	n, err := io.Copy(h, zstd.NewReader(f))
	fmt.Printf("%d %x %v\n", n, h.Sum(nil), err)
}

// ---- registry ----

func TestResolve(t *testing.T) {
	f := newFake(t)
	index := f.publish("2026.12.4", tarOf(t, file("a", "1")))
	o := f.options("", "")
	rel, err := Latest(context.Background(), o)
	if err != nil || rel.Version != "2026.12.4" || rel.Index != index || rel.Image == index || rel.Download == 0 {
		t.Fatal(rel, err)
	}
	// The newest token runs out: the client gets another one and goes on.
	f.tokens++
	if _, err = Latest(context.Background(), o); err != nil {
		t.Fatal(err)
	}
	o.Digest = index
	if again, err := Latest(context.Background(), o); err != nil || again.Image != rel.Image {
		t.Fatal(err)
	}
	o.Digest = rel.Image // a manifest without its index
	if again, err := Latest(context.Background(), o); err != nil || again.Image != rel.Image {
		t.Fatal(err)
	}
	other := "sha256:" + strings.Repeat("a", 64)
	f.documents[other] = f.documents[index]
	o.Digest = other
	r, _ := newRegistry(o.Registry, o.HTTP)
	if _, err = quick(r).resolve(context.Background(), "stable", other); err == nil {
		t.Fatal("a manifest with another digest was accepted")
	}
	for _, bad := range []Options{{Tag: "../x"}, {Tag: "a b"}, {Digest: "sha256:1"}, {Registry: "http://ghcr.io"}, {Registry: "https://u:p@ghcr.io"}} {
		if _, err = Latest(context.Background(), bad); err == nil {
			t.Errorf("%+v was accepted", bad)
		}
	}
	if _, err = Latest(context.Background(), Options{Tag: "none", Registry: f.main.URL, HTTP: f.client()}); err == nil {
		t.Fatal("a missing tag was found")
	}
	f.documents["stable"] = []byte(`{"schemaVersion":2,"manifests":[{"digest":"` + other + `","size":5,"platform":{"architecture":"amd64","os":"linux"}}]}`)
	if _, err = Latest(context.Background(), f.options("", "")); err == nil || !strings.Contains(err.Error(), "arm64") {
		t.Fatal(err)
	}
}

func TestPlainHTTPRedirectRefused(t *testing.T) {
	f := newFake(t)
	f.publish("1", tarOf(t, file("a", "1")))
	f.fault = func(w http.ResponseWriter, r *http.Request, digest string, blob []byte) bool {
		http.Redirect(w, r, "http://127.0.0.1:1/x", http.StatusFound)
		return true
	}
	r, _ := newRegistry(f.main.URL, f.client())
	if _, err := quick(r).resolve(context.Background(), "stable", ""); err == nil || !strings.Contains(err.Error(), "주소") {
		t.Fatal(err)
	}
}

func TestDownloadFaults(t *testing.T) {
	noise := make([]byte, 900_000)
	rand.New(rand.NewSource(3)).Read(noise)
	layers := [][]byte{tarOf(t, file("big", string(noise))), tarOf(t, file("small", "1"))}
	get := func(t *testing.T, f *fakeRegistry, dir string) error {
		r, err := newRegistry(f.main.URL, f.client())
		if err != nil {
			t.Fatal(err)
		}
		fault := f.fault
		f.fault = nil
		rel, err := quick(r).resolve(context.Background(), "stable", "")
		if err != nil {
			t.Fatal(err)
		}
		f.fault = fault
		_, err = r.fetch(context.Background(), rel.layers[0], dir, func(int64) {})
		return err
	}
	// cut sends only the first part of what was asked for and then drops the connection.
	cut := func(part int) func(http.ResponseWriter, *http.Request, string, []byte) bool {
		return func(w http.ResponseWriter, r *http.Request, digest string, blob []byte) bool {
			from := 0
			if _, err := fmt.Sscanf(r.Header.Get("Range"), "bytes=%d-", &from); err == nil {
				w.Header().Set("Content-Range", fmt.Sprintf("bytes %d-%d/%d", from, len(blob)-1, len(blob)))
			}
			w.Header().Set("Content-Length", fmt.Sprint(len(blob)-from))
			if from > 0 {
				w.WriteHeader(http.StatusPartialContent)
			}
			w.Write(blob[from:min(from+part, len(blob))])
			if from+part < len(blob) {
				panic(http.ErrAbortHandler)
			}
			return true
		}
	}
	t.Run("continued", func(t *testing.T) {
		f := newFake(t)
		f.publish("1", layers...)
		f.fault = cut(300_000)
		if err := get(t, f, t.TempDir()); err != nil {
			t.Fatal(err)
		}
		if !slices.ContainsFunc(f.log, func(s string) bool { return strings.HasPrefix(s, "file bytes=") }) {
			t.Fatal("started over instead of going on")
		}
	})
	t.Run("gives up, then goes on next time", func(t *testing.T) {
		f, dir := newFake(t), t.TempDir()
		f.publish("1", layers...)
		f.fault = cut(1000)
		if err := get(t, f, dir); err == nil {
			t.Fatal("a truncated blob was accepted")
		}
		if left := names(t, dir); len(left) != 1 || !strings.HasSuffix(left[0], ".part") {
			t.Fatal(left)
		}
		f.fault = nil
		if err := get(t, f, dir); err != nil {
			t.Fatal(err)
		}
	})
	t.Run("wrong contents", func(t *testing.T) {
		f, dir := newFake(t), t.TempDir()
		f.publish("1", layers...)
		f.fault = func(w http.ResponseWriter, r *http.Request, digest string, blob []byte) bool {
			bad := bytes.Clone(blob)
			bad[len(bad)/2] ^= 1
			w.Write(bad)
			return true
		}
		if err := get(t, f, dir); err == nil || !strings.Contains(err.Error(), "SHA-256") {
			t.Fatal(err)
		}
		if left := names(t, dir); len(left) != 0 {
			t.Fatal("kept a wrong file", left)
		}
	})
	t.Run("a wrong part on the PC", func(t *testing.T) {
		f, dir := newFake(t), t.TempDir()
		f.publish("1", layers...)
		digest := digestOf(gz(layers[0]))
		os.WriteFile(filepath.Join(dir, "sha256-"+digest[7:]+".part"), []byte("something else"), 0o600)
		if err := get(t, f, dir); err != nil {
			t.Fatal(err)
		}
	})
	t.Run("no ranges", func(t *testing.T) {
		f, dir := newFake(t), t.TempDir()
		f.publish("1", layers...)
		digest := digestOf(gz(layers[0]))
		os.WriteFile(filepath.Join(dir, "sha256-"+digest[7:]+".part"), gz(layers[0])[:1000], 0o600)
		f.fault = func(w http.ResponseWriter, r *http.Request, digest string, blob []byte) bool {
			w.Write(blob)
			return true
		}
		if err := get(t, f, dir); err != nil {
			t.Fatal(err)
		}
	})
	t.Run("longer than listed", func(t *testing.T) {
		f := newFake(t)
		f.publish("1", layers...)
		f.fault = func(w http.ResponseWriter, r *http.Request, digest string, blob []byte) bool {
			w.Write(append(bytes.Clone(blob), make([]byte, 1<<20)...))
			return true
		}
		if err := get(t, f, t.TempDir()); err == nil {
			t.Fatal("accepted")
		}
	})
	t.Run("server errors pass", func(t *testing.T) {
		f, n := newFake(t), 0
		f.publish("1", layers...)
		f.fault = func(w http.ResponseWriter, r *http.Request, digest string, blob []byte) bool {
			if n++; n < 3 {
				w.WriteHeader(http.StatusServiceUnavailable)
				return true
			}
			return false
		}
		if err := get(t, f, t.TempDir()); err != nil {
			t.Fatal(err)
		}
	})
}

func TestWrongDiffID(t *testing.T) {
	smallData(t)
	f, stick := newFake(t), t.TempDir()
	l := tarOf(t, file("a", "1"))
	f.publishLayers("1", layer{gzipLayer, []byte("not this"), gz(l)})
	if _, err := Prepare(context.Background(), nil, f.options(stick, t.TempDir())); err == nil || !strings.Contains(err.Error(), "SHA-256") {
		t.Fatal(err)
	}
	if got := names(t, filepath.Join(stick, Folder)); len(got) != 0 {
		t.Fatal(got)
	}
}

// ---- the whole way ----

func TestPrepareAndUpdate(t *testing.T) {
	smallData(t)
	f, stick, cache := newFake(t), t.TempDir(), filepath.Join(t.TempDir(), "cache")
	f.publish("2026.12.4", tarOf(t, dir("usr"), file("usr/a", "1"), file("b", "2")), tarOf(t, file(".wh.b", "")))
	o := f.options(stick, cache)
	o.Data = 5 << 20
	var seen []Step
	o.Progress = func(p Progress) {
		if p.Done > p.Total || p.Total <= 0 {
			t.Errorf("progress %+v", p)
		}
		if len(seen) == 0 || seen[len(seen)-1] != p.Step {
			seen = append(seen, p.Step)
		}
	}
	if s, err := Query(stick); err != nil || s != (State{}) {
		t.Fatal(s, err)
	}
	s := mustPrepare(t, o)
	if s.Version != "2026.12.4" || s.Data != 5<<20 || s.Made.Unix() != 1767312000 {
		t.Fatalf("%+v", s)
	}
	if got := names(t, filepath.Join(stick, Folder)); !slices.Equal(got, []string{"data.000", "data.001", "ha.txt", "rootfs.img"}) {
		t.Fatal(got)
	}
	if len(onStick(t, stick, "data.000")) != 4<<20 || len(onStick(t, stick, "data.001")) != 1<<20 {
		t.Fatal("split")
	}
	if _, err := os.Stat(cache); !os.IsNotExist(err) {
		t.Fatal("the cache was left behind")
	}
	if seen[0] != StepDownload || !slices.Contains(seen, StepUnpack) || !slices.Contains(seen, StepWrite) || seen[len(seen)-1] != StepVerify {
		t.Fatal(seen)
	}
	m := readErofs(t, onStick(t, stick, rootFile))
	expect(t, m, "/config", "/dev", "/etc", "/etc/ct1105-ha.env", "/proc", "/run", "/sys", "/tmp", "/usr", "/usr/a")
	if env := m["/etc/ct1105-ha.env"].raw; env != "PATH=/usr/local/bin:/usr/bin:/bin\nLANG=C.UTF-8\nUV_SYSTEM_PYTHON=true\n" {
		t.Fatalf("%q", env)
	}
	first := onStick(t, stick, rootFile)
	wantInfo := fmt.Sprintf("ct1105-ha 1\nversion 2026.12.4\nimage %s\nmade 1767312000\nrootfs.img %d %s\ndata.000 4194304\ndata.001 1048576\n",
		s.Image, len(first), digestOf(first)[7:])
	if got := string(onStick(t, stick, infoFile)); got != wantInfo {
		t.Fatalf("%s\n%s", got, wantInfo)
	}

	// The person's data: a changed block must survive everything but Fresh.
	data := filepath.Join(stick, Folder, "data.000")
	mark := func() {
		h, _ := os.OpenFile(data, os.O_WRONLY, 0)
		h.WriteAt([]byte("my home"), 1<<20)
		h.Close()
	}
	mark()
	marked := onStick(t, stick, "data.000")

	// The same release again: nothing to download or write.
	before := len(f.log)
	o.Data = 3 << 20 // the choice is only for new data
	if again := mustPrepare(t, o); again.Data != 5<<20 || !bytes.Equal(onStick(t, stick, "data.000"), marked) {
		t.Fatal("touched the data")
	}
	if slices.ContainsFunc(f.log[before:], func(s string) bool { return strings.Contains(s, "file") }) && len(f.log)-before > 8 {
		t.Fatal("downloaded again", f.log[before:])
	}

	// A newer release replaces rootfs.img and ha.txt only.
	f.publish("2027.1.0", tarOf(t, dir("usr"), file("usr/a", "new")))
	rel, err := Latest(context.Background(), o)
	if err != nil {
		t.Fatal(err)
	}
	state, _ := Query(stick)
	if n := Needed(rel, state, o); n.Stick > maxImage || n.Stick != rel.Download*4-state.RootFS+slack {
		t.Fatalf("%+v", n)
	}
	if s = mustPrepare(t, o); s.Version != "2027.1.0" || !bytes.Equal(onStick(t, stick, "data.000"), marked) {
		t.Fatal("update")
	}
	if readErofs(t, onStick(t, stick, rootFile))["/usr/a"].raw != "new" {
		t.Fatal("old contents")
	}

	// rootfs.img went bad on the stick: seen by its hash and written again.
	h, _ := os.OpenFile(filepath.Join(stick, Folder, rootFile), os.O_WRONLY, 0)
	h.WriteAt([]byte{0xff}, 5000)
	h.Close()
	mustPrepare(t, o)
	if readErofs(t, onStick(t, stick, rootFile))["/usr/a"].raw != "new" || !bytes.Equal(onStick(t, stick, "data.000"), marked) {
		t.Fatal("repair")
	}

	o.Fresh, o.Data = true, 3<<20
	if s = mustPrepare(t, o); s.Data != 3<<20 || bytes.Contains(onStick(t, stick, "data.000"), []byte("my home")) {
		t.Fatal("fresh start")
	}
	if got := names(t, filepath.Join(stick, Folder)); !slices.Equal(got, []string{"data.000", "ha.txt", "rootfs.img"}) {
		t.Fatal(got)
	}
}

func TestSameBytesEveryTime(t *testing.T) {
	smallData(t)
	f := newFake(t)
	var many []entry
	for i := 0; i < 3000; i++ {
		many = append(many, file(fmt.Sprintf("d%d/f%d", i%37, i), strings.Repeat("z", i)))
	}
	f.publish("1", tarOf(t, many...), tarOf(t, file("d3/.wh.f3", "")))
	a, b := t.TempDir(), t.TempDir()
	mustPrepare(t, f.options(a, t.TempDir()))
	mustPrepare(t, f.options(b, t.TempDir()))
	for _, name := range []string{rootFile, infoFile, "data.000"} {
		if !bytes.Equal(onStick(t, a, name), onStick(t, b, name)) {
			t.Fatalf("%s differs", name)
		}
	}
}

// TestInterrupted stops an update at every kind of moment and runs it again.
func TestInterrupted(t *testing.T) {
	smallData(t)
	f := newFake(t)
	noise := make([]byte, 3<<20)
	rand.New(rand.NewSource(4)).Read(noise)
	old, next := tarOf(t, file("v", "old")), tarOf(t, file("v", "new"), file("noise", string(noise)))
	for _, fresh := range []bool{false, true} {
		for _, step := range []Step{StepDownload, StepUnpack, StepWrite, StepVerify} {
			for _, when := range []int64{0, 50, 100} {
				stick, cache := t.TempDir(), t.TempDir()
				if !fresh {
					f.publish("1", old)
					mustPrepare(t, f.options(stick, cache))
					h, _ := os.OpenFile(filepath.Join(stick, Folder, "data.000"), os.O_WRONLY, 0)
					h.WriteAt([]byte("mine"), 1<<20)
					h.Close()
				}
				f.publish("2", next)
				o := f.options(stick, cache)
				ctx, cancel := context.WithCancel(context.Background())
				o.Progress = func(p Progress) {
					if p.Step == step && p.Done*100 >= p.Total*when {
						cancel()
					}
				}
				_, err := Prepare(ctx, nil, o)
				cancel()
				s, _ := Query(stick)
				if err == nil && !s.Installed {
					t.Fatalf("%s %d: success without a finished stick", step, when)
				}
				if s.Installed && s.Version == "1" && readErofs(t, onStick(t, stick, rootFile))["/v"].raw != "old" {
					t.Fatalf("%s %d: ha.txt does not fit", step, when)
				}
				o.Progress = nil
				if s = mustPrepare(t, o); s.Version != "2" {
					t.Fatal(s)
				}
				if !fresh && string(onStick(t, stick, "data.000")[1<<20:1<<20+4]) != "mine" {
					t.Fatalf("%s %d: the data is gone", step, when)
				}
				if got := names(t, filepath.Join(stick, Folder)); !slices.Equal(got, []string{"data.000", "ha.txt", "rootfs.img"}) {
					t.Fatal(got)
				}
			}
		}
	}
}

// contents is every file of Home Assistant on a stick.
func contents(t testing.TB, stick string) map[string]string {
	t.Helper()
	all := map[string]string{}
	for _, name := range names(t, filepath.Join(stick, Folder)) {
		all[name] = string(onStick(t, stick, name))
	}
	return all
}

// TestOtherStick pulls the stick during each step and plugs in one with the Home Assistant of somebody else,
// which then has the same path. Nothing on that one may change.
func TestOtherStick(t *testing.T) {
	smallData(t)
	f := newFake(t)
	noise := make([]byte, 3<<20)
	rand.New(rand.NewSource(6)).Read(noise)
	old, next := tarOf(t, file("v", "old")), tarOf(t, file("v", "new"), file("noise", string(noise)))
	used := func(mark string) string {
		f.publish("1", old)
		stick := filepath.Join(t.TempDir(), "USB")
		if err := os.Mkdir(stick, 0o755); err != nil {
			t.Fatal(err)
		}
		mustPrepare(t, f.options(stick, t.TempDir()))
		h, err := os.OpenFile(filepath.Join(stick, Folder, "data.000"), os.O_WRONLY, 0)
		if err != nil {
			t.Fatal(err)
		}
		h.WriteAt([]byte(mark), 1<<20)
		h.Close()
		return stick
	}
	another := errors.New("another stick")
	for _, c := range []struct {
		name               string
		empty, fresh, seen bool // the first stick is new, its data goes, the tool can tell the sticks apart
		steps              []Step
	}{
		{"new stick", true, false, true, []Step{StepDownload, StepUnpack, StepWrite, StepVerify}},
		{"fresh start", false, true, true, []Step{StepDownload, StepUnpack, StepWrite, StepVerify}},
		{"update", false, false, true, []Step{StepDownload, StepUnpack, StepWrite, StepVerify}},
		{"same release", false, false, true, []Step{StepCheck}},
		{"repair", false, false, true, []Step{StepCheck, StepDownload}},
		{"only the files tell", true, false, false, []Step{StepDownload, StepUnpack}},
	} {
		for _, step := range c.steps {
			for _, when := range []int64{0, 50, 100} {
				stick, other := "", used("theirs")
				if c.empty {
					stick = t.TempDir()
				} else {
					stick = used("mine")
				}
				before := contents(t, other)
				switch c.name {
				case "same release":
				case "repair":
					b := onStick(t, stick, rootFile)
					b[1000] ^= 1
					if err := os.WriteFile(filepath.Join(stick, Folder, rootFile), b, 0o644); err != nil {
						t.Fatal(err)
					}
				default:
					f.publish("2", next)
				}
				first, err := os.Stat(stick)
				if err != nil {
					t.Fatal(err)
				}
				o := f.options(stick, t.TempDir())
				o.Fresh = c.fresh
				if c.seen {
					o.Check = func() error {
						if now, err := os.Stat(stick); err != nil || !os.SameFile(first, now) {
							return another
						}
						return nil
					}
				}
				pulled := false
				o.Progress = func(p Progress) {
					if !pulled && p.Step == step && p.Done*100 >= p.Total*when {
						pulled = true
						if err := errors.Join(os.Rename(stick, stick+" pulled"), os.Rename(other, stick)); err != nil {
							t.Skip("this system does not rename a folder in use", err)
						}
					}
				}
				_, err = Prepare(context.Background(), nil, o)
				if !pulled || err == nil {
					t.Fatalf("%s, %s %d: pulled %v, %v", c.name, step, when, pulled, err)
				}
				if after := contents(t, stick); !maps.Equal(before, after) {
					t.Fatalf("%s, %s %d: the other stick changed, %v", c.name, step, when, err)
				}
			}
		}
	}
}

func TestRoomAndBrokenData(t *testing.T) {
	smallData(t)
	f, stick := newFake(t), t.TempDir()
	f.publish("1", tarOf(t, file("v", "1")))
	o := f.options(stick, t.TempDir())
	o.Free = 4 << 20
	if _, err := Prepare(context.Background(), nil, o); err == nil || !strings.Contains(err.Error(), "공간") {
		t.Fatal(err)
	}
	o.Free = 64 << 20
	mustPrepare(t, o)
	noise := make([]byte, 20<<20)
	rand.New(rand.NewSource(5)).Read(noise)
	f.publish("2", tarOf(t, file("v", string(noise))))
	o.Free = 40 << 20
	if s := mustPrepare(t, o); s.Version != "2" {
		t.Fatal(s)
	}
	// No room for both images: the old one goes first, ha.txt with it.
	f.publish("3", tarOf(t, file("v", string(noise)+"3")))
	o.Free = 18 << 20
	gone := false
	o.Progress = func(p Progress) {
		if p.Step == StepWrite {
			_, e1 := os.Stat(filepath.Join(stick, Folder, infoFile))
			_, e2 := os.Stat(filepath.Join(stick, Folder, rootFile))
			gone = os.IsNotExist(e1) && os.IsNotExist(e2)
		}
	}
	if s := mustPrepare(t, o); s.Version != "3" || !gone {
		t.Fatal(s, gone)
	}
	o.Progress = nil

	os.WriteFile(filepath.Join(stick, Folder, "note.txt"), []byte("someone's"), 0o644)
	if err := os.Truncate(filepath.Join(stick, Folder, "data.000"), 1<<20); err != nil {
		t.Fatal(err)
	}
	if s, _ := Query(stick); !s.DataBroken || s.Installed {
		t.Fatalf("%+v", s)
	}
	if _, err := Prepare(context.Background(), nil, o); err == nil || !strings.Contains(err.Error(), "온전하지") {
		t.Fatal(err)
	}
	o.Fresh, o.Free = true, 0
	mustPrepare(t, o)
	if string(onStick(t, stick, "note.txt")) != "someone's" {
		t.Fatal("touched a foreign file")
	}
}

// The PC can lose one file of a stick with a damaged FAT. What is left is reported, never thrown away unasked.
func TestMissingFirstPart(t *testing.T) {
	smallData(t)
	for _, size := range []int64{3 << 20, 5 << 20} {
		f, stick := newFake(t), t.TempDir()
		f.publish("1", tarOf(t, file("v", "1")))
		o := f.options(stick, t.TempDir())
		o.Data = size
		mustPrepare(t, o)
		if err := os.Remove(filepath.Join(stick, Folder, "data.000")); err != nil {
			t.Fatal(err)
		}
		if s, err := Query(stick); err != nil || !s.DataBroken || s.Installed {
			t.Fatalf("%+v %v", s, err)
		}
		before := contents(t, stick)
		f.publish("2", tarOf(t, file("v", "2")))
		if _, err := Prepare(context.Background(), nil, o); err == nil || !strings.Contains(err.Error(), "온전하지") {
			t.Fatal(err)
		}
		if !maps.Equal(before, contents(t, stick)) {
			t.Fatal("changed")
		}
		o.Fresh = true
		if s := mustPrepare(t, o); s.Version != "2" || s.Data != size {
			t.Fatalf("%+v", s)
		}
	}
}

func TestInfo(t *testing.T) {
	good := info{version: "2026.12.4", image: "sha256:" + strings.Repeat("a", 64), made: 5, rootSize: 4096, rootSum: strings.Repeat("b", 64), data: []int64{1, 2}}
	if got, err := parseInfo(good.String()); err != nil || fmt.Sprint(got) != fmt.Sprint(good) {
		t.Fatal(got, err)
	}
	text := good.String()
	for _, bad := range []string{"", text[:len(text)-1], text + "x\n", strings.Replace(text, "ha 1", "ha 2", 1), strings.Replace(text, "\n", "\r\n", 1), strings.Replace(text, "2026", "20 26", 1)} {
		if _, err := parseInfo(bad); err == nil {
			t.Errorf("%q was accepted", bad)
		}
	}
	if got := cleanVersion("2026.12.4\n<b>한글"); got != "2026.12.4b" {
		t.Fatal(got)
	}
}

// TestTemplates expands the real data images and compares them with what mke2fs made.
func TestTemplates(t *testing.T) {
	for _, s := range slices.Clone(sizes) {
		tm, err := s.load()
		if err != nil {
			t.Fatal(err)
		}
		t.Run(s.Name, func(t *testing.T) {
			t.Parallel()
			h := sha256.New()
			at := int64(0)
			for _, n := range s.split {
				if n > 1<<32-1 {
					t.Fatal("too large for FAT32")
				}
				got, err := io.CopyBuffer(struct{ io.Writer }{h}, struct{ io.Reader }{tm.reader(at, n)}, make([]byte, 4<<20))
				if err != nil || got != n {
					t.Fatal(got, err)
				}
				at += n
			}
			if at != s.Bytes || hex.EncodeToString(h.Sum(nil)) != tm.sha256 {
				t.Fatal("differs")
			}
		})
	}
	// Reads that do not fit the blocks.
	tm, _ := sizes[0].load()
	whole, _ := io.ReadAll(tm.reader(0, 1<<20))
	odd, _ := io.ReadAll(io.LimitReader(&slowReader{tm.reader(1000, 1<<20-1000)}, 1<<20))
	if !bytes.Equal(whole[1000:], odd) {
		t.Fatal("odd reads")
	}
}

type slowReader struct{ r io.Reader }

func (s *slowReader) Read(p []byte) (int, error) { return s.r.Read(p[:min(len(p), 777)]) }

// TestExport writes a large synthetic image and the list of what must be in it, for a comparison by a
// real kernel: HAUSB_EXPORT=DIRECTORY. See hardware/usb-installer/run-ha/test/erofs_kernel.py.
func TestExport(t *testing.T) {
	out := os.Getenv("HAUSB_EXPORT")
	if out == "" {
		t.Skip("HAUSB_EXPORT is not set")
	}
	r := rand.New(rand.NewSource(7))
	blob := func(n int) string { b := make([]byte, n); r.Read(b); return string(b) }
	var one []entry
	for i := 0; i < 40000; i++ {
		e := file(fmt.Sprintf("usr/lib/p%d/m%d.py", i%331, i), blob([]int{0, 30, 900, 2047, 2048, 2049, 4095, 4096, 4097, 9000, 20000}[r.Intn(11)]))
		e.mode, e.uid, e.gid = int64([]int{0o644, 0o755, 0o4755, 0o600, 0o2750}[r.Intn(5)]), r.Intn(3)*40000, r.Intn(70000)
		one = append(one, e)
	}
	for i := 0; i < 5000; i++ {
		one = append(one, link(fmt.Sprintf("links/h%d", i), fmt.Sprintf("usr/lib/p%d/m%d.py", i%331, i)), symlink(fmt.Sprintf("links/s%d", i), strings.Repeat("../", i%700)+"x"))
	}
	for i := 0; i < 9000; i++ {
		one = append(one, file(fmt.Sprintf("wide/%d%s", i, strings.Repeat("가", i%70)), fmt.Sprint(i)))
	}
	one = append(one, file("large", blob(150<<20)), entry{name: "pipe", kind: tar.TypeFifo, mode: 0o640})
	two := []entry{file("usr/lib/p0/.wh.m0.py", ""), file("wide/.wh.1가", ""), dir("links"), link("again", "large")}
	m, tr, err := treeOf(t, tarOf(t, one...), tarOf(t, two...))
	if err != nil {
		t.Fatal(err)
	}
	img, _ := tr.layout()
	w, err := os.Create(filepath.Join(out, "test.erofs"))
	if err != nil {
		t.Fatal(err)
	}
	if err = img.write(context.Background(), w, imageUUID("x"), 1, nil); err != nil {
		t.Fatal(err)
	}
	w.Close()
	type named struct {
		Path string `json:"path"` // base64, as names need not be UTF-8
		stat
	}
	var list []named
	for _, p := range append([]string{""}, paths(m)...) {
		list = append(list, named{base64.StdEncoding.EncodeToString([]byte(p)), m[p]})
	}
	text, _ := json.Marshal(list)
	if err = os.WriteFile(filepath.Join(out, "test.json"), text, 0o644); err != nil {
		t.Fatal(err)
	}
}

// TestStick makes the files of a stick with a synthetic image, the whole way through Prepare, for the
// virtual TV: HAUSB_STICK=DIRECTORY HAUSB_PYTHON3=PROGRAM HAUSB_VERSION=2026.12.4. See
// hardware/usb-installer/run-ha/test/vm_test.py.
func TestStick(t *testing.T) {
	stick, version := os.Getenv("HAUSB_STICK"), os.Getenv("HAUSB_VERSION")
	if stick == "" {
		t.Skip("HAUSB_STICK is not set")
	}
	program, err := os.ReadFile(os.Getenv("HAUSB_PYTHON3"))
	if err != nil {
		t.Fatal(err)
	}
	python := file("usr/local/bin/python3", string(program))
	python.mode = 0o755
	f := newFake(t)
	f.publish(version,
		tarOf(t, dir("usr"), dir("usr/local"), dir("usr/local/bin"), file("usr/local/bin/python3", "replaced below"), dir("etc"),
			symlink("etc/resolv.conf", "/run/systemd/resolve/stub-resolv.conf"), file("etc/hosts", ""), dir("media"), dir("media/usb"), file("old", "x")),
		tarOf(t, python, file("usr/local/lib/libjemalloc.so.2", "not a library"), file("usr/share/image", version), file(".wh.old", "")))
	mustPrepare(t, f.options(stick, t.TempDir()))
}
