// SPDX-License-Identifier: MIT
package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/hausb"
	"github.com/dasjjl-svg/KT_TABLE_TV/tools/usb-oneclick/lineageusb"
)

// runFile holds one word. The installer on the TV starts that system by itself after a countdown, and its
// menu with installation, stock backup and restore stays one key away. Without the file it opens the menu.
const runFile = "ct1105-run.txt"

var modes = []struct{ word, folder, title string }{
	{"", "", "TV 내장 저장소에 설치  ·  순정 백업과 복원"},
	{"lineage", lineageusb.Folder, "USB로 LineageOS 구동  ·  TV에 설치하지 않음"},
	{"ha", hausb.Folder, "USB로 Home Assistant 구동  ·  TV에 설치하지 않음"},
}

// plan is what the person chose for a stick, before anything is written.
type plan struct {
	mode  int
	fresh bool  // throw the data of that system on the stick away
	room  int64 // bytes that the mode adds to the stick
	data  int64 // size of a new Home Assistant data image
	rel   *hausb.Release
	keep  bool // Home Assistant stays as it is: no newer version could be looked up
}

var latest = hausb.Latest // replaced by the tests: they use no network

// choose returns the index of an option. Enter takes the first one, anything unknown cancels.
func choose(question string, options []string) (int, error) {
	for i, o := range options {
		fmt.Printf("  [%d]  %s\n", i+1, o)
	}
	answer := ask("\n" + question + " (Enter 1)  ")
	if answer == "" {
		return 0, nil
	}
	n, err := strconv.Atoi(answer)
	if err != nil || n < 1 || n > len(options) {
		return 0, errors.New("선택 취소")
	}
	return n - 1, nil
}

// erase asks about data of the person that is already on the stick. Only the whole word deletes it.
func erase(what string, broken bool) (bool, error) {
	if broken {
		fmt.Printf("\nUSB에 있는 %s 데이터가 온전하지 않습니다. 필요한 파일이 있으면 먼저 PC로 복사하세요.\n", what)
		if ask("지우고 처음부터 만들려면 '지우기' 입력, 취소는 Enter  ") == "지우기" {
			return true, nil
		}
		return false, errors.New("기존 데이터를 지우지 않고 취소했습니다")
	}
	fmt.Printf("\n이 USB에는 사용하던 %s 데이터가 있습니다. 기본은 그대로 두는 것입니다.\n", what)
	switch ask("그대로 쓰려면 Enter, 지우고 처음부터 만들려면 '지우기' 입력  ") {
	case "":
		return false, nil
	case "지우기":
		return true, nil
	}
	return false, errors.New("선택 취소")
}

// planFor asks everything a mode needs to know and looks Home Assistant up. It writes nothing.
func planFor(mode int, dir string) (plan, error) {
	l := plan{mode: mode}
	switch modes[mode].word {
	case "lineage":
		s, err := lineageusb.Query(dir)
		if err != nil {
			return l, err
		}
		if s.Installed || s.Damaged {
			if l.fresh, err = erase("LineageOS", s.Damaged); err != nil {
				return l, err
			}
		}
		l.room = lineageusb.Needed(s, l.fresh, lineageusb.ReleaseBytes)
	case "ha":
		s, err := hausb.Query(dir)
		if err != nil {
			return l, err
		}
		if s.Data > 0 || s.DataBroken {
			if l.fresh, err = erase("Home Assistant", s.DataBroken); err != nil {
				return l, err
			}
		}
		fmt.Println("\nHome Assistant 공식 이미지의 최신 버전을 확인합니다.")
		if l.rel, err = latest(context.Background(), hausb.Options{}); err != nil {
			if s.Installed && !l.fresh {
				fmt.Printf("새 버전을 확인하지 못했습니다. USB에 있는 %s을 그대로 둡니다. %v\n", s.Version, err)
				l.keep = true
				return l, nil
			}
			return l, fmt.Errorf("Home Assistant를 내려받으려면 인터넷 연결이 필요합니다. %w", err)
		}
		if s.Installed && s.Image == l.rel.Image {
			fmt.Printf("USB의 Home Assistant %s이 최신입니다.\n", s.Version)
		} else {
			fmt.Printf("Home Assistant %s   |   ghcr.io/home-assistant   |   내려받기 %.2f GB\n", l.rel.Version, float64(l.rel.Download)/1e9)
		}
		if s.Data == 0 || l.fresh {
			fmt.Println("\n설정과 기록을 저장할 공간입니다. 나중에 늘리려면 처음부터 다시 만들어야 합니다.")
			sizes := hausb.DataSizes()
			names := make([]string, len(sizes))
			for i, size := range sizes {
				names[i] = size.Name
			}
			n, err := choose("데이터 공간 선택", names)
			if err != nil {
				return l, err
			}
			l.data = sizes[n].Bytes
		}
		need := hausb.Needed(l.rel, s, hausb.Options{Data: l.data, Fresh: l.fresh})
		l.room = need.Stick
		if need.PC > 0 {
			fmt.Printf("PC에도 임시 공간이 최대 %.1f GB 필요합니다. 끝나면 지웁니다.\n", float64(need.PC)/1e9)
		}
	}
	return l, nil
}

// fill puts the chosen system on a stick that already has the verified release files. guard finds out whether
// it is still the same stick.
func (l plan) fill(d drive, guard func() error) error {
	last := ""
	show := func(step string, done, total int64) {
		if step != last && last != "" {
			fmt.Println()
		}
		last = step
		fmt.Printf("\r    %s  %3d%%   %.1f / %.1f MB  ", step, done*100/max(total, 1), float64(done)/1e6, float64(total)/1e6)
	}
	var err error
	switch modes[l.mode].word {
	case "lineage":
		_, err = lineageusb.Prepare(context.Background(), lineageusb.Options{Stick: d.Path, Free: d.Free, Fresh: l.fresh, Check: guard,
			Progress: func(p lineageusb.Progress) { show(string(p.Step), p.Done, p.Total) }})
	case "ha":
		if !l.keep {
			_, err = hausb.Prepare(context.Background(), l.rel, hausb.Options{Stick: d.Path, Free: d.Free, Fresh: l.fresh, Data: l.data, Check: guard,
				Progress: func(p hausb.Progress) { show(string(p.Step), p.Done, p.Total) }})
		}
	}
	if last != "" {
		fmt.Println()
	}
	return err
}

// complete tells whether the chosen system is whole on the stick.
func (l plan) complete(dir string) bool {
	switch modes[l.mode].word {
	case "lineage":
		s, err := lineageusb.Query(dir)
		return err == nil && s.Installed
	case "ha":
		s, err := hausb.Query(dir)
		return err == nil && s.Installed
	}
	return false
}

// setRun names the system that the stick starts by itself, or none.
func setRun(dir, word string) error {
	path := filepath.Join(dir, runFile)
	if word == "" {
		if err := os.Remove(path); err != nil && !os.IsNotExist(err) {
			return err
		}
		return nil
	}
	f, err := os.Create(path)
	if err != nil {
		return err
	}
	_, err = f.WriteString(word + "\n")
	return errors.Join(err, f.Sync(), f.Close())
}

// ourRun tells whether a ct1105-run.txt is one of ours. An empty one was cut off while it was written.
func ourRun(path string) bool {
	text, err := os.ReadFile(path)
	if err != nil {
		return false
	}
	for _, m := range modes {
		if strings.TrimSpace(string(text)) == m.word {
			return true
		}
	}
	return false
}

// next tells what to do on the TV.
func (l plan) next() {
	word := modes[l.mode].word
	if word == "" {
		fmt.Println("USB를 안전하게 꺼내세요. TV에서 백업 후 설치할 방법을 선택하세요.")
		return
	}
	fmt.Println("USB를 안전하게 꺼내 TV에 꽂고 전원을 넣으세요. 8초 뒤 USB에서 시작합니다. 그 전에 리모컨의 아무 키나 누르면 설치·백업·복원 메뉴가 나옵니다.")
	fmt.Println("• 이 프로젝트의 LineageOS를 설치한 TV는 바로 시작합니다.")
	fmt.Println("• KT 순정 TV는 USB의 설치 도우미에서 ③을 한 번 눌러 부팅 설정을 바꿔야 합니다. 시스템과 데이터는 그대로입니다.")
	fmt.Println("  그 뒤 CT1105-SB·LW·CT1105는 이 USB 없이 켜지지 않습니다. 되돌리려면 USB 메뉴에서 [순정 복원]을 고르세요.")
	if word == "ha" {
		fmt.Println("• 유선 LAN을 연결하세요. 접속 주소는 TV 화면에 나옵니다. 사용하는 동안 USB를 뽑지 마세요.")
	} else {
		fmt.Println("• 계정과 앱은 USB에 저장됩니다. 사용하는 동안 USB를 뽑지 마세요.")
	}
}
