// SPDX-License-Identifier: MIT
package main

import (
	"bytes"
	"cmp"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"hash"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/hausb"
	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/lineageusb"
)

// The CT1105-BW images ship with the BL31 range zero. A pinned hash is the hash with that range zero.
const (
	bl31At    = 16520
	bl31Bytes = 36904
	bwImage   = "kttvboot.img"
)

var bl31SHA256 = "b79b41a2ebc1a3e1ff460da3dff688bbd1e9d4a1aa54d73cba4f90b87cb4c99d"
var bwFiles = []string{bwImage, "ct1105/boot-bw.img"}

const (
	slack        = 16 << 20
	partial      = ".ct1105-new" // our own unfinished copies, the only files this tool removes
	manifestName = "ct1105/manifest.txt"
	manifestHead = "# sha256, bytes, file, partition\n"
)

// Every file of a release, in the order it is published. With the manifest first, the installer and
// the TV helper refuse a set that was cut off halfway. The files a TV starts from come last.
var order = []string{manifestName, "ct1105/env.bin", "ct1105/boot.img", "ct1105/boot-bw.img", "ct1105/system.img", "ct1105/userdata.pack", "ct1105/tmpdata.pack", "ct1105/cache.pack", "README.txt", "THIRD_PARTY_NOTICES.md", "ct1105.img", bwImage, "SmartFactory.apk"}

type stick struct {
	kept []string         // the owner's folders, never written to by put
	have map[string]int64 // sizes of release files to replace and of unfinished copies
}

// leftover is the room that unfinished copies of an interrupted run give back.
func (s stick) leftover() (n int64) {
	for name, size := range s.have {
		if strings.HasSuffix(name, partial) {
			n += size
		}
	}
	return n
}

// ownerFolder names what the TV or the person made: backups, button 2 of the TV helper, the data of a
// system that runs from the stick, and the folder in which Android keeps what it rescued from a FAT.
func ownerFolder(lower string) bool {
	return strings.HasPrefix(lower, "ct1105-stock-") || strings.HasPrefix(lower, "ct1105-backup-") || strings.HasPrefix(lower, "ct1105-diag-") ||
		slices.Contains([]string{"ct1105_stock_inputs", lineageusb.Folder, hausb.Folder, "lost.dir"}, lower)
}

// systemNames are what PCs leave at the top of a stick by themselves: rescued clusters, the trash of one user,
// folder views. Most are hidden, so nobody can be asked to move them. autorun.inf is not one of them.
var systemNames = regexp.MustCompile(`^(found\.[0-9]{3}|\.trash-[0-9]+|\.temporaryitems|\.apdisk|desktop\.ini|thumbs\.db)$`)

// inspect accepts an empty stick and one that holds nothing but a release and the owner's folders.
// FAT ignores case, so names are compared without it. Links are never followed.
func inspect(dir string) (stick, error) {
	s := stick{have: map[string]int64{}}
	// Nobody may be led to format the stick that holds the only way back to stock.
	foreign := func(name string) (stick, error) {
		if len(s.kept) > 0 {
			return s, fmt.Errorf("이 USB에는 백업이나 사용하던 데이터가 있습니다. 포맷하지 마세요. %q만 PC로 옮긴 뒤 다시 실행하세요", name)
		}
		return s, fmt.Errorf("빈 USB나 이 도구로 만든 USB가 필요합니다. 기존 항목 %q을 확인하세요", name)
	}
	known := map[string]string{}
	for _, n := range order {
		known[strings.ToLower(n)] = n
		known[strings.ToLower(n)+partial] = n + partial
	}
	for _, sub := range []string{"", "ct1105/"} {
		entries, e := os.ReadDir(filepath.Join(dir, sub))
		if sub != "" && os.IsNotExist(e) {
			continue
		}
		if e != nil {
			return s, e
		}
		other := "" // refused only after the whole folder: the owner's folders may come later
		for _, ent := range entries {
			// macOS keeps the extended attributes of X in ._X on FAT.
			lower, sidecar := strings.CutPrefix(strings.ToLower(ent.Name()), "._")
			sidecar = sidecar && ent.Type().IsRegular()
			owner, folder := sub == "" && ownerFolder(lower), sub == "" && lower == "ct1105"
			name, ours := known[sub+lower]
			switch lower {
			case "", ".spotlight-v100", ".fseventsd", ".trashes", ".ds_store", "system volume information", "$recycle.bin", "lost+found":
				continue
			}
			if sub == "" && systemNames.MatchString(lower) {
				continue
			}
			switch {
			case sidecar && (owner || folder || ours || sub == "" && lower == runFile):
			case strings.HasPrefix(ent.Name(), "._"):
				other = cmp.Or(other, sub+ent.Name())
			case owner && ent.IsDir():
				s.kept = append(s.kept, ent.Name())
			case folder && ent.IsDir():
			case sub == "" && lower == runFile && ent.Type().IsRegular() && ourRun(filepath.Join(dir, ent.Name())):
			case ours && ent.Type().IsRegular():
				info, e := ent.Info()
				if e != nil {
					return s, e
				}
				s.have[name] = info.Size()
			default:
				other = cmp.Or(other, sub+ent.Name())
			}
		}
		if other != "" {
			return foreign(other)
		}
	}
	// A name alone proves nothing. README.txt may be anyone's unless our manifest is there too.
	head := make([]byte, len(manifestHead))
	if f, e := os.Open(filepath.Join(dir, filepath.FromSlash(manifestName))); e == nil {
		_, _ = io.ReadFull(f, head)
		f.Close()
	}
	if string(head) != manifestHead {
		var found []string
		for _, n := range order {
			if _, ok := s.have[n]; ok {
				found = append(found, n)
			}
		}
		if len(found) > 0 {
			return foreign(strings.Join(found, ", "))
		}
	}
	return s, nil
}

// required counts a new file next to the old one, which gives its room back only after the exchange.
func (p payload) required(s stick) int64 {
	n, beside := int64(slack), int64(0)
	for name, f := range p.Files {
		n += max(f.Bytes-s.have[name], 0)
		beside = max(beside, min(f.Bytes, s.have[name]))
	}
	return n + beside
}

// room is what must be free for the exchange of the release files and, after it, for extra bytes of a system.
func (p payload) room(s stick, extra int64) int64 {
	after := slack + extra
	for name, f := range p.Files {
		after += f.Bytes - s.have[name]
	}
	return max(p.required(s), after)
}

// bw tells whether the release has the CT1105-BW images.
func (p payload) bw() bool {
	_, found := p.Files[bwImage]
	return found
}

// masked hashes an image with the BL31 range read as zero and keeps what was in the range.
type masked struct {
	hash.Hash
	at  int64
	cut []byte
}

func (m *masked) Write(b []byte) (int, error) {
	from, to := max(bl31At-m.at, 0), min(bl31At+bl31Bytes-m.at, int64(len(b)))
	m.at += int64(len(b))
	if from < to {
		m.cut = append(m.cut, b[from:to]...)
		b = slices.Clone(b)
		clear(b[from:to])
	}
	return m.Hash.Write(b)
}

// filled checks the range on its own: all zero, or the one known BL31.
func (m *masked) filled() (bool, error) {
	if len(bytes.Trim(m.cut, "\x00")) == 0 {
		return false, nil
	}
	if sum := sha256.Sum256(m.cut); hex.EncodeToString(sum[:]) != bl31SHA256 {
		return false, errors.New("BL31 영역이 확인된 순정 값과 다릅니다")
	}
	return true, nil
}

// imageBL31 reads the BL31 that an installer image on the stick already holds, or returns nil.
func imageBL31(path string) []byte {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() {
		return nil
	}
	f, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer f.Close()
	b := make([]byte, bl31Bytes)
	if _, err = f.ReadAt(b, bl31At); err != nil {
		return nil
	}
	if sum := sha256.Sum256(b); hex.EncodeToString(sum[:]) != bl31SHA256 {
		return nil
	}
	return b
}

// stockBL31 reads the BL31 that the TV helper saved from a stock CT1105-BW. root is a stick or one
// ct1105-stock folder. A wrong file is an error, not a reason to look for another one.
func stockBL31(root string) (data []byte, from string, err error) {
	entries, err := os.ReadDir(root)
	if err != nil {
		return nil, "", err
	}
	folders := []string{root}
	for _, ent := range entries {
		if ent.IsDir() && strings.HasPrefix(strings.ToLower(ent.Name()), "ct1105-stock-") {
			folders = append(folders, filepath.Join(root, ent.Name()))
		}
	}
	for _, folder := range folders {
		path := filepath.Join(folder, "bl31.bin")
		info, e := os.Lstat(path)
		if os.IsNotExist(e) {
			continue
		}
		if e != nil {
			return nil, "", e
		}
		var b []byte
		if info.Mode().IsRegular() && info.Size() == bl31Bytes {
			if b, e = os.ReadFile(path); e != nil {
				return nil, "", e
			}
		}
		if sum := sha256.Sum256(b); hex.EncodeToString(sum[:]) != bl31SHA256 {
			return nil, "", fmt.Errorf("확인된 CT1105-BW의 BL31이 아닙니다 %s", path)
		}
		if data == nil {
			data, from = b, folder
		}
	}
	return data, from, nil
}
