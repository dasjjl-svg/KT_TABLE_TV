# KT_TABLE_TV · CT1105-SB 및 CT1105-LW용 LineageOS 23.2 (Android 16 TV)

[v1.1.6 변경 사항](#v116-변경-사항) · [USB 설치 및 업데이트](#usb-설치-및-업데이트) · [실제 TV 화면](#실제-tv-화면) · [순정 기능 20개 집계](docs/port-status/progress.md) · [성능 비교](docs/port-status/benchmarks.md)

| 순정 기능 이식 완료율 | 개발 진행률 추정 | 남은 순정 기능 |
| --- | --- | --- |
| **60%** · 12 / 20개 | **78.75%** · 1,575 / 2,000점 | **8개** · [반응 확인 대기 1개, 부분 검증 5개, 사전 점검 2개](#순정-kt-기능-이식-현황) |

2026-12-31 기준 CT1105-SB 개발기에서 확인한 누적 결과입니다. 후면 LED 제어와 타이머 복귀를 부분 검증에 반영해 진행률이 **2.5%p** 올랐습니다. [기능별 점수와 검증 근거](docs/port-status/progress.md)

> **[USB 딸깍툴 v1.1.6](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.6)** · [설치 매뉴얼](docs/USB_INSTALL_KO.md) · [1.1.4·1.1.5에서 업데이트](docs/TV_UPDATE_1.1.6_KO.md) · [커널 변경 소스](hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/README.md)
>
> [Windows x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.6/KT-TableTV-OneClick-Windows-x64.exe) · [macOS Intel·Apple Silicon](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.6/KT-TableTV-OneClick-macOS.zip) · [Linux x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.6/KT-TableTV-OneClick-Linux-x64) · [Linux ARM64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.6/KT-TableTV-OneClick-Linux-arm64) · [설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.6/CT1105-SB-LW-USB-Installer-v1.1.6.zip)
>
> **v1.1.1의 설치 파일과 기존에 만든 v1.1.1 USB는 사용하지 마세요.** KT 로고 뒤 내장 화면이 검게 남을 수 있어 v1.1.2부터 LCD 타이밍 강제 변경 코드를 제거했습니다.
>
> **기기 라벨에서 CT1105-SB 또는 CT1105-LW를 확인하세요.** 순정에서 설치하면 계정·앱·설정이 모두 지워집니다. 순정 복구에는 본체를 열고 UART를 연결해야 합니다. 기존 LineageOS에서도 업데이트 전 중요한 데이터를 따로 백업하세요.
>
> **1.1.4·1.1.5에서 업데이트할 때는 빈 USB에 1.1.6 전체를 준비하고 ‘설정 유지하고 설치’를 선택하세요.** 선택지가 없으면 취소하세요. 사용자 데이터 영역을 유지해도 빠진 시스템 앱의 설정은 쓸 수 없습니다. **최종 USB의 실기 설치와 LW 실기 부팅은 미검증입니다.**

KT 기가지니 테이블TV **CT1105-SB와 CT1105-LW**에 64비트 LineageOS 23.2를 이식하는 프로젝트입니다. 내장 11.6인치 FHD 화면과 하만카돈 스피커, 기존 리모컨으로 스트리밍 앱과 USB 미디어를 이용할 수 있습니다. 홈패널은 Home Assistant와 연결할 수 있습니다.

**기기 사양**　HiSilicon Hi3798CV200 · RAM 2 GB · eMMC 8 GB

## v1.1.6 변경 사항

**내장 시스템을 6개 논리 파티션으로 분리하고 UI9 앱 6개를 통합했습니다.** 기존 19개 물리 파티션과 사용자 데이터 영역의 크기는 그대로입니다. USB 설치기는 새 부팅 이미지와 시스템을 한 묶음으로 확인합니다.

| 변경 | 1.1.6에 들어간 내용 |
| --- | --- |
| 저장 구조 | p15 안에 압축 F2FS 2개와 ext4 4개를 두고 평상시 모두 읽기 전용으로 마운트합니다. [구성 및 용량](docs/TV_UPDATE_1.1.6_KO.md#저장-구조) |
| 화면과 조작 | 홈 0.80과 음성 1.11의 하단 팝업, 리모컨 1.32의 음량 키 반복과 작은 창 확대, 키보드 0.16, 브라우저 0.14, 설정 2.8 |
| 커널 | `#51x1-lp6-cpu26ro`에 F2FS 지원 추가. CPU 전압 쓰기와 깊은 절전은 잠그고, 보호 조건이 맞을 때 600 MHz 하한과 10 ms 간격을 적용합니다. |
| 업데이트 | **1.1.4와 1.1.5에서 바로 업데이트**하는 경로를 제공합니다. 설정 유지 모드에서는 p19를 포맷하지 않습니다. USB 일반 백업은 유지하며 TWRP는 포함하지 않습니다. |

**업데이트 전 주의**　기존 6분할 구성대로 시스템 앱 18개와 오버레이 2개를 제외했습니다. TV 채널 목록, 설정 검색, 연락처와 백업을 사용하는 앱에는 제약이 생길 수 있습니다. [제외 목록](hardware/usb-installer/roles/removed-apps.json) · [설치 및 검증 범위](docs/TV_UPDATE_1.1.6_KO.md)

| 리모컨 키보드 | 설정 메뉴 |
| --- | --- |
| ![UI9 키보드 포커스](docs/port-status/images/ui9-keyboard.png) | ![UI9 시스템 설정](docs/port-status/images/ui9-settings.png) |

CT1105-SB 개발기에 UI9 앱을 적용했을 때의 화면입니다. 1.1.6 통합판은 QEMU에서 6개 영역을 읽기 전용으로 마운트하고 파일 해시 4,794개를 대조했습니다. 아래의 CPU 측정값은 이전 개발 커널에서 얻은 값입니다.

## v1.1.5 변경 사항

| 항목 | v1.1.4 | v1.1.5 |
| --- | --- | --- |
| 지원 모델 | CT1105-SB | **CT1105-SB · CT1105-LW** 공통 설치 파일 |
| USB 준비 | 설치 ZIP을 직접 풀어 복사 | Windows·macOS·Linux 딸깍툴이 다운로드부터 복사 후 **11개 파일 재검증**까지 수행. 수동 설치도 가능 |
| 설치 후 커널 | `#35-lcd-c03-qbs7-r7` | [`#51x1-ir4-lk3-cpu26ro`](docs/TV_UPDATE_1.1.5_KO.md#커널-구조와-통합-범위) |
| CPU 자동 클럭 | 400~1,596 MHz · 5 ms | 보호 조건 통과 시 **600~1,596 MHz · 10 ms** |
| CPU 보호 | 기본 온도 감시 | 클럭 전환 직전·직후에 온도 센서 값을 다시 읽고, 판독이 불안정하면 상승을 보류하거나 전환 결과를 재확인 |

10 ms는 `schedutil`이 주파수 변경을 요청하는 최소 간격입니다. 부팅 후 커널과 전압 잠금, 온도 상태를 확인한 뒤 새 설정을 적용합니다. CPU 전압 쓰기와 깊은 절전은 계속 차단합니다. C01·C03 영상 가속, HiPQ 화질, QBS fix7 음향과 W6 Wi-Fi는 유지합니다.

### 커널 구조와 드라이버 변경

**v1.1.5에서 Linux 6.12.96-4k 기반의 커널 Image는 194 KiB 커졌고, 물리 파티션 19개의 배치와 부팅 설정은 그대로입니다.** 부팅 파일은 기존 p8에 32 MiB로 설치합니다. p15는 800 MiB EROFS 시스템 영역이고 p19는 사용자 데이터 영역입니다.

| 영역 | v1.1.5에 포함한 변경 | 확인 범위 |
| --- | --- | --- |
| 전원 관리 · USB | Linux 대기 모드(s2idle)에서 USB 컨트롤러 클럭을 유지하고 복귀 순서를 보완 | SB 개발 커널 `#42`에서 복귀 후 두 허브 모두 **480 Mbps** 유지. 깊은 절전은 차단 |
| Wi-Fi | QCA6174의 PCIe 복귀와 송신 완료 처리를 보완하고 연결 직후 12초간 절전 전환을 지연 | `#51x1` 개발기에서 송신 대기 시간 초과가 남아 복귀 안정성은 검증 중 |
| IR · 후면 키 · LED | IR 수신기 상태 재확인, 후면 키 입력 처리, 적색·녹색 상태 LED 장치 등록 | `#50x1`에서 **5.193초 뒤 타이머 복귀** 확인. 실물 리모컨 깨우기와 최종 USB의 키·LED 동작은 미검증 |
| JPEG · PNG | C06 하드웨어 디코더 드라이버를 커널에 내장 | 배포용 Android 이미지에는 기존 라이브러리를 유지. 앱 전반의 가속 효과는 미검증 |
| 부팅 인증서 | X.509 인증서 목록의 끝에서 정렬용 3바이트를 제외 | 인증서 내용은 동일. `#46x1` 개발기에서 부팅 경고 **1건 → 0건** |

v1.1.5는 단일 EROFS와 홈패널 0.77을 사용했습니다. v1.1.6부터 6개 논리 파티션과 UI9를 적용합니다.

[부팅 이미지 구조와 드라이버별 변경 내역](docs/TV_UPDATE_1.1.5_KO.md#커널-구조와-통합-범위) · [커널 소스와 패치 적용 순서](hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/README.md)

### CT1105-SB 실측 · CPU26

**13분 동안 클럭을 32,751회 전환했고, 휴식 구간 10번 모두 600 MHz로 돌아왔습니다.** 온도 센서 값이 한 눈금 달랐던 5건은 모두 클럭을 낮추는 과정에서 발생했고 재검사로 복구됐습니다.

| 측정 항목 | 13분 혼합 부하 시험 결과 |
| --- | --- |
| 클럭 전환 | 상승 16,383회 · 하강 16,368회 · 보호 보류 **0회** |
| 온도 센서 | 평균 **60.36°C** · 최고 **65.84°C** · 마지막 1분 평균 **57.73°C** |
| 클럭 체류 시간 비율 | 400 MHz **0%** · 600 MHz **38.38%** · 1,596 MHz **59.67%** |

[![CT1105-SB CPU26의 13분 온도와 부하 변화, 클럭 전환 시 온도 센서 재검사 시점](docs/port-status/images/cpu26-temperature.png)](docs/port-status/images/cpu26-temperature.png)

그래프 아래쪽의 CPU25 두 줄은 이전 개발 커널의 시험 기록입니다. **13분 시험 밖에서는** CPU26 부팅 중 한 번, 추가 대기 22초 시점에 한 번 보호 보류가 발생했습니다. 두 건 모두 복구됐으며 추가 대기 시험은 22초에 중단했습니다. 물리 전압과 소비 전력은 측정하지 않았습니다.

[측정 조건과 결과](docs/port-status/benchmarks.md#cpu26-자동-클럭과-온도) · [표본 3,121개 CSV](docs/port-status/cpu26.csv) · [업데이트 검증 내역](docs/TV_UPDATE_1.1.5_KO.md)

## 실제 TV 화면

홈패널 왼쪽에는 집 안의 온도와 습도, 공기질이 표시됩니다. 오른쪽에는 리모컨으로 선택한 앱이 열립니다. 아래 화면을 누르면 CT1105-SB에서 캡처한 **1920×1080 원본**을 볼 수 있습니다.

<table>
  <tr>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/home.png"><img src="docs/port-status/images/home.png" alt="홈패널 홈 화면" width="100%"></a><br><strong>홈패널 홈 화면</strong></td>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/apps.png"><img src="docs/port-status/images/apps.png" alt="전체 앱 목록" width="100%"></a><br><strong>전체 앱 목록</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/netflix.png"><img src="docs/port-status/images/netflix.png" alt="넷플릭스 웹 로그인" width="100%"></a><br><strong>넷플릭스 웹 로그인</strong></td>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/browser.png"><img src="docs/port-status/images/browser.png" alt="인터넷 브라우저" width="100%"></a><br><strong>인터넷 브라우저</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/chzzk.png"><img src="docs/port-status/images/chzzk.png" alt="치지직 홈" width="100%"></a><br><strong>치지직 홈</strong></td>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/soop.png"><img src="docs/port-status/images/soop.png" alt="SOOP 홈" width="100%"></a><br><strong>SOOP 홈</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/video.png"><img src="docs/port-status/images/video.png" alt="USB 동영상 재생" width="100%"></a><br><strong>USB 동영상 재생</strong></td>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/music.png"><img src="docs/port-status/images/music.png" alt="USB 음악 재생" width="100%"></a><br><strong>USB 음악 재생</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/picture.png"><img src="docs/port-status/images/picture.png" alt="HiPQ 화질 모드" width="100%"></a><br><strong>HiPQ 화질 모드</strong></td>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/eye.png"><img src="docs/port-status/images/eye.png" alt="시력 보호 단계" width="100%"></a><br><strong>시력 보호 단계</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/sound.png"><img src="docs/port-status/images/sound.png" alt="QBS 음향 모드" width="100%"></a><br><strong>QBS 음향 모드</strong></td>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/hdmi.png"><img src="docs/port-status/images/hdmi.png" alt="HDMI 출력 설정" width="100%"></a><br><strong>HDMI 출력 설정</strong></td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/ir.png"><img src="docs/port-status/images/ir.png" alt="가전 IR 리모컨" width="100%"></a><br><strong>가전 IR 리모컨</strong></td>
    <td width="50%" align="center" valign="top"><a href="docs/port-status/images/keyboard.png"><img src="docs/port-status/images/keyboard.png" alt="리모컨 한글 입력" width="100%"></a><br><strong>리모컨 한글 입력</strong></td>
  </tr>
</table>

개발 단계별로 캡처해 앱 구성과 메뉴가 다를 수 있습니다. 넷플릭스 사진은 초기 웹 로그인 화면입니다. 모바일 앱의 재생 결과는 아래 지원 범위에 정리했습니다. USB는 시험용 영상과 음원으로 재생했고, HDMI 사진은 내장 LCD에서 연 설정 메뉴입니다.

## 순정 KT 기능 이식 현황

CT1105-SB 개발기에서 순정 기능 20개 중 **12개**의 핵심 동작을 확인했습니다. 같은 기능을 여러 빌드에서 확인해도 한 번만 셌습니다. [v1.1.6 설치 시험 범위](docs/TV_UPDATE_1.1.6_KO.md#커널과-검증)는 별도로 정리했습니다.

**실기 확인 12개**　부팅과 홈 진입, LCD와 밝기, 대기 시계, 기본 리모컨, 유선 LAN, Wi-Fi, 영상 재생, 내장 스피커와 음량, USB 음악 재생, 화질 조절, 시력 보호, QBS 음향 효과입니다.

**남은 순정 기능 8개**

| 검증 단계 | 기능 수 | 남은 확인 사항 |
| --- | ---: | --- |
| 상대 기기 반응 확인 대기 | 1 | 가전 IR 명령 송신 후 공기청정기의 풍량 변화 |
| 부분 검증 | 5 | 외부 TV 영상·소리 출력, 내장 마이크 음성 호출, 물리 버튼 6개, 상태 표시등의 실제 점등, 깊은 절전 진입과 깨우기 |
| 사전 점검 | 2 | 블루투스로 휴대폰 음악 받기, 블루투스 주변기기 연결 |

[기능별 확인 결과와 계산 방법](docs/port-status/progress.md) · [20개 항목 CSV](docs/port-status/features.csv)

가입형 IPTV와 KT 서버 기능은 평가에서 제외했습니다. TWRP와 코덱 확대 등은 아래 이식·확장 18건에서 별도로 관리합니다. 두 목록에 공통 항목이 있어 합산하지 않습니다.

**실기 성능 (`v1.1.4` 반영)**　720p VP9 슈퍼프레임 영상의 소프트웨어 폴백을 해소해 Codec2 CPU 시간이 2,130 → **1,520 ms(28.6% 감소, 1차 1,500 ms · 29.6% 감소)** 로 줄었고, **1080p60 변종 스트림(VP9 슈퍼프레임·세그멘테이션, H.264 CAVLC·다중 슬라이스, VP8 다중 파티션)에서는 동일 파일 소프트웨어 디코딩 대비 Codec2 CPU 시간이 43.8~74.9% 감소**했습니다. [측정 조건과 그래프](docs/port-status/benchmarks.md)

<details>
<summary><strong>순정과 포팅판 비교 · v1.1.6 및 개발판 지원 범위</strong></summary>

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
| **v1.1.6 배포판** | 6개 논리 파티션, UI9, 설정 유지 업데이트. [확인 범위](docs/TV_UPDATE_1.1.6_KO.md) |
| **v1.1.5 배포판** | SB·LW 공통 USB, 설정 유지 업데이트, CPU26 전압 잠금과 온도 재판독, 600 MHz·10 ms 자동 적용. [검증 내역](docs/TV_UPDATE_1.1.5_KO.md) |
| **v1.1.4 배포판 (통합)** | 홈패널 **0.77**, 설정 **2.7**(우측 실시간 미리보기·가전 IR 메뉴), 리모컨 **1.30**(투명 상단바), `#35-lcd-c03-qbs7-r7` 커널과 W6 Wi-Fi. HiPQ 화질 4종, 시력 보호 4단계, QBS fix7 음향 7종(부팅 1.4초 조기 복원), R6·R7 화면·디코더 복구, NTFS 읽기 전용 |
| **C01 · 2번 완료 (`v1.1.4` 포함)** | 기존 1080p60 단일 가속에서 H.264·HEVC 8비트(CTB 16/32/64)·VP8·VP9의 **480p·540p·720p·1080p** 다중 해상도 하드웨어 가속으로 확대 |
| **C03 · 3번 완료 (`v1.1.4` 포함)** | **VP9 슈퍼프레임·Alt-Ref·`show_existing`·세그멘테이션·`frame_parallel=0`**, **H.264 Baseline·CAVLC·다중 슬라이스·커스텀 양자화 행렬**, **VP8 `1/2/4/8` 다중 토큰 파티션(`VP8_V2`)** 하드웨어 가속. 실기 39개 시험(`12,150`프레임) 연속 통과 |
| **홈·가전 IR·음향** | 설정 우측 미리보기 및 가전 IR 파형 송신 도우미(`ct1105_ird`) 통합. 개발기에서 삼성 AX85 풍량 올림 송신 완료와 부팅 1.4초 QBS 조기 복원 확인 |

AV1은 64비트 dav1d로 CPU에서 처리합니다. 10비트 스트림(HEVC Main10, H.264 Hi10P)과 미지원 프로필은 자동으로 FFmpeg 소프트웨어 경로로 폴백합니다.

모바일 넷플릭스는 별도 설치한 앱에서 960×540 영상을 내장 FHD 화면에 확대해 재생했습니다. TV판과 원본 1080p 스트리밍은 지원 범위에서 제외합니다. 이후 개발기에서 시험용 Google 앱 등을 정리한 뒤에는 모바일판 프로필 진입까지 다시 확인했습니다. 현재 개발기에는 Play 스토어와 Google Play 서비스가 없습니다.

</details>

<details>
<summary><strong>실기 성능 비교 · C01·C03 하드웨어 디코딩, Wi-Fi, QBS</strong></summary>

## 얼마나 달라졌나

기존에 12프레임 뒤 슈퍼프레임 때문에 소프트웨어로 전환되던 720p VP9 파일이 끝까지 하드웨어로 재생되면서 **Codec2 CPU 시간이 28.6~29.6% 줄었고**, 유튜브·OTT·생방송에서 자주 쓰이는 **1080p60 변종 스트림(다중 슬라이스·CAVLC·슈퍼프레임·다중 파티션)에서는 동일 파일 소프트웨어 디코딩 대비 Codec2 CPU 시간이 43.8~74.9% 감소**했습니다. 아래 수치는 개발 TV(`CT1105-SB`) 한 대의 실측 비교이며, KT 순정과 동일 조건에서 측정한 속도 자료는 없습니다.

| 측정 항목 | 이전 / SW 경로 | **이후 / HW 경로** | 조건과 해석 |
| --- | ---: | ---: | --- |
| **720p VP9 슈퍼프레임 CPU** (`vp9-720.webm`) | 2,130 ms | **1,520 ms** | C01(SW 폴백) → C03 최종(`90/90` 전부 HW 완주, **28.6% 감소**, 드롭 `0` · 1차 `1,500 ms`) |
| 같은 720p VP9 첫 화면 | 486 ms | 587 ms | 101 ms 증가 (1차 `636 ms` 대비 49 ms 단축) |
| **1080p60 H.264 High · CABAC · 4슬라이스** | 12,390 ms | **3,110 ms** | 동일 파일 360장 SW vs HW · **CPU 74.9% 감소**, 4코어 점유 `61.1% → 31.9%`, 드롭 `0 → 0` |
| **1080p60 H.264 Baseline · CAVLC · 4슬라이스** | 8,120 ms | **2,810 ms** | 동일 파일 360장 SW vs HW · **CPU 65.4% 감소**, 4코어 점유 `47.9% → 31.1%`, 드롭 `0 → 0` |
| **1080p60 VP8 V2 · 4토큰 파티션 · 샤프니스 3** | 9,730 ms | **4,670 ms** | 동일 파일 360장 SW vs HW · **CPU 52.0% 감소**, 4코어 점유 `52.8% → 28.3%`, 드롭 `0 → 0` |
| **1080p60 VP9 슈퍼프레임 · 세그멘테이션** | 9,500 ms | **5,340 ms** | 동일 파일 360장 SW vs HW · **CPU 43.8% 감소**, 4코어 점유 `51.9% → 38.3%`, 드롭 `2 → 2` |
| **540p60 · 720p60 4대 코덱 가속 (C01)** | 3,540~9,720 ms | **1,670~4,030 ms** | 6초 360장 SW vs HW · 540p60 **23.7~67.7% 감소**, 720p60 **34.5~76.2% 감소**, 드롭 `0` |
| **Wi-Fi 재연결** (일시 거절 후 중앙값) | 2.36초 | **1.34초** | W7(4회) → W8(2회), 같은 2.4 GHz 공유기 |
| Wi-Fi 켜기 → IP 확보 / 종료 시간 초과 | 1.57초 · 2/24회 | **1.58초 · 0/24회** | 각 24회 중앙값, 두 버전 모두 24/24 연결 성공 |
| **QBS 저장 모드 활성 확인** | 약 101.37초 | **1.411초** | 부팅 직후 조기 복원 적용 (R7 통합판 `1.382초` 재확인, 전체 부팅 약 87초 유지) |

![C01 및 C03 하드웨어 디코딩 시 Codec2 CPU 시간 감소율](docs/port-status/decoder.svg)

C03 최종 실기 검증에서는 540p·720p·1080p 변종 스트림과 10비트 폴백을 포함한 **39개 케이스(`12,150`프레임)** 를 연속 재생해 `c2_hal` 무재시작과 FD 누수 `0`건을 확인했습니다. 단일 VDH 엔진 특성상 `720p60`·`1080p30` 8슬라이스 CABAC 및 `1080p60` 4슬라이스 CABAC/CAVLC는 드롭 `0`장으로 처리하며, 초당 480슬라이스를 넘기는 `1080p60` 8슬라이스 CABAC에서만 슬라이스 경계 트림 재시도로 처리량이 약 `58.8 fps`에 도달해 프레임 드롭이 발생합니다.

[측정 조건과 상세 표](docs/port-status/benchmarks.md) · [영상 시험 74건](docs/port-status/video.csv) · [무선 시험 48건](docs/port-status/wifi.csv)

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
| 13 | 13 | 전면 LED 바·상태등 | 매우 어려움 | 후면 LED 제어값 전환 확인. 전면 LED 바 통신과 실제 점등 확인 필요 |
| 14 | 12 | 상단 전원·볼륨 버튼 3개 | 매우 어려움 | 전원·풀업 회로와 실제 누름·해제 확인 |
| 15 | 16 | 내장 마이크 | 최상 | 실제 목소리 수음, 호출·차단·복귀 확인 |
| 16 | 17 | CPU·GPU DVFS / AVS | 최상 | CPU26 자동 클럭과 센서 보호 적용. 전압 쓰기 잠금, 물리 전압 검증과 GPU 전압 제어 미완료 |
| 17 | 18 | 깊은 절전과 깨우기 | 최상 | Linux 대기 중 타이머 복귀 확인. 깊은 절전과 실물 리모컨 깨우기는 미확인 |
| 18 | 19 | TrustedCore 연동 | 최상 | 정상 기동 및 커널·사용자 서비스 연동 확인 |

</details>

<details>
<summary><strong>KT 사용 설명서와 SDK·BSP 자료</strong></summary>

## 참고 자료

- [KT 제품 소개](https://gigagenie.kt.com/tatv/main.do) · [KT 사용 설명서](https://gigagenie.kt.com/storage/upload/contract/KT_TABLE_TV.pdf#page=18)
- [USB 설치 프로그램 빌드](hardware/usb-installer/README.md) · [USB 매뉴얼](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/docs/USB_INSTALL_KO.md) · [외부 구성 요소 및 권리 고지](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/THIRD_PARTY_NOTICES.md)
- HiSilicon SDK 비교 자료　[SPC041](https://github.com/QGB/hi3796mv100) · [SPC060](https://github.com/JasonFreeLab/HiSTBLinuxV100R005C00SPC060) · [SPC070 명칭 저장소](https://github.com/wangyunlin545259389/HiSTBLinuxV100R005C00SPC070)
- 커뮤니티 BSP　[Linux 6.12.y](https://github.com/HiSilicon-Development/linux-6.12.y) · [Linux 6.18.y](https://github.com/HiSilicon-Development/linux-6.18.y)

이 프로젝트는 KT와 무관한 개인 개발 프로젝트입니다. KT 가입형 방송과 전용 서버 서비스는 이식 범위에 포함하지 않습니다.

</details>

---

## USB 설치 및 업데이트

현재 지원하는 방식은 USB 설치 프로그램으로 본체 내장 저장소에 LineageOS 23.2를 설치하거나 업데이트하는 것입니다. 설치가 끝나면 USB를 빼도 부팅됩니다.

[v1.1.6 딸깍툴](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.6)을 열고 빈 MBR·FAT32 USB를 선택하면 설치 파일을 받아 복사한 후 다시 읽어 검증합니다. 수동 설치는 [전체 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.6/CT1105-SB-LW-USB-Installer-v1.1.6.zip)을 USB 최상위에 풉니다. 예전 USB의 일부 파일만 바꾸면 설치가 중단될 수 있습니다.

- **KT 순정 TV**는 [매뉴얼 3단계](docs/USB_INSTALL_KO.md)에서 시작합니다. v1.1.6 묶음의 `SmartFactory.apk`를 사용합니다. **③ 설치 준비 후에는 순정으로 켜지지 않습니다.** 설치가 끝날 때까지 USB가 필요합니다.
- **이미 이 LineageOS를 쓰는 TV**는 [4단계](docs/USB_INSTALL_KO.md)로 건너뜁니다. **설정 유지하고 설치**도 모든 데이터의 보존을 보장하지 않습니다. **초기화하고 설치**는 계정·앱·설정을 지웁니다.
- 설치 완료 안내가 나오면 USB를 뽑고 재부팅합니다. **홈 화면이 뜨면 앱 설치가 끝날 때까지 기다리세요. Wi-Fi 업데이트 준비를 위해 3분 정도 더 기다린 뒤 TV를 직접 한 번 더 다시 시작하세요.** 첫 부팅에서 준비한 W6 Wi-Fi 서비스와 오른쪽 앱 창 설정이 다음 부팅부터 적용됩니다. 자동으로 재시작하지 않습니다.

기본 설정에서 첫 리모컨 페어링 안내를 건너뜁니다. 내장 블루투스 컨트롤러는 시험 기기에서 감지되지 않았습니다. 본체 키 대신 리모컨을 사용하세요. **본체 음성인식 키를 누르면 TV가 재부팅될 수 있습니다.**

세 버전의 ZIP을 사용한 [설정 유지 검증](docs/TV_UPDATE_1.1.6_KO.md)은 파일 기반 시험입니다. 업데이트 후 특정 앱이 사라질 수 있으므로 사용자 데이터와 중요한 설정은 별도로 백업하세요.

이전 배포본 · [v1.1.5 USB 설치](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.5) · [v1.1.4 USB 설치](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.4) · [v1.1.3 USB 설치](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.3) · [v1.1.0 USB 설치](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.0) · [v1.0.1 USB 설치](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.0.1) · [v0.9.0-beta eMMC 업데이트](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v0.9.0-beta)([안내](docs/EMMC_0_9_0_BETA_KO.md), 호환 LineageOS 23.2와 ARM64 Linux 복구 콘솔 필요, 실물 TV 기록·재부팅 미검증)

[설치 문제 해결](docs/USB_INSTALL_KO.md#문제가-생겼을-때) · [파일 형식과 빌드](hardware/usb-installer/README.md)

> **배포 파일 안내**　공개 소스에는 개인 설정, 인증 정보, 순정 펌웨어 덤프를 넣지 않습니다. USB 설치 묶음에는 `BL31`, 무선 펌웨어, Widevine, 스트리밍 앱 APK가 포함됩니다. 구성 요소와 권리자는 [외부 구성 요소 및 권리 고지](THIRD_PARTY_NOTICES.md)에서 확인할 수 있습니다. v1.1.0부터는 개발용 ADB 공개키와 자동 등록 코드를 제거했습니다.

---

## 문서 목차

| 문서 | 내용 |
| --- | --- |
| **[USB 설치 매뉴얼](docs/USB_INSTALL_KO.md)** | USB 만들기부터 설치, 업데이트, 첫 부팅과 문제 해결까지 |
| [v1.1.6 업데이트와 검증](docs/TV_UPDATE_1.1.6_KO.md) | 6개 논리 파티션, UI9와 설정 유지 설치 |
| [v1.1.5 업데이트와 검증](docs/TV_UPDATE_1.1.5_KO.md) | 두 모델의 공통 설치 방식, 커널 전환과 보호 조건 |
| [v1.1.4 변경 사항과 지원 범위](docs/TV_UPDATE_1.1.4_KO.md) | 버전별 변경 사항과 앱별 리모컨 조작 |
| [USB 설치 프로그램 내부](hardware/usb-installer/README.md) | 부팅 설정을 옮기는 방식, 설치 파일·묶음 형식, 빌드 방법 |
| [CT110X 파티션 구조 & 순정 입력 추출 가이드](docs/CT110X_PARTITION_AND_PORTING_GUIDE_KO.md) | `CT1100`~`CT1105_SB` 듀얼 슬롯(`bootid`) 구조 및 `extract_stock_inputs.py` 사용법 |
| [v7 네이티브 VDP KMS & Codec2 아키텍처](docs/V7_NATIVE_VDP_KMS_AND_CODEC2_KO.md) | `Hi3798CV200 VDP` KMS, `minigbm`/`HWC3`, 4코어 Direct-`NV12` `Codec2` 설계 |
| [v6 Panfrost GPU · 오디오 · IR 리모컨 · 온도/DVFS](docs/V6_GPU_AUDIO_INPUT_LIGHTS_THERMAL_KO.md) | `Mesa3D 25.3 Panfrost`, `AIAO` 오디오 HAL, `RTD2313E` 백라이트 제어, IR 키레이아웃 |
| [v5 PCIe Wi-Fi · I2C 클럭 보정](docs/V5_WIFI_I2C_PANFROST_INTEGRATION_KO.md) | `QCA6174A` `ath10k_pci` + Android 16 `IWifi`/`ISupplicant`, `CRG27` I2C 클럭 복원 |
| [v4 블루투스 AIDL HAL & 고속 부팅(`bootopt-v3`)](docs/BLUETOOTH_AND_V4_INTEGRATION_KO.md) | `IBluetoothHci` AIDL HAL 및 [`BOOTOPT_V3_FINDINGS_KO.md`](docs/BOOTOPT_V3_FINDINGS_KO.md) (`480 Mbps` 부팅 벤치마크) |
| [Home Assistant 연결](docs/HOME_ASSISTANT_KO.md) | HA 설치, SmartThings·Tuya·Sonoff·LG ThinQ 통합 및 방·센서 지정 |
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
