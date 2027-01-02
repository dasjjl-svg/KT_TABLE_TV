# `candidate-20261130-bootopt-v3` 실기 콜드부트 측정 및 USB 2.0 `480 Mbps` 고속 부팅 달성 리포트

> **보존용 기록**　이 문서는 v3 외장 USB 부팅을 CT1105-SB 개발기에서 측정한 기록입니다. 현재 버전은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)이고 설치는 [USB 설치 매뉴얼](USB_INSTALL_KO.md)을 따릅니다.
>
> **지금과 다른 점**　아래 68.40초는 v1.1.8을 설치했거나 [USB로 구동](USB_RUN_KO.md)할 때의 부팅 시간이 아닙니다. 이후 내장 블루투스 인식과 검색을 확인했고 [절전 복귀 시험](WORK_IN_PROGRESS_KO.md#전원과-wi-fi)에서 USB 480 Mbps를 유지했습니다.
>
> [버전별 기록](README.md#이전-버전)

- **검증 일시**: `2026-11-30 04:50 ~ 07:08 KST`
- **대상 이미지**: `candidate-20261130-bootopt-v3/ct1105-lineage-23.2-candidate.img` (`3,188,719,616 B`, SHA-256 `5c994347ea633de33bb6cf5954122e48861c2485151afa1cf407fe4f2492ce0f`, MBR Disk ID `0xc1105a16`)
- **내장 스토리지 무결성**: 모든 부팅 전 `mmc@9830000` `status = "disabled"` 리드백 확인 완료, `/dev/block/mmcblk*` 열거 `false` (**내장 플래시 쓰기 0 바이트**)

---

## 1. 부팅 시간 종합 비교 (`12 Mbps` OHCI vs **`480 Mbps` EHCI High-Speed**)

| 측정 단계 (커널 Uptime 기준) | 11/27 첫 부팅 (`12 Mbps`) | 11/27 재부팅 (`12 Mbps`, Warm) | 11/30 `bootopt-v3` 첫 부팅 (`12 Mbps`, Fresh) | **11/30 `bootopt-v3` + USB2 `480 Mbps` (Warm)** | 단축 배율 (Warm 대비) |
| --- | ---: | ---: | ---: | ---: | ---: |
| USB 버스 연결 속도 | `12 Mbps` (`ohci`) | `12 Mbps` (`ohci`) | `12 Mbps` (`ohci`) | **`480 Mbps` (`ehci-platform`, `1.46s`)** | **40.0배 대역폭** |
| `[sda]` 블록 디바이스 인식 | `3.39s` | `3.39s` | `3.39s` | **`2.63s`** | `1.29x` |
| Android 1단계 `init` 진입 | `14.69s` | `14.69s` | `6.03s` | **`5.12s`** | **`2.87x`** |
| `vold` (`post-fs-data`) | `69.08s` | `58.47s` | `38.35s` | **`7.52s`** | **`7.78x`** |
| `apexd` 37개 APEX 활성화 완료 | `641.46s` (미캐시) | `84.98s` | `71.36s` (25 CAPEX 캐시 히트!) | **`12.15s ~ 13.40s`** | **`6.34x`** |
| `ct1105-display` (`fb_id=37` 점등) | 수동 스크립트 | `281.46s` | `100.52s` | **`13.99s`** | **`20.12x`** |
| `IAllocator` / `HWC3 IComposer` 등록 | — | `~160s` | `152.64s` / `160.25s` | **`18.51s` / `18.89s`** | **`8.48x`** |
| `bootanim` 시작 | — | `~240s` | `242.79s` | **`< 23.35s`** | **`>10.3x`** |
| `ActivityManagerService` 준비 완료 | — | `~390s` | `392.70s` | **`37.10s`** | **`10.58x`** |
| **`bootanim` 종료 + `sys.boot_completed=1`** | **`>1,200s` (>20분)** | **`514.61s` (8분 35초)** | **`734.29s` (12분 14초)** | **`63.48s ~ 68.40s` (1분 08초, 실측)** | **`7.52x` (7분 26초 단축!)** |

> **측정 범위 명시**: 위 `63.48s ~ 68.40s` 수치는 `candidate-20261130-bootopt-v3` + `usb2hs` 런처 조합의 캐시(Warm) 상태에서 **커널 시작(`0.00s`) 이후 `sys.boot_completed=1`까지의 단일 실행 실측치**입니다. 전원 인가(`BootROM`)부터 홈 화면까지 단일 실행으로 연속 측정한 기록은 없으며, 서로 다른 실행 구간을 임의로 합산하지 않습니다. 이후 `v4`~`v7` 후보 이미지는 호스트 빌드 및 오프라인 무결성·단위 테스트 검증 완료 상태이며 실기 부팅 측정은 별도 수행 대상입니다.

---

## 2. 아스트라 공유용: `display_bind_mounts_readonly=false` 마운트 네임스페이스 원인 및 수정 코드

- **원인**: `init.rc:740`의 `enter_default_mount_ns` 이후 `on post-fs-data`에서 `ct1105-display`가 실행되므로 `bind_ro`는 `default` 마운트 네임스페이스에서 실행됩니다. `MS_BIND` 자체는 `/system`(`shared:28`) 공유 전파를 통해 `bootstrap` 네임스페이스(`service console`)에 전파되지만, Linux VFS `do_reconfigure_mnt()` (`MS_BIND | MS_REMOUNT | MS_RDONLY`)는 호출자 네임스페이스의 `vfsmount`에만 `MNT_READONLY`를 설정하고 피어 네임스페이스에는 전파하지 않습니다 (`/proc/1/mountinfo`는 `ro`, `console`의 `/proc/self/mountinfo`만 `rw`).
- **해결 코드**: `hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/bind_ro_allns.c` (`proc_fd` 기준 상대 `SYS_openat` + `SYS_setns(CLONE_NEWNS)`로 모든 피어 마운트 네임스페이스까지 `ro` 강제, Lima `abi` VM 검증 통과).

---

## 3. USB `480 Mbps` 복구 원리 및 내장 무선(Wi-Fi/Bluetooth) 하드웨어 실리콘 규명

순정 커널(`mmcblk0p18.analysis.elf`) 및 순정 `system` 이미지(`system-homepanel.img`) 역어셈블 결과:

1. **외장 USB 2.0 `480 Mbps` (`ehci-platform`) 복구 완료**:
   - 업스트림 `hi3798cv200.dtsi`에서 `usb2_phy1`의 `port0`(`CRG47` bit 8, 실제 `xhci0`)과 `port1`(`CRG47` bit 9, 실제 `ehci`/`ohci`)이 뒤바뀌어 있었고, `PERI_USB3`(`0xf8a2012c`: `(val & ~0x201) | 0x8` 호스트 먹스) 및 28nm InnoPHY High-Speed 보정(`0x06=0x07`, `p1:0x00=0x1c`, `0x0a=0xab`, `p1:0x11=0x40`, `p1:0x10=0x41`)이 누락되어 있었습니다.
   - 이를 적용하자 실기에서 `[ 1.461766] usb 1-1: new high-speed USB device number 2 using ehci-platform` 및 `/sys/bus/usb/devices/1-1/speed = 480`으로 즉시 연결되어 전체 부팅 시간이 `68.40s`로 단축되었습니다.
2. **내장 무선/블루투스 모듈 미탐지 원인 (4중 게이트 규명 완료)**:
   - **전원/리셋 GPIO 게이트 (`hiclk_enable_pcie` `@0xa053ae98..0xa053b02c`)**: 순정 커널은 `GPIO6_4=1 → GPIO7_3=1 → GPIO7_0=1 → GPIO3_0=1 → GPIO3_4=0→1(PERST#)` 순서로 무선/BT 복합 모듈 전원을 인가합니다. 당시 브링업 DTB에는 이 시퀀스가 없어 `histb-pcie f9860000.pcie: Phy link never came up` 상태이며 무선/BT 모듈 전원이 꺼져 있습니다.
   - **업스트림 `xhci-histb.c` 오타 및 DWC3 Host 모드**: `drivers/usb/host/xhci-histb.c:53`이 `"phy-names"` 대신 `"phys-names"`를 검사하여 `xHCI` 리셋 후 `REG_GUSB2PHYCFG0`(`0xc200`) UTMI+ 8-bit 설정을 건너뛰며, `DWC3 GCTL`(`0xc110`) `PRTCAPDIR=HOST`(`0x1`) 및 `PERI_CTRL+0x13c |= 0x20` 설정이 필요합니다 (`bin/init.resume.sh`에서 내장 BT USB 리셋이 `0xf8a220bc` bit 8 = `xHCI0` USB2 port0임을 확인). 또한 `/dev/ttyAMA1`(`uart@f8b02000`, 현 커널 `/dev/ttyAMA2`)에는 KT iBeacon 광고용 AT 커맨드 BLE MCU(`libkt_bleserver_api.so`: `AT+START`, `AT+UUID`)가 별도로 연결되어 있습니다.
   - **커널 드라이버 설정**: `CONFIG_BT_HCIBTUSB=y` 외에 `CONFIG_BT_QCA=y`, `CONFIG_BT_BCM=y`, `CONFIG_BT_HIDP=y`, `CONFIG_BT_RFCOMM=y` 내장(`=y`) 빌드가 필요합니다 (순정 이미지에는 `btusb.ko` `0a5c:21ff` 및 `btfw32.tlv`/`btnv32.bin` QCA6174A 펌웨어가 함께 존재).
   - **Android 16 HAL 계층**: `/vendor/bin/hw/android.hardware.bluetooth-service.btlinux`(`IBluetoothHci` AIDL) 서비스 및 VINTF 매니페스트 등록이 필요합니다 (`servicemanager: Could not find android.hardware.bluetooth.IBluetoothHci/default`).
- **통합 커널 초기화 드라이버**: `hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/drivers/hisi_ct1105_usb_init.c`
