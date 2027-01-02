# KT_TABLE_TV · CT1105-SB · CT1105-LW · CT1105 · CT1105-BW

KT 기가지니 테이블TV에서 **LineageOS 23.2**(Android 16 TV)를 쓰는 오픈소스 프로젝트입니다. USB 메모리 하나로 진행하며 본체를 열거나 납땜하지 않습니다.

- **설치**　TV 내장 저장소에 Android 16 TV를 설치합니다.
- **USB로 실행**　설치하지 않고 USB에서 LineageOS를 켜거나, TV를 Home Assistant 서버로 씁니다.
- **순정 백업과 복원**　설치하기 전에 KT 순정 전체를 USB에 백업하고, 나중에 같은 TV를 순정으로 되돌립니다.

**[딸깍툴 v1.1.8 다운로드](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.8)** · [지원 기종](#지원-기종) · [사용 방식 고르기](#사용-방식-고르기) · [설치 순서](#usb-설치-및-업데이트) · [v1.1.7과 비교](#v118-변경-사항) · [자주 묻는 질문](#자주-묻는-질문) · [실제 화면](#실제-tv-화면) · [전체 문서](docs/README.md)

> [!WARNING]
> **v1.1.8은 실제 TV에서 아직 한 번도 실행하지 않았습니다.** 파일 시험과 가상 TV 시험만 통과했습니다. [확인한 것과 확인하지 못한 것](#확인한-것과-확인하지-못한-것)을 먼저 읽고 결정하세요.
>
> - 순정에서 설치하거나 **초기화하고 설치**를 고르면 계정·앱·설정이 모두 지워집니다.
> - **순정 백업 없이 설치하면 순정으로 되돌릴 수 없습니다.** 이미 설치한 TV에서는 순정 백업을 만들 수 없습니다.
> - 순정 도우미의 **③**은 TV의 부팅 설정을 바꿉니다. 그 뒤 CT1105-SB·LW·CT1105는 설치를 끝내거나 되돌리기 전까지 **USB가 있어야 켜집니다.** 부트로더가 어떤 USB도 읽지 못하면 본체를 열어 UART로 복구해야 합니다. 그 복구 순서는 아직 문서로 정리하지 못했습니다.
> - v1.1.1의 USB는 사용하지 마세요. 내장 화면이 검게 남을 수 있습니다.

## 지원 기종

| 모델 | 상태 | 실기 확인 | 알아 둘 점 |
| --- | --- | --- | --- |
| **CT1105-SB** | 지원 | 이전 버전을 한 대에서 확인 | 이 프로젝트의 개발기입니다. |
| **CT1105-LW** | **확인 중** | 없음 | SB와 색상만 다르다고 적었지만 확인한 근거가 없어 고쳤습니다. 아직 설치하지 마세요. |
| **CT1105** | **확인 중** | 없음 | KT 소프트웨어가 접미사 없이 표시하는 이름입니다. 제보된 한 대는 부트로더가 SB·BW와 달라 ③이 TV를 바꾸지 않고 멈췄습니다([이슈 #6](https://github.com/dasjjl-svg/KT_TABLE_TV/issues/6)). 아직 설치하지 마세요. |
| **CT1105-BW** | **실험** | 없음 | 부트로더, LCD, Wi-Fi 데이터가 SB와 달라 [별도 커널과 부트 이미지](hardware/lineage-port/targets/android-16-tv/kernel/ct1105-bw/README.md)를 씁니다. |
| **CT1105-BB** | **이름만 인식** | 없음 | 기판을 확인한 자료가 없습니다. 부트로더가 SB나 BW와 같을 때만 진행합니다. |
| `CT1100`과 그 밖의 모델 | 지원하지 않음 | | 설치하지 마세요. |

모델은 본체 라벨에서 확인합니다. 순정 도우미는 모델명을 확인한 다음 **부트로더의 해시**로 기종을 정합니다. 부트로더가 확인된 두 종류(SB, BW)와 다르면 이름이 CT1105-SB여도 ③은 아무것도 쓰지 않고 멈춥니다. 설치한 뒤 기기 정보에는 다른 기종도 SB로 표시될 수 있습니다. [기종별 차이](docs/USB_INSTALL_KO.md#기종별-차이)

**공통 사양**　Hi3798CV200 · 2 GB RAM · 8 GB eMMC · 11.6인치 FHD · 스테레오 스피커 (CT1105-SB 기준)

## 사용 방식 고르기

딸깍툴을 실행하면 세 가지 중 하나를 고릅니다. 어느 것을 골라도 설치 파일이 함께 들어가므로, 같은 USB로 설치·순정 백업·순정 복원을 할 수 있습니다.

| 하고 싶은 일 | 고를 것 | TV 내장 저장소 | 필요한 것 | 안내 |
| --- | --- | --- | --- | --- |
| TV에 설치해서 쓰기 | 딸깍툴 **[1]** | 새 시스템을 씁니다. 순정에서 설치하면 모두 지워집니다. | USB 16 GB 이상 | [설치 매뉴얼](docs/USB_INSTALL_KO.md) |
| 설치하지 않고 LineageOS 쓰기 | 딸깍툴 **[2]** | 쓰지 않습니다. 계정과 앱은 USB에 저장됩니다. | 빠른 USB 3.0 메모리 16 GB 이상 | [USB로 구동](docs/USB_RUN_KO.md) |
| TV를 Home Assistant 서버로 쓰기 | 딸깍툴 **[3]** | 쓰지 않습니다. 설정과 기록은 USB에 저장됩니다. | USB 8 GB 이상(16 GB 권장), **유선 LAN**, USB를 만들 때 PC의 인터넷 연결 | [USB로 구동](docs/USB_RUN_KO.md#usb로-home-assistant) |
| 순정 백업, 순정으로 되돌리기 | 어느 USB든 TV 메뉴에서 | 백업은 읽기만 합니다. 복원은 순정을 다시 씁니다. | USB에 5~8 GB의 빈 공간 | [순정 백업과 복원](docs/STOCK_RESTORE_KO.md) |

- **순정 TV는 어느 방식이든 ③으로 부팅 설정을 한 번 바꿔야 USB로 켜집니다.** USB 실행도 TV를 전혀 건드리지 않는 방식은 아닙니다. 순정 시스템과 데이터는 그대로 남고, 메뉴의 **순정 복원**으로 부팅 설정을 되돌릴 수 있습니다.
- 설치 파일이 약 1.35 GB, USB용 LineageOS 데이터가 약 6.4 GB입니다. USB 실행과 순정 백업을 한 USB에 함께 담으려면 32 GB가 넉넉합니다.

## 설치 파일 받기

| 사용 환경 | 받을 파일 | 실행 방법 |
| --- | --- | --- |
| Windows x64 | [원클릭 EXE](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/KT-TableTV-OneClick-Windows-x64.exe) | 실행 파일을 엽니다. |
| macOS Intel·Apple Silicon | [유니버설 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/KT-TableTV-OneClick-macOS.zip) | 압축을 풀고 `USB 만들기.command`를 엽니다. |
| Linux | [x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/KT-TableTV-OneClick-Linux-x64) · [ARM64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/KT-TableTV-OneClick-Linux-arm64) | 실행 권한을 주고 터미널에서 실행합니다. |
| 수동·오프라인 | [전체 USB 설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/CT1105-USB-Installer-v1.1.8.zip) · [SHA256SUMS](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/SHA256SUMS) | 실행 파일 옆에 ZIP을 두거나 USB 최상위에 내용물을 풉니다. |

- 딸깍툴은 설치 ZIP(약 829 MB)을 스스로 내려받아 SHA-256을 확인합니다. 순정 TV에서 쓰는 `SmartFactory.apk`도 ZIP 안에 있으므로 따로 받지 않아도 됩니다.
- Windows 상용 서명과 Apple 공증이 없습니다. 운영체제가 실행을 막으면 ZIP을 [직접 푸는 방법](docs/USB_INSTALL_KO.md#수동-설치-1단계--usb-만들기-pc에서)을 쓰세요. ZIP만 풀어서는 USB 실행([2], [3])을 쓸 수 없습니다.
- 이미 설치한 TV에 넷플릭스만 추가하려면 v1.1.7 릴리스의 [추가 설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/CT1105-Netflix-Mobile-v1.1.7.zip)을 그대로 씁니다. **앱을 추가하려고 초기화하지 마세요.** [미디어 앱 7개와 설치 방법](docs/MEDIA_APPS_KO.md)

## USB 설치 및 업데이트

아래는 전체 흐름입니다. 처음 설치한다면 화면별 설명과 오류 대처가 있는 [설치 매뉴얼](docs/USB_INSTALL_KO.md)을 함께 여세요.

### 1. PC에서 USB 만들기

1. **MBR·FAT32** USB를 준비합니다. 이 도구로 만들었거나 백업이 든 USB는 **포맷하지 말고** 그대로 씁니다. Windows 기본 도구는 32 GB를 넘는 USB를 FAT32로 포맷하지 못합니다.
2. 딸깍툴에서 [사용 방식](#사용-방식-고르기) 번호와 USB 번호를 고르고 `Y`를 입력합니다. 도구는 포맷하지 않습니다. 모르는 파일이 있으면 아무것도 쓰지 않고 멈춥니다.
3. 파일 13개를 USB에서 다시 읽어 검사하고 **USB 준비 완료**가 나오면 안전하게 꺼냅니다. 중간에 멈춘 USB는 TV에 꽂지 말고 같은 USB로 도구를 다시 실행하세요.

### 2. KT 순정 TV에서 시작하기

1. TV 전원을 끄고 USB를 꽂은 뒤 켭니다. 다른 USB 저장장치는 모두 빼세요. 순정 화면이 나온 다음 조금 기다리면 **KT 테이블 TV · USB 설치 도우미 v1.1.8** 화면이 뜹니다. 제목의 버전을 확인하세요.
2. **① 개발자 옵션 열기**에서 개발자 옵션과 **USB 디버깅**을 켜고 리모컨의 뒤로 가기로 돌아옵니다.
3. **③ 이 USB로 부팅 준비** → **바꾸기**를 누릅니다. 몇 분 걸립니다. **"준비가 끝났습니다"** 창이 뜰 때까지 전원과 USB를 그대로 두세요. 멈추거나 거절하면 [매뉴얼 3단계](docs/USB_INSTALL_KO.md#3단계--순정-tv에서-usb로-켜기)의 ‘③에서 오류가 나올 때’를 보세요.
4. 창을 닫고, USB를 꽂아 둔 채 전원 어댑터를 뽑았다가 다시 꽂습니다. 그 뒤 **설치 프로그램이 뜰 때까지 전원을 뽑지 마세요.** 처음 10초쯤은 부트로더가 부팅 설정을 옮기는 시간이며, 반만 옮겨지면 TV가 켜지지 않을 수 있습니다.
5. 설치 프로그램 메뉴가 뜹니다. [2]나 [3]으로 만든 USB는 8초 뒤 그 시스템을 시작합니다. 메뉴를 쓰려면 그 전에 리모컨의 아무 키나 누르세요. **USB로 실행만 하려면 여기까지입니다.** 끌 때는 [USB로 구동](docs/USB_RUN_KO.md)의 방법을 따르세요. 쓰는 중에 USB나 전원을 뽑으면 저장하던 내용이 사라질 수 있습니다. USB의 `ct1105-stock-<번호>` 폴더는 순정으로 돌아갈 때 필요하니 PC에도 복사해 두세요. 메뉴가 나온 화면에서는 전원 어댑터를 뽑고 USB를 PC로 옮겨도 됩니다. 다시 꽂고 켜면 설치 프로그램이 다시 뜹니다.
6. 설치하려면 **USB에 백업** → **백업 시작**으로 순정부터 백업합니다. 20~40분쯤 걸립니다. 끝나면 **계속**을 눌러 메뉴로 돌아간 다음, **설치하기 전에** 5번과 같은 방법으로 `ct1105-stock-<번호>` 폴더를 PC에도 복사해 두세요.
7. **설치** → **초기화하고 설치**를 고릅니다. 몇 분에서 10분쯤 걸립니다. 끝날 때까지 USB와 전원을 뽑지 마세요.

### 3. 이미 이 LineageOS를 쓰는 TV

1. 순정 도우미를 건너뜁니다. USB를 꽂고 전원을 넣으면 설치 프로그램이 뜹니다.
2. **설치** → **설정 유지하고 설치**를 고릅니다. **이 항목이 없으면 취소하세요.** 초기화 설치는 데이터를 지웁니다.
3. 이미 설치한 CT1105-BW는 `ct1105-stock-…` 폴더를 넣고 [정해진 순서](docs/USB_INSTALL_KO.md#usb를-다시-만들거나-바꿀-때)로 만든 USB에서만 설치 프로그램이 뜹니다.

v1.1.4~v1.1.7에서 올리는 과정을 파일로 재현해 확인했습니다. 시스템과 앱이 같으므로 **v1.1.7을 잘 쓰고 있다면 다시 설치하지 않아도 됩니다.** 중요한 데이터는 업데이트 전에 따로 백업하세요.

### 4. 설치를 마친 뒤

1. "**설치를 마쳤습니다**"가 나오면 **돌아가기**를 누르고, USB를 뽑은 다음 **재부팅**을 고릅니다. 화면이 잠시 검어도 로고가 나올 때까지 전원을 뽑지 마세요.
2. 첫 부팅은 2분쯤 걸립니다. 홈에서 앱 설치가 끝나면 3분쯤 더 기다리고 TV를 한 번 더 다시 시작하세요. W6 Wi-Fi와 오른쪽 앱 창 설정이 그때 적용됩니다.
3. 본체의 음성인식(마이크) 키를 누르면 TV가 재부팅될 수 있으므로 리모컨을 사용하세요.
4. CT1105-BW는 설치를 마친 뒤 `ct1105-stock-…` 폴더를 PC에 한 번 더 복사하세요. 설치하면서 그 TV의 와이파이 데이터가 이 폴더에 추가됩니다.

## v1.1.8 변경 사항

[기능별 설명과 검증 범위](docs/TV_UPDATE_1.1.8_KO.md) · [전체 소스 비교](https://github.com/dasjjl-svg/KT_TABLE_TV/compare/v1.1.7...v1.1.8) · [v1.1.7에서 바뀐 앱](docs/TV_UPDATE_1.1.7_KO.md) · [이전 버전](docs/README.md#이전-버전)

### v1.1.7과 비교

| 항목 | v1.1.7 | v1.1.8 |
| --- | --- | --- |
| 지원 기종 | SB · LW · CT1105 | **CT1105-BW 추가(실험).** LW와 CT1105는 공개 후 **확인 중**으로 바꿨습니다([지원 기종](#지원-기종)). CT1105-BB는 이름만 인식하고, 부트로더가 확인된 것과 같을 때만 진행 |
| 구형 `CT1105` 소프트웨어 | 이름은 받아들였지만 2020-09-14 빌드의 KT 라이브러리에서 ②·③이 멈춤 | **그 라이브러리를 대조해 등록** ([이슈 #5](https://github.com/dasjjl-svg/KT_TABLE_TV/issues/5)). 모르는 버전이면 실행하지 않고 모델명·크기·SHA-256을 표시. 라이브러리를 통과해도 부트로더가 확인된 것과 다르면 ③은 멈춤([이슈 #6](https://github.com/dasjjl-svg/KT_TABLE_TV/issues/6)) |
| 순정 백업과 복원 | 순정을 되살릴 수 없는 시스템 백업만 제공. 되돌리려면 UART 필요 | **USB로 순정 전체를 백업하고 같은 TV에 복원.** 설치하지 않았다면 부팅 설정만 몇 초 만에 되돌림 |
| USB로 LineageOS 실행 | 없음 | **추가** ([이슈 #4](https://github.com/dasjjl-svg/KT_TABLE_TV/issues/4)). 내장 저장소를 분리하고 USB에서 시작. 계정·앱·설정은 USB의 `ct1105-usb` 폴더에 저장 |
| USB로 Home Assistant 실행 | 없음 | **추가.** PC가 공식 이미지를 받아 USB에 넣고, TV는 유선 LAN에서 서버로 동작. 데이터는 `ct1105-ha` 폴더에 저장 |
| 순정 도우미 `SmartFactory.apk` | 1.44 | **1.45.** ③의 이름과 검사, 오류 안내를 바꾸고 진단 파일을 추가 ([아래](#순정-도우미-145)) |
| TV 설치 프로그램 메뉴 | 다시 검사 · USB에 백업 · 설치 · 재부팅 | **순정 복원**과, 그 방식으로 만든 USB에서만 보이는 **USB로 LineageOS 실행 · USB로 HA 실행** 추가 |
| PC 딸깍툴 | 빈 USB에 설치 파일만 복사 | **사용 방식 메뉴.** 만들었던 USB를 포맷하지 않고 [제자리에서 업데이트](#pc-딸깍툴) |
| 권장 USB | 2 GB 이상, 백업하면 8 GB 이상 | **16 GB 이상** |
| 시스템과 앱 | 홈 0.88 · 리모컨 1.37 · 설정 오버레이 2.11 · CPU26 · W6 | **바뀌지 않음** |

### 순정 도우미 1.45

- **③의 검사를 늘렸습니다.** v1.1.7은 모델명, KT 라이브러리, USB 파일, 부팅 설정 영역의 위치를 확인했습니다. v1.1.8은 플래시를 두 번 읽어 **부트로더의 해시, 지금 쓰는 부팅 설정, 순정 커널의 서명**까지 확인합니다. 하나라도 다르면 TV에 쓰지 않습니다. 그래서 몇 분 걸립니다.
- **③이 저장하는 원본이 늘었습니다.** v1.1.7은 덮어쓸 부분만 `ct1105-stock-bootargs`에 남겼습니다. v1.1.8은 순정으로 되돌릴 때 필요한 부팅 설정과 플래시 사본을 `ct1105-stock-<번호>` 폴더에 쓰고, 다시 읽어 확인한 다음 TV를 바꿉니다.
- **오류 안내가 구체적입니다.** 다시 누르면 되는 경우, 다시 눌러도 같은 경우, 전원을 그대로 둬야 하는 경우를 나눠 알립니다.
- **②가 진단 파일을 만듭니다.** CT1105-SB와 다르거나 부팅 설정이 확인된 것과 다른 TV에서는 `ct1105-diag-…` 폴더를 만듭니다. 공개해도 되는 파일은 그 안의 `info.txt`뿐입니다.

### PC 딸깍툴

- 시작할 때 **[1] TV 내장 저장소에 설치 · [2] USB로 LineageOS 구동 · [3] USB로 Home Assistant 구동** 중에서 고릅니다.
- 이 도구로 만든 USB는 비우지 않아도 됩니다. 설치 파일만 새 파일로 바꾸고 `ct1105-stock-…`, `ct1105-backup-…`, `ct1105-diag-…` 폴더는 그대로 둡니다. v1.1.7로 만든 USB도 같은 방법으로 올립니다.
- USB에 저장된 LineageOS와 Home Assistant의 데이터도 그대로 둡니다. 물어볼 때 `지우기`를 직접 입력한 경우에만 처음부터 다시 만듭니다.
- 새 파일을 옆에 쓰고 다시 읽어 확인한 뒤에 이름을 바꿉니다. 중간에 끊기면 같은 USB로 다시 실행합니다.
- 이미 설치한 CT1105-BW용 USB를 새로 만들 때 쓰는 `--stock 폴더경로`를 추가했습니다. [모든 사용법](tools/usb-oneclick/README.md)

### 바뀐 파일과 바뀌지 않은 파일

설치 ZIP의 파일은 11개에서 13개가 됐습니다.

| 파일 | v1.1.7 | v1.1.8 |
| --- | ---: | ---: |
| `SmartFactory.apk` (순정 도우미) | 215,413바이트 | 237,948바이트 |
| `ct1105.img` (설치 프로그램) | 29,065,216바이트 | 31,555,584바이트 |
| `kttvboot.img` (CT1105-BW 설치 프로그램) | 없음 | 31,555,584바이트 |
| `ct1105/boot-bw.img` (CT1105-BW 커널) | 없음 | 33,554,432바이트 |
| `ct1105/manifest.txt` (설치 목록) | 590바이트 | 688바이트 |
| `README.txt`, `THIRD_PARTY_NOTICES.md` | | 내용 갱신 |
| `ct1105/`의 `system.img`, `boot.img`, `env.bin`, `userdata.pack`, `tmpdata.pack`, `cache.pack` | | **바이트 단위로 같음** |

시스템, SB·LW·CT1105용 커널, 초기화용 앱 7개가 같으므로 홈·리모컨·설정·화질·소리·Wi-Fi의 동작과 [순정 기능 이식 점수](#순정-kt-기능-이식-현황)는 바뀌지 않았습니다. [6개 논리 영역](hardware/usb-installer/roles/README.md)과 [제외한 앱·오버레이 20개](hardware/usb-installer/roles/removed-apps.json)도 그대로라 채널 목록, 설정 검색, 연락처와 백업에 제약이 있습니다. [파일별 크기와 SHA-256](tools/usb-oneclick/payload.json)

### 새 화면 4장 (가상 TV)

**실제 TV가 아니라 가상 TV(QEMU)에서 찍었습니다.** 저장소를 줄이고 지어낸 데이터를 넣은 시험 환경이라 용량, 커널, 부팅 설정 줄의 값은 실제 TV와 다릅니다. Home Assistant 화면은 시험용 가짜 이미지로 띄운 것이며 주소, 버전, 시각도 시험용 값입니다.

| 가상 TV · 설치 프로그램 첫 화면 | 가상 TV · 순정으로 되돌리기 확인 |
| --- | --- |
| [![가상 TV에서 찍은 설치 프로그램 첫 화면. 다시 검사, USB에 백업, 설치, 순정 복원, USB로 LineageOS 실행, USB로 HA 실행, 재부팅 버튼이 있다](docs/port-status/images/v118-menu.png)](docs/port-status/images/v118-menu.png) | [![가상 TV에서 찍은 순정으로 되돌리기 확인 화면. 취소와 순정으로 되돌리기 버튼이 있다](docs/port-status/images/v118-restore.png)](docs/port-status/images/v118-restore.png) |
| **가상 TV · USB에서 LineageOS를 시작하기 전 카운트다운** | **가상 TV · USB에서 실행한 Home Assistant의 주소와 상태** |
| [![가상 TV에서 찍은 카운트다운 화면. 4초 뒤 USB에서 LineageOS를 시작한다고 알린다](docs/port-status/images/v118-usb-lineage.png)](docs/port-status/images/v118-usb-lineage.png) | [![가상 TV에서 찍은 Home Assistant 상태 화면. 접속 주소와 상태, 네트워크, 버전, 데이터, 시각이 나온다](docs/port-status/images/v118-usb-ha.png)](docs/port-status/images/v118-usb-ha.png) |

## 확인한 것과 확인하지 못한 것

개발기는 CT1105-SB 한 대입니다. **그 TV에서도 v1.1.8은 실행하지 않았습니다.**

| 기능 | PC와 가상 머신에서 확인한 것 | 확인하지 못한 것 |
| --- | --- | --- |
| 순정 백업·설치·복원 | 가상 TV에서 백업 → 설치 → 복원을 하고, 복원 중에 전원을 끊었다가 다시 해서 저장소의 모든 바이트가 처음과 같음. ③만 한 TV의 부팅 설정 되돌리기 | 배포 파일로 실제 TV에 설치, 실제 부트로더가 되돌린 설정을 옮기는 단계, 복원 뒤 순정 첫 부팅 |
| CT1105-BW | 같은 도구로 SB 커널을 바이트까지 똑같이 다시 만든 뒤 BW 변경을 적용. QEMU에서 커널 시작. 가상 TV에서 백업 → 설치 → 복원 | 실제 BW에서 부팅, 화면, 터치, 키, Wi-Fi, 소리 등 전부 |
| CT1105-BB | 이름 인식과 거절 | 기판과 부트로더 |
| 구형 `CT1105` 라이브러리 | SB 라이브러리와 명령 60개를 기계어 수준에서 대조해 같음 | 제보된 TV는 부트로더가 확인된 것과 달라 ③에서 멈춤([이슈 #6](https://github.com/dasjjl-svg/KT_TABLE_TV/issues/6)). 그 부트로더의 동작과 첫 부팅까지 전부 |
| USB로 LineageOS | QEMU에서 Android 시작 완료 신호(`sys.boot_completed=1`), 정상 재시작, 쓰는 중 전원 차단 뒤 복구 | 홈 화면, 영상, 소리, 실제 USB 메모리에서의 속도 |
| USB로 Home Assistant | 가상 TV에서 합성(가짜) 이미지로 시작, 재시작, 이미지 교체, USB 분리, 데이터 오류 | 진짜 Home Assistant 이미지와 `ghcr.io` 내려받기, 실제 TV의 LAN과 USB 동글 |
| 설정을 유지하는 업데이트 | v1.1.4·v1.1.5·v1.1.6·v1.1.7의 배포 파일에서 올리는 과정을 파일로 재현 | 실제 TV에서 v1.1.8로 업데이트 |
| PC 딸깍툴 | 맥에서 배포 파일 전체를 임시 폴더에 쓰고 다시 확인 | 윈도우와 리눅스에서 실행 |

가상 TV는 부트로더, 실제 화면과 리모컨, USB 단자의 호환성을 흉내 내지 못합니다. 통과했다고 실제 TV에서 된다는 뜻은 아닙니다. 배포하는 `ct1105.img`에서 꺼낸 설치 프로그램으로 배포하는 `system.img`, `boot.img`, `env.bin`과 초기화용 묶음 3개를 실제 크기(7.8 GB)의 가상 저장소에 설치하고, 파일의 모든 바이트가 제자리에 쓰였는지 비교했습니다. 백업 → 설치 → 복원 전체 과정에는 배포하는 `ct1105.img`, `kttvboot.img`, `system.img`가 아니라, **같은 소스로 만든 시험용 설치 프로그램과 지어낸 작은 시스템**을 썼습니다. Android 시작 완료 신호와 일부 시험은 마지막 수정 직전 빌드에서 확인했습니다. [시험별 빌드와 남은 확인](docs/WORK_IN_PROGRESS_KO.md#v118에-새로-넣은-작업)

이전 버전에서는 CT1105-SB 한 대로 USB 부팅, 설치, 첫 부팅을 확인했습니다. 순정 상태의 TV에서 ①부터 첫 부팅까지 한 번에 돌려 본 적은 없습니다.

## 자주 묻는 질문

**v1.1.7을 쓰고 있습니다. 업데이트해야 하나요?**

아니요. 시스템과 앱이 같습니다. USB로 Home Assistant나 LineageOS를 실행해 보고 싶다면 v1.1.8로 USB만 만들고, TV에 다시 설치하지 않아도 됩니다. v1.1.4~v1.1.6이라면 [v1.1.7에서 바뀐 앱](docs/TV_UPDATE_1.1.7_KO.md)까지 함께 올라갑니다.

**이미 설치한 TV를 순정으로 되돌릴 수 있나요?**

**설치하기 전에 그 TV에서 만든 순정 백업이 있을 때만** 됩니다. v1.1.7 이하에서 만든 `ct1105-backup-…`은 순정 백업이 아니고, 다른 TV의 백업도 쓸 수 없습니다. 이 프로젝트는 KT 순정 이미지를 배포하지 않습니다. 같은 TV의 순정 eMMC 전체와 SPI를 다른 방법으로 떠 두었다면 [PC에서 변환](docs/STOCK_RESTORE_KO.md#예전에-떠-둔-전체-덤프가-있다면)할 수 있습니다.

**USB로 실행하면 TV가 바뀌나요?**

실행하는 동안에는 TV 내장 저장소의 드라이버를 분리하므로 내장 저장소에 쓰지 않습니다. 이미 이 LineageOS를 설치한 TV는 USB를 빼고 켜면 원래 시스템이 켜집니다. **순정 TV는 처음에 ③으로 부팅 설정을 바꿔야 합니다.** CT1105-SB·LW·CT1105는 그 뒤로 USB가 없으면 켜지지 않습니다. 순정으로 돌아가려면 ③을 한 USB로 켜서 카운트다운 중에 아무 키나 누르고 **순정 복원**을 고르세요.

**③을 눌렀더니 USB 없이 켜지지 않습니다. 고장인가요?**

CT1105-SB·LW·CT1105의 정상 상태입니다. USB를 꽂고 전원을 넣으면 설치 프로그램이 뜹니다. 설치를 끝내거나 **순정 복원**을 하면 USB 없이 켜집니다. CT1105-BW는 설치하기 전까지 USB를 빼면 순정으로 켜지도록 만들었지만 실기에서 확인하지 못했습니다.

**③이 거절하면 무엇을 보내야 하나요?**

화면에 "**TV는 바꾸지 않았습니다**"나 "**원래대로 되돌렸습니다**"가 있으면 TV는 누르기 전과 같습니다. 아래 내용을 [이슈](https://github.com/dasjjl-svg/KT_TABLE_TV/issues)에 올려 주세요.

| 화면에 나오는 말 | 보낼 것 |
| --- | --- |
| KT 소프트웨어는 아직 확인하지 못한 버전입니다 | 화면의 모델명, 라이브러리 크기, SHA-256 |
| 부트로더는 확인된 종류가 아닙니다 · 지금 부팅 설정이 확인된 순정 설정과 다릅니다 | **②**를 눌러 생긴 `ct1105-diag-…` 폴더의 **`info.txt` 하나만** |
| 그 밖의 말과 괄호 안의 코드 | 화면의 글과 괄호 안의 코드 |

`private` 폴더와 `ct1105-stock-…` 폴더에는 그 TV의 식별 정보가 들어 있습니다. 올리지 마세요. 진단 폴더 이름의 번호도 그 TV에서 나온 값이니 가려 주세요. "작업이 끝났는지 확인하지 못했습니다"나 "되돌리지도 못했습니다"가 나오면 **전원과 USB를 그대로 두고** [매뉴얼 3단계](docs/USB_INSTALL_KO.md#3단계--순정-tv에서-usb로-켜기)의 ‘③에서 오류가 나올 때’를 따르세요.

**USB를 포맷하거나 다른 USB로 바꿔도 되나요?**

`ct1105-stock-…` 폴더가 있는 USB는 포맷하지 마세요. 그 TV를 순정으로 되돌릴 때 꼭 필요합니다. 꼭 바꿔야 하면 [폴더부터 PC에 복사하고 새 USB에 먼저 넣으세요](docs/USB_INSTALL_KO.md#usb를-다시-만들거나-바꿀-때). 백업에는 계정과 개인 정보가 들어 있으므로 USB를 남에게 주지 마세요.

**v1.1.7 도우미로 ③만 누르고 설치하지 않았습니다.**

그때 저장된 `ct1105-stock-bootargs` 폴더만으로는 순정 백업도 순정 복원도 할 수 없습니다. [선택할 수 있는 방법](docs/USB_INSTALL_KO.md#순정-tv에서-설치를-고르면)을 먼저 읽으세요.

**USB로 실행한 Home Assistant에서 애드온을 쓸 수 있나요?**

아니요. 공식 컨테이너 이미지의 Home Assistant Core만 실행하며 애드온 스토어와 슈퍼바이저가 없습니다. 와이파이와 내장 블루투스도 쓰지 않습니다. 처음 주소가 나오면 **바로 계정을 만드세요.** 그 전에는 같은 네트워크의 누구나 먼저 관리자가 될 수 있습니다. [할 수 없는 것](docs/USB_RUN_KO.md#usb로-home-assistant)

## 사진과 설정 화면

아래 네 장은 **실제 CT1105-SB**의 화면입니다.

| 앱 목록 → 사진 | 설정 → 화면 → 배경화면 |
| --- | --- |
| [![사진 네 장이 최신순으로 표시된 앱 화면](docs/port-status/images/v117-photos.png)](docs/port-status/images/v117-photos.png) | [![숲빛 배경 미리보기 및 사진 앱 선택](docs/port-status/images/v117-wallpaper.png)](docs/port-status/images/v117-wallpaper.png) |
| **설정 → 화면 → 화질 모드** | **설정 → 소리 → 음향 모드** |
| [![또렷한 화면을 선택한 화질 설정](docs/port-status/images/v117-picture.png)](docs/port-status/images/v117-picture.png) | [![표준을 선택한 음향 설정](docs/port-status/images/v117-sound.png)](docs/port-status/images/v117-sound.png) |

2027-01-01 CT1105-SB 개발기에 v1.1.7의 앱 4개를 적용한 뒤 캡처했습니다. v1.1.8의 앱도 같은 파일입니다. 위 사진은 시험용 이미지입니다. 사진을 열고 리모컨의 **위**를 누른 다음 미리보기에서 **설정**을 선택하면 배경화면으로 저장됩니다. 원본을 제거한 후에도 사본이 유지됩니다. **기본 배경 복원**을 누르면 저장된 사본이 지워집니다.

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

| 순정 기능 이식 완료율 | 개발 진행률 추정 | 남은 순정 기능 |
| --- | --- | --- |
| **65%** · 13 / 20개 | **82.5%** · 1,650 / 2,000점 | **[7개](#남은-순정-기능-7개)** |

2027-01-01 기준 CT1105-SB 개발기 누적 결과입니다. **v1.1.8은 시스템이 v1.1.7과 같아 점수를 바꾸지 않았습니다.** [v1.1.6 공개 당시](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/docs/port-status/features.csv)에는 완료율 60%, 진행률 76.25%, 남은 기능 8개였습니다. 그 뒤 삼성 AX85의 실제 풍량 변화를 확인해 가전 IR을 완료 처리했습니다. 진행률에는 부분 검증 점수를 반영합니다. [20개 항목의 계산과 판정 근거](docs/port-status/progress.md)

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

v1.1.8에 새로 들어간 CT1105-BW 지원, 순정 백업과 복원, USB 실행은 [새로 넣은 작업](docs/WORK_IN_PROGRESS_KO.md#v118에-새로-넣은-작업)에 따로 정리했습니다. 아래는 그 전부터 진행한 8개 작업입니다. [상세 기록](docs/WORK_IN_PROGRESS_KO.md)에서 모델별 설치 검증과 다음 시험을 확인할 수 있습니다. [성능 비교와 측정 조건](docs/port-status/benchmarks.md)도 별도로 정리했습니다.

| 작업 | 확인한 결과 | 다음 확인 | v1.1.8 반영 |
| --- | --- | --- | --- |
| 홈·설정·리모컨 | SB 실기에서 설정 키와 블루투스 검색·필터 확인. USB 사진 목록과 Wi-Fi 4단계 표시는 모의 시험 통과 | 실제 USB 사진 삽입·분리, 무선 연결 중 신호 표시, 새 기기 페어링 | **v1.1.7의 앱 4개 그대로 포함** |
| 본체 입력·표시등 | 후면 빨강 → 녹색 전환과 내장 블루투스 동작을 확인했습니다. 버튼 진단 V5.2는 오프라인 검사 12건과 ARM64 통합 빌드를 통과했습니다. | 볼륨 ± 및 후면 키 입력 복구, 전면 LED 바와 전환 키 조명, 마이크·HDMI 오디오 | 기존 LK3 유지. V5.2 제외 |
| 코덱·PIP | 개발기 `#61p2 r2`에서 HEVC Main10 4K60과 AVC 720p30을 동시에 재생했습니다. 120초간 주 영상은 평균 **59.78fps**였습니다. MPEG-1·2·4 Part 2와 H.263은 총 96장 출력·순서를 대조했습니다. MVC는 기본 시점 한 장만 확인했습니다. | VP9 4K60·MVC 양안 미완료. VC-1·AVS·DivX 3 실기 오류, VP6 파서 오류, RV8·9는 모의 시험만 통과. 내장 출력은 FHD 8비트 SDR | C01·C03 유지. 개발기 4K·시스템 PIP 제외 |
| 전원·Wi-Fi | `#54d2`에서 정상 종료 시 데이터 영역 분리를 개선했습니다. `#55w1`에서 얕은 절전 5회 통과, USB 480 Mbps 유지, 유선 병행 시 Wi-Fi IP 확보 4/4회 | 무선 단독 장시간 유지, 예외 종료 때의 데이터 분리, 깊은 절전과 리모컨 복귀 | W6 유지. 후속 전원 변경 제외 |
| 소프트웨어 안정성 | 개발 커널 기반 QEMU 비교에서 부팅 경고 4종을 해소하고 예외 복구 모의 시험 19건을 통과했습니다. | 제품 부팅 초기화 호환성, 실제 전원 손실 후 자동 복구, 긴 재생에서 음성 동기 확인 | 경고 수정 후보 제외 |
| TWRP v4 | 단일 EROFS·6분할 자동 인식, 커널과 시스템을 짝으로 저장하는 백업과 Mac 도구를 개발했습니다. 이전 6분할 전용판 QEMU 시험 13회, 새 백업 형식 오프라인 시험 29건 통과 | 최신 통합판 회귀 시험과 실제 USB 부팅·화면·리모컨·백업 | TWRP 제외. 순정 백업·복원은 설치 프로그램이 따로 제공 |
| CPU·GPU 전력 관리 | CPU26은 보호 조건이 맞으면 600~1,596 MHz, 요청 간격 10 ms를 적용합니다. [SB 혼합 부하 시험](docs/port-status/benchmarks.md#cpu26-자동-클럭과-온도)에서 32,751회 전환, 최고 65.84°C를 기록했습니다. | 300초 추가 대기, 물리 전압 실측, GPU 제어 및 AVS | **기존 CPU26 유지**. 전압 쓰기·깊은 절전 잠금 |
| TrustedCore | QEMU에서 독립 부팅 3회로 순정 서비스와 내장 보안 앱(TA) 호출을 확인했습니다. 가상 카드 2장으로 6회 부팅해 저장과 재부팅 후 통신도 확인했습니다. 별도 Android 16 가상 환경에서는 개발용 SDK의 TA 호출 16건을 통과했습니다. | 실제 부팅 인계와 장애 복구, 서비스 통신 및 저장소 호환성 | 오프라인 후보 제외 |

## 더 알아보기

[전체 문서](docs/README.md) · [순정 백업과 복원](docs/STOCK_RESTORE_KO.md) · [USB로 구동](docs/USB_RUN_KO.md) · [이전 버전 변경 이력](docs/README.md#이전-버전) · [설치 문제 해결](docs/USB_INSTALL_KO.md#문제가-생겼을-때) · [리모컨 조작](hardware/lineage-port/targets/android-16-tv/apps/RemoteKeysTV/README.md) · [홈과 스마트홈 연결](docs/HOME_ASSISTANT_KO.md)

[KT 제품 소개](https://gigagenie.kt.com/tatv/main.do) · [KT 사용 설명서](https://gigagenie.kt.com/storage/upload/contract/KT_TABLE_TV.pdf#page=18) · [개인정보와 재배포](docs/PRIVACY_KO.md) · [외부 구성 요소 및 권리 고지](THIRD_PARTY_NOTICES.md)

KT와 무관한 개인 개발 프로젝트입니다. 가입형 IPTV·VOD와 KT 계정·서버 서비스는 이식 범위에서 제외합니다. 프로젝트 자체 코드는 [MIT](LICENSE), 커널 드라이버와 AOSP 파생 파일은 각 파일의 라이선스를 따릅니다. USB의 앱과 펌웨어에 대한 권리는 각 제공자에게 있습니다.
