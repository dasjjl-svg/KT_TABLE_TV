# CT1105-SB · CT1105-LW · CT1105 · CT1105-BW USB 딸깍툴

**v1.1.8 설치 방식**　초기화용 전체 ZIP은 미디어 앱 7개의 설치 파일을 포함합니다. 기존 사용자 영역을 보존하면 넷플릭스가 자동으로 추가되지 않습니다. [기존 사용자용 ZIP과 추가 설치 절차](../../docs/MEDIA_APPS_KO.md)를 확인하세요. 앱 추가 ZIP은 USB 딸깍툴의 `--verify` 대상에서 제외합니다. [모델별 검증](../../docs/WORK_IN_PROGRESS_KO.md#설치-검증)

[Windows x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/KT-TableTV-OneClick-Windows-x64.exe) · [macOS Intel·Apple Silicon](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/KT-TableTV-OneClick-macOS.zip) · [Linux x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/KT-TableTV-OneClick-Linux-x64) · [Linux ARM64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/KT-TableTV-OneClick-Linux-arm64) · [설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.8/CT1105-USB-Installer-v1.1.8.zip)

TV에서 하는 일까지 포함한 전체 순서는 [설치 매뉴얼](../../docs/USB_INSTALL_KO.md)에 있습니다. 이 문서는 PC 도구만 설명합니다.

1. 빈 USB 메모리의 첫 파티션을 MBR·FAT32로 준비합니다. 이 도구로 만들었던 USB는 포맷하지 말고 그대로 다시 쓰세요. 순정 백업까지 하려면 16 GB 이상을 권장합니다.
2. Windows에서는 실행 파일을 열고 Mac은 ZIP을 풀어 `USB 만들기.command`를 실행합니다. Linux에서는 실행 권한을 준 뒤 터미널에서 실행합니다. Windows 상용 서명과 Apple 공증은 없습니다. 실행이 제한되면 설치 ZIP 전체를 USB 맨 위에 직접 풀어도 됩니다. v1.1.8로 실제 USB 메모리를 만들어 보지는 않았습니다. Mac에서는 임시 폴더에 전체 파일을 쓰고 다시 확인했고, Windows와 Linux용은 실행해 보지 않았습니다.
3. [사용 방식](#사용-방식)과 USB 번호를 고릅니다. 경로와 용량을 확인한 뒤 Y를 입력합니다. 프로그램은 포맷하지 않습니다. USB가 분리됐거나 [허용된 항목](#기존-usb-업데이트) 외의 자료가 있으면 중단합니다. Windows에서는 PowerShell, Linux에서는 lsblk, macOS에서는 diskutil로 마운트 정보를 확인합니다.
4. 다운로드한 설치 ZIP과 내부 파일을 검증합니다. 오프라인에서는 같은 버전의 설치 ZIP을 **실행 파일 옆에** 둡니다. 파일 이름은 `CT1105-USB-Installer-v1.1.8.zip` 그대로여야 합니다. Mac에서는 압축을 푼 `KT-TableTV-USB` 폴더 안에 둡니다. 복사 후 USB에서 읽은 모든 파일의 해시가 일치할 때까지 기다립니다. 오류가 나면 그 USB로 부팅하지 말고 같은 USB로 도구를 다시 실행하세요.
5. `USB 준비 완료 · 13개 파일 검증 통과`가 나오면 안전하게 꺼낸 뒤 TV에서 설치 방식을 선택합니다. 기존 1.1.4~1.1.7은 **설정 유지하고 설치**를 사용합니다. 초기화 설치나 순정에서 설치하면 계정·앱·설정이 지워집니다.

어느 기종이든 같은 ZIP을 사용합니다. **CT1105-LW와 접미사 없는 CT1105는 [확인 중](../../docs/USB_INSTALL_KO.md#기종별-차이)이니 아직 설치하지 마세요.** PC에서는 TV 모델을 조회하지 않습니다. 순정 앱과 TV 설치기가 각 단계에서 지원 대상을 확인합니다. `--changes`로 실행하면 USB 연결이나 다운로드 없이 [변경 사항과 검증 범위](changes-ko.txt)를 볼 수 있습니다. [실제 화면과 개발 현황](../../README.md)

소스 폴더의 `KT-TableTV-OneClick.bat`, `KT-TableTV-OneClick.command`, `KT-TableTV-OneClick.sh`도 인수 없이 열면 현재 USB 설치기를 실행합니다. 별도 `Lineage-1/2/3` 스크립트는 과거 UART Live-USB용입니다. 이 릴리스의 내장 설치 절차에 사용하지 마세요.

### 화면 순서

| 화면 | 할 일 |
|---|---|
| `USB를 어떻게 쓸까요? (Enter 1)` | [사용 방식](#사용-방식)의 번호를 입력합니다. 그냥 Enter를 누르면 1번입니다. |
| `USB 번호 선택 (Enter 취소)` | 경로, 전체 용량, 남은 공간을 보고 고릅니다. |
| `이 USB에는 사용하던 … 데이터가 있습니다` | 2·3번에서만 나옵니다. **Enter를 누르면 그대로 둡니다.** `지우기`를 입력하면 그 시스템의 계정과 설정을 지우고 처음부터 만듭니다. |
| `데이터 공간 선택` | 3번으로 처음 만들 때만 나옵니다. 2GB·4GB·8GB이며 Enter는 2GB입니다. 나중에 늘리려면 처음부터 다시 만들어야 합니다. |
| `그대로 둡니다`, `데이터를 그대로 씁니다`, `지우고 새로 만듭니다` | USB에 있는 폴더마다 어떻게 할지 보여 줍니다. 생각과 다르면 다음 질문에서 Enter를 눌러 취소합니다. |
| `진행하려면 Y 입력 후 Enter` | 여기까지는 USB에 아무것도 쓰지 않습니다. `Y`를 입력해야 시작합니다. |
| `[1]` ~ `[3]`, 2·3번은 `[4]`까지 | ZIP 준비, 복사, 13개 파일 다시 읽기, USB 구동 시스템 쓰기입니다. 끝날 때까지 USB를 뽑지 마세요. |

### 터미널 한 줄로 실행하기

실행 파일을 직접 받는 대신 아래 명령을 쓸 수 있습니다. 실행 파일과 SHA-256을 받아 대조한 뒤 사용자 폴더의 `KT_TableTV_Data/bin`에 두고 실행합니다. 관리자 권한을 요구하지 않습니다. 이 방법으로 오프라인 ZIP을 쓰려면 ZIP도 그 `bin` 폴더에 둡니다.

```sh
# macOS · Linux (x86_64, ARM64)
curl -fsSL https://github.com/dasjjl-svg/KT_TABLE_TV/releases/latest/download/KT-TableTV.sh | sh
```

```powershell
# Windows 10 · 11 64비트, PowerShell 5.1 이상
irm https://github.com/dasjjl-svg/KT_TABLE_TV/releases/latest/download/KT-TableTV.ps1 | iex
```

## 사용 방식

| 번호 | USB가 하는 일 | USB에 더 쓰는 것 |
|---|---|---|
| 1 | TV 내장 저장소에 설치, 순정 백업과 복원 | 없음 |
| 2 | **USB로 LineageOS 구동.** TV에 설치하지 않음 | `ct1105-usb/` 약 6.4 GB |
| 3 | **USB로 Home Assistant 구동.** TV에 설치하지 않음 | `ct1105-ha/` 이미지 1~2 GB + 데이터 2·4·8 GB |

- 어느 것을 골라도 설치 파일은 함께 들어갑니다. 2번과 3번 USB를 꽂고 켜면 8초 뒤 그 시스템을 시작하고, 그 전에 리모컨의 아무 키나 누르면 설치·백업·복원 메뉴가 나옵니다. 어느 시스템을 시작할지는 `ct1105-run.txt`에 적습니다. 1번으로 다시 만들면 이 파일을 지우므로 저절로 시작하는 것이 없습니다. 데이터 폴더는 남고 메뉴의 실행 버튼도 그대로 나옵니다.
- 계정·앱·설정은 그 폴더 안의 파일에 저장됩니다. 도구를 다시 실행해도 그대로 둡니다. `지우기`를 직접 입력했을 때만 처음부터 다시 만듭니다. 두 폴더를 한 USB에 함께 둘 수 있고, 방식만 바꾸려면 도구를 다시 실행해 번호를 고르면 됩니다.
- Home Assistant는 이 저장소에서 배포하지 않습니다. PC가 공식 저장소 `ghcr.io/home-assistant/home-assistant`에서 최신 안정판(arm64)을 받아 해시를 확인하고 읽기 전용 이미지로 바꿉니다. 받는 동안 PC에 임시 공간 몇 GB가 필요하며, 필요한 크기는 시작하기 전에 나옵니다. 받은 파일은 PC의 사용자 캐시 폴더 안 `KT-TableTV-HomeAssistant`에 두었다가 끝나면 지웁니다. 중간에 끊기면 남겨 두고 다음에 이어서 받습니다. USB에 이미 같은 버전이 온전하게 있으면 다시 받지 않습니다.
- KT 순정 TV는 USB만 꽂아서는 시작하지 않습니다. 설치 도우미 ③으로 부팅 설정을 한 번 바꿔야 합니다. 그 뒤 CT1105-SB·LW·CT1105는 USB 없이 켜지지 않습니다. USB 메뉴의 **순정 복원**에서 부팅 설정만 되돌릴 수 있습니다.

쓰는 코드는 [lineageusb](lineageusb/lineageusb.go)와 [hausb](hausb/hausb.go), TV에서 시작하는 코드는 [run-lineage](../../hardware/usb-installer/run-lineage)와 [run-ha](../../hardware/usb-installer/run-ha)에 있습니다.

## 기존 USB 업데이트

USB 맨 위에 아래 항목만 있으면 포맷하지 않고 설치 파일만 새로 바꿉니다. 다른 항목이 하나라도 있으면 아무것도 쓰지 않고 중단합니다. 백업이 든 USB라면 포맷하지 말고 화면에 나온 항목만 PC로 옮기세요.

| 항목 | 처리 |
|---|---|
| 이 프로젝트의 설치 파일 (`ct1105/manifest.txt`로 확인) | 새 파일을 옆에 `.ct1105-new` 이름으로 쓰고 다시 읽어 SHA-256을 대조한 뒤 이름을 바꿉니다. |
| `ct1105-stock-…/`, `ct1105-backup-…/`, `ct1105-diag-…/`, `CT1105_STOCK_INPUTS/`, `LOST.DIR/` | 목록에 표시하고 그대로 둡니다. 쓰거나 지우지 않습니다. `ct1105-stock-…`은 순정으로 돌아갈 유일한 자료이므로 PC에도 복사해 두세요. |
| `ct1105-usb/`, `ct1105-ha/` | USB로 구동하던 시스템의 데이터입니다. 고른 방식의 폴더만 [위 규칙](#사용-방식)대로 쓰고 나머지는 그대로 둡니다. |
| `ct1105-run.txt` | 고른 방식으로 바꿉니다. 모두 확인한 뒤 마지막에 씁니다. |
| PC가 만든 `System Volume Information/`, `FOUND.000/`, `.Trash-1000/`, `desktop.ini` 등 | 그대로 둡니다. `autorun.inf`는 거절합니다. |

- 공간이 충분하면 모두 쓰고 확인한 다음 한꺼번에 바꿉니다. 모자라면 확인이 끝난 파일부터 바꿔 자리를 만듭니다. 중간에 끊기면 파일마다 이전 것이나 새것이 남고, TV의 설치 프로그램은 섞인 묶음을 거절합니다. 도구를 다시 실행하면 남은 임시 파일을 지우고 처음부터 다시 씁니다.
- 파일을 지우거나 이름을 바꾸기 전에 처음에 고른 USB인지 다시 확인합니다. Home Assistant를 내려받는 동안 USB가 바뀌었으면 아무것도 지우지 않고 중단합니다.
- USB 구동 시스템을 새로 받다가 실패해도 쓰던 것이 온전하면 그대로 시작하도록 둡니다.
- 다시 읽어 검사할 때 macOS와 Linux에서는 PC의 파일 캐시를 거치지 않습니다. Windows에서는 캐시에서 읽을 수 있습니다. TV의 설치 프로그램은 쓰기 전에 USB의 파일을 다시 검사합니다.
- FAT32에는 저널이 없습니다. 복사 중에 USB를 뽑으면 파일 시스템 자체가 손상될 수 있습니다.
- 16 GB보다 작은 USB에서는 순정 백업이 들어가지 않을 수 있다고 알리고 계속합니다. CT1105-SB 한 대의 백업은 7.8 GB 중 약 4.5 GB였습니다. 많으면 8 GB이며 설치 파일 자리는 따로 필요합니다.

## USB가 목록에 나오지 않을 때

아래를 모두 만족하는 USB만 나옵니다. 내장 디스크를 고르는 실수를 막기 위한 조건입니다.

- USB로 연결됐고 쓰기 금지가 아닙니다. 노트북에 내장된 SD 카드 단자처럼 USB가 아닌 방식으로 연결된 것은 나오지 않습니다.
- 파티션 방식이 **MBR**(마스터 부트 레코드)이고 **첫 파티션이 FAT32**입니다. GPT, exFAT, NTFS는 나오지 않습니다.
- 운영체제가 연결한 상태입니다. Windows는 드라이브 문자가 있어야 하고, macOS는 `/Volumes`, Linux는 `/media`, `/run/media`, `/mnt` 아래에 마운트돼 있어야 합니다.

[FAT32로 포맷하는 방법](../../docs/USB_INSTALL_KO.md#1-2-usb를-fat32로-포맷하기)을 보세요. `ct1105-stock-…` 폴더가 있는 USB라면 포맷하기 전에 [폴더부터 옮깁니다](../../docs/USB_INSTALL_KO.md#usb를-다시-만들거나-바꿀-때).

## 오류가 나오면

`중단 ·` 뒤에 이유가 나옵니다. **어느 경우에도 먼저 포맷하지 마세요.** 순정으로 돌아갈 자료가 든 USB일 수 있습니다.

| 화면 | 할 일 |
|---|---|
| 사용할 USB가 없습니다 | [목록에 나오는 조건](#usb가-목록에-나오지-않을-때)을 확인합니다. |
| 이 USB에는 백업이나 사용하던 데이터가 있습니다. 포맷하지 마세요. "…"만 PC로 옮긴 뒤… | 이름이 나온 항목 하나만 PC로 옮기고 다시 실행합니다. 다른 항목이 또 나오면 되풀이합니다. |
| 빈 USB나 이 도구로 만든 USB가 필요합니다. 기존 항목 "…"을 확인하세요 | 다른 자료가 든 USB입니다. 필요한 파일을 옮기거나 다른 USB를 쓰세요. |
| USB 여유 공간이 부족합니다 | 쓰지 않는 `ct1105-usb`, `ct1105-ha` 폴더를 PC로 옮기거나 더 큰 USB를 씁니다. `ct1105-stock-…`은 사본을 만들기 전에 지우지 마세요. |
| USB가 바뀌었거나 분리됐습니다 · 준비하는 동안 USB의 Home Assistant 파일이 달라졌습니다 | 처음에 고른 USB만 꽂고 다시 실행합니다. |
| 완료되지 않았습니다. 이 USB를 TV에 꽂지 말고 같은 USB로 다시 실행하세요 | 그대로 합니다. 끝에 나온 이유가 반복되면 `ct1105-`로 시작하는 폴더를 옮겨 담은 다른 USB를 씁니다. |
| 새로 바꾸지 못했습니다. USB에 있던 시스템과 데이터는 그대로이고… | 쓰던 USB를 그대로 써도 됩니다. 나중에 다시 실행합니다. |
| 다운로드 응답 오류 · 서버 응답 … | 인터넷 연결을 확인하고 다시 실행합니다. 반복되면 설치 ZIP을 브라우저로 받아 실행 파일 옆에 둡니다. |
| 설치 ZIP 파일 크기가 다릅니다 · ZIP 검증 실패 | 실행 파일 옆에 둔 ZIP이 덜 받아졌거나 다른 버전입니다. 지우고 다시 받거나, ZIP 없이 실행해 도구가 받게 합니다. |
| USB에 쓴 …을 다시 읽으니 내용이 다릅니다 · USB를 다시 읽은 결과가 쓴 내용과 다릅니다 · 크기 또는 SHA-256 불일치 | USB 메모리가 내용을 제대로 저장하지 못한 것입니다. 한 번 더 하고, 같으면 다른 USB를 씁니다. |
| USB에 있는 … 데이터가 온전하지 않습니다 | 필요하면 그 폴더를 PC에 복사합니다. 다시 실행해 `지우기`를 입력하면 그 시스템만 새로 만듭니다. |
| USB의 … 폴더에 이 도구가 만들지 않은 "…"이 있습니다 | 그 파일을 PC로 옮기고 다시 실행합니다. |
| Home Assistant를 내려받으려면 인터넷 연결이 필요합니다 | 3번을 처음 만들 때는 오프라인으로 할 수 없습니다. |
| 확인된 CT1105-BW의 BL31이 아닙니다 · BL31 영역이 확인된 순정 값과 다릅니다 · bl31.bin이 있는 ct1105-stock-… 폴더를 찾지 못했습니다 | [아래](#ct1105-bw와-ct1105-bb)를 봅니다. 그 TV에서 ③으로 만든 폴더인지 확인하세요. 폴더는 지우지 말고 이슈로 알려 주세요. |
| Windows 저장소 정보를 읽을 수 없습니다 · lsblk로 USB 정보를 확인할 수 없습니다 | 도구가 USB 정보를 읽지 못하는 PC입니다. 설치 ZIP을 [직접 풀어](../../docs/USB_INSTALL_KO.md#1-3-압축-풀어-넣기) 씁니다. |

TV 화면에 나오는 말은 [설치 매뉴얼](../../docs/USB_INSTALL_KO.md#문제가-생겼을-때), [순정 백업과 복원](../../docs/STOCK_RESTORE_KO.md#화면에-나오는-말), [USB로 구동](../../docs/USB_RUN_KO.md#시작하지-못할-때)에 있습니다.

## CT1105-BW와 CT1105-BB

`payload.json`에 `kttvboot.img`와 `ct1105/boot-bw.img`가 함께 들어 있는 릴리스에서만 표시합니다. 모델별 상태는 [supported-models.json](../../hardware/lineage-port/targets/android-16-tv/supported-models.json)에 있습니다.

- **CT1105-BW**는 별도 부트 이미지를 쓰는 실험적 지원입니다. 이 프로젝트에서 실기로 확인하지 않았습니다.
- **CT1105-BB**는 이름만 인식합니다. TV에서 읽은 값이 확인된 기판과 같을 때만 설치됩니다.

BW 이미지 두 개는 BL31 자리(16520바이트부터 36904바이트)를 비워 배포합니다. 고정한 SHA-256도 그 자리를 0으로 둔 값입니다. 검사할 때는 그 자리를 0으로 보고 해시를 계산하고, 자리 자체는 모두 0이거나 확인된 BL31이어야 통과합니다.

- 순정 BW TV에서는 설치 도우미 ③이 그 TV의 순정 영역에서 `kttvboot.img`를 채웁니다. PC에서 할 일은 없습니다.
- 이미 LineageOS를 설치한 BW TV에는 예전 USB의 `ct1105-stock-<id>` 폴더가 필요합니다. USB에 그 폴더가 있으면 도구가 `bl31.bin`으로 채웁니다. 새 USB라면 폴더를 USB 맨 위에 복사한 뒤 실행하거나 `--stock 폴더경로`로 지정합니다. 지정하면 그 폴더만 사용하고, 폴더 자체를 USB에 복사하지는 않습니다. 폴더가 없어도 USB의 `kttvboot.img`가 이미 채워져 있으면 그 값을 그대로 옮깁니다.
- `bl31.bin`의 해시가 다르면 아무것도 쓰지 않고 중단합니다.

## 개발 및 확인

Go 1.24 표준 라이브러리로 빌드합니다. 호스트에서 실행하는 검증 모드는 USB를 기록하지 않습니다. `KT_USB_ZIP`을 지정하면 임시 폴더로 전체 복사·재판독까지 시험합니다.

    go vet .
    go test -count=1 .
    KT_USB_ZIP=/path/to/CT1105-USB-Installer-v1.1.8.zip go test -count=1 -v .
    go run . --verify /path/to/CT1105-USB-Installer-v1.1.8.zip
    go run . --verify /path/to/extracted-root
    python3 -m unittest tests.test_usb_payload tests.test_usb_release    # 저장소 최상위에서

macOS에서 `sh build-macos.sh /path/to/output`으로 Windows x64, Linux x64·ARM64와 macOS 유니버설 실행 파일을 만듭니다. Go 라이선스를 동봉합니다. `payload.json`은 실행 파일에 내장되므로 ZIP, 이름, 파일 개수, 파일 해시가 바뀌면 도구도 다시 빌드해야 합니다. 출시할 때는 각 원본 실행 파일의 `.sha256`도 함께 게시합니다. 저장소 최상위의 `KT-TableTV.sh`와 `KT-TableTV.ps1`은 같은 버전의 파일과 해시를 내려받습니다.

## 릴리스 파일 고정하기

아래는 v1.1.8의 예입니다. `payload.json`의 해시를 손으로 고치지 마세요. ZIP이 1바이트라도 바뀌면 3번부터 다시 합니다.

1. 설치 폴더를 만듭니다. 저장소 최상위에서 실행합니다. `boot-bw.img`는 32 MiB 이하여야 합니다. BW 이미지에는 KT 파일이 들어 있으면 안 됩니다. `--check` 결과의 모든 자리가 `empty`인지 확인합니다.

       python3 hardware/usb-installer/make_bw_image.py --check boot-bw.img
       python3 hardware/usb-installer/make_payload.py system.img boot.img env.bin USB/ct1105 \
           fastplay-bw=boot-bw.img userdata=userdata.pack cache=cache.pack tmpdata=tmpdata.pack

2. `USB/ct1105/manifest.txt`의 해시를 고정한 설치 프로그램과 설치 도우미를 빌드해 `ct1105.img`, `kttvboot.img`, `SmartFactory.apk`를 `USB/`에 두고 `README.txt`와 `THIRD_PARTY_NOTICES.md`를 넣습니다. 그 밖의 파일은 넣지 않습니다.

       python3 hardware/usb-installer/make_bw_image.py --check USB/kttvboot.img

3. ZIP을 만듭니다.

       (cd USB && zip -X -r ../CT1105-USB-Installer-v1.1.8.zip README.txt THIRD_PARTY_NOTICES.md \
           SmartFactory.apk ct1105.img kttvboot.img ct1105 -x '*.DS_Store' '*/._*')

4. `main.go`의 `version`과 `changes-ko.txt` 첫 줄을 `1.1.8`로 바꾸고 해시를 만듭니다. `make_pins.py`는 BL31 자리가 비어 있는지, BW 이미지 두 개가 모두 있는지, `manifest.txt`가 파일과 일치하는지 확인하고 BW·BB를 모델 목록에 넣습니다.

       cd tools/usb-oneclick
       python3 make_pins.py /path/to/CT1105-USB-Installer-v1.1.8.zip > payload.new && mv payload.new payload.json

5. 같은 ZIP으로 시험하고 빌드합니다.

       go vet . && KT_USB_ZIP=/path/to/CT1105-USB-Installer-v1.1.8.zip go test -count=1 .
       go run . --verify /path/to/CT1105-USB-Installer-v1.1.8.zip
       (cd ../.. && python3 -m unittest tests.test_usb_release)
       sh build-macos.sh /path/to/output
