# KT_TABLE_TV 문서 안내

[프로젝트 첫 화면](../README.md) · [v1.1.8 다운로드](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.8) · [v1.1.8 변경 사항](TV_UPDATE_1.1.8_KO.md) · [진행 중인 작업](WORK_IN_PROGRESS_KO.md)

현재 버전은 **v1.1.8**입니다. 실제 TV에서는 아직 실행하지 않았습니다. 설치하기 전에 [검증 범위](TV_UPDATE_1.1.8_KO.md#검증-범위)를 확인하세요.

처음이라면 [첫 화면의 사용 방식 표](../README.md#사용-방식-고르기) → [USB 매뉴얼](USB_INSTALL_KO.md) → [순정 백업과 복원](STOCK_RESTORE_KO.md) 순서로 읽으세요.

## 설치 방식 고르기

| 목적 | 시작 문서 | 확인할 점 |
| --- | --- | --- |
| CT1105-SB·BW(실험)에 Android 16 TV 설치. LW·CT1105는 [확인 중](USB_INSTALL_KO.md#기종별-차이) | [USB 매뉴얼](USB_INSTALL_KO.md) · [딸깍툴](../tools/usb-oneclick/README.md) | 순정에서 설치하면 개인 데이터가 지워집니다. ③ 이후 부팅 설정이 바뀝니다. |
| 순정 백업, 순정으로 되돌리기 | [순정 백업과 복원](STOCK_RESTORE_KO.md) | 설치하기 전에 만든 그 TV의 백업이 있어야 합니다. |
| 설치하지 않고 USB로 LineageOS·Home Assistant 쓰기 | [USB로 구동](USB_RUN_KO.md) | 순정 TV는 ③으로 부팅 설정을 한 번 바꿔야 합니다. Home Assistant는 유선 LAN이 필요합니다. |
| 만들어 둔 USB를 새 버전으로 바꾸기, 다른 USB로 옮기기 | [USB를 다시 만들거나 바꿀 때](USB_INSTALL_KO.md#usb를-다시-만들거나-바꿀-때) | `ct1105-stock-…` 폴더가 있는 USB는 포맷하지 마세요. |
| 이미 설치한 v1.1.4~v1.1.7 업데이트 | [이전 버전에서 업데이트](TV_UPDATE_1.1.8_KO.md#이전-버전에서-업데이트) | v1.1.7을 잘 쓰고 있다면 다시 설치하지 않아도 됩니다. **설정 유지하고 설치**가 없으면 취소하세요. |
| ③이 거절하거나 설치가 멈췄을 때 | [설치 매뉴얼 3단계](USB_INSTALL_KO.md#3단계--순정-tv에서-usb로-켜기)의 ‘③에서 오류가 나올 때’ · [문제가 생겼을 때](USB_INSTALL_KO.md#문제가-생겼을-때) | 이슈에는 화면의 글이나 `info.txt`만 올리세요. |
| 기존 TV에 넷플릭스만 추가 | [미디어 앱과 로그인](MEDIA_APPS_KO.md) | 초기화가 필요 없습니다. 설치 파일과 로그인 데이터는 분리합니다. |
| 홈 자동화 서버 연결 | [Home Assistant](HOME_ASSISTANT_KO.md) · [운영](OPERATIONS_KO.md) | 사용자의 서버와 연결 정보를 별도로 준비합니다. |
| 관리형 패널 직접 빌드 | [Mac과 순정 Android](INSTALL_KO.md) · [Linux](LINUX_KO.md) · [Windows·WSL2](WINDOWS_KO.md) | 이 경로에서 만드는 개인용 APK는 설치 USB에 덮어쓰지 마세요. |

## 검증과 개발

| 분야 | 문서 |
| --- | --- |
| 진행 상황 | [개발 작업과 다음 시험](WORK_IN_PROGRESS_KO.md) · [순정 기능 20개와 진행률 산정](port-status/progress.md) · [SB 성능 측정](port-status/benchmarks.md) |
| USB 설치 프로그램 | [동작 원리와 빌드](../hardware/usb-installer/README.md) · [논리 파티션 6개 및 검증](../hardware/usb-installer/roles/README.md) · [기기 없이 시험하는 가상 TV](../hardware/usb-installer/vm/README.md) |
| USB 실행 | [USB에서 LineageOS 시작](../hardware/usb-installer/run-lineage/README.md) · [USB에서 Home Assistant 시작](../hardware/usb-installer/run-ha/README.md) |
| PC 도구 | [딸깍툴 사용법과 빌드](../tools/usb-oneclick/README.md) |
| 기종과 파티션 | [CT110X 파티션과 다른 모델로 확장](CT110X_PARTITION_AND_PORTING_GUIDE_KO.md) · [CT1105-BW 커널](../hardware/lineage-port/targets/android-16-tv/kernel/ct1105-bw/README.md) |
| 배포 | [개인정보와 재배포](PRIVACY_KO.md) · [외부 구성 요소와 라이선스](../THIRD_PARTY_NOTICES.md) |

## 앱과 커널

| 분야 | 소스와 사용법 |
| --- | --- |
| 홈과 조작 | [홈패널](../hardware/lineage-port/targets/android-16-tv/apps/HomePanelTV/README.md) · [리모컨](../hardware/lineage-port/targets/android-16-tv/apps/RemoteKeysTV/README.md) · [TV 설정](../hardware/lineage-port/targets/android-16-tv/apps/TvSettingsPanel/README.md) · [패널 서비스](../hardware/lineage-port/targets/android-16-tv/host/panel-helpers/README.md) |
| 미디어 | [TV 플레이어](../hardware/lineage-port/targets/android-16-tv/apps/CT1105Player/README.md) · [Metrolist TV](../hardware/lineage-port/targets/android-16-tv/apps/MetrolistTV/README.md) · [AV1과 dav1d](../hardware/lineage-port/targets/android-16-tv/host/dav1d/README.md) · [HEVC](../hardware/lineage-port/targets/android-16-tv/host/hevc-vdec/README.md) |
| Wi-Fi | [첫 연결](../hardware/lineage-port/targets/android-16-tv/apps/TvSettingsFirstJoin/README.md) · [재시도 오버레이](../hardware/lineage-port/targets/android-16-tv/apps/TvWifiOverlay/README.md) · [W6 서비스](../hardware/lineage-port/targets/android-16-tv/host/wifi-w6/README.md) · [이전 W5 변경](../hardware/lineage-port/targets/android-16-tv/host/wifi-w5/README.md) · [W5 시험](CT1105_W5_KO.md) |
| 커널 | [SB·LW·CT1105 공통 CPU26](../hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/README.md) · [W8 LCD와 영상 가속](../hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/w8-lcd/README.md) · [CT1105-BW(실험)](../hardware/lineage-port/targets/android-16-tv/kernel/ct1105-bw/README.md) |

초기 개발 단계의 v3~v7은 커널 후보를 구분하는 이름입니다. [v3 부팅](BOOTOPT_V3_FINDINGS_KO.md) → [v4 블루투스](BLUETOOTH_AND_V4_INTEGRATION_KO.md) → [v5 Wi-Fi·I2C·GPU](V5_WIFI_I2C_PANFROST_INTEGRATION_KO.md) → [v6 소리·입력·온도](V6_GPU_AUDIO_INPUT_LIGHTS_THERMAL_KO.md) → [v7 화면 출력·Codec2](V7_NATIVE_VDP_KMS_AND_CODEC2_KO.md)

## 이전 버전

현재 버전의 기록은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)에 있습니다. 아래 사양과 수치는 각 시험 당시의 기록입니다. 설치에는 [현재 USB 매뉴얼](USB_INSTALL_KO.md)을 사용하세요.

| 기록 | 해당 버전의 주요 변경 |
| --- | --- |
| [v1.1.7](TV_UPDATE_1.1.7_KO.md) | 사진·배경화면, 빠른 설정, 넷플릭스 모바일. v1.1.8도 같은 시스템과 앱을 사용 |
| [v1.1.6](TV_UPDATE_1.1.6_KO.md) | 6개 논리 영역과 UI9 |
| [v1.1.5](TV_UPDATE_1.1.5_KO.md) | LW 추가, CPU26 보호 정책과 PC 딸깍툴 |
| [v1.1.4](TV_UPDATE_1.1.4_KO.md) | C01·C03 영상 가속과 QBS 조기 복원 |
| [v1.1.3](TV_UPDATE_1.1.3_KO.md) | 화질·음향 설정과 W6 |
| [v1.1.2](TV_UPDATE_1.1.2_KO.md) | LCD 타이밍 문제 수정 |
| [v1.1.1](TV_UPDATE_1.1.1_KO.md) | **배포 종료. 화면이 검게 남을 수 있어 해당 USB 사용 금지** |
| [v1.1.0](TV_UPDATE_20261227_KO.md) · [v1.0.1 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.0.1) | 이전 내장 설치 방식 |
| [v0.9.0-beta](EMMC_0_9_0_BETA_KO.md) · [v0.33 Live-USB](UART_AND_LIVEUSB_INSTALL_GUIDE_KO.md) | 과거 eMMC 업데이트와 UART 외장 부팅 기록. 현행 USB와 호환되지 않습니다. |

## 개발 참고 자료

- HiSilicon SDK 비교 자료　[SPC041](https://github.com/QGB/hi3796mv100) · [SPC060](https://github.com/JasonFreeLab/HiSTBLinuxV100R005C00SPC060) · [SPC070](https://github.com/wangyunlin545259389/HiSTBLinuxV100R005C00SPC070)
- 커뮤니티 커널 자료　[Linux 6.12.y](https://github.com/HiSilicon-Development/linux-6.12.y) · [Linux 6.18.y](https://github.com/HiSilicon-Development/linux-6.18.y)

새로 받은 소스에서 [자동 검증 절차](../.github/workflows/validate.yml)를 확인할 수 있습니다. 저장소 최상위에서 아래 명령으로 기본 검사를 실행합니다.

```sh
python3 -B scripts/privacy-audit.py . --ignore-git
npm --prefix panel test
python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s hardware/tests
python3 -B -m unittest discover -s hardware/usb-installer/upgrade
python3 -B -m unittest discover -s hardware/lineage-port/tools
python3 -B -m unittest discover -s hardware/lineage-port/targets/android-16-tv/host
```
