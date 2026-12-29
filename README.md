# KT_TABLE_TV · CT1105-SB 스마트홈 패널 & LineageOS 23.2 (Android 16 TV) 포팅

[순정 기능 20개 집계](docs/port-status/progress.md) · [성능 비교](docs/port-status/benchmarks.md) · [설치 방법](#세-가지-방식-안내)

| 순정 기능 이식 완료율 | 개발 진행률 추정 | 남은 순정 기능 |
| --- | --- | --- |
| **60%** · 12 / 20개 | **약 76%** · 1,525 / 2,000점 | **8개** · 부분 구현 포함 |

> **[USB 설치 v1.1.3](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.3)** · **[설치 매뉴얼](docs/USB_INSTALL_KO.md)** · [변경 내역과 앱별 지원 범위](docs/TV_UPDATE_1.1.3_KO.md) · [W8 커널과 화면 수정](hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/w8-lcd/README.md)
>
> **v1.1.3**에는 HiPQ 화질·시력 보호, QBS 음향 설정, W6 Wi-Fi 서비스가 포함됩니다.
>
> **v1.1.1의 설치 파일과 기존에 만든 v1.1.1 USB는 사용하지 마세요.** KT 로고 뒤 내장 화면이 검게 남을 수 있어 v1.1.2에서 LCD 타이밍을 강제로 바꾸던 코드를 제거했습니다.
>
> **CT1105-SB 전용입니다.** 순정에서 설치하면 계정·앱·설정이 모두 지워집니다. 순정 복구에는 본체를 열고 UART를 연결해야 합니다. 기존 LineageOS에서도 업데이트 전 중요한 데이터를 따로 백업하세요.
>
> **v1.1.3 전체 묶음의 실기 설치는 아직 검증하지 않았습니다.** 기존 USB 설치 방식은 CT1105-SB 한 대에서 단계별로 확인했습니다. [확인 범위와 주의 사항](docs/USB_INSTALL_KO.md#시작하기-전에-꼭-읽을-것)을 먼저 읽어 주세요.
>
> 이전 배포본 · [v1.1.0 USB 설치](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.0) · [v1.0.1 USB 설치](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.0.1) · [v0.9.0-beta eMMC 업데이트](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v0.9.0-beta)([안내](docs/EMMC_0_9_0_BETA_KO.md), 호환 LineageOS 23.2와 ARM64 Linux 복구 콘솔 필요, 실물 TV 기록·재부팅 미검증) · 아래 방식 A의 v0.33 Live-USB.

KT 기가지니 테이블 TV **CT1105-SB (`HiSilicon Hi3798CV200`, 2 GB RAM / 8 GB eMMC / 11.6" FHD 비터치 IPS 패널 · 하만카돈 전면 스피커)** 를 **Home Assistant 스마트홈 대시보드** 및 **64비트 LineageOS 23.2 (Android 16 TV, SDK 36) 스트리밍 스마트 디스플레이**로 활용하는 오픈소스 프로젝트입니다.

> **주의 (개인정보·제조사 바이너리 미포함)**: 이 저장소와 아래 방식 A·B의 배포본에는 개인 IP·계정·토큰·ADB 공개키·서명 개인키·순정 펌웨어 덤프·제조사 서명 바이너리(`fastboot.bin`, `BL31`, 무선 펌웨어)·서드파티 상용 APK가 일절 포함되어 있지 않습니다. 대신 **오픈소스 구성요소(Linux 6.12.96 · Mesa3D Panfrost · LineageOS 23.2 · 내장 TV 앱)와 파이썬·Rufus조차 필요 없는 독립 실행형 Rust 원클릭 실행파일(`.exe` / macOS `.app` / Linux 단일 바이너리)** 이 GitHub Releases에 제공되어, 더블클릭 **진짜 딸깍 한 번**으로 추출·합체·USB 직접 굽기·부팅까지 자동 진행됩니다.
>
> **예외 (USB 설치 묶음, v1.0.0 이후)**: [USB 설치 프로그램](hardware/usb-installer/README.md)의 설치 묶음은 위와 다릅니다. 납땜 없이 한 번에 설치되도록 `BL31`, 무선 펌웨어, Widevine, 스트리밍 앱 APK를 넣어 배포합니다. v1.1.0에서는 기존 부팅 이미지에 있던 개발용 ADB 공개키와 자동 등록 코드를 제거했습니다. 들어 있는 항목과 권리자는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있습니다.

## 순정 KT 기능 이식 현황

2026-12-29 기준, KT 기가지니 테이블TV 더 블랙의 로컬 기능 20개를 선정해 개발판과 비교했습니다. 실제 TV에서 핵심 동작을 확인한 경우에만 완료로 셌습니다. 진행률에는 부분 구현과 사전 점검도 반영했습니다. [순정 기능별 확인 결과와 계산 방법](docs/port-status/progress.md)

**실기 확인 12개**　부팅과 홈 진입, LCD와 밝기, 대기 시계, 기본 리모컨, 유선 LAN, Wi-Fi, 영상 재생, 내장 스피커와 음량, USB 음악 재생, 화질 조절, 시력 보호, QBS 음향 효과를 확인했습니다.

**미완료 8개**　가전 IR 제어, 외부 TV 영상·소리 출력, 본체 음성 호출, 물리 버튼, 상태 표시등, 블루투스 스피커 수신, 블루투스 주변기기 연결, 깊은 절전과 깨우기입니다. IR 송신 시험은 완료했고 가전의 실제 반응은 추가 확인 대상입니다.

가입형 IPTV와 KT 서버 기능은 평가에서 제외했습니다. TWRP와 코덱 확대 등은 아래 이식·확장 18건에서 별도로 관리합니다. 두 목록에 공통 항목이 있어 합산하지 않습니다.

**개발판 성능**　동일한 720p VP9 영상을 재생할 때 Codec2 CPU 시간은 2,130 → 1,500 ms로 **29.6% 감소**했고, 첫 화면은 150 ms 늦었습니다. C01과 C03을 각 1회 측정했습니다. [측정 조건과 그래프](docs/port-status/benchmarks.md)

<details>
<summary><strong>순정과 포팅판 비교 · v1.1.3 및 개발판 지원 범위</strong></summary>

## 어디까지 이식했나

| 구분 | KT 순정 | 현재 포팅 범위 |
| --- | --- | --- |
| 운영체제 | KT 1.0.2430 · Android 5.1.1 | LineageOS 23.2 · Android 16 TV |
| 커널·그래픽 | Linux 3.18.24 계열 · 제조사 드라이버 | ARM64 Linux 6.12.96-4k · Mesa Panfrost · 내장 FHD 화면 |
| 조작 | KT 홈과 전용 리모컨 | 홈패널, 천지인 한글 입력, 앱 숨김, LCD 시계, 미니패널·전체화면 전환 |
| 미디어 | 제조사 영상·음향 처리 | Android Codec2와 VDEC 연동, VDP 확대 출력, 내장 스테레오 스피커 |
| USB·네트워크 | 본체의 USB·유무선 장치 | FAT32·exFAT·NTFS 읽기, 영상·음악 재생, 유선 LAN 및 Wi-Fi 재연결 |

홈에서 리모컨 **확인**을 한 번 누르면 오른쪽 16:9 창에서 앱이 열립니다. 두 번 누르면 전체화면이 되고, 길게 누르면 바로가기 위치를 바꿀 수 있습니다. 본체 마이크 차단 버튼을 누르면 재부팅될 수 있어 조작에는 리모컨을 권장합니다.

### 공개 배포판과 개발판

| 구분 | 포함하거나 확인한 기능 |
| --- | --- |
| **v1.1.3 배포판** | 홈패널 0.74, 설정 2.5, 리모컨 1.29, W8 커널과 W6 Wi-Fi 서비스. HiPQ 화질 4종, 시력 보호 4단계, QBS 음향 7종, NTFS 읽기 전용 |
| **개발판 C01 · 2번 완료** | 기존 1080p60 가속에서 H.264·HEVC 8비트·VP8·VP9의 540p·720p 지원 입력으로 확대 |
| **개발판 C03 · 3번 완료** | **VP9 슈퍼프레임·세그멘테이션** 및 **H.264 Baseline·CAVLC·다중 슬라이스** 지원. 15개 시험에서 5,400장 전부 하드웨어에 제출, 5,397장 출력 |
| **개발판 홈·음향** | 가전 IR 메뉴에서 삼성 AX85 풍량 올림 명령 송신 완료 확인. QBS 저장 모드 조기 복원과 재부팅 후 적용 확인 |

AV1은 64비트 dav1d로 CPU에서 처리합니다. 3번의 완료 범위는 표에 적은 형식까지입니다. VP8 다중 파티션과 HEVC의 다른 변형은 별도 호환성 확인 대상으로 남겼습니다.

모바일 넷플릭스는 별도 설치한 앱에서 960×540 영상을 내장 FHD 화면에 확대해 재생했습니다. TV판과 원본 1080p 스트리밍은 지원 범위에서 제외합니다. 이후 개발기에서 시험용 Google 앱 등을 정리한 뒤에는 모바일판 프로필 진입까지 다시 확인했습니다. 현재 개발기에는 Play 스토어와 Google Play 서비스가 없습니다.

</details>

<details>
<summary><strong>실기 성능 비교 · 디코딩 그래프, Wi-Fi, QBS</strong></summary>

## 얼마나 달라졌나

같은 720p VP9 파일에서 **Codec2 CPU 시간이 29.6% 줄었습니다.** 첫 화면까지는 150 ms 더 걸렸습니다. 아래 수치는 개발 TV 한 대의 빌드별 비교입니다. KT 순정과 동일 조건에서 측정한 속도 자료는 없습니다.

| 측정 항목 | 이전 | 이후 | 조건과 해석 |
| --- | ---: | ---: | --- |
| VP9 디코더 CPU 시간 | 2,130 ms | **1,500 ms** | C01 → C03, 각 1회. 두 버전 모두 90장 출력 |
| 같은 VP9 첫 화면 | 486 ms | 636 ms | 150 ms 증가 |
| Wi-Fi 재연결 | 2.36초 | **1.34초** | 공유기 일시 거절 후 중앙값. W7 4회, W8 2회 |
| Wi-Fi 켜기 → IP 확보 | 1.57초 | 1.58초 | 전체 각 24회 중앙값. 두 버전 모두 24회 성공 |
| Wi-Fi 종료 시간 초과 | 2/24회 | **0/24회** | W7 → W8, 같은 2.4 GHz 공유기 |
| QBS 저장 모드 활성 확인 | 약 101.37초 | **1.411초** | 조기 복원 전후 각 1회. 전체 부팅 시간은 약 87초로 비슷함 |

![C01 하드웨어 디코딩 시 Codec2 CPU 시간 감소율](docs/port-status/decoder.svg)

C01에서 같은 움직임을 담은 6초 시험 영상으로 소프트웨어와 하드웨어 경로를 비교했습니다. **Codec2 프로세스의 누적 CPU 시간**이 코덱에 따라 540p60에서 23.7~67.7%, 720p60에서 34.5~76.2% 줄었습니다. 인코딩 조건이 달라 위의 동일 파일 비교와 구분합니다.

[측정 조건과 상세 표](docs/port-status/benchmarks.md) · [영상 시험 55건](docs/port-status/video.csv) · [무선 시험 48건](docs/port-status/wifi.csv)

</details>

<details>
<summary><strong>추가 검증이 필요한 기능 5개와 TWRP 진행 상황</strong></summary>

## 구현 후 확인이 더 필요한 기능

| 기능 | 확인한 범위 | 남은 실기 시험 |
| --- | --- | --- |
| HiPQ·QBS 동시 사용 | 화질 설정 유지와 QBS 활성화, 48 kHz 무음 6초 처리 | 내장 스피커 청감, 모드 전환 음량, 장시간 영상·음성 동기화 |
| HDMI 영상·CEC | 설정 메뉴, 출력 전환, 미연결 시 LCD 복귀 | 외부 TV 화면과 주사율, 전원 및 입력 전환 |
| “지니야” 호출과 AI 답변 | 합성 음성 인식 후 연결된 PC에서 답변 생성, 본체에서 음성 출력 | 내장 마이크를 통해 실제 목소리로 호출하고 질문하기 |
| 블루투스 리모컨 음성 | 음성 데이터 복원과 통신 모의 시험 | 내장 블루투스 인식, 페어링, 무선 수음 |
| USB·OTT 장시간 재생 | 실물 USB 영상·음악, 유튜브 반복 재생 | 영화 한 편 길이의 발열·끊김·음성 밀림, AC-3·E-AC-3·DTS 호환성 |

### TWRP 리커버리

TWRP 3.7.1_12 기반 v3 시험판은 QEMU에서 한국어 화면과 리모컨 방향키 입력을 확인했습니다. 별도 가상 저장장치에서 백업·복원과 시험 ZIP 설치 후 Android 홈 부팅까지 확인했습니다. **실제 TV에서 TWRP로 부팅하거나 복원한 기록은 없습니다.** 보드용 시험판의 쓰기 기능은 잠겨 있습니다.

</details>

<details>
<summary><strong>이식·확장 18건 · 예상 난이도가 낮은 순서</strong></summary>

## 남은 이식·확장 18건

쉬운 순으로 정리했습니다. **순위**는 현재 예상 난이도이고 **번호**는 기존 작업표에서 쓰던 번호입니다. 완료한 2번과 3번은 제외했습니다. 위 다섯 가지 추가 시험은 중복 집계하지 않습니다.

커널과 영상 처리는 HiSilicon SDK와 공개 BSP에서 같은 칩의 예제를 대조할 수 있습니다. CT1105-SB 동일 기판의 회로도는 확보하지 못했습니다. 전원이나 통신선을 직접 확인해야 하는 버튼·LED·마이크의 난이도를 높게 잡았습니다. Poplar 보드 회로도는 참고용입니다.

| 순위 | 번호 | 남은 작업 | 난이도 | 완료 조건 |
| ---: | ---: | --- | --- | --- |
| 1 | 1 | AV1 소프트웨어 최적화 | 비교적 쉬움 | 첫 화면 지연과 장시간 프레임 드롭 개선 |
| 2 | 14 | HDMI 오디오 | 보통 | PCM 송출, 외부 TV 동기화와 분리 후 스피커 복귀 |
| 3 | 4 | JPEG·PNG 가속 | 보통 | Android에서 가속기 사용과 화질·속도 대조 |
| 4 | 7 | VDEC → VDP 직접 출력 | 어려움 | 일반 앱에서 버퍼 회수, 자막 합성과 탐색 확인 |
| 5 | 5 | MPEG-1·2·4 Part 2 / H.263 가속 | 어려움 | 형식별 하드웨어 디코딩·탐색·오류 복구 |
| 6 | 6 | HEVC Main10 | 어려움 | 10비트 가속 및 출력 정밀도 검증 |
| 7 | 8 | 4K 하드웨어 디코딩 | 어려움 | 4K 입력을 디코딩해 내장 FHD로 축소 출력 |
| 8 | 9 | 다중 영상·PIP | 어려움 | 두 스트림의 동시 가속과 화면 합성 |
| 9 | 10 | VC-1·VP6·AVS/AVS+·MVC·RV·DivX 3 | 매우 어려움 | 규격별 디코딩·오류 복구와 호환성 시험 |
| 10 | 11 | 후면 버튼 3개 | 매우 어려움 | 화면 전환·마이크 차단·블루투스 키 입력과 재부팅 원인 확인 |
| 11 | 20 | TWRP 리커버리 | 매우 어려움 | 실기 부팅·LCD·리모컨·저장장치 인식과 백업·복원 |
| 12 | 15 | 내장 블루투스 | 매우 어려움 | 모듈 전원·리셋 확인 및 반복 페어링 |
| 13 | 13 | 전면 LED 바·상태등 | 매우 어려움 | 버튼과 공유하는 통신선 복구 및 실제 점등 |
| 14 | 12 | 상단 전원·볼륨 버튼 3개 | 매우 어려움 | 전원·풀업 회로와 실제 누름·해제 확인 |
| 15 | 16 | 내장 마이크 | 최상 | 실제 목소리 수음, 호출·차단·복귀 확인 |
| 16 | 17 | CPU·GPU DVFS / AVS | 최상 | CPU·GPU 전압 제어와 부하·온도별 안정성 확인 |
| 17 | 18 | 깊은 절전과 깨우기 | 최상 | 실제 절전 진입 및 정상 복귀 미확인 |
| 18 | 19 | TrustedCore 연동 | 최상 | 정상 기동 및 커널·사용자 서비스 연동 확인 |

</details>

<details>
<summary><strong>KT 사용 설명서와 SDK·BSP 자료</strong></summary>

## 참고 자료

- [KT 제품 소개](https://gigagenie.kt.com/tatv/main.do) · [KT 사용 설명서](https://gigagenie.kt.com/storage/upload/contract/KT_TABLE_TV.pdf#page=18)
- [기존 설치 및 빌드 안내](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.3/README.md) · [USB 매뉴얼](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.3/docs/USB_INSTALL_KO.md) · [외부 구성 요소 및 권리 고지](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.3/THIRD_PARTY_NOTICES.md)
- HiSilicon SDK 비교 자료　[SPC041](https://github.com/QGB/hi3796mv100) · [SPC060](https://github.com/JasonFreeLab/HiSTBLinuxV100R005C00SPC060) · [SPC070 명칭 저장소](https://github.com/wangyunlin545259389/HiSTBLinuxV100R005C00SPC070)
- 커뮤니티 BSP　[Linux 6.12.y](https://github.com/HiSilicon-Development/linux-6.12.y) · [Linux 6.18.y](https://github.com/HiSilicon-Development/linux-6.18.y)

이 프로젝트는 KT와 무관한 개인 개발 프로젝트입니다. KT 가입형 방송과 전용 서버 서비스는 이식 범위에 포함하지 않습니다.

</details>

---

## 세 가지 방식 안내

| 방식 | 본체 분해 | 내장 저장소 | 결과 |
| --- | --- | --- | --- |
| **USB 설치 (v1.1.3)** | 필요 없음 | 순정을 지우고 설치 | LineageOS 23.2로 전원만 넣으면 켜짐 |
| 방식 A · Live-USB (v0.33) | UART 납땜 필요 | 쓰지 않음 | UART로 부팅시킨 Live-USB에서 LineageOS (USB를 빼면 순정) |
| 방식 B · 순정 홈 패널 | 필요 없음 | 순정 그대로 | 순정 Android 5.1.1 위에 홈 패널 앱 |

### USB 설치 · 내장 저장소에 LineageOS 23.2 설치 또는 업데이트

[릴리스 v1.1.3](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.3)에서 `CT1105-SB-USB-Installer-v1.1.3.zip`(약 820 MB)을 받아 FAT32(MBR) USB 맨 위에 압축을 풉니다. 분해나 납땜 없이 설치합니다.

- **KT 순정 TV**는 [매뉴얼 3단계](docs/USB_INSTALL_KO.md)에서 시작합니다. v1.0.1과 같은 `SmartFactory.apk`를 사용합니다. **③ 설치 준비 후에는 순정으로 켜지지 않습니다.** 설치가 끝날 때까지 USB가 필요합니다.
- **이미 이 LineageOS를 쓰는 TV**는 [4단계](docs/USB_INSTALL_KO.md)로 건너뜁니다. **설정 유지하고 설치**도 모든 데이터의 보존을 보장하지 않습니다. **초기화하고 설치**는 계정·앱·설정을 지웁니다.
- 설치 완료 안내가 나오면 USB를 뽑고 재부팅합니다. **홈 화면이 뜨면 앱 설치가 끝날 때까지 기다리세요. Wi-Fi 업데이트 준비를 위해 3분 정도 더 기다린 뒤 TV를 직접 한 번 더 다시 시작하세요.** 첫 부팅에서 준비한 W6 Wi-Fi 서비스와 오른쪽 앱 창 설정이 다음 부팅부터 적용됩니다. 자동으로 재시작하지 않습니다.

기본 설정에서 첫 리모컨 페어링 안내를 건너뜁니다. 내장 블루투스 컨트롤러는 시험 기기에서 감지되지 않았습니다. 본체 키 대신 리모컨을 사용하세요. **본체 음성인식 키를 누르면 TV가 재부팅될 수 있습니다.**

[설치 문제 해결](docs/USB_INSTALL_KO.md#문제가-생겼을-때) · [파일 형식과 빌드](hardware/usb-installer/README.md)

### 방식 A · 무플래싱(`0 B` 내장 쓰기) `UART0` 납땜 & LineageOS 23.2 (Android 16 TV) Live-USB (`v0.33` 파이썬·Rufus 불필요 진짜 딸깍 1파일 지원)
내장 플래시(`SPI NOR`, `eMMC`, `OTP`)에 **단 1바이트도 쓰지 않고**, 메인보드 `3.3V UART0` 4핀 포트(`Pin 1 GND`, `Pin 2 RX`, `Pin 3 TX`, `Pin 4 3.3V 미연결`)와 외장 USB 메모리만으로 **64비트 Linux 6.12.96 + LineageOS 23.2 (Android 16 TV)** 를 구동합니다 (USB를 빼고 전원을 켜면 즉시 100% 순정 OS로 복귀).

- **한 줄로 실행하기 (내려받기 · SHA-256 확인 · 실행까지 자동, 항상 최신 릴리스 사용)**:

  ```sh
  # macOS · Linux(x86_64) 터미널
  curl -fsSL https://github.com/dasjjl-svg/KT_TABLE_TV/releases/latest/download/KT-TableTV.sh | sh
  ```

  ```powershell
  # Windows 10/11 PowerShell
  irm https://github.com/dasjjl-svg/KT_TABLE_TV/releases/latest/download/KT-TableTV.ps1 | iex
  ```

  실행기는 원클릭 실행파일을 사용자 폴더의 `KT_TableTV_Data/bin/`에 받아 SHA-256을 대조한 뒤 실행하기만 합니다. USB에 쓰기 전에는 실행파일이 대상 디스크를 보여 주고 확인을 받습니다. 스크립트를 먼저 읽어 보려면 [`KT-TableTV.sh`](KT-TableTV.sh) · [`KT-TableTV.ps1`](KT-TableTV.ps1)을 확인하세요.
- **파이썬 · Git · WSL2 · Rufus 설치조차 필요 없는 직접 내려받는 올인원 단독 실행파일 (다운로드 후 더블클릭 한 번으로 끝!)**:
  - **Windows 10/11 (64비트)**: [**`KT-TableTV-OneClick-Windows-x64.exe` 바로 다운로드**](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v0.33-liveusb/KT-TableTV-OneClick-Windows-x64.exe) *(더블클릭 후 `Enter` 한 번이면 추출 → 합체 → Windows 물리 USB 직접 굽기(Rufus 불필요!) → 콜드부팅까지 한 창에서 연속 자동 진행)*
  - **macOS (Apple Silicon & Intel 공용)**: [**`KT-TableTV-OneClick-macOS-universal.zip` 바로 다운로드**](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v0.33-liveusb/KT-TableTV-OneClick-macOS-universal.zip) *(압축 해제 후 `KT-TableTV-OneClick.app` 또는 `KT-TableTV-OneClick.command` 더블클릭)*
  - **Linux (x86_64 정적 바이너리)**: [**`KT-TableTV-OneClick-Linux-x64.tar.gz` 바로 다운로드**](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v0.33-liveusb/KT-TableTV-OneClick-Linux-x64.tar.gz) *(압축 해제 후 `KT-TableTV-OneClick-Linux-x64` 더블클릭 또는 `./KT-TableTV-OneClick-Linux-x64`)*
  - *(저장소 ZIP을 내려받은 경우에도 루트의 `KT-TableTV-OneClick.bat` / `KT-TableTV-OneClick.command` / `KT-TableTV-OneClick.sh`만 실행하면 파이썬 없이 자동 실행됩니다.)*
- **처음부터 끝까지 따라 하기**: **[`docs/UART_AND_LIVEUSB_INSTALL_GUIDE_KO.md` — `UART0` 납땜부터 파이썬 불필요 진짜 딸깍 1번 LineageOS 23.2 Live-USB 구동까지 완전 가이드](docs/UART_AND_LIVEUSB_INSTALL_GUIDE_KO.md)**
- **이전 버전의 실기 검증 기록 (`v0.33`)**:
  - **1080p 하드웨어 GPU & 미디어**: `Mesa3D 25.3 Panfrost` (`Mali-T720 MP3` GLES 3.0) + 네이티브 `Hi3798CV200 VDP` Atomic KMS(`G0 1920×1080@60Hz` 무복사 플립, 비블로킹 VBlank 파이프라이닝 `HWC3 v2`) + 4코어 Direct-`NV12` Vendor `Codec2` HAL + 32비트 `Widevine L3` / `ClearKey` DRM으로 **유튜브 · 라프텔 · 치지직 · SOOP · 유튜브 뮤직 · 웹 브라우저** 무왜곡 재생
  - **고속 부팅 & 저전력 대기**: USB 2.0 `480 Mbps` High-Speed InnoPHY 보정(`1분대` 부팅), `768 MiB` LZ4 `zram`, 대기 화면 진입 시 `CPU 400~800 MHz / GPU 200 MHz` 저전력 자동 전환, 순정 대비 가용 RAM `+111.1 MiB` 확장(`2,004,132 kB`)
  - **입출력·사운드·네트워크·한글 키패드**: 11.6인치 FHD 비터치 액정(`RTD2313E` 백라이트 제어) + 하만카돈(Harman/Kardon) 전면 스테레오 스피커(`AIAO`), 순정 KT 적외선(IR) 리모컨 62키 + **천지인(`3×4`) 리모컨 한글 입력기(`RemoteHangulIME`)**, 외장 USB 키보드·마우스/블루투스 입력·오디오 지원, 기가비트 유선랜(`eth0`), 듀얼밴드 Wi-Fi(`QCA6174A`), 미지원 항목을 모두 정리한 TV 설정(`TvSettingsDietOverlay v1.4`), `HomePanelTV v0.31` Home Assistant 대시보드 연동

```mermaid
flowchart LR
    HOST["호스트 PC (Windows / macOS / Linux)<br/>KT-TableTV-OneClick (단독 실행파일)"] -->|"3.3V UART0 115200 8N1<br/>Pin 1 GND · Pin 2 RX · Pin 3 TX"| UBOOT["순정 Fastboot (RAM 전용)<br/>VDP 1080p + USB2 480Mbps + mmc@9830000 비활성"]
    UBOOT -->|"Live-USB CT1105BOOT<br/>recovery-panfrost.img"| KERNEL["Linux 6.12.96 (ARM64)<br/>hisi-vdp KMS · Panfrost · AIAO · IR"]
    KERNEL --> ANDROID["LineageOS 23.2 / Android 16 TV<br/>HomePanelTV v0.33 · 스트리밍 · Home Assistant"]
```

### 방식 B · 무분해 순정 Android 5.1.1 홈 패널 + Home Assistant 서버
본체 분해 없이 순정 Android 5.1.1 환경에서 **macOS · Linux · Windows(WSL2) + Home Assistant** 리모컨 조작용 스마트홈 대시보드로 사용하는 방식입니다.

| 서버 환경 | 실행 방식 | 안내 |
| --- | --- | --- |
| macOS · Intel / Apple Silicon | `.command` 도우미 (`Setup.command`, `Start.command`) | [Mac 설치](docs/INSTALL_KO.md) |
| Linux · Ubuntu x86_64 | `.sh` 도우미, 선택적 systemd 사용자 서비스 | [Linux 설치](docs/LINUX_KO.md) |
| Windows 11 x64 · WSL2 Ubuntu x86_64 | WSL 미러 네트워크 + PowerShell 도우미(`Home-Panel.ps1`) | [Windows 설치](docs/WINDOWS_KO.md) |

- Home Assistant 계정 연결, 두 개의 방 온도·습도·CO₂·환경 이력, 서울 기본 네이버 날씨/HA 시간별 예보, 에어컨 장면 제어, 세탁기 상태·완료 알림, 검은 시계 대기 화면, 리모컨 `9999`/웹/HA 원격 복귀 및 서명 검증 원격 업데이트를 지원합니다 (LineageOS 23.2의 `HomePanelTV`도 동일한 패널 서버와 연동됩니다).

---

## 문서 목차

| 문서 | 내용 |
| --- | --- |
| **[USB 설치 매뉴얼](docs/USB_INSTALL_KO.md)** | **분해·납땜 없이 USB 하나로 순정 CT1105-SB에 LineageOS 23.2 설치: USB 만들기, 순정에서 시작, 설치, 첫 부팅, 문제 해결** |
| [USB 설치 프로그램 내부](hardware/usb-installer/README.md) | 부팅 설정을 옮기는 방식, 설치 파일·묶음 형식, 빌드 방법 |
| **[UART0 납땜 & LineageOS 23.2 Live-USB 완전 가이드](docs/UART_AND_LIVEUSB_INSTALL_GUIDE_KO.md)** | **`3.3V UART0` 4핀 납땜 핀맵·절연 안전 수칙, 순정 입력 추출, Android 16 TV Live-USB 빌드·플래싱·콜드부팅** |
| [CT110X 파티션 구조 & 순정 입력 추출 가이드](docs/CT110X_PARTITION_AND_PORTING_GUIDE_KO.md) | `CT1100`~`CT1105_SB` 듀얼 슬롯(`bootid`) 구조 및 `extract_stock_inputs.py` 사용법 |
| [v7 네이티브 VDP KMS & Codec2 아키텍처](docs/V7_NATIVE_VDP_KMS_AND_CODEC2_KO.md) | `Hi3798CV200 VDP` KMS, `minigbm`/`HWC3`, 4코어 Direct-`NV12` `Codec2` 설계 |
| [v6 Panfrost GPU · 오디오 · IR 리모컨 · 온도/DVFS](docs/V6_GPU_AUDIO_INPUT_LIGHTS_THERMAL_KO.md) | `Mesa3D 25.3 Panfrost`, `AIAO` 오디오 HAL, `RTD2313E` 백라이트 제어, IR 키레이아웃 |
| [v5 PCIe Wi-Fi · I2C 클럭 보정](docs/V5_WIFI_I2C_PANFROST_INTEGRATION_KO.md) | `QCA6174A` `ath10k_pci` + Android 16 `IWifi`/`ISupplicant`, `CRG27` I2C 클럭 복원 |
| [v4 블루투스 AIDL HAL & 고속 부팅(`bootopt-v3`)](docs/BLUETOOTH_AND_V4_INTEGRATION_KO.md) | `IBluetoothHci` AIDL HAL 및 [`BOOTOPT_V3_FINDINGS_KO.md`](docs/BOOTOPT_V3_FINDINGS_KO.md) (`480 Mbps` 부팅 벤치마크) |
| [Mac·공통 홈 패널 서버 설치](docs/INSTALL_KO.md) | 순정 Android 5.1.1 앱 빌드·USB 설치 및 패널 서버 구성 ([Linux](docs/LINUX_KO.md) · [Windows WSL2](docs/WINDOWS_KO.md)) |
| [Home Assistant 연결](docs/HOME_ASSISTANT_KO.md) | HA 설치, SmartThings·Tuya·Sonoff·LG ThinQ 통합 및 방·센서 지정 |
| [업데이트와 문제 해결](docs/OPERATIONS_KO.md) | 서버 실행 상태, 원격 업데이트, 기본 홈 복원, 복구 |
| [개인정보와 재배포](docs/PRIVACY_KO.md) | 공개 금지 파일 목록 및 `scripts/privacy-audit.py` 자동 검사 방법 |
| [외부 구성요소 및 라이선스](THIRD_PARTY_NOTICES.md) | 외부 오픈소스 구성요소 출처 및 라이선스 고지 |

---

## 검증 및 개인정보 감사

배포 전 아래 명령으로 개인정보·사설 IP·로컬 경로·바이너리 유출 차단 감사와 전체 단위 테스트를 실행할 수 있습니다:

```bash
python3 -B scripts/privacy-audit.py . --ignore-git
npm --prefix panel test
python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s hardware/tests
python3 -B -m unittest discover -s hardware/lineage-port/tools -p "test_*.py"
```

저장소 내 자체 작성 코드 및 스크립트는 [MIT 라이선스](LICENSE)를 따르며, Linux 커널 드라이버(`GPL-2.0`) 및 AOSP 파생 구성 파일(`Apache-2.0`)은 각 파일 헤더의 라이선스를 따릅니다. KT·가온미디어·Home Assistant의 공식 제품 또는 공식 지원 도구가 아닙니다.
