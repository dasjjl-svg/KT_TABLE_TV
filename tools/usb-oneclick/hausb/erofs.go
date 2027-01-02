// SPDX-License-Identifier: MIT
package hausb

import (
	"bufio"
	"context"
	"encoding/binary"
	"errors"
	"hash/crc32"
	"io"
)

/*
 * EROFS, the read-only file system of the TV's kernel, in its plainest form: no compression, 64-byte
 * inodes, no extended attributes. Layout of the image:
 *   block 0        1024 bytes free, 128 bytes superblock, then the first inodes (the root first)
 *   next blocks    inodes; a short end of a file, directory or link stands right after its inode
 *   the rest       whole blocks of contents, one run per file
 * An inode's number is its byte position / 32.
 */
const (
	blockSize    = 4096
	superAt      = 1024
	superSize    = 128
	inodeSize    = 64
	slotSize     = 32
	direntSize   = 12
	erofsMagic   = 0xE0F5E1E2
	inlineLimit  = 2048 // longer ends get a block of their own: they would leave bigger holes between inodes
	layoutPlain  = 0
	layoutInline = 2

	// maxImage keeps the file below the limit of FAT32, 4 GiB - 1, in whole blocks.
	maxImage = 1<<32 - blockSize
)

// fileTypes are the type numbers of directory entries.
var fileTypes = map[uint32]byte{modeRegular: 1, modeDir: 2, modeFIFO: 5, modeSymlink: 7}

type image struct {
	tree   *tree
	nodes  []*node // one per inode, in the order of their places
	parent map[*inode]*inode
	meta   int64 // bytes of block 0 and the inode blocks
	blocks int64 // whole image
}

func (m *image) size() int64 { return m.blocks * blockSize }

type dirent struct {
	name string
	to   *inode
	kind byte
}

// dirents returns the entries of a directory, cut into blocks.
func (m *image) dirents(n *node) [][]dirent {
	var blocks [][]dirent
	var block []dirent
	used := 0
	add := func(name string, to *inode) {
		if used+direntSize+len(name) > blockSize {
			blocks, block, used = append(blocks, block), nil, 0
		}
		block = append(block, dirent{name, to, fileTypes[to.mode&modeType]})
		used += direntSize + len(name)
	}
	// "." and ".." take their place in the order like any other name.
	todo := []string{".", ".."}
	for _, name := range n.names() {
		for len(todo) > 0 && todo[0] < name {
			add(todo[0], m.dots(n, todo[0]))
			todo = todo[1:]
		}
		add(name, n.kids[name].inode)
	}
	for _, name := range todo {
		add(name, m.dots(n, name))
	}
	return append(blocks, block)
}

func (m *image) dots(n *node, name string) *inode {
	if name == "." {
		return n.inode
	}
	return m.parent[n.inode]
}

func encodeDirents(block []dirent) []byte {
	at := len(block) * direntSize
	out := make([]byte, at)
	for i, e := range block {
		binary.LittleEndian.PutUint64(out[i*direntSize:], e.to.nid)
		binary.LittleEndian.PutUint16(out[i*direntSize+8:], uint16(at))
		out[i*direntSize+10] = e.kind
		out = append(out, e.name...)
		at += len(e.name)
	}
	return out
}

// layout gives every inode its place. Nothing is written yet, so the size is known beforehand.
func (t *tree) layout() (*image, error) {
	m := &image{tree: t, parent: map[*inode]*inode{t.root.inode: t.root.inode}}
	seen := map[*inode]bool{}
	var walk func(n *node)
	walk = func(n *node) {
		if seen[n.inode] {
			n.nlink++
			return
		}
		seen[n.inode] = true
		m.nodes = append(m.nodes, n)
		n.nlink = 1
		if !n.dir() {
			return
		}
		n.nlink = 2
		for _, name := range n.names() {
			kid := n.kids[name]
			if kid.dir() {
				m.parent[kid.inode] = n.inode
				n.nlink++
			}
			walk(kid)
		}
		blocks := m.dirents(n)
		n.size = int64(len(blocks)-1) * blockSize
		for _, e := range blocks[len(blocks)-1] {
			n.size += direntSize + int64(len(e.name))
		}
	}
	walk(t.root)

	// Inodes go one after another; the last few blocks that still have room are offered first.
	type gap struct{ at, room int64 }
	open := []gap{{superAt + superSize, blockSize - superAt - superSize}}
	m.meta = blockSize
	for i, n := range m.nodes {
		n.number = uint32(i + 1)
		tail := n.size % blockSize
		n.inline = tail > 0 && tail <= inlineLimit
		need := int64(inodeSize)
		if n.inline {
			need += tail
		}
		need = (need + slotSize - 1) / slotSize * slotSize
		best := -1
		for j := range open {
			if open[j].room >= need && (best < 0 || open[j].room < open[best].room) {
				best = j
			}
		}
		if best < 0 {
			open = append(open, gap{m.meta, blockSize})
			best = len(open) - 1
			m.meta += blockSize
		}
		n.nid = uint64(open[best].at / slotSize)
		open[best].at += need
		if open[best].room -= need; open[best].room < inodeSize {
			open = append(open[:best], open[best+1:]...)
		} else if len(open) > 32 {
			open = open[1:]
		}
	}
	if t.root.nid > 1<<16-1 {
		return nil, errors.New("이미지의 최상위 폴더가 잘못 놓였습니다")
	}
	m.blocks = m.meta / blockSize
	for _, n := range m.nodes {
		count := n.size / blockSize
		if !n.inline && n.size%blockSize > 0 {
			count++
		}
		if count > 0 {
			n.block = uint32(m.blocks)
		}
		if m.blocks += count; m.size() > maxImage {
			return nil, errors.New("Home Assistant 이미지가 FAT32 파일 한도(4 GiB)보다 큽니다")
		}
	}
	return m, nil
}

// content gives the bytes of a file, link or directory from off to its end.
func (m *image) content(n *node, off int64) io.Reader {
	switch n.mode & modeType {
	case modeRegular:
		return io.NewSectionReader(m.tree.spool, n.at+off, n.size-off)
	case modeSymlink:
		return &byteReader{[]byte(n.target)[off:]}
	case modeDir:
		var all []byte
		for i, b := range m.dirents(n) {
			all = append(all, make([]byte, i*blockSize-len(all))...)
			all = append(all, encodeDirents(b)...)
		}
		return &byteReader{all[off:]}
	}
	return &byteReader{}
}

type byteReader struct{ b []byte }

func (r *byteReader) Read(p []byte) (int, error) {
	if len(r.b) == 0 {
		return 0, io.EOF
	}
	n := copy(p, r.b)
	r.b = r.b[n:]
	return n, nil
}

// write sends the image to w from its first to its last byte.
func (m *image) write(ctx context.Context, w io.Writer, uuid [16]byte, built int64, progress func(int64)) error {
	out := bufio.NewWriterSize(w, 1<<20)
	done := int64(0)
	put := func(b []byte) error {
		_, err := out.Write(b)
		done += int64(len(b))
		return err
	}
	// The inode area is made in memory: some tens of megabytes for a hundred thousand files.
	meta := make([]byte, m.meta)
	le := binary.LittleEndian
	for _, n := range m.nodes {
		b := meta[n.nid*slotSize:]
		format := uint16(1 | layoutPlain<<1)
		if n.inline {
			format = 1 | layoutInline<<1
			tail := n.size % blockSize
			if _, err := io.ReadFull(m.content(n, n.size-tail), b[inodeSize:inodeSize+tail]); err != nil {
				return err
			}
		}
		le.PutUint16(b[0:], format)
		le.PutUint16(b[4:], uint16(n.mode))
		le.PutUint64(b[8:], uint64(n.size))
		le.PutUint32(b[16:], n.block)
		le.PutUint32(b[20:], n.number)
		le.PutUint32(b[24:], n.uid)
		le.PutUint32(b[28:], n.gid)
		le.PutUint64(b[32:], uint64(n.mtime))
		le.PutUint32(b[40:], n.nsec)
		le.PutUint32(b[44:], n.nlink)
	}
	s := meta[superAt:]
	le.PutUint32(s[0:], erofsMagic)
	le.PutUint32(s[8:], 1|2) // compatible features: superblock checksum, mtime
	s[12] = 12               // log2 of the block size
	le.PutUint16(s[14:], uint16(m.tree.root.nid))
	le.PutUint64(s[16:], uint64(len(m.nodes)))
	le.PutUint64(s[24:], uint64(built))
	le.PutUint32(s[36:], uint32(m.blocks))
	copy(s[48:], uuid[:])
	copy(s[64:], "ct1105-ha")
	// The kernel's crc32c does not invert the result at the end.
	le.PutUint32(s[4:], ^crc32.Checksum(meta[superAt:blockSize], crc32.MakeTable(crc32.Castagnoli)))
	if err := put(meta); err != nil {
		return err
	}
	zero := make([]byte, blockSize)
	for _, n := range m.nodes {
		whole := n.size
		if n.inline {
			whole -= n.size % blockSize
		}
		if whole == 0 {
			continue
		}
		base := done
		if base != int64(n.block)*blockSize {
			return errors.New("이미지 배치 오류")
		}
		got, err := copyContext(ctx, out, io.LimitReader(m.content(n, 0), whole), nil)
		if err != nil {
			return err
		}
		if done += got; got != whole {
			return io.ErrUnexpectedEOF
		}
		if rest := got % blockSize; rest > 0 {
			if err = put(zero[rest:]); err != nil {
				return err
			}
		}
		if progress != nil {
			progress(done)
		}
	}
	if done != m.size() {
		return errors.New("이미지 크기 오류")
	}
	return out.Flush()
}
