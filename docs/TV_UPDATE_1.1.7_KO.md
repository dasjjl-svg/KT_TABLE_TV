# CT1105 USB 설치 v1.1.7 변경 내역과 검증 결과

> **보존용 기록**　이 문서는 v1.1.7의 변경 내역과 당시 검증 결과입니다. 현재 버전은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)이고 설치는 [USB 설치 매뉴얼](USB_INSTALL_KO.md)을 따릅니다.
>
> **지금과 다른 점**　아래에는 순정 복구에 UART가 필요하다고 적혀 있습니다. v1.1.8부터 설치 전에 순정 백업을 만든 TV는 [USB로 순정을 복원](STOCK_RESTORE_KO.md)할 수 있습니다. 백업 없이 설치한 TV와, v1.1.7의 ③만 누르고 아직 설치하지 않은 TV는 이 방법으로 되돌릴 수 없습니다. CT1105-BW를 거부한다는 설명과 도우미 1.44도 당시 기준입니다. v1.1.8은 도우미 1.45를 쓰고, BW를 실험적으로 지원하며, 구형 KT 소프트웨어의 라이브러리를 한 종류 더 인식합니다. 시스템과 앱은 v1.1.7과 같아서 v1.1.7을 잘 쓰고 있다면 다시 설치할 필요가 없습니다. **CT1105-LW와 접미사 없는 CT1105는 [확인 중](USB_INSTALL_KO.md#기종별-차이)으로 바꿨으니 순정에서 새로 설치하지 마세요.** v1.1.7의 ③은 부트로더를 확인하지 않습니다.
>
> [버전별 기록](README.md#이전-버전)

구형 KT 소프트웨어에서 모델명을 `CT1105`로만 표시해도 순정 USB 도우미로 백업과 설치 준비를 진행할 수 있습니다. **CT1105-SB · CT1105-LW · CT1105 모두 같은 딸깍툴과 USB 한 종류를 사용**합니다. 사진을 홈 배경으로 저장하는 기능을 추가하고 리모컨의 빠른 설정을 개편했습니다. 초기화 설치용 USB에 넷플릭스 모바일판을 추가했습니다.

[딸깍툴 받기](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.7) · [당시 USB 설치 매뉴얼](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/docs/USB_INSTALL_KO.md) · [실제 화면 4장](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/README.md#사진과-설정-화면) · [v1.1.6에서 바뀐 소스 전체](https://github.com/dasjjl-svg/KT_TABLE_TV/compare/v1.1.6...v1.1.7)

> [!WARNING]
> **순정에서 설치하거나 ‘초기화하고 설치’를 선택하면 계정·앱·설정이 지워집니다.** 순정 도우미의 ②는 부트파일만 백업합니다. 개인 자료는 별도로 보관하세요. ③부터 부팅 설정이 바뀌고 순정 복구에는 UART 연결이 필요합니다.
>
> 새 USB로 실제 TV에 설치해 첫 부팅까지 확인하는 시험은 세 모델 표기 모두 남았습니다. 앱 4개는 CT1105-SB 개발기에서 각 패키지를 적용해 확인했습니다.

## 어떤 파일을 받아야 하나

- **일반 설치**　[Windows x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-Windows-x64.exe) · [macOS 유니버설 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-macOS.zip) · [Linux x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-Linux-x64) · [Linux ARM64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-Linux-arm64) 중 하나를 고릅니다. macOS에서는 압축을 풀고 `USB 만들기.command`를 엽니다.
- **오프라인·수동 설치**　[전체 설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/CT1105-USB-Installer-v1.1.7.zip)을 실행 파일 옆에 두거나 빈 MBR·FAT32 USB의 최상위에 풉니다. `SmartFactory.apk`도 ZIP에 들어 있습니다. 이전 USB에 일부 파일만 덮어쓰면 버전 검사를 통과하지 못할 수 있습니다.
- **이미 v1.1.4~v1.1.6을 사용하는 경우**　순정 도우미를 건너뛰고 새 USB로 부팅해 **설정 유지하고 설치**를 선택합니다. 이 항목이 없으면 취소하세요. 사용자 영역 p19를 유지해도 개별 앱의 설정 유지까지 보장되지는 않습니다.
- **첫 부팅**　설치 완료 안내에 따라 USB를 빼고 다시 시작합니다. 홈에서 앱 설치가 끝나면 약 3분을 더 기다리고 한 번 더 다시 시작하세요. 본체 마이크 차단 키를 누르면 재부팅될 수 있으니 리모컨을 사용하세요.

## v1.1.6과 비교한 사용자 동작

| 항목 | v1.1.6 | v1.1.7 |
| --- | --- | --- |
| 순정 USB 도우미 | 1.43, SB·LW만 인식 | 1.44, 접미사가 없는 `CT1105`도 인식. 화면에 설치 버전과 ② 백업·③ 부팅 설정 변경의 차이를 표시 |
| PC 딸깍툴 | SB·LW용 ZIP 검증, 복사 후 재검증 | 세 표기 공통 ZIP 사용. `--changes`로 내려받기 전에 변경 사항 열람. `--verify`로 ZIP·폴더 검사. 저장소의 기본 실행 스크립트도 새 도구로 연결 |
| 미디어 앱 | 초기화 설치용 6개 | 7개. 넷플릭스 모바일 9.93.0 추가. 기본 APK와 분할 APK 4개를 함께 대조해 설치 |
| 홈패널 | 0.80 | 0.88. 앱 목록에서 사진을 최신순으로 탐색하고 전체 화면에서 방향키 **위**를 누르고 미리보기에서 **설정**으로 배경 저장. 원본이 사라져도 저장한 사본 유지. 기본 배경으로 복원 가능 |
| 리모컨 | 1.32 | 1.37. **≡** 한 번으로 빠른 설정을 열고 손을 뗐다가 다시 누르면 전체 설정으로 이동. 중복 표시 방지. 음량·밝기 조절 및 화질·음향·Wi-Fi·블루투스 바로가기. 종전 빠른 설정의 알림 서비스 제거. 설치된 모바일 쿠팡플레이의 방향키와 포인터 조작 추가 |
| TV 설정 | 1.0 | 1.0 개정판. 오른쪽 목록에서 블루투스 기기를 약 60초간 검색하고 이름이 없는 기기는 선택해서 표시. APK 버전 번호가 같아도 파일이 달라짐 |
| 설정 오버레이 | 2.8 | 2.11. 화면과 소리를 나눠 배경화면·화질 모드와 음향 모드를 각각 찾을 수 있도록 정리 |

[홈패널 조작](../hardware/lineage-port/targets/android-16-tv/apps/HomePanelTV/README.md) · [리모컨 키](../hardware/lineage-port/targets/android-16-tv/apps/RemoteKeysTV/README.md) · [설정 앱](../hardware/lineage-port/targets/android-16-tv/apps/TvSettingsPanel/README.md)

### 앱 구성과 로그인 정보

USB에는 **넷플릭스 모바일 9.93.0, SmartTube 32.80, 라프텔 TV 2.1.11, 치지직 TV 1.5.1, SOOP TV 2.21.2, Metrolist와 Metrolist TV 14.1.0**의 설치 파일 22개가 있습니다. 초기화용 이미지에 앱을 넣었습니다. 사용하던 TV의 계정·쿠키·토큰·시청 기록과 앱 데이터 폴더를 가져오지 않았습니다. 각자 본인 계정으로 로그인하세요.

- **초기화 설치**　개발기의 넷플릭스 모바일판과 해시가 일치하는 보관 원본 5개(기본·ARMv7·xhdpi·한국어·영어)를 첫 부팅에서 함께 설치합니다. APK를 재서명하지 않았습니다.
- **설정 유지 설치**　이미 설치한 앱을 유지합니다. 넷플릭스가 없는 경우에만 [기존 사용자용 추가 설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/CT1105-Netflix-Mobile-v1.1.7.zip)을 사용하세요. PC에서 Python 3과 승인된 ADB 연결이 필요합니다. 이 앱을 추가하기 위해 초기화하지 마세요.
- **확인 범위**　SB에서 이전 모바일판 960×540 재생과 이후 프로필 화면 진입을 확인했습니다. 새 USB의 첫 실행과 로그인·재생은 미검증입니다. TV판 넷플릭스와 호환성 경고로 로그인 전에 종료된 쿠팡플레이는 제외했습니다.

[앱 설치 방법과 확인 범위](MEDIA_APPS_KO.md) · [패키지·버전·서명·파일 해시](../hardware/usb-installer/roles/media-apps.json)

### 모델 확인 방식

PC에서는 USB 저장장치와 설치 파일을 검사합니다. TV의 모델을 사용자가 선택할 필요는 없습니다.

1. 순정 Android USB 도우미의 [모델 검사](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/hardware/panel-app/src/net/quber/afactorymode/UsbInstallerModels.java)는 ②와 ③에서 `CT1105`, `CT1105-SB`, `CT1105-LW`, `CT1105_SB`, `CT1105_LW`라는 **전체 문자열**을 허용합니다. `CT1105-BW`, `CT11050`, `CT1100`, 빈 값이나 잘못된 접미사를 거부합니다.
2. [USB 설치기](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/hardware/usb-installer/usb_model.h)는 부팅한 커널의 기기 트리에서 제조사와 SoC를 포함한 이름을 따로 대조합니다. 예를 들어 `Kaonmedia CT1105 (Hi3798CV200)`를 허용합니다. 저장장치 배치와 파일 무결성 검사도 유지했습니다.
3. [제품 설정](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/hardware/lineage-port/targets/android-16-tv/supported-models.json)은 세 표기를 `lineage_ct1105_sb_tv`로 연결합니다. 설치 뒤 공통 이미지의 기기 정보에 SB가 표시될 수 있습니다. 다른 기기의 백업을 사용하지 마세요.

## 설치 묶음에서 바뀐 파일

[v1.1.6 파일 목록](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/tools/usb-oneclick/payload.json)과 [v1.1.7 파일 목록](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/tools/usb-oneclick/payload.json)의 SHA-256을 대조했습니다. ZIP은 **753,397,433 → 794,558,709바이트**로 41,161,276바이트 커졌습니다. 내부 11개 중 7개가 바뀌었습니다.

| 파일 | 변경 내용 |
| --- | --- |
| `SmartFactory.apk` | 순정의 ②·③ 모델 판정, 도우미 화면, 설치 이미지와 목록의 해시 갱신 |
| `ct1105.img` | USB로 부팅하는 설치기의 모델 판정과 메뉴 제목, 허용하는 목록 해시 갱신 |
| `ct1105/manifest.txt` | 설치할 파일 6개의 크기와 해시 중 시스템과 초기 사용자 데이터 항목 갱신 |
| `ct1105/system.img` | `product`의 홈·오버레이와 `system_ext`의 리모컨·TV 설정 및 첫 부팅 스크립트 갱신 |
| `ct1105/userdata.pack` | 초기화 설치용 홈·리모컨과 부팅 스크립트 갱신, 넷플릭스 모바일판 5개 APK 추가. 설정 유지 설치에서는 이 묶음을 p19에 쓰지 않음 |
| `README.txt` · `THIRD_PARTY_NOTICES.md` | 구형 KT 모델의 설치 안내, 배포 구성 및 외부 구성 요소 고지 갱신 |
| `ct1105/boot.img` · `env.bin` · `tmpdata.pack` · `cache.pack` | 네 파일은 모두 `ct1105/` 아래에 있으며 이전 배포본과 바이트 단위로 동일 |

물리 파티션 19개와 p15의 [논리 파티션 6개](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/hardware/usb-installer/roles/layout.json) 배치를 유지합니다. 내장 부팅 커널은 `#51x1-lp6-cpu26ro`입니다. C01·C03 영상 가속, W6 Wi-Fi, HiPQ·QBS와 전압 쓰기 제한을 유지합니다. [기존 제외 목록](../hardware/usb-installer/roles/removed-apps.json)의 앱 18개·오버레이 2개도 그대로여서 채널 목록, 설정 검색, 연락처, 백업에 제약이 있습니다.

[첫 부팅 갱신 코드](../hardware/usb-installer/upgrade/apps.sh)는 바뀐 네 패키지에만 새 완료 기록을 사용합니다. 설치된 파일을 다시 읽어 일치 여부를 확인하고, 설정 앱 확인이 끝나야 오버레이를 활성화합니다. 설치에 실패하면 완료로 기록하지 않습니다. 앱 데이터를 강제로 지우거나 버전을 강제로 낮추지 않습니다.

### 검증값

| 대상 | 바이트 | SHA-256 |
| --- | ---: | --- |
| `CT1105-USB-Installer-v1.1.7.zip` | 794,558,709 | `dd495f5ab6f9a0c34606eeb2a645aaa7e5a433aabfc657999ab7d4f604ccf3bc` |
| `SmartFactory.apk` | 215,413 | `14baac6b873dabbc57239402368fd084b286f3ec543932fc77d3d2c8860f43a0` |
| `CT1105-Netflix-Mobile-v1.1.7.zip` | 41,127,826 | `6dfb7ed00c2ddc65410affebf0b13941a20d30ed62d4cdfa2fb895ca3eb63455` |

[배포 파일 전체 SHA256SUMS](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/SHA256SUMS) · [딸깍툴 검증 모드](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/tools/usb-oneclick/README.md) · [외부 구성 요소 고지](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.7/THIRD_PARTY_NOTICES.md)

## 확인한 범위

| 환경 | 결과 |
| --- | --- |
| CT1105-SB 개발기 | 적용한 APK 4개의 해시 대조, 사진 선택과 배경 복원, 빠른 설정의 키 동작, 블루투스 검색 종료와 기기 이름 필터 확인 |
| Android 모의 시험 | 화면 동작 7건 통과. USB 사진 줄의 삽입·제거, 네 단계 Wi-Fi 신호, 배경 미리보기·복원과 버튼 입력 등을 시험 |
| PC | macOS에서 전체 ZIP과 임시 폴더에 복사한 11개 파일 재검증. Linux ARM64 가상 머신에서 ARM64·x64 실행 파일 자체 검사. Windows x64는 빌드 및 실행 스크립트 구문 검사. 실제 USB 기록은 미시험 |
| 이전 버전 업데이트 | v1.1.4·v1.1.5·v1.1.6의 실제 배포 파일을 대조하고 일반 파일로 저장장치를 모의 구현. `CT1105`로 설정 유지 설치 후 SB·LW로 재설치 시험. p9·p14·p18·p19 보존 확인 |
| 미디어 앱 | 7개 패키지의 설치 파일 22개에서 Android 16용 서명·버전·분할 구성을 확인. 기존 사용자용 ZIP의 파일 검증과 손상된 APK 거부 확인. 모의 설치 6건에서 누락·실패·재시도·기존 설치 유지 등을 점검 |
| 오류 처리 | 미지원 모델, 크기·위치가 맞지 않는 사용자 영역, 잘못된 갱신 기록, 이전 목록·설치 이미지 혼합, 손상된 부팅 파일과 이전 시스템 파일을 거부 |
| ARM64 QEMU | 6개 논리 영역을 읽기 전용으로 마운트. 항목 5,484개와 파일 해시 4,794개 대조, 추가 검사 152건 및 Bionic 링크 10건 통과. Android 프레임워크와 실제 주변기기 부팅은 시험 범위에서 제외 |
| 초기화용 데이터 | 묶음을 6,017,777,664바이트로 복원해 파일시스템 검사 통과. 동기화 파일 17개와 미디어 APK 22개를 포함한 총 100개 항목 확인 |

**실기에서 더 확인할 일**　세 표기의 순정 도우미 실행과 최종 USB 설치·첫 부팅, 실물 USB 사진의 삽입·분리, 무선 연결 중 신호 강도, 신규 블루투스 기기 연결과 재연결이 남았습니다. 구형 KT 소프트웨어의 모델명 차이를 수정한 것으로, 펌웨어별 동작은 별도 확인이 필요합니다.

## 순정 기능과 개발 작업

2027-01-01 기준 SB의 누적 이식 완료율은 **60% → 65%**(12 → 13개), 단계별 개발 진행률 추정은 **76.25% → 82.5%**(1,525 → 1,650점)입니다. 삼성 AX85의 실제 풍량 변화로 가전 IR을 완료 처리했습니다. 후면의 적·녹 LED를 확인해 표시등은 75점, 블루투스 검색과 얕은 절전은 각각 50점으로 반영했습니다.

남은 **7개**는 HDMI 영상·소리, 본체 음성 호출, 상단·후면 버튼, 표시등, 휴대폰 음악 수신, 블루투스 주변기기 연결, 깊은 절전·깨우기입니다. 이 집계에는 여러 개발 빌드의 실기 기록이 들어갑니다. 설치 성공률은 별도로 측정해야 합니다.

개발기 `#61p2 r2`의 HEVC Main10 4K60·Android 시스템 PIP, V5.2 본체 버튼, 후속 절전·무선 변경, TWRP v4, TrustedCore 시험판은 이번 USB에서 제외했습니다. 표준 USB 백업은 유지합니다.

[개발 작업 8개의 실기·모의 시험과 남은 과제](WORK_IN_PROGRESS_KO.md) · [전체 문서](README.md) · [점수 산정 근거](port-status/progress.md) · [기능 20개 CSV](port-status/features.csv)
