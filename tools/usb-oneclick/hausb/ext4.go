// SPDX-License-Identifier: MIT
package hausb

import (
	"bytes"
	"compress/gzip"
	"embed"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"slices"
)

//go:embed ext4/2g.ext4.gz ext4/4g.ext4.gz ext4/8g.ext4.gz
var embedded embed.FS
var templates fs.FS = embedded

// partBytes is the largest piece of the data image: 4092 MiB, below the 4 GiB limit of FAT32.
const partBytes = 4290772992

// DataSize is one choice for the space that Home Assistant keeps its settings, history and add-on
// packages in.
type DataSize struct {
	Name  string // "2GB", "4GB", "8GB"
	Bytes int64  // what it takes on the stick, in one or two files
	file  string
	split []int64 // sizes of data.000 and data.001
}

var sizes = []DataSize{
	{"2GB", 2147483648, "ext4/2g.ext4.gz", []int64{2147483648}},
	{"4GB", partBytes, "ext4/4g.ext4.gz", []int64{partBytes}},
	{"8GB", 2 * partBytes, "ext4/8g.ext4.gz", []int64{partBytes, partBytes}},
}

// DataSizes lists the choices, smallest first.
func DataSizes() []DataSize { return slices.Clone(sizes) }

func dataSize(total int64) (DataSize, bool) {
	for _, s := range sizes {
		if s.Bytes == total {
			return s, true
		}
	}
	return DataSize{}, false
}

// template is an empty ext4 file system: its blocks that are not zero. ext4/make.sh packs it as size (8
// bytes), number of blocks (4), SHA-256 of the whole (32), then number (4) and contents of each block.
type template struct {
	bytes  int64
	sha256 string
	blocks []uint32
	data   []byte
}

func (s DataSize) load() (*template, error) {
	packed, err := fs.ReadFile(templates, s.file)
	if err != nil {
		return nil, err
	}
	r, err := gzip.NewReader(bytes.NewReader(packed))
	if err != nil {
		return nil, err
	}
	raw, err := io.ReadAll(r)
	if err != nil {
		return nil, err
	}
	const head, item = 44, 4 + blockSize
	if len(raw) < head || (len(raw)-head)%item != 0 {
		return nil, errors.New("내장된 ext4 틀이 손상됐습니다")
	}
	t := &template{bytes: int64(binary.LittleEndian.Uint64(raw)), sha256: hex.EncodeToString(raw[12:head])}
	if count := (len(raw) - head) / item; t.bytes != s.Bytes || int(binary.LittleEndian.Uint32(raw[8:])) != count {
		return nil, fmt.Errorf("내장된 ext4 틀이 손상됐습니다 (%s)", s.Name)
	}
	for at := head; at < len(raw); at += item {
		t.blocks = append(t.blocks, binary.LittleEndian.Uint32(raw[at:]))
		t.data = append(t.data, raw[at+4:at+item]...)
	}
	return t, nil
}

// reader gives the bytes [from, from+size) of the expanded file system.
func (t *template) reader(from, size int64) io.Reader {
	return &templateReader{t: t, at: from, end: from + size}
}

type templateReader struct {
	t       *template
	at, end int64
	next    int // first template block that may still lie ahead
}

func (r *templateReader) Read(p []byte) (int, error) {
	if r.at >= r.end {
		return 0, io.EOF
	}
	p = p[:min(int64(len(p)), r.end-r.at)]
	clear(p)
	stop := r.at + int64(len(p))
	for i := r.next; i < len(r.t.blocks); i++ {
		start := int64(r.t.blocks[i]) * blockSize
		if start >= stop {
			break
		}
		if start+blockSize <= r.at {
			r.next = i + 1
			continue
		}
		block := r.t.data[i*blockSize : (i+1)*blockSize]
		if start < r.at {
			copy(p, block[r.at-start:])
		} else {
			copy(p[start-r.at:], block)
		}
	}
	r.at = stop
	return len(p), nil
}
