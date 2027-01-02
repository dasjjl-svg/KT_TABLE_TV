// SPDX-License-Identifier: MIT
package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func hashOf(v []byte) spec { return spec{int64(len(v)), fmt.Sprintf("%x", sha256.Sum256(v))} }
func fixture(t *testing.T, mutate string) (payload, string) {
	t.Helper()
	p, e := load()
	if e != nil {
		t.Fatal(e)
	}
	var data bytes.Buffer
	z := zip.NewWriter(&data)
	if mutate == "bw" {
		p.Models = append(p.Models, "CT1105-BW", "CT1105-BB")
		for _, name := range bwFiles {
			p.Files[name] = spec{}
		}
	}
	for name := range p.Files {
		value := sample(name, "sample-")
		p.Files[name] = hashOf(value)
		if name == "ct1105/system.img" {
			switch mutate {
			case "missing":
				continue
			case "bad":
				value[0] = 'Z'
			case "parent":
				name = "../system.img"
			case "duplicate":
				name = "ct1105.img"
			}
		}
		w, e := z.Create(name)
		if e != nil {
			t.Fatal(e)
		}
		if _, e = w.Write(value); e != nil {
			t.Fatal(e)
		}
	}
	if e := z.Close(); e != nil {
		t.Fatal(e)
	}
	p.spec = hashOf(data.Bytes())
	out := filepath.Join(t.TempDir(), p.Archive)
	if e := os.WriteFile(out, data.Bytes(), 0600); e != nil {
		t.Fatal(e)
	}
	return p, out
}
func sample(name, kind string) []byte {
	value := []byte(kind + name)
	if name == manifestName {
		value = append([]byte(manifestHead), value...)
	}
	if slices.Contains(bwFiles, name) {
		value = append(bytes.Repeat(value, 1+60000/len(value)), "end"...)
		clear(value[bl31At : bl31At+bl31Bytes])
	}
	return value
}
func ok() error { return nil }

const plenty = 1 << 40

func TestReleaseModels(t *testing.T) {
	original := embedded
	defer func() { embedded = original }()
	if err := run([]string{"--changes"}); err != nil || !strings.Contains(changes, "v"+version) {
		t.Fatal("release notes unavailable", err)
	}
	embedded = bytes.Replace(original, []byte(`"CT1105"`), []byte(`"CT1105-BW"`), 1)
	if _, err := load(); err == nil {
		t.Fatal("unrecognized model in manifest")
	}
}

func TestCopyAndReadback(t *testing.T) {
	p, src := fixture(t, "")
	target := t.TempDir()
	if e := p.put(src, target, plenty, nil, ok); e != nil {
		t.Fatal(e)
	}
	if e := p.verifyDir(target); e != nil {
		t.Fatal(e)
	}
	if e := p.put(src, target, plenty, nil, ok); e != nil {
		t.Fatal("own stick not updated", e)
	}
	if e := os.WriteFile(filepath.Join(target, "ct1105", "boot.img"), []byte("mismatch"), 0600); e != nil {
		t.Fatal(e)
	}
	if e := p.verifyDir(target); e == nil {
		t.Fatal("corruption missed")
	}
}
func TestArchiveFailures(t *testing.T) {
	for _, what := range []string{"missing", "bad", "duplicate", "parent", "wronghash"} {
		t.Run(what, func(t *testing.T) {
			p, src := fixture(t, what)
			if what == "wronghash" {
				p.SHA256 = strings.Repeat("0", 64)
			}
			out := t.TempDir()
			if e := p.put(src, out, plenty, nil, ok); e == nil {
				t.Fatal("invalid input installed")
			}
			if left, e := os.ReadDir(out); e != nil || len(left) > 0 {
				t.Fatal("partial publication", left, e)
			}
		})
	}
}
func TestDisconnect(t *testing.T) {
	p, src := fixture(t, "")
	out := t.TempDir()
	n := 0
	if e := p.put(src, out, plenty, nil, func() error {
		n++
		if n == 3 {
			return errors.New("removed")
		}
		return nil
	}); e == nil {
		t.Fatal("expected stop")
	}
	if _, err := os.Stat(filepath.Join(out, "SmartFactory.apk")); !os.IsNotExist(err) {
		t.Fatal("APK exposed")
	}
}
func TestExistingData(t *testing.T) {
	p, src := fixture(t, "")
	out := t.TempDir()
	marker := filepath.Join(out, "keep.txt")
	if err := os.WriteFile(marker, []byte("saved"), 0644); err != nil {
		t.Fatal(err)
	}
	if e := p.put(src, out, plenty, nil, ok); e == nil {
		t.Fatal("nonempty")
	}
	got, _ := os.ReadFile(marker)
	if string(got) != "saved" {
		t.Fatal("changed")
	}
}
func TestLinux(t *testing.T) {
	input := "{\"blockdevices\":[{\"name\":\"sdb\",\"type\":\"disk\",\"tran\":\"usb\",\"pttype\":\"dos\",\"children\":[{\"name\":\"sdb1\",\"type\":\"part\",\"fstype\":\"vfat\",\"fsver\":\"FAT32\",\"uuid\":\"test\",\"mountpoint\":\"/media/USB\",\"size\":3000000000,\"fsavail\":2000000000}]}]}"
	good, e := linuxVolumes([]byte(input))
	if e != nil || len(good) != 1 || good[0].Free != 2000000000 {
		t.Fatal(good, e)
	}
	for _, pair := range [][2]string{{"dos", "gpt"}, {"usb", "sata"}, {"FAT32", "FAT16"}, {"vfat", "exfat"}, {"/media/USB", "/"}, {"sdb1", "sdb2"}} {
		got, e := linuxVolumes([]byte(strings.Replace(input, pair[0], pair[1], 1)))
		if e != nil || len(got) > 0 {
			t.Fatal(pair)
		}
	}
}
func TestMac(t *testing.T) {
	if filepath.Separator != '/' {
		t.Skip("macOS path")
	}
	d := diskInfo{WritableMedia: true, DeviceIdentifier: "disk6s1", ParentWholeDisk: "disk6", MountPoint: "/Volumes/My USB", VolumeUUID: "test", FilesystemType: "msdos", Content: "DOS_FAT_32"}
	parent := diskInfo{DeviceIdentifier: "disk6", Content: "FDisk_partition_scheme", BusProtocol: "USB"}
	if !macCandidate(d, parent) {
		t.Fatal("USB not listed")
	}
	for _, fn := range []func(*diskInfo){func(p *diskInfo) { p.Internal = true }, func(p *diskInfo) { p.BusProtocol = "PCI" }, func(p *diskInfo) { p.Content = "GUID_partition_scheme" }} {
		bad := parent
		fn(&bad)
		if macCandidate(d, bad) {
			t.Fatal(bad)
		}
	}
}
func TestReleaseCopy(t *testing.T) {
	src := os.Getenv("KT_USB_ZIP")
	if src == "" {
		t.Skip("set KT_USB_ZIP to check full package in a temporary folder")
	}
	p, e := load()
	if e != nil {
		t.Fatal(e)
	}
	out := t.TempDir()
	if e = p.put(src, out, plenty, nil, ok); e != nil {
		t.Fatal(e)
	}
	if e = p.verifyDir(out); e != nil {
		t.Fatal(e)
	}
}
