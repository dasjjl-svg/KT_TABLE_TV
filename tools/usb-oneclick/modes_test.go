// SPDX-License-Identifier: MIT
package main

import (
	"archive/zip"
	"bufio"
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/hausb"
	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/lineageusb"
)

// answers feeds the questions of f and returns what it printed.
func answers(t *testing.T, lines string, f func()) string {
	t.Helper()
	old := in
	t.Cleanup(func() { in = old })
	in = bufio.NewReader(strings.NewReader(lines))
	return said(t, f)
}

// pack is a partition image with an ext4 mark, in the format of the release.
func pack(size int, name string) []byte {
	const block = 4 << 20
	image := make([]byte, block)
	copy(image, name)
	image[1080], image[1081] = 0x53, 0xef
	b := []byte("CT1105PACK1\x00\x00\x00\x00\x00")
	b = binary.LittleEndian.AppendUint64(b, uint64(size))
	for _, v := range []uint32{block, 1, 0} {
		b = binary.LittleEndian.AppendUint32(b, v)
	}
	return append(b, image...)
}

// realPacks is a release whose packs can be expanded.
func realPacks(t *testing.T) (payload, string) {
	t.Helper()
	p, e := load()
	if e != nil {
		t.Fatal(e)
	}
	var data bytes.Buffer
	z := zip.NewWriter(&data)
	for name := range p.Files {
		value := sample(name, "sample-")
		if n, found := map[string]int{"ct1105/userdata.pack": 12 << 20, "ct1105/tmpdata.pack": 8 << 20, "ct1105/cache.pack": 4 << 20}[name]; found {
			value = pack(n, name)
		}
		p.Files[name] = hashOf(value)
		w, e := z.Create(name)
		if e == nil {
			_, e = w.Write(value)
		}
		if e != nil {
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
func modeOf(word string) int {
	for i, m := range modes {
		if m.word == word {
			return i
		}
	}
	panic(word)
}
func runWord(t *testing.T, dir string) string {
	t.Helper()
	b, e := os.ReadFile(filepath.Join(dir, runFile))
	if e != nil && !os.IsNotExist(e) {
		t.Fatal(e)
	}
	return string(b)
}

func TestLineageStick(t *testing.T) {
	p, src := realPacks(t)
	dir := usedStick(t)
	d := drive{Path: dir, Size: 32e9, Free: plenty}
	again := func() (drive, error) { return d, nil }
	owner := snapshot(t, dir, ownerPrefixes...)
	build := func(typed string, wantFresh bool) {
		t.Helper()
		var l plan
		var e error
		answers(t, typed, func() { l, e = planFor(modeOf("lineage"), dir) })
		if e != nil || l.fresh != wantFresh {
			t.Fatal(l, e)
		}
		said(t, func() {
			if _, e = p.prepare(d, "", l); e == nil {
				e = p.make(src, nil, l, again, ok)
			}
		})
		if e != nil {
			t.Fatal(e)
		}
		if got := runWord(t, dir); got != "lineage\n" {
			t.Fatalf("starts %q", got)
		}
		if s, e := lineageusb.Query(dir); e != nil || !s.Installed {
			t.Fatal(s, e)
		}
	}
	build("", false)
	userdata := filepath.Join(dir, "ct1105-usb", "userdata.000")
	if info, e := os.Stat(userdata); e != nil || info.Size() != 12<<20 {
		t.Fatal(info, e)
	}

	// The person used it. Enter keeps the data, only the whole word deletes it.
	b, e := os.ReadFile(userdata)
	if e != nil {
		t.Fatal(e)
	}
	copy(b[5<<20:], "photos")
	write(t, dir, "ct1105-usb/userdata.000", b)
	build("\n", false)
	if now, _ := os.ReadFile(userdata); !bytes.Equal(now, b) {
		t.Fatal("data of the person changed")
	}
	for _, typed := range []string{"y\n", "지우\n"} {
		answers(t, typed, func() { _, e = planFor(modeOf("lineage"), dir) })
		if e == nil {
			t.Fatalf("%q accepted", typed)
		}
	}
	build("지우기\n", true)
	if now, _ := os.ReadFile(userdata); bytes.Contains(now, []byte("photos")) {
		t.Fatal("not a fresh start")
	}
	if got := snapshot(t, dir, ownerPrefixes...); !maps.Equal(got, owner) {
		t.Fatal("backups changed")
	}

	// Back to an installation stick: the data stays, but the TV opens the menu.
	said(t, func() { e = p.make(src, nil, plan{}, again, ok) })
	if e != nil || runWord(t, dir) != "" {
		t.Fatal(e, runWord(t, dir))
	}
	if s, e := lineageusb.Query(dir); e != nil || !s.Installed {
		t.Fatal(s, e)
	}
	noPartials(t, dir)
}

// A stick that is not complete must not start anything by itself.
func TestInterruptedModeStartsNothing(t *testing.T) {
	p, src := realPacks(t)
	dir := t.TempDir()
	if e := setRun(dir, "lineage"); e != nil {
		t.Fatal(e)
	}
	l := plan{mode: modeOf("lineage")}
	d := drive{Path: dir, Size: 32e9, Free: plenty}
	calls := 0
	gone := errors.New("gone")
	said(t, func() {
		e := p.make(src, nil, l, func() (drive, error) {
			if calls++; calls > 1 {
				return d, gone
			}
			return d, nil
		}, ok)
		if !errors.Is(e, gone) {
			t.Error(e)
		}
	})
	if got := runWord(t, dir); got != "" {
		t.Fatalf("starts %q", got)
	}
	said(t, func() {
		d.Free = 20 << 20 // the three images take 24 MiB
		if e := l.fill(d, ok); e == nil {
			t.Error("no room, no error")
		}
	})
	if _, e := os.Stat(filepath.Join(dir, "ct1105-usb", "usb.txt")); !os.IsNotExist(e) {
		t.Fatal("finished without room", e)
	}
}

// An update that fails before it touches the old system leaves a stick that starts as before.
func TestFailedUpdateKeepsStart(t *testing.T) {
	p, src := realPacks(t)
	dir := t.TempDir()
	d := drive{Path: dir, Size: 32e9, Free: plenty}
	again := func() (drive, error) { return d, nil }
	l := plan{mode: modeOf("lineage")}
	said(t, func() {
		if e := p.make(src, nil, l, again, ok); e != nil {
			t.Fatal(e)
		}
	})
	// A fresh start without room stops before anything is thrown away.
	l.fresh = true
	calls := 0
	said(t, func() {
		e := p.make(src, nil, l, func() (drive, error) {
			if calls++; calls > 1 {
				return drive{Path: dir, Size: 32e9, Free: 1}, nil
			}
			return d, nil
		}, ok)
		if !errors.Is(e, errOldSystem) {
			t.Error(e)
		}
	})
	if got := strings.TrimSpace(runWord(t, dir)); got != "lineage" {
		t.Fatalf("starts %q", got)
	}
	// Once the old system is gone as well, nothing starts.
	if e := os.Remove(filepath.Join(dir, "ct1105-usb", "usb.txt")); e != nil {
		t.Fatal(e)
	}
	calls = 0
	said(t, func() {
		e := p.make(src, nil, l, func() (drive, error) {
			if calls++; calls > 1 {
				return drive{Path: dir, Size: 32e9, Free: 1}, nil
			}
			return d, nil
		}, ok)
		if e == nil || errors.Is(e, errOldSystem) {
			t.Error(e)
		}
	})
	if got := runWord(t, dir); got != "" {
		t.Fatalf("starts %q", got)
	}
}

// Both systems ask whether it is still the same stick before they throw anything away.
func TestFillChecksStick(t *testing.T) {
	p, src := realPacks(t)
	dir := usedStick(t)
	d := drive{Path: dir, Size: 32e9, Free: plenty}
	l := plan{mode: modeOf("lineage")}
	said(t, func() {
		if e := p.make(src, nil, l, func() (drive, error) { return d, nil }, ok); e != nil {
			t.Error(e)
		}
	})
	write(t, dir, "ct1105-ha/data.000", []byte("home"))
	before := snapshot(t, dir)
	gone := errors.New("gone")
	for _, l := range []plan{{mode: modeOf("lineage"), fresh: true}, {mode: modeOf("ha"), fresh: true, rel: &hausb.Release{}}} {
		said(t, func() {
			if e := l.fill(d, func() error { return gone }); !errors.Is(e, gone) {
				t.Error(modes[l.mode].word, e)
			}
		})
	}
	if !maps.Equal(before, snapshot(t, dir)) {
		t.Fatal("changed")
	}
}

func TestHomeAssistantPlan(t *testing.T) {
	old := latest
	defer func() { latest = old }()
	offline := errors.New("offline")
	rel := &hausb.Release{Version: "2026.12.4", Image: "sha256:" + strings.Repeat("a", 64), Download: 500e6}
	online := func(context.Context, hausb.Options) (*hausb.Release, error) { return rel, nil }
	ha := modeOf("ha")
	dir := t.TempDir()
	var l plan
	var e error

	latest = func(context.Context, hausb.Options) (*hausb.Release, error) { return nil, offline }
	answers(t, "", func() { l, e = planFor(ha, dir) })
	if !errors.Is(e, offline) {
		t.Fatal(e)
	}
	latest = online
	out := answers(t, "2\n", func() { l, e = planFor(ha, dir) })
	sizes := hausb.DataSizes()
	if e != nil || l.data != sizes[1].Bytes || l.fresh || l.room < sizes[1].Bytes+500e6 || !strings.Contains(out, "2026.12.4") {
		t.Fatal(l, e, out)
	}
	answers(t, "\n", func() { l, e = planFor(ha, dir) })
	if e != nil || l.data != sizes[0].Bytes {
		t.Fatal(l, e)
	}
	for _, typed := range []string{"4\n", "x\n"} {
		if answers(t, typed, func() { _, e = planFor(ha, dir) }); e == nil {
			t.Fatalf("size %q accepted", typed)
		}
	}

	// Data that is not complete is only thrown away on request.
	write(t, dir, "ct1105-ha/data.000", []byte("cut off"))
	if answers(t, "\n", func() { _, e = planFor(ha, dir) }); e == nil {
		t.Fatal("broken data accepted")
	}
	if answers(t, "지우기\n\n", func() { l, e = planFor(ha, dir) }); e != nil || !l.fresh {
		t.Fatal(l, e)
	}
}

func TestModeMenu(t *testing.T) {
	for typed, want := range map[string]int{"\n": 0, "": 0, "1\n": 0, "2\n": 1, "3\n": 2, "4\n": -1, "0\n": -1, "ha\n": -1} {
		var got int
		var e error
		answers(t, typed, func() { got, e = choose("?", []string{"a", "b", "c"}) })
		if e != nil {
			got = -1
		}
		if got != want {
			t.Errorf("%q gives %d", typed, got)
		}
	}
}

func TestRunFileAndFolders(t *testing.T) {
	p, src := fixture(t, "")
	for text, good := range map[string]bool{"": true, "ha\n": true, "lineage\r\n": true, "my notes": false} {
		dir := t.TempDir()
		write(t, dir, "CT1105-RUN.TXT", []byte(text))
		if _, e := inspect(dir); (e == nil) != good {
			t.Errorf("%q: %v", text, e)
		}
	}
	dir := t.TempDir()
	folders := []string{"CT1105_STOCK_INPUTS/private/env.bin", "ct1105-usb/userdata.000", "ct1105-ha/data.000", "LOST.DIR/1"}
	for _, name := range folders {
		write(t, dir, name, []byte("only copy of "+name))
	}
	before := snapshot(t, dir)
	if e := p.put(src, dir, plenty, nil, ok); e != nil {
		t.Fatal(e)
	}
	after := snapshot(t, dir)
	for name, was := range before {
		if after[name] != was {
			t.Error("changed", name)
		}
	}
}

// The release files are exchanged before the system is written: the room for both is the larger of the two.
func TestRoomForMode(t *testing.T) {
	p, _ := fixture(t, "")
	total := int64(0)
	for _, f := range p.Files {
		total += f.Bytes
	}
	if got := p.room(stick{}, 1000); got != total+slack+1000 {
		t.Fatal(got)
	}
	same := stick{have: map[string]int64{}}
	for name, f := range p.Files {
		same.have[name] = f.Bytes
	}
	if got := p.room(same, 0); got != p.required(same) {
		t.Fatal(got)
	}
	if got := p.room(same, 1<<30); got != 1<<30+slack {
		t.Fatal(got)
	}
	dir := t.TempDir()
	write(t, dir, "ct1105-usb/usb.txt", []byte("x"))
	_, e := p.prepare(drive{Path: dir, Size: 32e9, Free: 1 << 30}, "", plan{mode: modeOf("ha"), room: 2 << 30})
	if e == nil || !strings.Contains(e.Error(), "ct1105-usb") {
		t.Fatal(e)
	}
}

func TestSelectUSB(t *testing.T) {
	p, _ := fixture(t, "")
	old := listDrives
	defer func() { listDrives = old }()
	full, used := t.TempDir(), usedStick(t)
	write(t, full, "photo.jpg", []byte("x"))
	list := []drive{{full, "a", 32e9, plenty}, {used, "b", 32e9, plenty}}
	slices.SortFunc(list, func(a, b drive) int { return strings.Compare(a.Path, b.Path) })
	number := map[string]string{list[0].ID: "1", list[1].ID: "2"}
	listDrives = func() ([]drive, error) { return slices.Clone(list), nil }
	before := snapshot(t, used)
	var l plan
	var again, chosen func() (drive, error)
	var e error
	for typed, want := range map[string]string{
		"\n" + number["b"] + "\ny\n":  "",
		"1\n" + number["b"] + "\nY\n": "",
		"2\n" + number["b"] + "\ny\n": "lineage",
		"2\n" + number["b"] + "\n\n":  "-",
		"2\n\n":                       "-",
		"5\n" + number["b"] + "\ny\n": "-",
		"2\n" + number["a"] + "\ny\n": "-", // holds something of the person
		"2\n3\ny\n":                   "-",
	} {
		answers(t, typed, func() { l, _, again, e = p.selectUSB("") })
		if want == "-" {
			if e == nil {
				t.Errorf("%q accepted", typed)
			}
			continue
		}
		if e != nil || modes[l.mode].word != want {
			t.Errorf("%q: %v %v", typed, l, e)
			continue
		}
		if d, e := again(); e != nil || d.ID != "b" {
			t.Error(d, e)
		}
		chosen = again
	}
	if !maps.Equal(before, snapshot(t, used)) {
		t.Error("written before the start")
	}
	list = list[:0]
	if _, e = chosen(); e == nil {
		t.Error("the stick is gone")
	}
}
