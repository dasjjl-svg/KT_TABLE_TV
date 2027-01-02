// SPDX-License-Identifier: MIT
package hausb

import (
	"archive/tar"
	"bufio"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"sort"
	"strings"
	"time"

	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/hausb/internal/zstd"
)

// File types of Linux, as they stand in the upper bits of a mode.
const (
	modeFIFO    = 0o010000
	modeDir     = 0o040000
	modeRegular = 0o100000
	modeSymlink = 0o120000
	modeType    = 0o170000
)

const (
	maxEntries  = 2_000_000
	maxUnpacked = 8 << 30 // one layer as an archive, and all files together; the finished image is limited to 4 GiB anyway
	maxLinkHops = 40
)

type inode struct {
	mode     uint32 // type and permissions
	uid, gid uint32
	mtime    int64
	nsec     uint32
	size     int64
	at       int64  // where the contents start in the spool file
	target   string // of a symbolic link

	nlink  uint32
	number uint32 // from here on: the place in the EROFS image
	nid    uint64
	block  uint32
	inline bool
}

// node is a name. Hard links are several nodes with one inode.
type node struct {
	*inode
	kids  map[string]*node // of a directory
	layer int              // the last layer that mentioned it
}

func (n *node) dir() bool { return n.mode&modeType == modeDir }

func newDir(mode uint32) *node {
	return &node{inode: &inode{mode: modeDir | mode}, kids: map[string]*node{}}
}

// tree is a root file system: names and attributes in memory, file contents in one spool file. So no
// name, owner, mode or link ever has to exist on the PC's own file system.
type tree struct {
	root    *node
	spool   *os.File
	out     *bufio.Writer
	end     int64
	entries int
	skipped int // device nodes and sockets
}

func newTree(spool *os.File) *tree {
	return &tree{root: newDir(0o755), spool: spool, out: bufio.NewWriterSize(spool, 1<<20)}
}

// codecOf names the compression of a layer by its media type.
func codecOf(mediaType string) (string, error) {
	switch mediaType {
	case "application/vnd.oci.image.layer.v1.tar+gzip", "application/vnd.docker.image.rootfs.diff.tar.gzip":
		return "gzip", nil
	case "application/vnd.oci.image.layer.v1.tar+zstd", "application/vnd.docker.image.rootfs.diff.tar.zstd":
		return "zstd", nil
	case "application/vnd.oci.image.layer.v1.tar":
		return "tar", nil
	}
	return "", fmt.Errorf("지원하지 않는 이미지 계층 형식입니다 (%.80q)", mediaType)
}

// splitPath checks a name from an archive. The root itself gives no parts.
func splitPath(name string) ([]string, error) {
	if strings.HasPrefix(name, "/") || strings.ContainsRune(name, 0) || len(name) > 4096 {
		return nil, fmt.Errorf("이미지 안에 허용되지 않는 경로가 있습니다 (%.80q)", name)
	}
	var parts []string
	for _, p := range strings.Split(name, "/") {
		switch {
		case p == "" || p == ".":
		case p == ".." || len(p) > 255:
			return nil, fmt.Errorf("이미지 안에 허용되지 않는 경로가 있습니다 (%.80q)", name)
		default:
			parts = append(parts, p)
		}
	}
	return parts, nil
}

// folder walks to a directory the way a system running in the tree would: through symbolic links, never
// above the root. For a layer >= 0 it adds missing directories and marks all on the way as part of that
// layer. Otherwise it only looks, and returns nil when there is no such directory.
func (t *tree) folder(parts []string, layer int) (*node, error) {
	path := []*node{t.root}
	hops := 0
	for len(parts) > 0 {
		name := parts[0]
		parts = parts[1:]
		switch name {
		case "", ".":
			continue
		case "..":
			path = path[:max(len(path)-1, 1)]
			continue
		}
		here := path[len(path)-1]
		next := here.kids[name]
		if next == nil {
			if layer < 0 {
				return nil, nil
			}
			next = newDir(0o755)
			here.kids[name] = next
		}
		next.layer = max(next.layer, layer)
		switch next.mode & modeType {
		case modeDir:
			path = append(path, next)
		case modeSymlink:
			if hops++; hops > maxLinkHops {
				return nil, errors.New("이미지 안의 링크가 끝없이 이어집니다")
			}
			if strings.HasPrefix(next.target, "/") {
				path = path[:1]
			}
			parts = append(strings.Split(next.target, "/"), parts...)
		default:
			return nil, fmt.Errorf("이미지 안의 경로가 파일을 지나갑니다 (%.80q)", name)
		}
	}
	return path[len(path)-1], nil
}

// hide removes what earlier layers left under n and keeps what this layer has already brought.
func hide(n *node, layer int) {
	for name, kid := range n.kids {
		if kid.layer < layer {
			delete(n.kids, name)
		} else if kid.dir() {
			hide(kid, layer)
		}
	}
}

// apply adds one layer to the tree. Entries of a layer may come in any order, whiteouts included.
func (t *tree) apply(ctx context.Context, src io.Reader, layer int) error {
	r := tar.NewReader(src)
	for {
		if err := ctx.Err(); err != nil {
			return err
		}
		h, err := r.Next()
		if err == io.EOF {
			return nil
		}
		if err != nil {
			return err
		}
		if h.Typeflag == tar.TypeXGlobalHeader {
			continue
		}
		if t.entries++; t.entries > maxEntries {
			return errors.New("이미지의 파일이 너무 많습니다")
		}
		if err = t.entry(ctx, r, h, layer); err != nil {
			return err
		}
	}
}

func (t *tree) entry(ctx context.Context, r io.Reader, h *tar.Header, layer int) error {
	parts, err := splitPath(h.Name)
	if err != nil {
		return err
	}
	ino := &inode{mode: uint32(h.Mode) & 0o7777, uid: uint32(h.Uid), gid: uint32(h.Gid), mtime: h.ModTime.Unix(),
		nsec: uint32(h.ModTime.Nanosecond())}
	if h.Uid < 0 || h.Gid < 0 || h.Uid > 1<<32-2 || h.Gid > 1<<32-2 {
		return fmt.Errorf("이미지 안의 소유자 번호가 올바르지 않습니다 (%.80q)", h.Name)
	}
	if h.ModTime.IsZero() || ino.mtime < 0 {
		ino.mtime, ino.nsec = 0, 0
	}
	if len(parts) == 0 {
		if h.Typeflag != tar.TypeDir {
			return errors.New("이미지의 최상위 항목이 폴더가 아닙니다")
		}
		ino.mode |= modeDir
		t.root.inode, t.root.layer = ino, layer
		return nil
	}
	name, touch := parts[len(parts)-1], layer
	hidden, whiteout := strings.CutPrefix(name, ".wh.")
	if whiteout {
		touch = -1
	}
	parent, err := t.folder(parts[:len(parts)-1], touch)
	if err != nil {
		return err
	}
	if whiteout {
		if parent == nil {
			return nil
		}
		if name == ".wh..wh..opq" {
			hide(parent, layer)
			return nil
		}
		if strings.HasPrefix(hidden, ".wh.") || hidden == "" || hidden == "." || hidden == ".." {
			return nil // .wh..wh.plnk and the like belong to the tool that made the layer
		}
		if old := parent.kids[hidden]; old != nil {
			if old.layer < layer {
				delete(parent.kids, hidden)
			} else if old.dir() {
				hide(old, layer)
			}
		}
		return nil
	}
	old := parent.kids[name]
	switch h.Typeflag {
	case tar.TypeDir:
		ino.mode |= modeDir
		if old != nil && old.dir() {
			old.inode, old.layer = ino, layer
			return nil
		}
		parent.kids[name] = &node{inode: ino, kids: map[string]*node{}, layer: layer}
	case tar.TypeReg, tar.TypeGNUSparse:
		ino.mode |= modeRegular
		// A sparse entry is small in the archive and can still unpack to any size.
		if h.Size < 0 || h.Size > maxUnpacked-t.end {
			return errors.New("이미지가 예상보다 너무 큽니다")
		}
		if ino.size, ino.at, err = t.store(ctx, r); err != nil {
			return err
		}
		if ino.size != h.Size {
			return io.ErrUnexpectedEOF
		}
		parent.kids[name] = &node{inode: ino, layer: layer}
	case tar.TypeSymlink:
		if h.Linkname == "" || len(h.Linkname) > 4095 || strings.ContainsRune(h.Linkname, 0) {
			return fmt.Errorf("이미지 안의 링크가 올바르지 않습니다 (%.80q)", h.Name)
		}
		ino.mode = modeSymlink | 0o777
		ino.target, ino.size = h.Linkname, int64(len(h.Linkname))
		parent.kids[name] = &node{inode: ino, layer: layer}
	case tar.TypeLink:
		to, err := splitPath(h.Linkname)
		if err != nil || len(to) == 0 {
			return fmt.Errorf("이미지 안의 링크가 올바르지 않습니다 (%.80q)", h.Name)
		}
		from, err := t.folder(to[:len(to)-1], -1)
		if err != nil {
			return err
		}
		if from == nil || from.kids[to[len(to)-1]] == nil || from.kids[to[len(to)-1]].dir() {
			return fmt.Errorf("이미지 안의 링크 대상이 없습니다 (%.80q)", h.Name)
		}
		parent.kids[name] = &node{inode: from.kids[to[len(to)-1]].inode, layer: layer}
	case tar.TypeFifo:
		ino.mode |= modeFIFO
		parent.kids[name] = &node{inode: ino, layer: layer}
	case tar.TypeChar, tar.TypeBlock:
		t.skipped++ // the TV makes its own /dev
	default:
		return fmt.Errorf("이미지 안에 알 수 없는 항목이 있습니다 (%.80q)", h.Name)
	}
	return nil
}

func (t *tree) store(ctx context.Context, r io.Reader) (size, at int64, err error) {
	at = t.end
	size, err = copyContext(ctx, t.out, r, nil)
	t.end += size
	return size, at, err
}

// put adds or replaces a small file of our own.
func (t *tree) put(path string, data []byte, when int64) error {
	parts := strings.Split(path, "/")
	parent, err := t.folder(parts[:len(parts)-1], maxLayers)
	if err != nil {
		return err
	}
	n := &node{inode: &inode{mode: modeRegular | 0o644, mtime: when, size: int64(len(data)), at: t.end}, layer: maxLayers}
	if _, err = t.out.Write(data); err != nil {
		return err
	}
	t.end += n.size
	parent.kids[parts[len(parts)-1]] = n
	return nil
}

// names lists a directory in the byte order that EROFS searches by.
func (n *node) names() []string {
	names := make([]string, 0, len(n.kids)+2)
	for name := range n.kids {
		names = append(names, name)
	}
	sort.Strings(names)
	return names
}

// applyFile unpacks a downloaded layer and checks the digest of the unpacked archive as well.
func (t *tree) applyFile(ctx context.Context, path, mediaType, diffID string, layer int, progress func(int64)) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	codec, err := codecOf(mediaType)
	if err != nil {
		return err
	}
	packed := &counter{r: f, report: progress}
	var plain io.Reader = bufio.NewReaderSize(packed, 1<<20)
	switch codec {
	case "gzip":
		if plain, err = gzip.NewReader(plain); err != nil {
			return err
		}
	case "zstd":
		plain = zstd.NewReader(plain)
	}
	h := sha256.New()
	limited := &io.LimitedReader{R: plain, N: maxUnpacked}
	all := io.TeeReader(limited, h)
	if err = t.apply(ctx, all, layer); err != nil {
		return err
	}
	if _, err = copyContext(ctx, io.Discard, all, nil); err != nil { // the padding after the last entry
		return err
	}
	if limited.N <= 0 {
		return errors.New("이미지 계층이 예상보다 너무 큽니다")
	}
	if "sha256:"+hex.EncodeToString(h.Sum(nil)) != diffID {
		return errors.New("푼 이미지 계층의 SHA-256이 다릅니다")
	}
	return t.out.Flush()
}

type counter struct {
	r      io.Reader
	n      int64
	report func(int64)
}

func (c *counter) Read(p []byte) (int, error) {
	n, err := c.r.Read(p)
	c.n += int64(n)
	if c.report != nil {
		c.report(c.n)
	}
	return n, err
}

// prepare adds what run-ha expects in the image: the mount points and the environment that the image
// gives to its programs, which a container runtime would otherwise pass on.
func (t *tree) prepare(env []string, when time.Time) error {
	for _, name := range []string{"config", "dev", "etc", "proc", "run", "sys", "tmp"} {
		if _, err := t.folder([]string{name}, maxLayers); err != nil {
			return err
		}
	}
	var b strings.Builder
	for _, line := range env {
		key, value, ok := strings.Cut(line, "=")
		if ok && key != "" && !strings.ContainsAny(key, " \t\r\n\x00") && !strings.ContainsAny(value, "\r\n\x00") {
			b.WriteString(key + "=" + value + "\n")
		}
	}
	if err := t.put(envFile, []byte(b.String()), max(when.Unix(), 0)); err != nil {
		return err
	}
	return t.out.Flush()
}
