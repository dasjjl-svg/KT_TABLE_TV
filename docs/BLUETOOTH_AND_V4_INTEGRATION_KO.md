# CT1105-SB 블루투스·무선 모듈 전원 및 Android 16 AIDL HAL 통합 (`bt-usb2hs-v4`)

> **보존용 기록**　이 문서는 내장 블루투스를 처음 켠 v4의 개발 기록입니다. 현재 버전은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)이고 설치는 [USB 설치 매뉴얼](USB_INSTALL_KO.md)을 따릅니다.
>
> **지금과 다른 점**　2027-01-01에 CT1105-SB 개발기에서 컨트롤러 활성화와 [설정 앱](../hardware/lineage-port/targets/android-16-tv/apps/TvSettingsPanel/README.md)의 약 60초 검색을 확인했습니다. [KT18·KT19](port-status/progress.md#추가-확인-또는-구현이-필요한-7개)의 휴대폰 음악 수신과 주변기기 페어링·재연결은 각각 시험해야 합니다. 새 USB로 설치한 뒤의 동작은 미확인입니다.
>
> [버전별 기록](README.md#이전-버전)

## 1. 하드웨어 및 커널 계층 원인 규명 (`Hi3798CV200`)

순정 커널 및 순정 시스템 파티션 분석을 통해 블루투스 및 외장 고속 USB 브링업에 필요한 4가지 핵심 조건을 규명하고 커널/DTB에 통합했습니다:

1. **무선/블루투스 복합 모듈 전원 및 `PERST#` GPIO 시퀀스 (`hiclk_enable_pcie`)**
   - `GPIO6_4 = 1` → `GPIO7_3 = 1` → `GPIO7_0 = 1` → `GPIO3_0 = 1` → `GPIO3_4 = 0 → 1` (`10ms` 간격)
   - `hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/drivers/hisi_ct1105_usb_init.c`의 `ct1105_power_on_wireless_module()`에서 `subsys_initcall` 단계에 자동 인가.
2. **USB 2.0 `480 Mbps` High-Speed (`ehci-platform`) 보정**
   - `PERI_USB3` (`0xf8a2012c`) 호스트 먹스 전환 (`(val & ~0x201) | 0x8`) 및 28nm InnoPHY1 아이 다이어그램/스퀠치 보정(`0x06=0x07`, `p1:0x00=0x1c`, `0x0a=0xab`, `p1:0x11=0x40`, `p1:0x10=0x41`).
   - `hi3798cv200-ct1105-sb-bringup-usb2hs.dts`에서 업스트림 제네릭 `phy-hisi-inno-usb2` `phys` 참조를 제거하여 보정값 덮어쓰기 방지.
3. **USB 3.0 / 내장 BT 포트 (`xhci-histb.c` & `DWC3_GCTL`)**
   - 업스트림 `drivers/usb/host/xhci-histb.c`가 `"phy-names"` 대신 `"phys-names"` 오타를 검사하던 문제를 수정하고, `xhci_gen_setup()` 리셋 전후 모두 `DWC3_GCTL` (`0xc110`) `PRTCAPDIR=HOST` (`0x1000`) 및 UTMI+ 8-bit 설정 유지.
4. **블루투스 드라이버 및 프로파일 내장 (`=y`)**
   - `CONFIG_BT_QCA=y` (`CONFIG_POWER_SEQUENCING=y` + `CONFIG_NVMEM=y` 포함), `CONFIG_BT_BCM=y`, `CONFIG_BT_RTL=y`, `CONFIG_BT_MTK=y`, `CONFIG_BT_HIDP=y`, `CONFIG_BT_RFCOMM=y`, `CONFIG_BT_BNEP=y`, `CONFIG_UHID=y` 및 `0a5c:21ff` ID 추가.
   - 순정 `QCA6174A` Rome 3.2 펌웨어(`btfw32.tlv` → `qca/rampatch_usb_00000302.bin`, `btnv32.bin` → `qca/nvm_usb_00000302.bin`)가 업스트림 `btusb_setup_qca` 규격(`rampatch_hdr=28, ver_offset=16, nvm_hdr=4`)과 일치함을 검증(바이너리 펌웨어 자체는 저장소에 포함하지 않으며 각자 보유한 순정 기기 백업에서 추출해 주입).

---

## 2. Android 16 `IBluetoothHci/default` AIDL HAL (`ct1105_bt_hci_service.cpp`)

- 소스: `hardware/lineage-port/targets/android-16-tv/bluetooth-hal/ct1105_bt_hci_service.cpp`
- 순수 LLNDK(`libbinder_ndk.so`, `liblog.so`, `libc.so`, `libm.so`, `libdl.so`) + 정적 `libc++_static` 링크로 `/system`·`/vendor` 링커 네임스페이스 제약을 모두 회피.
- 업스트림 AOSP `BluetoothHci.cpp`의 버그 2건 해결:
  1. `mFd < 0` 실패 시 `initializationComplete(UNABLE_TO_OPEN_INTERFACE)` 호출 직후 `return` 누락으로 인해 `WatchFdForNonBlockingReads(-1)` 및 중복 `Status::SUCCESS`가 호출되던 크래시 버그 수정.
  2. Linux 6.12 `HCI_CHANNEL_USER` 바인딩 전 `ioctl(HCIDEVDOWN)` 선행 및 펌웨어 다운로드 중 `EBUSY` 발생 시 최대 `5.0s`(`100ms x 50`) 재시도 로직 적용.

---

## 3. 전 마운트 네임스페이스 읽기 전용 바인드 (`bind_ro_allns.c`)

- 소스: `hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/bind_ro_allns.c`
- Android `init`의 `default` 마운트 네임스페이스에서 수행한 파일 단위 `MS_BIND | MS_REMOUNT | MS_RDONLY`가 공유 마운트 전파 그룹의 피어(`bootstrap` 네임스페이스)에는 `rw`로 남는 Linux VFS 동작을 해결하기 위해, `/proc/<pid>/ns/mnt`를 순회하며 `setns(CLONE_NEWNS)`로 모든 네임스페이스에 `MS_RDONLY`를 강제하고 검증합니다.
