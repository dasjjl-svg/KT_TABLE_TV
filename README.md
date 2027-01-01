# KT_TABLE_TV · CT1105-SB · CT1105-LW · CT1105

KT 기가지니 테이블TV에 **LineageOS 23.2 (Android 16 TV)**를 설치하는 프로젝트입니다. 구형 KT 소프트웨어에서 모델명이 **`CT1105`로만 표시돼도 v1.1.7부터 같은 USB를 사용**합니다. 별도로 SB나 LW를 고를 필요가 없습니다.

**[딸깍툴 v1.1.7 다운로드](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.7)** · [설치 순서](#usb-설치-및-업데이트) · [v1.1.6과 비교](#v117-변경-사항) · [실제 화면](#실제-tv-화면) · [개발 중인 작업](docs/WORK_IN_PROGRESS_KO.md) · [전체 문서](docs/README.md)

| 순정 기능 이식 완료율 | 개발 진행률 추정 | 남은 순정 기능 |
| --- | --- | --- |
| **65%** · 13 / 20개 | **82.5%** · 1,650 / 2,000점 | **[7개](#순정-kt-기능-이식-현황)** |

2027-01-01 기준 CT1105-SB 개발기 누적 결과입니다. [v1.1.6 공개 당시](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/docs/port-status/features.csv)에는 완료율 60%, 진행률 76.25%, 남은 기능 8개였습니다. 삼성 AX85의 실제 풍량 변화를 확인해 가전 IR을 완료 처리했습니다. 진행률에는 부분 검증 점수를 반영합니다. [20개 항목의 계산과 판정 근거](docs/port-status/progress.md)

## 설치 파일 받기

| 사용 환경 | 받을 파일 | 실행 방법 |
| --- | --- | --- |
| Windows x64 | [원클릭 EXE](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-Windows-x64.exe) | 실행 파일을 엽니다. |
| macOS Intel·Apple Silicon | [유니버설 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-macOS.zip) | 압축을 풀고 `USB 만들기.command`를 엽니다. |
| Linux | [x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-Linux-x64) · [ARM64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-Linux-arm64) | 실행 권한을 주고 터미널에서 실행합니다. |
| 수동·오프라인 | [전체 USB 설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/CT1105-USB-Installer-v1.1.7.zip) · [SHA256SUMS](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/SHA256SUMS) | 실행 파일 옆에 ZIP을 두거나 USB 최상위에 내용물을 풉니다. |

## USB 설치 및 업데이트

1. 빈 MBR·FAT32 USB를 준비합니다. 2 GB 이상, 백업까지 하면 8 GB 이상을 권합니다. 딸깍툴에서 드라이브와 용량을 확인한 뒤 `Y`를 누릅니다. 포맷 없이 복사하고 11개 파일을 다시 읽어 검사합니다.
2. **KT 순정 TV**는 [매뉴얼 3단계](docs/USB_INSTALL_KO.md#3단계--순정-tv에서-설치-준비하기)에서 시작합니다. 도우미 제목의 v1.1.7을 확인하고 ②로 순정 부트파일부터 보관하세요. 앱과 개인 자료는 별도로 백업해야 합니다.
3. **이미 이 LineageOS를 쓰는 TV**는 순정 도우미를 건너뛰고 [4단계](docs/USB_INSTALL_KO.md#4단계--설치하기)에서 **설정 유지하고 설치**를 고릅니다. 항목이 없으면 취소하세요. v1.1.4~v1.1.6에서의 업데이트는 파일 기반 모의 시험을 통과했습니다.
4. 설치 완료 안내가 나오면 USB를 빼고 재시작합니다. 홈에서 앱 설치가 끝나면 약 3분 더 기다리고 한 번 더 재시작하세요. W6 Wi-Fi와 오른쪽 앱 창 설정이 적용됩니다.

> [!WARNING]
> **순정에서 설치하거나 ‘초기화하고 설치’를 고르면 계정·앱·설정이 지워집니다.** 순정 도우미의 ③은 부팅 설정을 바꿉니다. 이후에는 설치가 끝날 때까지 USB가 필요하며 순정 복구에는 UART 연결이 필요합니다. 본체 마이크 차단 키는 재부팅될 수 있으므로 리모컨을 사용하세요.
>
> **최종 USB의 실기 설치와 첫 부팅은 세 표기 모두 미검증입니다.** v1.1.1의 USB는 내장 화면이 검게 남을 수 있으므로 사용하지 마세요.

## v1.1.7 변경 사항

[파일별 변경과 시험 결과](docs/TV_UPDATE_1.1.7_KO.md) · [전체 소스 비교](https://github.com/dasjjl-svg/KT_TABLE_TV/compare/v1.1.6...v1.1.7)

| 항목 | v1.1.6 | v1.1.7 |
| --- | --- | --- |
| 순정 USB 백업·설치 | SB·LW 및 밑줄 표기만 허용 | `CT1105` 단독 표기도 허용. 도우미 1.43 → 1.44, 단계별 주의사항 표시 |
| PC 딸깍툴 | SB·LW 공통 ZIP, 복사 후 재검증 | 세 표기 공통 `CT1105-USB-Installer-v1.1.7.zip`. `--changes`로 오프라인 변경 요약 열람, `--verify`로 ZIP 또는 복사본 검증 |
| 홈패널 | 0.80 | **0.88**. 앱 목록에서 기기 사진을 최신순으로 열고 배경화면으로 저장. 홈 상단의 흰 격자와 톱니바퀴 복원 |
| 리모컨 | 1.32 | **1.37**. 빠른 설정에서 Wi-Fi·블루투스·음질·화면 설정을 열고 밝기와 음량 조절. 설정 키를 다시 누르면 전체 설정으로 이동. 설정 위의 중복 표시 수정, 빠른 설정의 알림 서비스 제거 |
| TV 설정과 오버레이 | 설정 1.0, 오버레이 2.8 | **설정 1.0 개정판, 오버레이 2.11**. 화면과 소리 메뉴 분리, 화질·음향 모드 이름 정리. 오른쪽 블루투스 목록에서 최대 60초 검색, 이름 없는 기기 표시 선택 |
| 미디어 앱 | 초기화용 앱 6개 | **넷플릭스 모바일 9.93.0** 추가. 원본 기본 APK와 분할 APK 4개를 사용하며 개인 로그인 정보는 포함하지 않음 |
| 설정 유지 업데이트 | UI9 갱신 기록 사용 | 변경된 4개 패키지만 새 버전 기준으로 재확인. 설정 앱을 먼저 확인한 뒤 오버레이 적용. 기존 사용자 영역 p19 유지 |

**기존 사용자용 넷플릭스**　앱이 없는 경우에만 [추가 설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/CT1105-Netflix-Mobile-v1.1.7.zip)을 사용하세요. **앱을 추가하려고 초기화하지 마세요.** [미디어 앱 7개와 설치 방법](docs/MEDIA_APPS_KO.md)

**지원 범위**　순정 Android의 `CT1105_SB`와 `CT1105_LW`도 허용합니다. `CT1105-BW`, `CT1100`과 기타 접미사는 지원하지 않습니다. 설치 뒤 공통 이미지의 기기 정보에 SB가 표시될 수 있습니다. [모델 판정](docs/TV_UPDATE_1.1.7_KO.md#모델-확인-방식)

**기존 구성**　Hi3798CV200 · 2 GB RAM · 8 GB eMMC · 11.6인치 FHD · 스테레오 스피커. 물리 파티션 19개와 [6개 논리 영역](hardware/usb-installer/roles/README.md)을 유지합니다. [제외한 앱·오버레이 20개](hardware/usb-installer/roles/removed-apps.json)로 인해 채널 목록, 설정 검색, 연락처와 백업에 제약이 있습니다.

### 사진과 설정 화면

| 앱 목록 → 사진 | 설정 → 화면 → 배경화면 |
| --- | --- |
| [![사진 네 장이 최신순으로 표시된 앱 화면](docs/port-status/images/v117-photos.png)](docs/port-status/images/v117-photos.png) | [![숲빛 배경 미리보기 및 사진 앱 선택](docs/port-status/images/v117-wallpaper.png)](docs/port-status/images/v117-wallpaper.png) |
| **설정 → 화면 → 화질 모드** | **설정 → 소리 → 음향 모드** |
| [![또렷한 화면을 선택한 화질 설정](docs/port-status/images/v117-picture.png)](docs/port-status/images/v117-picture.png) | [![표준을 선택한 음향 설정](docs/port-status/images/v117-sound.png)](docs/port-status/images/v117-sound.png) |

2027-01-01 CT1105-SB 개발기에 이 릴리스의 앱 4개를 적용한 뒤 캡처했습니다. 위 사진은 시험용 이미지입니다. 사진을 열고 리모컨의 **위**를 누른 다음 미리보기에서 **설정**을 선택하면 배경화면으로 저장됩니다. 원본을 제거한 후에도 사본이 유지됩니다. **기본 배경 복원**을 누르면 저장된 사본이 지워집니다.

## 실제 TV 화면

[새 사진·배경화면과 화질·음향 설정 화면 보기](#사진과-설정-화면)

홈패널 왼쪽에는 집 안의 온도와 습도, 공기질이 표시됩니다. 오른쪽에는 리모컨으로 선택한 앱이 열립니다. 아래 화면을 누르면 CT1105-SB에서 캡처한 **1920×1080 원본**을 볼 수 있습니다.

<details>
<summary>홈과 앱, 영상·음악, 설정 등 개발 단계별 실기 화면 16장</summary>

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
  <tr>
    <td align="center"><img src="docs/port-status/images/ui9-keyboard.png" alt="UI9 키보드" width="100%"><br><strong>UI9 키보드</strong></td>
    <td align="center"><img src="docs/port-status/images/ui9-settings.png" alt="UI9 설정" width="100%"><br><strong>UI9 설정</strong></td>
  </tr>
</table>

개발 단계별로 캡처해 앱 구성과 메뉴가 다를 수 있습니다. 넷플릭스 사진은 초기 웹 로그인 화면입니다. 모바일판의 재생 결과는 [미디어 앱 안내](docs/MEDIA_APPS_KO.md)를 참고하세요. USB는 시험용 영상과 음원으로 재생했고, HDMI 사진은 내장 LCD에서 연 설정 메뉴입니다.

</details>

## 순정 KT 기능 이식 현황

**실기 확인 13개**　부팅과 홈 진입, LCD와 밝기, 대기 시계, 기본 리모컨, 유선 LAN, Wi-Fi, 영상 재생, 내장 스피커와 음량, USB 음악 재생, 화질 조절, 시력 보호, QBS 음향 효과, 가전 IR 제어입니다.

### 남은 순정 기능 7개

| 번호 | 기능 | 현재 점수 | 완료까지 남은 확인 |
| --- | --- | ---: | --- |
| KT14 | 외부 TV 영상·소리 | 50 | HDMI 출력 영상·오디오, CEC와 분리 후 스피커 복귀 |
| KT15 | 본체 음성 호출 | 50 | 내장 마이크로 실제 호출·응답·차단·해제 |
| KT16 | 상단·후면 버튼 | 50 | 여섯 키의 실제 누름·해제와 화면 반응. 전원·마이크 차단 키의 재부팅 위험 확인 |
| KT17 | 상태 표시등 | 75 | 전면 LED 바와 화면 전환 버튼의 흰색 LED가 HDMI·LCD 선택에 맞춰 동작하는지 확인 |
| KT18 | 휴대폰 음악 수신 | 25 | 휴대폰에서 보낸 음악을 블루투스로 수신해 내장 스피커로 재생 |
| KT19 | 블루투스 주변기기 | 50 | 실제 페어링 후 입력 또는 오디오 사용, 재연결 |
| KT20 | 깊은 절전과 깨우기 | 50 | 깊은 절전 진입, 실물 리모컨으로 깨우기, 복귀 후 주변기기와 대기전력 검증 |

[기능별 확인 기록 CSV](docs/port-status/features.csv)

## 개발 작업별 현황

[8개 작업의 상세 기록](docs/WORK_IN_PROGRESS_KO.md)에서 모델별 설치 검증과 다음 시험을 확인할 수 있습니다. [성능 비교와 측정 조건](docs/port-status/benchmarks.md)도 별도로 정리했습니다.

| 작업 | 확인한 결과 | 다음 확인 | v1.1.7 반영 |
| --- | --- | --- | --- |
| 홈·설정·리모컨 | SB 실기에서 설정 키와 블루투스 검색·필터 확인. USB 사진 목록과 Wi-Fi 4단계 표시는 모의 시험 통과 | 실제 USB 사진 삽입·분리, 무선 연결 중 신호 표시, 새 기기 페어링 | **앱 4개 포함** |
| 본체 입력·표시등 | 후면 빨강 → 녹색 전환과 내장 블루투스 동작을 확인했습니다. 버튼 진단 V5.2는 오프라인 검사 12건과 ARM64 통합 빌드를 통과했습니다. | 볼륨 ± 및 후면 키 입력 복구, 전면 LED 바와 전환 키 조명, 마이크·HDMI 오디오 | 기존 LK3 유지. V5.2 제외 |
| 코덱·PIP | 개발기 `#61p2 r2`에서 HEVC Main10 4K60과 AVC 720p30을 동시에 재생했습니다. 120초간 주 영상은 평균 **59.78fps**였습니다. MPEG-1·2·4 Part 2와 H.263은 총 96장 출력·순서를 대조했습니다. MVC는 기본 시점 한 장만 확인했습니다. | VP9 4K60·MVC 양안 미완료. VC-1·AVS·DivX 3 실기 오류, VP6 파서 오류, RV8·9는 모의 시험만 통과. 내장 출력은 FHD 8비트 SDR | C01·C03 유지. 개발기 4K·시스템 PIP 제외 |
| 전원·Wi-Fi | `#54d2`에서 정상 종료 시 데이터 영역 분리를 개선했습니다. `#55w1`에서 얕은 절전 5회 통과, USB 480 Mbps 유지, 유선 병행 시 Wi-Fi IP 확보 4/4회 | 무선 단독 장시간 유지, 예외 종료 때의 데이터 분리, 깊은 절전과 리모컨 복귀 | W6 유지. 후속 전원 변경 제외 |
| 소프트웨어 안정성 | 개발 커널 기반 QEMU 비교에서 부팅 경고 4종을 해소하고 예외 복구 모의 시험 19건을 통과했습니다. | 제품 부팅 초기화 호환성, 실제 전원 손실 후 자동 복구, 긴 재생에서 음성 동기 확인 | 경고 수정 후보 제외 |
| TWRP v4 | 단일 EROFS·6분할 자동 인식, 커널과 시스템을 짝으로 저장하는 백업과 Mac 도구를 개발했습니다. 이전 6분할 전용판 QEMU 시험 13회, 새 백업 형식 오프라인 시험 29건 통과 | 최신 통합판 회귀 시험과 실제 USB 부팅·화면·리모컨·백업 | 일반 USB 백업만 제공. TWRP·자동 복원 제외 |
| CPU·GPU 전력 관리 | CPU26은 보호 조건이 맞으면 600~1,596 MHz, 요청 간격 10 ms를 적용합니다. [SB 혼합 부하 시험](docs/port-status/benchmarks.md#cpu26-자동-클럭과-온도)에서 32,751회 전환, 최고 65.84°C를 기록했습니다. | 300초 추가 대기, 물리 전압 실측, GPU 제어 및 AVS | **기존 CPU26 유지**. 전압 쓰기·깊은 절전 잠금 |
| TrustedCore | QEMU에서 독립 부팅 3회로 순정 서비스와 내장 보안 앱(TA) 호출을 확인했습니다. 가상 카드 2장으로 6회 부팅해 저장과 재부팅 후 통신도 확인했습니다. 별도 Android 16 가상 환경에서는 개발용 SDK의 TA 호출 16건을 통과했습니다. | 실제 부팅 인계와 장애 복구, 서비스 통신 및 저장소 호환성 | 오프라인 후보 제외 |

## 더 알아보기

[전체 문서](docs/README.md) · [이전 버전 변경 이력](docs/README.md#이전-버전) · [설치 문제 해결](docs/USB_INSTALL_KO.md#문제가-생겼을-때) · [리모컨 조작](hardware/lineage-port/targets/android-16-tv/apps/RemoteKeysTV/README.md) · [홈과 스마트홈 연결](docs/HOME_ASSISTANT_KO.md)

[KT 제품 소개](https://gigagenie.kt.com/tatv/main.do) · [KT 사용 설명서](https://gigagenie.kt.com/storage/upload/contract/KT_TABLE_TV.pdf#page=18) · [개인정보와 재배포](docs/PRIVACY_KO.md) · [외부 구성 요소 및 권리 고지](THIRD_PARTY_NOTICES.md)

KT와 무관한 개인 개발 프로젝트입니다. 가입형 IPTV·VOD와 KT 계정·서버 서비스는 이식 범위에서 제외합니다. 프로젝트 자체 코드는 [MIT](LICENSE), 커널 드라이버와 AOSP 파생 파일은 각 파일의 라이선스를 따릅니다. USB의 앱과 펌웨어에 대한 권리는 각 제공자에게 있습니다.
