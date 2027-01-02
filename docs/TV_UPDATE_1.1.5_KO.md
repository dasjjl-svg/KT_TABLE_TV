# KT 테이블TV v1.1.5 업데이트

> **보존용 기록**　이 문서는 v1.1.5의 변경 내역과 CPU26 커널의 당시 측정 기록입니다. 현재 버전은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)이고 설치는 [USB 설치 매뉴얼](USB_INSTALL_KO.md)을 따릅니다.
>
> **지금과 다른 점**　당시에는 SB·LW만 인식했습니다. CT1105-BW(실험)는 v1.1.8을 사용하세요. **CT1105-LW와 접미사 없는 CT1105는 [확인 중](USB_INSTALL_KO.md#기종별-차이)으로 바꿨으니 설치하지 마세요.** 아래에서 SB와 LW가 외장 색상만 다르다고 한 설명은 확인한 근거가 없습니다. 설치 USB로 순정에 돌아갈 수 없다는 설명도 바뀌었습니다. v1.1.8부터 설치 전에 순정 백업을 만든 TV는 [USB로 순정을 복원](STOCK_RESTORE_KO.md)할 수 있습니다. 이 버전에서 v1.1.8로 설정을 유지하고 올리는 과정은 파일로만 재현했습니다. **설정 유지하고 설치**가 화면에 없으면 취소하세요.
>
> [버전별 기록](README.md#이전-버전)

**CT1105-SB와 CT1105-LW에 같은 설치 파일을 사용합니다.** 외장 색상이 달라도 커널 구조가 같은 두 모델입니다. 기기 라벨을 먼저 확인하세요. 공통 제품명과 장치 트리 때문에 LW에서도 SB로 표시될 수 있습니다. v1.1.5에서는 CT1105-BW, 접미사가 없는 CT1105와 CT1100 계열을 제외했습니다.

[Windows x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/KT-TableTV-OneClick-Windows-x64.exe) · [macOS Intel·Apple Silicon](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/KT-TableTV-OneClick-macOS.zip) · [Linux x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/KT-TableTV-OneClick-Linux-x64) · [Linux ARM64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/KT-TableTV-OneClick-Linux-arm64) · [설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/CT1105-SB-LW-USB-Installer-v1.1.5.zip)

## 1.1.4에서 설정을 유지하는 방법

1. 앱 데이터와 계정을 별도로 백업합니다. 설치 화면에서 만드는 백업에는 사용자 영역이 없습니다.
2. 빈 MBR·FAT32 USB에 [딸깍툴](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/tools/usb-oneclick/README.md)로 1.1.5 전체를 준비하세요. 예전 USB에 새 커널만 덮어쓰면 안 됩니다. 직접 준비하려면 설치 ZIP 전체를 USB 맨 위에 풉니다.
3. 기존 LineageOS에서는 순정용 SmartFactory 단계를 건너뜁니다. [USB 설치 매뉴얼](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/docs/USB_INSTALL_KO.md)의 4단계에서 **설정 유지하고 설치**를 고릅니다. 이 항목이 없으면 **취소**합니다. 초기화 설치는 계정·앱·설정을 지웁니다.
4. 설치 도중 USB를 빼거나 전원을 끄지 마세요. 완료 표시 뒤 USB를 빼고 재부팅합니다. 앱 설치가 끝나면 Wi-Fi 서비스 준비를 위해 3분 정도 기다렸다가 수동으로 한 번 더 재시작합니다.

순정 TV는 [설치 매뉴얼](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/docs/USB_INSTALL_KO.md)을 처음부터 따라야 합니다. 순정에서 설치하면 데이터가 지워집니다. 설치 USB로 순정 복귀는 지원하지 않습니다. 부팅 실패 시 UART 복구가 필요할 수 있습니다.

## 커널과 설치 경로

| 항목 | v1.1.4 | v1.1.5 |
| --- | --- | --- |
| 설치 후 커널 | 6.12.96-4k `#35-lcd-c03-qbs7-r7` | 6.12.96-4k `#51x1-ir4-lk3-cpu26ro` |
| CPU 자동 클럭 | 기본 정책에서 400 MHz 하한과 5 ms | 보호 조건 통과 시 600 MHz 하한과 10 ms |
| 부팅 파일 | Android boot v0, 16 KiB 페이지 | 같은 형식, CPU26과 변경된 장치 트리 및 램디스크 |
| 부팅·시스템 영역 | p8 fastplay 40 MiB, p15 system 800 MiB | 배치 유지, 32 MiB 부팅 파일과 800 MiB 시스템 파일 갱신 |
| 기존 사용자 환경 | p19 userdata | 설정 유지 설치 시 사용자 영역 초기화 생략 |

USB에서 실행하는 `ct1105.img`와 TV에 설치하는 `ct1105/boot.img`는 역할이 다릅니다. 두 버전의 USB·내장 부팅 경로는 같은 19개 파티션을 참조합니다. [커널 구조와 통합 범위](#커널-구조와-통합-범위)에서 변경된 부분을 확인할 수 있습니다.

- PC에서는 ZIP과 내부 파일 11개의 크기 및 SHA-256을 대조합니다. USB에 쓴 뒤 다시 읽습니다.
- 순정용 앱은 설치 프로그램과 파일 목록을 확인하고, TV 설치 프로그램은 고정된 목록과 각 파일의 크기·해시, 대상 파티션 이름·위치·크기를 확인합니다.
- 설정 유지 모드에서는 시스템, 부팅 이미지, 부팅 설정, 설치 명령 순서로 기록하고 각 영역을 다시 읽습니다. 백업용 p9에 기록하지 않습니다. 설치 중 전원 손실에 대한 원자적 복구는 보장하지 않습니다.
- 첫 부팅에서는 동기화 파일 17개 중 바뀐 `voice_boot.sh`가 반영됩니다. 시스템에서 CPU 정책 스크립트를 먼저 복사한 뒤 `start.sh`를 교체합니다. 복사가 실패하면 새 스크립트 실행을 보류하고 다음 호출 때 다시 시도합니다. 기존 W6 갱신 조건에 CPU26을 추가했습니다.
- [설정 유지 설치 모의 시험](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/usb-installer/upgrade/verify_114.py)은 두 버전의 실제 배포 파일을 임시 일반 파일에 설치합니다. 1.1.4의 목록·부팅 이미지·시스템 이미지를 각각 섞은 세 경우, 부팅 파티션 위치 변경, 시스템 용량 부족, 모델명 불일치 등 여섯 가지 오류를 모두 대상 쓰기 전에 감지했습니다.

## 커널 구조와 통합 범위

두 배포 ZIP에서 꺼낸 `boot.img` 안의 커널 Image를 해당 빌드의 산출물과 바이트 단위로 대조했습니다. 두 버전 모두 커널 시작 위치는 파일의 53,488바이트 지점입니다. **커널이 커진 만큼 장치 트리와 램디스크 위치를 조정했고, eMMC의 물리 파티션 위치와 크기는 유지했습니다.**

| 부팅 이미지 내부 | v1.1.4 | v1.1.5 |
| --- | ---: | ---: |
| ARM64 커널 Image | 27,347,456 B | 27,546,112 B |
| 장치 트리(DTB) 시작 오프셋 | 27,400,944 B | 27,599,600 B |
| 램디스크 시작 오프셋 | 27,426,816 B | 27,623,424 B |
| 램디스크 크기 | 5,863,248 B | 5,863,376 B |
| 정렬 후 부팅 이미지 사용량 | 33,292,288 B | 33,488,896 B |
| 32 MiB 배포 파일 안의 남은 공간 | 256 KiB | 64 KiB |
| X.509 모듈 인증서 목록 길이 | 1,360 B | 1,357 B |

- 커널은 **198,656바이트(194 KiB)** 커졌습니다. 16 KiB 페이지 경계에 맞춘 사용량은 192 KiB 늘었습니다. 위 여유 공간은 32 MiB 파일 안의 패딩입니다. 물리 파티션 p8은 40 MiB이며 백업 영역 p9는 설치 대상에 포함되지 않습니다.
- 기존 부팅 환경과 BL31, 초기 부팅 프로그램을 유지했습니다. 새 장치 트리는 LED와 GPIO 항목을 반영하고 새 램디스크 크기에 맞춰 끝 주소를 갱신합니다. 두 커널의 외부 모듈용 심볼 16,313개와 각 CRC가 일치했습니다.
- [커널 빌드 구성](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/README.md)에는 [보드 드라이버](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/drivers/soc/hisilicon/Makefile), [GPIO LED 정의](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/rear.dtsi), [패치 23개의 적용 순서](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/series)가 들어 있습니다. CPU 관련 드라이버는 CPU26 최종 소스로 제공합니다.

### 함께 반영된 커널 작업

| 기능 | 반영한 내용 | 범위와 제한 |
| --- | --- | --- |
| 전원 관리 | [PMOC와 Linux 대기 처리](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/0007-s2idle.patch)를 연결하고 영상 디코더·화면·GPIO의 대기 진입 조건을 검사합니다. | Linux s2idle 진단 경로입니다. 깊은 절전과 대기용 MCU 실행은 차단합니다. |
| 내장 USB | [EHCI·OHCI·xHCI의 클럭과 리셋](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/0009-ct1105-usb-retain.patch)을 대기 중 유지하도록 조정했습니다. | 복귀 후 허브가 12 Mbps로 떨어지던 문제를 보완했습니다. |
| 무선 네트워크 | [PCIe 복귀](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/0011-ct1105-s2idle-qca6174.patch), [송신 완료 확인](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/0013-ct1105-wmi-completions.patch), [연결 직후 12초 절전 유예](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/0023-ct1105-sta-guard.patch)를 반영했습니다. | 첫 연결과 절전 복귀 이후의 장시간 안정성은 추가 확인이 필요합니다. |
| 리모컨 | [IR 대기 준비](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/0017-ct1105-ir4-kt-wake.patch)와 [수신 상태 재확인](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/0020-ct1105-s2idle-ir-readback.patch)을 보완했습니다. | 타이머로 돌아오는 시험과 실물 리모컨으로 깨우는 시험을 구분합니다. |
| 후면 버튼 · LED | [전원·음량 키의 누름과 해제 판정](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/0015-ct1105-panel-pm.patch)을 보완하고 적색·녹색 GPIO LED를 등록합니다. | 입력 장치 버전 0103에 대응하는 개발기 전용 키 배치와 앱은 별도입니다. 배포본의 모든 버튼과 LED 자동 전환을 보장하지 않습니다. |
| 이미지 디코딩 | [C06 JPGD·PNGD 드라이버](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/drivers/soc/hisilicon/hisi_ct1105_gfxdec.c)를 커널에 포함했습니다. | 개발기의 JPEG·PNG 연동 라이브러리와 C05 AV1 디코더 교체본은 배포 ZIP에 넣지 않았습니다. |
| 인증서 | [X.509 목록의 경계](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/patches/0018-ct1105-x509-der-bounds.patch)를 조정해 정렬에 쓰인 3바이트를 제외했습니다. | 기존 공개 인증서 1,357바이트는 그대로 유지합니다. |

### SB 개발기의 단계별 확인 결과

아래는 변경을 통합해 온 개발 빌드별 기록입니다. CPU26 최종 설치 ZIP에서 이 시험을 모두 다시 실행하지는 않았습니다.

| 개발 커널 | 확인한 동작 | 남은 제한 |
| --- | --- | --- |
| `#42` | freezer·devices 시험 후 내장 허브 두 개 모두 **480 Mbps** 유지 | 깊은 절전은 미실행 |
| `#46x1` | 부팅 시 인증서 파싱 경고 **1건 → 0건** | 파티션 재구성 없이 부팅 이미지에 적용 |
| `#50x1` | Linux 전원 시험 **8회 성공, 실패 0회**. IR 수신기를 준비하고 **5.193초 후 타이머 복귀** | 실물 리모컨 입력 미확인 |
| `#51x1` CPU13 기반 | Linux 전원 시험 **5회 성공, 실패 0회**. 두 허브 모두 480 Mbps | 별도 Wi-Fi 시험에서 비콘 누락과 송신 큐 대기 시간 초과가 발생해 무선 판정 보류 |

### 별도 개발본과 다른 점

배포판은 [1.1.4의 Android 앱과 미디어 구성](TV_UPDATE_1.1.4_KO.md)을 이어갑니다. 홈패널 0.77, 리모컨 1.30, 음성 서비스 1.9, 한글 입력기 0.14, 브라우저 0.13, 설정 2.7이 들어 있습니다. 부팅 때 동기화하는 17개 파일 중 `voice_boot.sh`만 달라졌습니다. 시스템의 CPU 정책과 시작 스크립트는 별도로 갱신합니다.

- **파티션 분리와 복구** 실험에서는 p15 내부를 F2FS 2개와 ext4 4개로 나누고 논리 영역별 백업·복원과 TWRP를 시험했습니다. 1.1.5는 단일 EROFS를 유지하므로 그 시험 이미지나 복구 도구를 혼용하면 안 됩니다.
- **Android 개발기에서만 시험한 변경**에는 새 홈패널과 음성 팝업을 포함한 UI9, 추가 키 배치, 종료 시 사용자 영역 분리 도우미가 있습니다. 해당 기능과 관련된 개발기 기록은 이 ZIP의 동작을 보장하지 않습니다.

## CPU 보호와 시험 범위

[온도 그래프와 개발 커널별 비교](port-status/benchmarks.md#cpu26-자동-클럭과-온도) · [13분 실측 표본 3,121개 CSV](port-status/cpu26.csv)

부팅 완료 후 [CPU 정책 스크립트](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/lineage-port/targets/android-16-tv/host/panel-helpers/ct1105_cpu21.sh)가 커널, 전압 잠금, 온도와 센서 상태를 확인합니다. 조건이 맞으면 schedutil에서 600~1,596 MHz와 10 ms 제한 간격을 사용합니다. 10 ms는 주파수 요청 사이의 제한값입니다. 온도 보호가 우선입니다. CPU 전압 쓰기는 잠겨 있으며 표시되는 1.15 V는 레지스터 설정값입니다. 물리 전압은 계측하지 않았습니다. GPU 전압 제어도 활성화하지 않았습니다.

| 시험 | 확인한 결과 |
| --- | --- |
| SB 개발기의 CPU26 커널 | 13분 혼합 부하에서 전환 32,751회, 보호 보류 0회, 한 눈금 불일치 5회 모두 재검사로 복구 |
| 부하 시험 밖의 보호 동작 | 부팅 중 1회와 별도 대기 22초 시점 1회 보류 후 복구. 별도 대기 시험은 그 시점에 중단 |
| PC 모의 업데이트 | 1.1.4와 1.1.5 배포 파일로 [설치 코드](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.5/hardware/usb-installer/upgrade/verify_114.py)를 임시 파일에 실행. 설정 유지 및 같은 버전 재설치 통과. 이전 파일 혼합, 용량 부족, 위치 변경, 대상 외 모델은 쓰기 전 중단 |
| 이번에 시험하지 않은 범위 | 실제 USB 메모리 작성과 새 배포본 전체의 TV 설치·부팅, LW 실기, Windows·Linux에서의 실제 드라이브 선택과 복사 |

설치 프로그램은 장치 트리에서 케이스 색상을 판별할 수 없습니다. 다른 모델에 사용하지 마세요. 위 모의 시험은 각 TV의 데이터 보존이나 실기 부팅을 보장하지 않습니다.
