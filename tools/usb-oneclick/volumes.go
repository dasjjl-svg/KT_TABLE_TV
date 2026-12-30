// SPDX-License-Identifier: MIT
package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
)

// Normalize only mounted USB FAT32 partitions. Never open a raw block device.
func drives() ([]drive, error) {
	switch runtime.GOOS {
	case "darwin":
		return darwinDrives()
	case "windows":
		return windowsDrives()
	case "linux":
		return linuxDrives()
	}
	return nil, errors.New("지원하지 않는 운영체제입니다")
}

type diskInfo struct {
	DeviceIdentifier, ParentWholeDisk, MountPoint, VolumeUUID, Content, BusProtocol, FilesystemType, FilesystemName, FilesystemUserVisibleName string
	TotalSize, FreeSpace                                                                                                                       int64
	Internal, WritableMedia, ReadOnlyVolume                                                                                                    bool
}

func diskutil(dev string) (diskInfo, error) {
	var d diskInfo
	pl, e := exec.Command("/usr/sbin/diskutil", "info", "-plist", dev).Output()
	if e != nil {
		return d, e
	}
	conv := exec.Command("/usr/bin/plutil", "-convert", "json", "-o", "-", "-")
	conv.Stdin = bytes.NewReader(pl)
	b, e := conv.Output()
	if e != nil {
		return d, e
	}
	return d, json.Unmarshal(b, &d)
}
func macCandidate(d, parent diskInfo) bool {
	return !d.Internal && !parent.Internal && d.WritableMedia && !d.ReadOnlyVolume &&
		parent.DeviceIdentifier != "" && parent.DeviceIdentifier == d.ParentWholeDisk && parent.Content == "FDisk_partition_scheme" &&
		parent.BusProtocol == "USB" && d.FilesystemType == "msdos" && d.VolumeUUID != "" &&
		(d.Content == "DOS_FAT_32" || d.Content == "Windows_FAT_32" || d.FilesystemName == "MS-DOS FAT32" || d.FilesystemUserVisibleName == "MS-DOS (FAT32)") &&
		filepath.Dir(d.MountPoint) == "/Volumes" && d.DeviceIdentifier == d.ParentWholeDisk+"s1"
}
func darwinDrives() ([]drive, error) {
	items, e := os.ReadDir("/Volumes")
	if e != nil {
		return nil, e
	}
	var result []drive
	for _, i := range items {
		if !i.IsDir() {
			continue
		}
		path := filepath.Join("/Volumes", i.Name())
		d, e := diskutil(path)
		if e != nil || d.Internal || d.MountPoint != path || !strings.HasPrefix(d.ParentWholeDisk, "disk") || d.FilesystemType != "msdos" {
			continue
		}
		parent, e := diskutil(d.ParentWholeDisk)
		if e == nil && macCandidate(d, parent) {
			result = append(result, drive{path, d.DeviceIdentifier + "-" + d.VolumeUUID, d.TotalSize, d.FreeSpace})
		}
	}
	return result, nil
}

const storageQuery = "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); " +
	"$rows=@(foreach($disk in (Get-Disk | Where-Object { $_.BusType -eq 'USB' -and $_.PartitionStyle -eq 'MBR' -and !$_.IsBoot -and !$_.IsSystem -and !$_.IsOffline -and !$_.IsReadOnly })) { " +
	"foreach($p in (Get-Partition -DiskNumber $disk.Number | Where-Object { $_.PartitionNumber -eq 1 -and $_.DriveLetter -match '^[A-Za-z]$' -and !$_.IsBoot -and !$_.IsSystem -and !$_.IsReadOnly })) { " +
	"$v=Get-Volume -DriveLetter $p.DriveLetter; if($v.FileSystem -eq 'FAT32' -and $v.UniqueId){[pscustomobject]@{Path=([string]$p.DriveLetter+':\\'); ID=($disk.Number.ToString()+'-'+$v.UniqueId); Size=[Int64]$v.Size; Free=[Int64]$v.SizeRemaining}} }}); " +
	"ConvertTo-Json -InputObject $rows -Compress"

func windowsDrives() ([]drive, error) {
	shell := filepath.Join(os.Getenv("SystemRoot"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
	b, e := exec.Command(shell, "-NoProfile", "-NonInteractive", "-Command", storageQuery).Output()
	if e != nil {
		return nil, errors.New("Windows 저장소 정보를 읽을 수 없습니다. 수동 설치 안내를 확인하세요")
	}
	var rows []drive
	if e = json.Unmarshal(bytes.TrimPrefix(b, []byte{0xef, 0xbb, 0xbf}), &rows); e != nil {
		return nil, e
	}
	for _, r := range rows {
		if len(r.Path) != 3 || r.Path[1:] != ":\\" || r.ID == "" || strings.EqualFold(r.Path[:2], os.Getenv("SystemDrive")) {
			return nil, errors.New("USB 경로 오류")
		}
	}
	return rows, nil
}

type lsDisk struct {
	Name, Type, Tran, Pttype, Fstype, Fsver, Mountpoint, UUID string
	Size                                                      int64
	Free                                                      int64 `json:"fsavail"`
	RO                                                        bool
	Children                                                  []lsDisk
}

func linuxVolumes(jsonBytes []byte) ([]drive, error) {
	var obj struct{ Blockdevices []lsDisk }
	if e := json.Unmarshal(jsonBytes, &obj); e != nil {
		return nil, e
	}
	var result []drive
	for _, disk := range obj.Blockdevices {
		if disk.Type != "disk" || disk.Tran != "usb" || disk.Pttype != "dos" || disk.RO || len(disk.Children) == 0 {
			continue
		}
		d := disk.Children[0]
		if d.Type != "part" || d.RO || d.Fstype != "vfat" || d.Fsver != "FAT32" || d.UUID == "" || d.Name != disk.Name+"1" {
			continue
		}
		if !strings.HasPrefix(d.Mountpoint, "/media/") && !strings.HasPrefix(d.Mountpoint, "/run/media/") && !strings.HasPrefix(d.Mountpoint, "/mnt/") {
			continue
		}
		if filepath.Clean(d.Mountpoint) != d.Mountpoint {
			continue
		}
		result = append(result, drive{d.Mountpoint, d.Name + "-" + d.UUID, d.Size, d.Free})
	}
	return result, nil
}
func linuxDrives() ([]drive, error) {
	raw, err := exec.Command("lsblk", "--bytes", "--json", "-o", "NAME,TYPE,TRAN,PTTYPE,FSTYPE,FSVER,MOUNTPOINT,UUID,SIZE,FSAVAIL,RO").Output()
	if err != nil {
		return nil, errors.New("lsblk로 USB 정보를 확인할 수 없습니다")
	}
	return linuxVolumes(raw)
}
