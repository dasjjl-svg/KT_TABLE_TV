# 서드파티 고지

KT 테이블TV USB 설치 묶음, PC 딸깍툴, 소스 저장소에 든 외부 소프트웨어와 그 라이선스입니다. 이 파일은 배포 ZIP과 USB 맨 위에도 들어 있습니다.

이 프로젝트가 만든 코드에는 [MIT 라이선스](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/LICENSE)를 적용합니다. 파일에 다른 라이선스가 적혀 있으면 그것을 따릅니다. 아래 항목의 권리는 각 권리자에게 있으며 MIT 라이선스가 적용되지 않습니다. KT, 가온미디어, HiSilicon, Google, Netflix, 네이버, 라프텔, SOOP, Home Assistant의 공식 배포물이 아니고 제휴 관계도 없습니다. 권리자가 요청하면 해당 항목을 뺍니다.

## USB v1.1.8 · CT1105-SB · CT1105-LW · CT1105 · CT1105-BW

`system.img`, `boot.img`, `env.bin`, 초기화용 묶음 세 개는 v1.1.7과 같은 파일입니다. v1.1.8에서 새로 들어간 것은 **BW용 커널, USB 시리얼 모듈, PC 딸깍툴의 zstd 코드와 빈 ext4 이미지**입니다.

### 설치 ZIP과 USB에 든 것

| 구성 요소 | 들어 있는 곳 | 라이선스 | 소스와 참고 |
|---|---|---|---|
| LineageOS 23.2 / AOSP (Android 16) | `system.img`, 부트 이미지의 램디스크 | Apache-2.0과 그 밖의 라이선스. 구성 요소마다 다름 | [LineageOS](https://github.com/LineageOS) · [변경 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/lineage-port) |
| Linux 6.12.96 커널, SB·LW·CT1105용 | `ct1105.img`, `boot.img` | GPL-2.0 | [변경 소스와 설정](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26) |
| Linux 6.12.96 커널, BW용 | `kttvboot.img`, `boot-bw.img` | GPL-2.0 | [변경 소스, 기기 트리와 빌드 방법](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-bw) |
| 커널 모듈 exFAT, UVC, NTFS3 | `system.img` | GPL-2.0 | 위 SB 커널과 같은 소스 |
| USB 시리얼 모듈 `usbserial`, `cp210x`, `ch341`, `ftdi_sio`, `cdc-acm` | `ct1105.img`, `kttvboot.img` | GPL-2.0 | 커널 소스를 고치지 않고 빌드. [빌드 방법](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/usb-installer/run-ha/modules) |
| Mesa3D (Panfrost) | `system.img`, `userdata.pack` | MIT | [mesa3d.org](https://www.mesa3d.org/) |
| Codec2 구성 요소, FFmpeg 7.1.1, dav1d 1.6.0, libvpx, libyuv | `system.img`, `userdata.pack` | Apache-2.0, LGPL-2.1, BSD | [영상 디코더와 빌드 의존성](#ct1105-영상-디코더와-빌드-의존성) |
| Android Wi-Fi 서비스 W6 (AOSP 변경분) | `system.img` | Apache-2.0 | [소스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/lineage-port/targets/android-16-tv/host/wifi-w6) |
| HangulComposer (Hacker's Keyboard 2) | `system.img`, `userdata.pack`의 입력기 앱 | Apache-2.0 | [원본](https://github.com/jcb1ee/hackerskeyboard2) · [변경 기록과 라이선스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/lineage-port/targets/android-16-tv/apps/RemoteHangulIME/assets/licenses) |
| AndroidX Media3 1.12.0-rc01 | `system.img`의 시험 플레이어 | Apache-2.0 | [androidx/media](https://github.com/androidx/media) |
| Noto Sans CJK / KR 글리프 일부 | 부트 이미지 안의 설치 프로그램과 `run-ha` | SIL OFL 1.1 | [notofonts/noto-cjk](https://github.com/notofonts/noto-cjk) |
| Metrolist 14.1.0, Metrolist TV 14.1.0 | `userdata.pack` | GPL-3.0 | [원본](https://github.com/MetrolistGroup/Metrolist/tree/v14.1.0) · [TV 빌드의 변경분](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/lineage-port/targets/android-16-tv/apps/MetrolistTV) |
| SmartTube 32.80 | `userdata.pack` | MIT | [yuliskov/SmartTube](https://github.com/yuliskov/SmartTube) |
| 무선랜·블루투스 펌웨어 (Qualcomm QCA6174) | `system.img`, `userdata.pack` | 재배포 가능. `LICENSE.QualcommAtheros-ath10k`, `NOTICE.qca` | [linux-firmware](https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git) |
| 넷플릭스 9.93.0, 라프텔 2.1.11, 치지직 1.5.1, SOOP 2.21.2 | `userdata.pack` | 각 회사의 상용 앱. **재배포 허락을 확인하지 못함** | [버전과 SHA-256](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/hardware/usb-installer/roles/media-apps.json) |
| Widevine DRM 서비스 (Google) | `system.img`, `userdata.pack` | 비공개 바이너리. **재배포 허락 없음** | |
| BL31 (HiSilicon의 ARM Trusted Firmware 빌드), SB·LW·CT1105용 | `ct1105.img`, `boot.img` | 제조사 부트 코드. **재배포 허락 없음** | BW용 이미지에는 없음 |

`SmartFactory.apk`는 이 프로젝트의 코드입니다. 순정 시스템 권한이 필요해 AOSP 5.1.1의 [공개 플랫폼 테스트 키](https://android.googlesource.com/platform/build/+/android-5.1.1_r38/target/product/security/)로 서명했습니다. 키 파일은 배포본에 없습니다.

### PC 딸깍툴에 든 것

| 구성 요소 | 라이선스 | 소스와 참고 |
|---|---|---|
| Go 1.24 표준 라이브러리와 런타임 | BSD 3-Clause | [GO-LICENSE](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/tools/usb-oneclick/GO-LICENSE). 그 밖의 Go 모듈은 쓰지 않음 |
| zstd 해제 코드 | BSD 3-Clause | Go 1.24.1의 `internal/zstd`를 [복사해 고친 코드](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/tools/usb-oneclick/hausb/internal/zstd) · [LICENSE](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/tools/usb-oneclick/hausb/internal/zstd/LICENSE) |
| 빈 ext4 이미지 세 개 | 해당 없음 | e2fsprogs 1.47.4로 만든 [빈 파일 시스템](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/tools/usb-oneclick/hausb/ext4). e2fsprogs는 들어 있지 않음 |

### 배포하지 않는 것

- **KT와 제조사의 BW 파일**　BW의 BL31과 Wi-Fi 보정 데이터는 넣지 않았습니다. `kttvboot.img`와 `boot-bw.img`의 그 자리는 0으로 비어 있습니다. 그 TV의 순정 영역에서 읽은 사본으로 그 TV의 USB와 저장소에만 채웁니다.
- **KT 순정 시스템과 기기 데이터**　순정 시스템 이미지와 특정 TV에서 나온 번호·설정은 넣지 않습니다. 제조사 코드 중 SB·LW·CT1105용 BL31만 배포본에 있으며 위 표에 적었습니다. 순정 백업은 사용자의 TV에서 사용자의 USB로만 저장됩니다. 그 백업에는 KT의 소프트웨어와 개인 정보가 들어 있으므로 남에게 주거나 인터넷에 올리지 마세요.
- **Home Assistant**　이 프로젝트가 재배포하지 않습니다. USB를 만들 때 사용자의 PC가 공식 저장소 `ghcr.io/home-assistant/home-assistant`에서 [컨테이너 이미지](https://github.com/home-assistant/core/pkgs/container/home-assistant)를 직접 받습니다. Home Assistant Core에는 [Apache-2.0](https://github.com/home-assistant/core/blob/dev/LICENSE.md)이, 이미지 안의 다른 구성 요소에는 각자의 라이선스가 적용됩니다.

### 사실만 참고한 것

[nabi-chan/kt-tv-table](https://github.com/nabi-chan/kt-tv-table)이 CT1105-BW 실기에서 확인해 공개한 값(해시, 오프셋, 파티션, 부팅 명령, 핀 번호)을 참고했습니다. 소스 코드, 설명문, 바이너리는 복사하지 않았습니다.

### 소스 저장소에만 있는 것

- [가상 TV의 QEMU 패치](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/hardware/usb-installer/vm/qemu-emmc.patch)는 QEMU 11.2.0의 변경분이며 GPL-2.0-or-later입니다. QEMU 자체는 배포하지 않습니다.
- 예전 UART 도구(`tools/oneclick-rs`)는 crates.io의 `crc32fast`, `flate2`, `serde_json`, `sha1`, `sha2`, `tar`, `ureq`, `libc`, `windows-sys`를 빌드할 때 내려받습니다. v1.1.8 릴리스 파일에는 이 도구가 없습니다.

## USB v1.1.7 · CT1105-SB · CT1105-LW · CT1105

넷플릭스 모바일판 `com.netflix.mediaclient` 9.93.0 build 8 74808의 기본 APK와 ARMv7·xhdpi·한국어·영어 분할 APK를 초기화용 USB 및 기존 사용자용 추가 설치 ZIP에 포함합니다. 앱의 권리는 Netflix에 있습니다. [Netflix 모바일 앱](https://play.google.com/store/apps/details?id=com.netflix.mediaclient) · [앱 구성과 검증](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/docs/MEDIA_APPS_KO.md) · [파일별 SHA-256](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/hardware/usb-installer/roles/media-apps.json). 원본 서명을 유지합니다. 이 프로젝트와 Netflix는 제휴 관계가 없으며 재배포에 관한 별도 허가는 확인되지 않았습니다. 서비스 이용에는 각자 계정과 이용 조건이 적용됩니다. 로그인 정보와 사용자 프로필은 포함하지 않습니다.

기존 고지를 유지합니다. [USB 설치기](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.7/hardware/usb-installer), [TV 앱 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.7/hardware/lineage-port/targets/android-16-tv/apps), [Go 라이선스](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/tools/usb-oneclick/GO-LICENSE)를 확인하세요. 홈패널에서 표시하는 앱 이름과 아이콘의 권리는 각 제공자에게 있습니다. SOOP 아이콘은 기존 설치 앱 식별용입니다. 커널과 모듈은 1.1.6과 동일합니다.

## USB v1.1.6 · CT1105-SB 및 CT1105-LW

기존 배포판의 라이선스 및 고지가 계속 적용됩니다. CPU26 커널과 UVC, exFAT 및 NTFS3 모듈은 각 커널 소스의 GPL 고지를 따릅니다. [커널 설정과 변경 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.6/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26) 및 [UI9 앱 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.6/hardware/lineage-port/targets/android-16-tv/apps)를 확인하세요.

## USB v1.1.5 · CT1105-SB 및 CT1105-LW

- 공통 LineageOS 제품과 기존 사용자 공간을 유지하고 CPU26 잠금 커널과 부팅 정책을 통합했습니다. [커널 변경과 빌드 설정](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26), [정책](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.5/hardware/lineage-port/targets/android-16-tv/host/panel-helpers), [설치 도구](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.5/tools/usb-oneclick)를 공개합니다. 커널은 각 파일의 GPL 고지를 따릅니다.
- PC용 USB 준비 도구는 Go 표준 라이브러리를 사용합니다. Go 라이선스는 [GO-LICENSE](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.5/tools/usb-oneclick/GO-LICENSE)에 보존했습니다. 설치 화면은 기존 Noto Sans CJK 글꼴의 일부를 사용합니다.

## USB v1.1.4

- 통합 커널(`#35-lcd-c03-qbs7-r7`)에 C01 다중 해상도·C03 변종 스트림 VDEC 드라이버, QBS fix7 오디오 드라이버, R7 디코더 복구를 반영했습니다. [커널 변경분](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.4/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/w8-lcd)과 [Codec2 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.4/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/tools), [패널·적외선 도우미](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.4/hardware/lineage-port/targets/android-16-tv/host/panel-helpers)는 각 파일의 라이선스 표기를 따릅니다.
- 적외선 도우미(`ct1105_ird`, `ct1105_ir`)는 오픈소스 파형 인코더와 칩 내장 기본 코드셋만 사용하며 순정 `irblaster`·`libqsp.so` 추출 코드셋 바이너리를 포함하지 않습니다.

## USB v1.1.3

- W8 커널에 LCD 타이밍 수정과 HiPQ 화질 처리, QBS 음향 처리를 통합했습니다. [커널 변경분](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.3/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/w8-lcd)과 [패널 서비스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.3/hardware/lineage-port/targets/android-16-tv/host/panel-helpers)는 각 파일의 라이선스 표기를 따릅니다.
- [W6 Android Wi-Fi 서비스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.3/hardware/lineage-port/targets/android-16-tv/host/wifi-w6)는 W5의 후속 변경분입니다. 시스템에는 Android 기본 Wi-Fi 모듈과 별도의 서명된 W6 업데이트가 들어 있습니다. AOSP Wi-Fi 코드에는 Apache-2.0이 적용됩니다.

## USB v1.1.2 커널 변경

- [W8과 LCD 수정 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.2/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb)는 기존 Linux 커널 라이선스를 따릅니다. v1.1.2에서는 W5 Android Wi-Fi 서비스를 유지했습니다.

## 개발과 선택 설치에 쓰는 외부 소프트웨어

제품명과 상표는 각 소유자에게 속합니다. 다음 항목은 별도로 설치하거나 내려받습니다. 해당 프로젝트의 라이선스와 사용 조건을 따릅니다.

- [React](https://github.com/facebook/react): MIT. 패널 UI의 의존성.
- [Vite](https://github.com/vitejs/vite): MIT. 프런트엔드 빌드 도구.
- [Node.js](https://nodejs.org/): 자체 배포 라이선스 및 포함된 의존성 라이선스.
- [Android SDK / NDK](https://developer.android.com/studio): Google 배포 도구. SDK 라이선스는 설치자가 확인하고 동의합니다.
- [AOSP Android 5.1.1 build target security 자료](https://android.googlesource.com/platform/build/+/android-5.1.1_r38/target/product/security/): Android 빌드 호환성 확인에 사용하는 공개 테스트 서명 자료. 설치 도우미에서 원본과 해시를 검증해 별도로 받습니다. 공개 테스트 키는 개인 인증 수단이 아닙니다. 원격 업데이트 승인에는 설치자별로 새로 만드는 별도 서명키와 토큰을 사용합니다.
- [Home Assistant](https://www.home-assistant.io/): 별도의 서버·통합 소프트웨어. 이 저장소와 릴리스에 HA OS 이미지나 컨테이너 이미지를 넣지 않습니다.
- [SonoffLAN](https://github.com/AlexxIT/SonoffLAN): 선택적인 별도 커스텀 통합. 소스나 계정 데이터를 이 저장소에 재배포하지 않습니다.
- [LineageOS / AOSP](https://github.com/LineageOS) 및 [Linux Kernel](https://www.kernel.org/) / [Mesa3D Panfrost](https://www.mesa3d.org/): `hardware/lineage-port/`의 Live-USB 빌드 도구 및 GitHub Releases의 오픈소스 전용 베이스 번들은 LineageOS 23.2(Apache-2.0)·Linux 6.12(GPL-2.0)·Mesa3D(MIT) 오픈소스 구성요소로만 이루어져 있으며, 해당 커널·드라이버 및 HAL 소스는 모두 이 저장소(`hardware/lineage-port/`)에 공개되어 있습니다. `linux-firmware`(Qualcomm Atheros `ath10k` 재배포 가능 펌웨어)는 사용자 PC에서 공식 `kernel.org` 저장소로부터 직접 내려받습니다.

소스 저장소와 구형 Live-USB 오픈소스 묶음에는 KT APK, 상용 서드파티 스트리밍 APK, 제조사 서명 부트로더(`fastboot.bin`, `BL31`), 무선 펌웨어 바이너리, eMMC/SPI 펌웨어 이미지, 기기별 인증 저장소, 개인용 APK는 일절 포함하지 않습니다. 재사용하는 기기의 순정 시스템과 외부 소프트웨어에 대한 권리는 이 라이선스가 부여하지 않습니다.

Windows 실행 경로는 [Microsoft WSL2](https://learn.microsoft.com/windows/wsl/)를 사용합니다. Linux 자동 실행은 선택적으로 systemd 사용자 서비스를 사용하며, 이 저장소는 WSL 또는 systemd 자체를 배포하지 않습니다.

## USB 설치 묶음에 들어 있는 것

`hardware/usb-installer`로 만드는 설치 묶음(시스템 이미지와 초기화 설치용 사용자 영역)에는 이 프로젝트가 만들지 않은 다음 파일이 그대로 들어 있습니다. 소스 저장소에는 들어 있지 않습니다. 각 파일의 권리는 해당 권리자에게 있으며, 이 프로젝트의 MIT 라이선스가 적용되지 않습니다. 권리자가 요청하면 묶음에서 뺍니다.

- 무선랜·블루투스 펌웨어 (Qualcomm QCA6174, `ath10k/QCA6174/hw3.0`·`qca/*_usb_00000302.bin`): [linux-firmware](https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git)에 실린 파일입니다. 그 저장소의 `WHENCE`는 재배포 가능(Redistributable)으로 적고 있으며 조건은 `LICENSE.QualcommAtheros-ath10k`와 `NOTICE.qca`에 있습니다.
- [Metrolist](https://github.com/MetrolistGroup/Metrolist): GPL-3.0. 소스는 해당 저장소에 있습니다. 함께 든 `MetrolistTV.apk`는 Metrolist의 공식 빌드가 아닙니다. v14.1.0 소스에 이 프로젝트의 [변경분](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/lineage-port/targets/android-16-tv/apps/MetrolistTV)을 적용한 TV용 빌드입니다.
- [SmartTube](https://github.com/yuliskov/SmartTube): MIT. 해당 프로젝트는 공식 배포처를 자기 GitHub 릴리스로 한정하고 있으므로, 최신판은 그곳에서 받으세요.
- `BL31` (HiSilicon ARM Trusted Firmware 빌드): SB·LW·CT1105용 부트 이미지 안에 들어 있는 제조사 부트 코드입니다. 이 프로젝트는 재배포 허락을 받지 않았습니다. BW용 이미지에는 없습니다.
- 치지직(네이버), 라프텔, SOOP의 Android TV 앱과 넷플릭스 모바일 앱: 각 회사의 상용 앱입니다. 수정하지 않은 원본이며 이 프로젝트는 재배포 허락을 받지 않았습니다.
- Widevine DRM 서비스(Google): Google의 비공개 바이너리이며 이 프로젝트는 재배포 허락을 받지 않았습니다.

## USB v1.1.1에서 추가한 구성

- [W5 소스와 변경 사항](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/hardware/lineage-port/targets/android-16-tv/host/wifi-w5/README.md) 중 Linux 무선 드라이버 변경분은 GPL-2.0-only, Android Wi-Fi 서비스의 AOSP 코드는 Apache-2.0입니다. v1.1.1과 v1.1.2에는 서명된 W5 업데이트가 포함되었습니다.
- Linux 6.12의 [NTFS3](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tree/fs/ntfs3?h=v6.12.96)은 GPL-2.0을 따릅니다. 이 배포본은 NTFS 볼륨을 읽기 전용으로 연결합니다.
- 음성 앱의 기본 호출어 모델은 합성 발음에서 추출한 특징값으로 구성됩니다. 사용자별 등록 발음은 포함하지 않습니다. SOOP 바로가기 이미지의 권리는 해당 권리자에게 있습니다. v1.1.1 당시에는 넷플릭스 앱을 배포하지 않았습니다. v1.1.7부터의 구성은 문서 상단을 참고하세요.

## CT1105 영상 디코더와 빌드 의존성

- [Android Open Source Project의 Codec2 구성요소](https://android.googlesource.com/platform/frameworks/av/+/refs/heads/main/media/codec2/components/)에 [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0)이 적용됩니다. [AV1 어댑터](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/lineage-port/targets/android-16-tv/host/dav1d)는 원본 저작권 표시를 유지합니다. CT1105용으로 영상 출력 변환과 별도 ARM64 처리 프로세스 연동을 추가했습니다.
- [dav1d 1.6.0](https://downloads.videolan.org/pub/videolan/dav1d/1.6.0/)은 VideoLAN과 dav1d 저작자의 BSD 2-Clause 소프트웨어입니다. [원문 고지와 면책 조항](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/hardware/lineage-port/targets/android-16-tv/host/dav1d/COPYING.dav1d)을 포함했습니다.
- [FFmpeg 7.1.1](https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz)의 libavcodec과 libavutil을 사용하는 빌드에는 [FFmpeg 라이선스 안내](https://github.com/FFmpeg/FFmpeg/blob/n7.1.1/LICENSE.md)와 [GNU LGPL 2.1 원문](https://github.com/FFmpeg/FFmpeg/blob/n7.1.1/COPYING.LGPLv2.1)을 참조하세요. 빌드 스크립트는 VP9 필터 정책과 HEVC 메타데이터 처리 코드를 수정합니다. FFmpeg의 GPL 및 nonfree 옵션을 켜지 않습니다.
- [libvpx](https://chromium.googlesource.com/webm/libvpx/+/refs/heads/main/)의 [라이선스](https://chromium.googlesource.com/webm/libvpx/+/refs/heads/main/LICENSE)와 [특허 고지](https://chromium.googlesource.com/webm/libvpx/+/refs/heads/main/PATENTS), [libyuv 라이선스](https://chromium.googlesource.com/libyuv/libyuv/+/refs/heads/main/LICENSE)는 각 프로젝트에서 확인할 수 있습니다. [VP9 패치](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/tools/codec2/ct1105-vp9-row-mt.patch)는 행 단위 병렬 처리 조건을 조정합니다.
- [CT1105 VDEC 커널 드라이버](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/drivers/hisi_ct1105_vdec.c)의 라이선스는 [GNU GPL 2.0](https://www.gnu.org/licenses/old-licenses/gpl-2.0.html)입니다. [HEVC 빌드 안내](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.8/hardware/lineage-port/targets/android-16-tv/host/hevc-vdec)는 선택 입력과 소프트웨어 디코딩 조건을 설명합니다.

이 소스 배포에는 FFmpeg·dav1d 원본 압축 파일, 빌드한 코덱 바이너리, 기기별 CABAC 데이터가 들어 있지 않습니다.

## 추가 앱 소스

- [Metrolist TV 변경분](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/hardware/lineage-port/targets/android-16-tv/apps/MetrolistTV/README.md)은 Metrolist v14.1.0을 대상으로 합니다. [GPLv3 원문](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/hardware/lineage-port/targets/android-16-tv/apps/MetrolistTV/LICENSE)과 패치를 함께 제공합니다.
- [시험 플레이어](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.8/hardware/lineage-port/targets/android-16-tv/apps/CT1105Player/README.md)는 [AndroidX Media3](https://github.com/androidx/media)를 Gradle 의존성으로 사용합니다.
