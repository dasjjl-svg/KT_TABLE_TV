# CT1105-SB · CT1105-LW · CT1105 · CT1105-BW USB 설치 프로그램

**v1.1.8** · [안전 규칙](#안전-규칙) · [파일 형식](#파일-형식) · [빌드](#빌드) · [시험](#시험) · [기종 판별, 순정 복원, USB 구동](#v118-기종-판별-순정-복원-usb-구동) · [설치 묶음의 앱](../../docs/MEDIA_APPS_KO.md) · [실기 검증 현황](../../docs/WORK_IN_PROGRESS_KO.md#설치-검증)

> 설치하려는 분은 **[USB 설치 매뉴얼](../../docs/USB_INSTALL_KO.md)** 을 보세요. 이 문서는 동작 방식과 파일 형식, 빌드와 시험 방법을 적은 것입니다.

> **v1.1.8은 실제 TV에서 실행해 보지 않았습니다.** 확인은 가상 TV(QEMU)와 PC에서 했습니다. CT1105-BW와 CT1105-BB는 이 프로젝트에 기기가 없습니다. [확인한 범위](#시험)

분해·납땜·UART 없이 USB만으로 설치하기 위한 프로그램입니다. USB로 부팅해 기기 검사, 백업, 설치, 순정 복원을 하고, USB에 있는 LineageOS나 Home Assistant를 설치 없이 시작합니다.

- **백업**은 TV를 읽기만 하고 USB의 `ct1105-backup-<번호>` 폴더에 씁니다. 사용자 영역(userdata)은 넣지 않습니다. 복사한 뒤 USB를 다시 읽어 해시를 대조하고, 통과해야 `manifest.txt`가 생깁니다.
- **순정 백업과 복원**은 순정 TV의 내장 저장소 전체를 `ct1105-stock-<id>` 폴더에 두고 같은 TV에만 다시 씁니다. [사용법](../../docs/STOCK_RESTORE_KO.md)
- **USB 구동**은 내장 저장소 드라이버를 떼어 낸 뒤 램디스크 안의 `run-lineage`나 `run-ha`로 넘어갑니다. [사용법](../../docs/USB_RUN_KO.md)
- **설치**는 USB의 `ct1105` 폴더를 TV에 씁니다. 파일을 모두 확인한 뒤 시스템, (초기화할 때) 메타데이터·캐시·사용자 영역, 부트 이미지, 부팅 설정 순으로 쓰고, 쓴 영역마다 다시 읽어 해시를 대조합니다. 시스템과 부트 이미지는 같은 내용인 블록을 건너뛰므로 끊겨도 다시 돌리면 됩니다.
- **초기화 설치**는 세 영역을 지우고 미리 만든 파일시스템(묶음 파일)을 씁니다. USB에 `userdata`, `tmpdata`, `cache` 묶음이 모두 있어야 합니다. 하나라도 없으면 TV에 쓰기 전에 "이 설치 파일로는 초기화 설치를 할 수 없습니다"라고 알리고 멈춥니다. TV의 사용자 영역이 이 시스템의 것이 아니면 초기화 설치만 됩니다.

## 화면과 버튼

첫 화면에는 기기 이름, 설치 커널, 내장 저장소, 부팅 설정, 부트로더 명령, USB, 순정 백업 상태가 나옵니다. 방향키로 고르고 확인을 누릅니다.

| 첫 화면의 버튼 | 하는 일 |
|---|---|
| `다시 검사` | 기기와 USB를 다시 읽습니다. |
| `USB에 백업` | TV가 아직 순정이면 순정 백업, 아니면 지금 시스템의 백업입니다. 순정 백업이 이미 끝났으면 덮어쓰지 않습니다. 끝나지 않은 순정 복원이 있으면 백업하지 않습니다. TV에는 쓰지 않습니다. |
| `설치` | 아래 순서로 묻고 설치합니다. |
| `순정 복원` | 순정 TV에서 ③만 했으면 부팅 설정만, 설치한 TV면 백업 전체를 되돌립니다. |
| `USB로 LineageOS 실행` | USB에 `ct1105-usb/usb.txt`가 있을 때만 나옵니다. |
| `USB로 HA 실행` | USB에 `ct1105-ha/ha.txt`가 있을 때만 나옵니다. |
| `재부팅` | USB를 놓고 다시 시작합니다. |

`설치`를 누르면 경우에 따라 다음을 묻습니다. 순정 TV에서는 첫 물음에서 계속하면 `취소` · `초기화하고 설치`를 한 번 더 묻습니다. 커서는 늘 `취소`에 있습니다.

| 경우 | 버튼 |
|---|---|
| 순정 TV, 순정 백업이 아직 없고 USB에 ③의 기록이 있음 | `취소` · `순정 백업 후 설치` · `백업 없이 설치` |
| 순정 TV, 지금 USB로는 순정 백업을 만들거나 쓸 수 없음 | `취소` · `백업 없이 설치` |
| 이 시스템의 사용자 영역이 있음 | `취소` · `설정 유지하고 설치` · `초기화하고 설치` |
| 그 밖 | `취소` · `초기화하고 설치` |

순정 백업이 이미 있으면 설치하기 전에 복원할 때 쓸 수 있는 백업인지 먼저 확인합니다. 백업한 뒤 KT 업데이트가 있었으면 여기서 걸립니다.

## 안전 규칙

코드에서 지키는 규칙입니다. 고칠 때도 이 규칙을 깨면 안 됩니다.

| 작업 | TV에 쓰는 곳 |
|---|---|
| 첫 화면, 백업 두 가지, USB 구동 | 없음 |
| 설정 유지 설치 | 시스템(p15), 부트 이미지(p8), SB·LW·CT1105는 부팅 설정(p2)과 misc(p10) |
| 초기화 설치 | 위에 더해 메타데이터(p14), 캐시(p18), 사용자 영역(p19) |
| 순정 복원에서 부팅 설정만 | p2의 앞 128 KiB, misc의 앞 64바이트 |
| 순정 복원 전체 | 아래 세 영역을 뺀 저장소 전체에서 내용이 다른 1 MiB 단위만 |

1. **쓰지 않는 영역.** 부트로더가 켤 때마다 서명을 검사하는 세 곳, bootargs1(0\~1 MiB), trustedcore(461\~501 MiB), 슬롯 2의 순정 커널(1421\~1461 MiB)에는 설치도 복원도 쓰지 않습니다. 복원은 이 세 곳이 백업과 다르면 시작하지 않습니다. SPI 플래시에도 직접 쓰지 않습니다. 설치는 p9(fastplaybak)에도 쓰지 않습니다.
2. **기판 확인.** 기기 트리는 어느 이미지로 켰는지만 알려 줍니다. bootargs1의 SHA-256이 BW의 것인지, BW라면 순정 BL31까지 맞는지 확인합니다. 이미지와 기판이 맞지 않으면 설치하지 않습니다.
3. **배치 확인.** 대상 파티션은 이름, 번호, 시작 위치, 크기가 [usb_layout.h](usb_layout.h)의 표와 모두 같아야 합니다.
4. **목록 고정.** `ct1105/manifest.txt`의 SHA-256이 실행 파일에 들어 있습니다. 다른 버전의 파일을 섞으면 "설치 버전이 다릅니다"라고 알리고 멈춥니다.
5. **확인 뒤에 쓰기.** 설치 파일이나 백업을 전부 읽어 해시를 확인한 다음에 첫 바이트를 씁니다. 쓴 곳은 저장소에서 다시 읽어 대조합니다.
6. **부팅에 쓰이는 것은 마지막.** 부트 이미지와 부팅 설정을 마지막에 씁니다. 그 전에 전원이 끊기면 TV는 같은 USB로 다시 켜집니다. SB·LW·CT1105에서는 시스템을 쓰기 전에 misc에 남아 있는 부트로더 명령을 지웁니다. 남겨 두면 다음에 켤 때 순정 설정이 돌아옵니다.
7. **사용자 영역.** 설정 유지는 사용자 영역이 이 시스템의 ext4(`CT1105_…`)이고, 메타데이터 영역도 ext4이며, 크기가 맞을 때만 됩니다. 확인한 뒤 달라졌으면 초기화로 넘어가지 않고 멈춥니다. 초기화는 사용자 영역의 앞 4 KiB를 먼저 지웁니다. 중간에 끊긴 사용자 영역은 유지할 수 있는 것으로 보지 않습니다.
8. **백업은 덮어쓰지 않습니다.** 끝난 백업 폴더에는 다시 쓰지 않습니다. 끝났다는 표시(`manifest.txt`, `stock.txt`)는 USB에서 다시 읽어 확인한 뒤 마지막에 생깁니다.
9. **USB 구동 중에는 내장 저장소가 없습니다.** 모든 mmc 장치의 드라이버를 떼고 `mmcblk0`이 사라진 것을 확인합니다. 사라지지 않으면 시작하지 않습니다. 재부팅해야 다시 나타납니다.

## 동작 방식

1. 순정 부트로더는 misc 파티션에 `boot-kernel` / `install-success-2` 명령이 있으면 `bootargs2`(p2)의 부팅 설정을 SPI로 스스로 옮깁니다. 체크섬만 확인합니다.
2. 그 설정의 부팅 명령이 USB의 이미지를 먼저 읽게 하면 USB에서 설치 프로그램이 뜹니다.
   - SB·LW·CT1105: `ct1105.img` → 내장 저장소의 LineageOS 부트 이미지
   - BW: `kttvboot.img` → 내장 저장소의 LineageOS 부트 이미지 → 순정 커널
3. 설치 프로그램은 부트 이미지의 램디스크에 `/init`으로 들어 있는 정적 실행 파일 하나입니다. 화면(DRM)과 리모컨(`/dev/input`)을 직접 다룹니다.

이전 버전의 CT1105-SB 실기(부트로더 `3.3.0-00119`) 한 대에서 확인한 것: 위 1~3, 백업과 Mac에서의 재검증, "설정 유지" 설치 뒤 USB 없이 정상 부팅, 초기화 설치 뒤 첫 부팅이 스스로 끝나는 것. 아직 확인하지 않은 것: 순정 Android에서 시작하는 경로를 순정 상태의 실기에서 처음부터 끝까지 돌려 보는 것(아래 "순정 TV에서 시작하기"), v1.1.8의 모든 기능, 다른 기기.

USB 전송 단위(`max_sectors`)를 1 MiB로 올리면 처음에는 빨라지지만 시험한 USB에서 장치가 반복해 재시작하고 데이터가 깨졌습니다. 기본값(120 KiB)을 그대로 씁니다.

## 순정 TV에서 시작하기

순정(Android 5.1.1) TV는 부팅 설정이 순정용이라 USB를 꽂기만 해서는 설치 프로그램이 뜨지 않습니다. USB 맨 위의 `SmartFactory.apk`가 그 설정을 바꿉니다.

1. USB(FAT32) 맨 위에 `SmartFactory.apk`, `ct1105.img`, `kttvboot.img`, `ct1105` 폴더를 둡니다. 기종과 관계없이 모두 둡니다.
2. TV 전원을 끄고 USB를 꽂은 뒤 켭니다. 순정 시스템이 USB의 `SmartFactory.apk`를 스스로 실행합니다.
3. **① 개발자 옵션 열기**에서 개발자 옵션과 USB 디버깅을 켜고 뒤로 돌아옵니다.
4. (선택) **② 순정 부트파일 USB로 추출**은 UART 복구용 파일을 `CT1105_STOCK_INPUTS` 폴더에 남깁니다. BW이거나 확인된 것과 다른 TV에서는 진단 파일(`ct1105-diag-…`)을 만듭니다.
5. **③ 이 USB로 부팅 준비**를 누르고 확인합니다. 끝났다는 창이 뜨면 전원 어댑터를 뽑았다 꽂습니다.
6. 설치 프로그램이 뜨면 **USB에 백업**으로 순정을 백업하고 **설치**를 고릅니다. 순정에서 올 때는 초기화 설치만 됩니다.

- **SB·LW·CT1105는 ③을 한 뒤 USB 없이 켜지지 않습니다.** 새 부팅 명령은 USB와 LineageOS의 부트 이미지 자리만 보기 때문입니다. 설치를 끝내거나 `순정 복원`으로 부팅 설정을 되돌리기 전까지 그렇습니다.
- BW는 USB가 없고 설치한 시스템도 없으면 순정으로 켜지도록 부팅 명령을 만들었습니다. 실기에서 확인하지 않았습니다.
- SB·LW·CT1105의 부트로더가 그 USB 메모리를 읽지 못하면 설치 프로그램도 순정도 뜨지 않습니다. 다른 USB 메모리(FAT32, MBR)로 먼저 바꿔 보세요. `ct1105-stock-…` 폴더도 새 USB의 맨 위에 복사해야 순정으로 되돌릴 수 있습니다. 어느 USB로도 켜지지 않으면 UART로 되돌려야 하는데, 그 전체 순서는 아직 정리하지 못했습니다. [배선과 부팅 기록 확인](../../docs/UART_AND_LIVEUSB_INSTALL_GUIDE_KO.md)
- 순정 TV는 파티션 배치가 이 시스템과 다릅니다(앞의 13개만 같음). 그래서 순정 백업은 파티션이 아니라 저장소 전체를 순서대로 읽습니다. 이 시스템의 배치로 뜨는 `ct1105-backup-…`으로는 순정을 되돌릴 수 없습니다.
- 확인한 것: 이전 버전의 루트 도우미가 이 시스템이 돌고 있는 실기에서 실행되어 USB가 없을 때 TV를 건드리지 않고 거절하는 것, 검사 규칙의 단위 테스트, 그리고 같은 내용을 같은 자리에 썼을 때 부트로더가 옮기는 것(위 1). 순정 상태의 실기에서 앱 버튼으로 끝까지 돌려 보지는 못했습니다.

`SmartFactory.apk`는 `hardware/panel-app`에서 만듭니다 (AOSP 5.1.1 공개 플랫폼 테스트 키 서명).

```sh
python3 hardware/panel-app/build.py --standalone-extractor-out SmartFactory.apk --aosp-key-dir <공개 키 폴더>
```

## 설치한 뒤 첫 부팅

- 첫 부팅은 2분쯤 걸립니다.
- v1.1.7부터 초기 리모컨 연결 안내를 건너뛰도록 구성했습니다. 안내가 뜨면 리모컨의 뒤로 가기를 누릅니다.
- 홈 화면이 뜨면 앱 설치가 끝날 때까지 기다리세요. Wi-Fi 업데이트 준비를 위해 3분 정도 더 기다린 뒤 TV를 직접 한 번 더 다시 시작하세요. 첫 부팅에서 준비한 W6 Wi-Fi 서비스와 오른쪽 앱 창 설정이 다음 부팅부터 적용됩니다. 자동으로 재시작하지 않습니다.
- BW에서는 W6 Wi-Fi 서비스와 CPU 기본 클럭 조정이 적용되지 않습니다. `system.img`의 부팅 스크립트가 SB 커널의 이름을 확인하는데 BW 커널은 이름이 다릅니다. Android의 기본 Wi-Fi 서비스와 커널의 기본 클럭 설정을 씁니다.
- 초기화 설치를 하면 유선 랜 주소(MAC)가 새로 정해져 공유기가 주는 IP가 바뀔 수 있습니다.
- **알려진 버그**: 무선랜에 처음 연결할 때 연결 창에 "연결 실패"가 뜰 수 있습니다. 잠시 뒤 스스로 다시 연결되며, 그대로 두거나 한 번 더 연결하면 됩니다.

## 초기화 설치용 묶음

이 시스템은 화면·무선랜·블루투스 드라이버와 부팅 스크립트를 `/data/local/tmp`에 두므로, 빈 사용자 영역으로는 화면이 나오지 않습니다. 그래서 초기화 설치는 그 파일들이 든 ext4 이미지(씨앗)를 씁니다.

- 묶음은 이미지에서 0이 아닌 4 MiB 블록만 모은 파일입니다. 설치할 때 영역 전체를 0으로 지운 뒤 그 블록만 씁니다. 이번 배포본의 사용자 영역은 6.0 GB이고 묶음은 361 MB입니다.
- 이미지 크기는 대상 영역과 같아야 합니다. `installer --pack 이미지 묶음`으로 만듭니다 (TV의 Android에서도 실행됩니다).
- **사용자 영역 씨앗에는 `/cache` 폴더(system:cache, 0770, `cache_file` 레이블)가 있어야 합니다.** 이 시스템의 `/cache`는 `/data/cache`로 가는 링크입니다. 폴더가 없으면 첫 부팅에서 마운트 단계가 실패해 주요 서비스가 시작되지 않고, 두 번째 부팅부터만 정상이 됩니다.
- 메타데이터(`tmpdata`)와 캐시는 빈 ext4(`CT1105_META_V6`, `CT1105_CACHE`)입니다.

묶음 세 개는 이 시스템이 돌고 있는 TV에서 `make_seed.sh`로 만듭니다 (루트 권한, `/data`에 300 MB쯤 필요).

```bash
sh make_seed.sh /data/seedwork/installer /data/seedwork/out
```

`/data/local/tmp`를 복사하되 다음은 넣지 않습니다.

- 숨김 표시 파일: 첫 부팅 때 기본 앱이 다시 설치되게 합니다.
- `ct1105_panel_config.json`, `adb_keys`: 그 TV 주인의 서버 주소·토큰·키입니다.
- `display_prepare.sh`의 개발자 adb 키 등록 부분: 복사하면서 걸러 냅니다. 묶음에 키나 토큰 글자가 남아 있으면 스크립트가 실패합니다.

씨앗에는 다른 곳에서 만든 파일도 들어갑니다 (스트리밍 앱 APK, Widevine, 무선랜·블루투스 펌웨어). 배포 묶음에 이들을 모두 넣으며, 항목과 권리자는 [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md)에 적습니다. 권리자가 요청하면 해당 항목을 묶음에서 뺍니다.

## 파일 형식

USB는 MBR의 첫 파티션이 FAT32여야 합니다. 아래 텍스트 파일은 모두 ASCII이고 줄 끝은 LF입니다.

| USB의 이름 | 만드는 쪽 | 내용 |
|---|---|---|
| `ct1105.img` · `kttvboot.img` | 배포본 | 설치 프로그램이 든 Android 부트 이미지. SB·LW·CT1105용과 BW용 |
| `ct1105/` | 배포본 | [설치 파일과 목록](#설치-파일-목록-ct1105manifesttxt) |
| `ct1105-run.txt` | PC 딸깍툴 | [자동으로 시작할 시스템](#자동-시작-ct1105-runtxt) |
| `ct1105-usb/` · `ct1105-ha/` | PC 딸깍툴 | USB 구동용 데이터. 형식은 [run-lineage](run-lineage/README.md#usb의-파일)와 [run-ha](run-ha/README.md#usb의-파일) |
| `ct1105-backup-<번호>/` | 설치 프로그램 | [설치한 시스템의 백업](#일반-백업-ct1105-backup-번호) |
| `ct1105-stock-<id>/` | ③과 설치 프로그램 | [순정 백업](#순정-백업-ct1105-stock-id) |

### 설치 파일 목록 `ct1105/manifest.txt`

한 줄에 `<SHA-256> <바이트 수> <파일> <대상>`을 공백 하나로 나눠 적습니다. `#`으로 시작하는 줄과 빈 줄은 건너뜁니다. 파일은 2048바이트보다 작고 항목은 7개까지입니다. 목록 전체의 SHA-256이 `installer.c`의 `CT1105_MANIFEST_SHA256`과 같아야 읽습니다.

| 대상 | v1.1.8의 파일 | 쓰는 기판 |
|---|---|---|
| `system` | `system.img` | 모두. 필수 |
| `fastplay` | `boot.img` | SB·LW·CT1105. 필수 |
| `fastplay-bw` | `boot-bw.img` | BW. 필수. 파티션은 똑같이 p8(fastplay)입니다 |
| `bootargs2` | `env.bin` | SB·LW·CT1105. 정확히 64 KiB. BW에서는 쓰지 않지만 목록에는 있어야 합니다 |
| `userdata` · `cache` · `tmpdata` | `*.pack` | 모두. 초기화 설치에 필요 |

`boot-bw.img`의 해시는 BL31과 Wi-Fi 데이터 자리를 0으로 둔 값입니다. 설치 프로그램은 두 자리를 0으로 보고 해시를 계산하며, 자리 자체는 모두 0이거나 확인된 KT 파일이어야 합니다. 쓰지 않는 기판의 부트 이미지는 읽지 않습니다. [자리의 위치와 길이](../lineage-port/targets/android-16-tv/kernel/ct1105-bw/README.md#tv에서-채우는-두-자리)

### 묶음 `*.pack`

파티션 이미지에서 0이 아닌 블록만 담습니다. 숫자는 모두 리틀 엔디언입니다.

| 위치 | 길이 | 내용 |
|---|---|---|
| 0 | 16 | `CT1105PACK1`과 0 |
| 16 | 8 | 이미지의 바이트 수 |
| 24 | 4 | 블록 크기. 4,194,304만 됩니다 |
| 28 | 4 | 블록 수 |
| 32 | 블록 수 × 4 | 블록 번호. 작은 것부터 |
| 그 뒤 | | 블록 내용. 마지막 블록은 이미지 끝에서 잘립니다 |

설치할 때 첫 블록을 마지막에 씁니다. 중간에 끊긴 영역은 파일시스템으로 보이지 않습니다.

### 자동 시작 `ct1105-run.txt`

`lineage` 또는 `ha` 한 단어입니다. 앞 15글자까지만 읽고 줄바꿈이나 공백에서 끊습니다. 그 시스템의 `usb.txt`나 `ha.txt`가 있으면 8초를 세고 시작합니다. 그 전에 아무 키나 누르면 첫 화면이 나옵니다. 파일이 없거나 다른 글자면 늘 첫 화면이 나옵니다.

### 일반 백업 `ct1105-backup-<번호>`

`<번호>`는 내장 저장소 고유 번호(CID) 32자리 가운데 19번째부터 8자리입니다. 끝난 백업이 있으면 `-2`부터 `-99`까지 붙은 새 폴더를 씁니다. 여유 공간은 복사할 크기에 64 MiB를 더한 만큼 필요합니다.

| 파일 | 내용 |
|---|---|
| `mmcblk0.NNN` | 저장소 처음부터 사용자 영역 앞까지. 256 MiB씩 나눔 |
| `mmcblk0-after-userdata.NNN` | 사용자 영역 뒤. 없으면 파일도 없음 |
| `mmcblk0boot0.NNN` · `mmcblk0boot1.NNN` | eMMC 부트 영역. 기기에 있을 때만 |
| `manifest.txt` | `<SHA-256> <바이트 수> <파일>`. 확인이 끝나기 전 이름은 `manifest.new` |

사용자 영역을 찾지 못하면 저장소 전체를 복사합니다. 이 폴더를 TV에 다시 쓰는 버튼은 없습니다. 보관용이며 UART나 별도 도구로 써야 합니다.

### 순정 백업 `ct1105-stock-<id>`

`<id>`는 2 MiB 위치(deviceinfo)의 MAC 주소를 소문자로 바꿔 SHA-256을 구한 앞 12자리입니다. 그 TV에만 맞습니다. 계정과 개인 정보가 들어 있으므로 남에게 주지 마세요.

| 파일 | 만드는 쪽 | 내용 |
|---|---|---|
| `bootargs2.bin` | ③ | 바꾸기 전 bootargs2의 앞 128 KiB |
| `misc.bin` | ③ | 바꾸기 전 misc의 앞 64바이트 |
| `spi-nor.bin` | ③ | SPI 플래시 전체 4 MiB |
| `bl31.bin` | ③ (BW만) | 그 TV의 순정 BL31, 36,904바이트 |
| `stock-boot.txt` | ③ | 아래 형식. 위 파일을 모두 쓴 뒤 마지막에 |
| `emmc.NNN` | 설치 프로그램 | 내장 저장소를 16 MiB씩 나눈 것. 모두 0인 조각은 파일이 없음 |
| `stock.txt` | 설치 프로그램 | 아래 형식. 모두 다시 읽어 확인한 뒤 마지막에 |
| `wifi.bin` | 설치 프로그램 (BW만) | 설치할 때 남겨 두는 그 TV의 Wi-Fi 데이터, 8,124바이트 |

`stock-boot.txt`는 이 순서의 여덟 줄입니다. 글자 하나라도 다르면 손상된 기록으로 봅니다.

```text
ct1105-stock-boot 1
profile sb
id <12자리>
slot 2
model CT1105_SB
firmware <순정 버전>
bootargs2 <bootargs2.bin의 SHA-256>
misc <misc.bin의 SHA-256>
```

`profile`은 `sb`나 `bw`, `slot`은 `1`이나 `2`입니다.

`stock.txt`는 백업이 끝났다는 표시입니다. 이 파일이 없으면 복원하지 않고, 있으면 그 폴더에 다시 백업하지 않습니다.

```text
ct1105-stock 1
id <12자리>
profile sb
slot 2
bytes <내장 저장소 바이트 수>
chunk 16777216
file <SHA-256> stock-boot.txt
file <SHA-256> bootargs2.bin
file <SHA-256> misc.bin
file <SHA-256> spi-nor.bin
000 <SHA-256 또는 zero>
001 <SHA-256 또는 zero>
…
end <위 줄 전체의 SHA-256>
```

- `emmc.NNN`에는 ③이 바꾼 두 곳(bootargs2 앞 128 KiB, misc 앞 64바이트)을 바꾸기 전 내용으로 넣습니다. 그래서 백업은 ③을 하기 전 상태입니다.
- 저장소는 2 GiB 이상 16,000 MiB 이하만 받습니다. 여유 공간은 아직 없는 조각의 크기에 32 MiB를 더한 만큼 필요합니다.
- ③은 이 밖에 `ct1105-stock-bootargs` 폴더에도 바꾸기 전 bootargs2를 남깁니다. 설치 프로그램은 이 폴더를 읽지 않습니다.
- 예전에 뜬 순정 덤프는 `make_stock_backup.py`로 이 형식으로 바꿉니다.

### 복원 중 표시

복원을 시작하면 내장 저장소의 60 MiB 위치(p8의 처음) 4 KiB에 `CT1105 stock restore not finished`와 0을 씁니다. 순정 TV에서는 비어 있는 자리입니다. 시스템과 데이터를 모두 쓰고 다시 읽어 확인한 뒤에 지우고, 그다음에 부팅 설정을 씁니다.

표시가 남은 TV는 순정으로 보지 않습니다. 모든 백업과 "부팅 설정만 되돌리기"를 거절하고, `순정 복원`을 처음부터 다시 하게 합니다. 이때는 복원을 시작할 때 쓴 백업 폴더가 필요합니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `installer.c` | 설치 프로그램. 시험과 제작용 모드가 [따로](#실행-모드) 있습니다. |
| `stock.h` | 순정 백업, 복원, 부팅 설정 되돌리기. 일반 파일로도 돌아가므로 호스트에서 시험합니다. |
| `digest.h` | SHA-256과 CRC32 |
| `usb_model.h` · `usb_layout.h` | 기기 트리로 기판 구분, USB 부팅 뒤의 파티션 배치 검사 |
| `fat_mark.h` | FAT32의 "사용 중" 표시를 읽고 지웁니다. `run-lineage`와 `run-ha`가 함께 씁니다. |
| `backlight.h` | SB 기판의 백라이트를 켜고 끕니다. 다른 기판에서는 아무것도 하지 않습니다. |
| `run-lineage/` · `run-ha/` | USB에서 [LineageOS](run-lineage/README.md)와 [Home Assistant](run-ha/README.md)를 시작하는 정적 실행 파일 |
| `build.sh` | Android NDK로 AArch64 정적 실행 파일을 만듭니다. |
| `gen_font.py` · `gen_logo.py` | 화면에 쓰는 글자만 뽑은 `font_data.h`와, 우측 상단 로고(`logo.png`)의 `logo_data.h`를 만듭니다 (Pillow 필요). |
| `make_boot_image.py` | 기존 부트 이미지의 램디스크 뒤에 설치 프로그램, 두 실행 파일, 커널 모듈을 덧붙여 `ct1105.img`를 만듭니다. 커널과 원래 램디스크는 그대로 둡니다. |
| `make_bw_image.py` | CT1105-BW용 `kttvboot.img`와 `boot-bw.img`를 만듭니다. `--check`는 KT 파일 자리를 검사하고, `--fill`은 PC에서 준비하는 USB에 그 TV의 순정 파일을 채웁니다. |
| `make_payload.py` | 시스템·부트 이미지·부팅 설정·묶음으로 설치 파일 폴더(`ct1105`)와 `manifest.txt`를 만듭니다. |
| `make_seed.sh` | 초기화 설치용 묶음 세 개를 TV에서 만듭니다. |
| `make_stock_backup.py` | 예전에 뜬 순정 덤프를 `ct1105-stock-<id>` 형식으로 바꾸고 `--check`로 검사합니다. |
| `roles/` | [시스템 이미지의 구성과 검사기](roles/README.md), 부팅 스크립트, 앱 목록 |
| `upgrade/` | 이전 버전에서 올릴 때 쓰는 스크립트와 그 시험 |
| `vm/` | [가상 TV](vm/README.md). eMMC와 USB를 붙인 QEMU에서 설치 프로그램을 리모컨 키로 조작하고 화면과 저장소를 확인합니다. |

### 실행 모드

| 인자 | 하는 일 |
|---|---|
| 없음 | `/init`으로 실행될 때의 설치 프로그램 |
| `--pack 이미지 묶음` | 파티션 이미지로 묶음을 만듭니다. |
| `--render 파일.ppm` | 실행 중인 시스템에서 첫 화면을 그림으로만 그립니다. 화면과 USB는 건드리지 않습니다. |
| `--run-failed "이유"` | USB 구동이 실패했을 때 돌아오는 화면. `run-lineage`와 `run-ha`가 부릅니다. |

## 빌드

Android NDK(r30을 썼습니다), Python 3과 Pillow, 한글 글꼴이 필요합니다. `PYTHON`으로 Pillow가 있는 Python을 지정할 수 있습니다.

```bash
export ANDROID_NDK_HOME=/path/to/android-ndk FONT=/path/to/NotoSansKR-Regular.ttf
./build.sh out                       # out/installer
run-lineage/build.sh out-lineage     # out-lineage/run-lineage
run-ha/build.sh out-ha               # out-ha/run-ha
```

설치 이미지에는 USB 시리얼 모듈 다섯 개도 넣습니다. [모듈 빌드](run-ha/README.md#빌드)

```bash
python3 make_boot_image.py boot.img out/installer ct1105.img \
    /ct1105/run-lineage=out-lineage/run-lineage /ct1105/run-ha=out-ha/run-ha \
    /ct1105/modules/usbserial.ko=modules/usbserial.ko /ct1105/modules/cp210x.ko=modules/cp210x.ko \
    /ct1105/modules/ch341.ko=modules/ch341.ko /ct1105/modules/ftdi_sio.ko=modules/ftdi_sio.ko \
    /ct1105/modules/cdc-acm.ko=modules/cdc-acm.ko
```

`boot.img`는 배포본의 `ct1105/boot.img`입니다. 덧붙인 파일의 권한은 0755이고 완성된 이미지는 32 MiB 이하여야 합니다.

BW용 이미지 두 개는 완성된 `ct1105.img`의 램디스크를 그대로 써서 만듭니다. `Image`와 `ct1105-bw.dtb`는 [BW 커널](../lineage-port/targets/android-16-tv/kernel/ct1105-bw/README.md#빌드)에서 나옵니다.

```bash
mkdir -p bw
python3 make_bw_image.py boot.img Image ct1105-bw.dtb ct1105.img bw     # bw/boot-bw.img, bw/kttvboot.img
python3 make_bw_image.py --check bw/boot-bw.img bw/kttvboot.img         # 모든 자리가 empty여야 배포할 수 있음
```

설치 파일 폴더는 다음과 같이 만듭니다.

```bash
python3 make_payload.py system.img boot.img env.bin USB/ct1105 \
    fastplay-bw=bw/boot-bw.img userdata=userdata.pack cache=cache.pack tmpdata=tmpdata.pack
```

`boot-bw.img`에는 설치 프로그램이 들어가지 않습니다. 그래서 목록을 만들 때는 이전에 만든 `ct1105.img`를 넣어도 되고, 목록의 해시를 넣어 설치 프로그램을 다시 빌드하고 `make_bw_image.py`를 다시 실행해도 `boot-bw.img`는 바뀌지 않습니다.

묶음 인자는 선택입니다. 빼면 "설정 유지" 설치만 되는 설치 파일이 됩니다.

글꼴은 빌드할 때만 읽습니다. 글리프가 실행 파일에 들어가므로 배포본에는 Noto Sans KR(OFL 1.1)처럼 임베딩이 허용된 글꼴을 쓰세요. `run-lineage`나 `run-ha`의 문구를 바꾸면 설치 프로그램도 다시 빌드해야 합니다. 두 프로그램의 실패 이유를 설치 프로그램이 화면에 그리기 때문입니다.

**배포본은 정해진 순서로 고정합니다.** 앞 단계의 해시가 다음 단계에 들어갑니다.

1. 설치 파일 폴더와 `manifest.txt`
2. `installer.c`의 `CT1105_MANIFEST_SHA256` (컴파일할 때 `-D`로 바꿀 수도 있습니다)
3. 설치 프로그램, `ct1105.img`, `kttvboot.img`
4. [pin_release.py](../panel-app/pin_release.py)로 앱의 해시를 바꾸고 `SmartFactory.apk` 빌드
5. ZIP과 `payload.json`, PC 딸깍툴. [릴리스 파일 고정하기](../../tools/usb-oneclick/README.md#릴리스-파일-고정하기)

## 시험

저장소의 `hardware/usb-installer`에서 실행합니다. 앞의 네 줄은 C 컴파일러와 Python 3만 있으면 되고 TV도 USB도 쓰지 않습니다.

```bash
python3 -B -m unittest discover -s ../tests -p test_usb_stock.py     # 순정 백업·복원 19건
python3 -B -m unittest discover -s upgrade                           # 설치, 기판 구분, 이전 버전에서 올리기 30건
python3 -B roles/verify.py /path/to/1.1.8/ct1105/system.img
python3 -B upgrade/verify_114.py /path/to/1.1.7 /path/to/1.1.8       # 배포본 두 개를 각각 푼 폴더
python3 -B vm/scenarios.py 결과_폴더                                  # Lima 가상 머신의 QEMU 필요
```

`verify_114.py`의 첫 인자는 1.1.4, 1.1.5, 1.1.6, 1.1.7 중 하나입니다. 첫 줄은 기가바이트 단위의 임시 파일을 여러 번 읽고 써서 10분 가까이 걸릴 수 있습니다. 둘째 줄의 30건 중 한 건은 개발 PC에 이전 릴리스의 작업 파일이 없으면 건너뜁니다.

v1.1.8에서 확인한 것은 다음과 같습니다.

| 시험 | 확인한 것 |
|---|---|
| 가상 TV, 최종 빌드 | [`backup`, `stock`, `bw`, `undo`, `run`](vm/README.md#시나리오) 통과. 백업·설치·복원을 한 뒤 저장소의 모든 바이트가 처음과 같음 |
| 가상 TV, 배포 파일 | [`release_check.py`](vm/README.md#배포-파일-확인) 통과. 배포하는 `ct1105.img`에서 꺼낸 설치 프로그램으로 배포하는 `system.img`, `boot.img`, `env.bin`과 초기화용 묶음 3개를 실제 크기(7.8 GB)의 가상 저장소에 설치하고, 파일의 모든 바이트가 제자리에 쓰였는지 비교함 |
| 일반 파일로 재현 | 1.1.4, 1.1.5, 1.1.6, 1.1.7에서 1.1.8로 설정 유지 업데이트 |
| USB 구동 | [run-lineage](run-lineage/README.md#시험)와 [run-ha](run-ha/README.md#시험)에 따로 적음 |
| **실제 TV** | **v1.1.8은 실행하지 않음.** 부트로더가 이미지를 읽는지, 순정 TV에서 시작하는 전체 과정, BW의 모든 것이 미확인 |

## v1.1.8 기종 판별, 순정 복원, USB 구동

[사용자 안내와 검증 범위](../../docs/TV_UPDATE_1.1.8_KO.md)

**기종 판별.** 순정 도우미는 모델명을 입구에서만 보고, 실제 방식은 SPI에서 읽은 부트로더의 SHA-256으로 정합니다. 루트 명령 번호는 `libhisysmanagerservice.so`의 크기와 해시가 표([HiSysManagerBuilds.java](../panel-app/src/net/quber/afactorymode/HiSysManagerBuilds.java))와 모두 같을 때만 씁니다. 번호가 다르면 다른 명령이 실행되기 때문입니다. SB의 38번은 MAC 주소를 바꾸고, BW에서는 같은 38번이 우리가 쓰는 명령입니다. 표에는 SB, 2020년 9월 14일에 빌드된 구형 CT1105, BW 1.0.2160의 세 가지가 있습니다. 설치 프로그램은 기기 트리, p1의 해시, BL31로 기판을 다시 확인합니다.

CT1105-LW와 접미사 없는 CT1105는 [확인 중](../../docs/USB_INSTALL_KO.md#기종별-차이)입니다. 아래 표의 `SB · LW · CT1105`는 부트로더가 SB와 같을 때의 방식이며, 제보된 CT1105 한 대는 부트로더가 달라 ③이 멈췄습니다([이슈 #6](https://github.com/dasjjl-svg/KT_TABLE_TV/issues/6)).

CT1105-BB는 모델명만 받습니다. 기판 정보가 없으므로 부트로더가 확인된 SB나 BW의 것과 같을 때만 ③이 진행됩니다. 다르면 아무것도 바꾸지 않고 멈춥니다.

| | SB · LW · CT1105 | BW |
|---|---|---|
| USB에서 읽는 이미지 | `ct1105.img` | `kttvboot.img` |
| 순정 슬롯 | 1과 2 | 2만 |
| 부팅 설정 | `env.bin`을 그대로 | 그 TV의 순정 설정에서 부팅 명령과 커널 인자의 두 곳만 바꿈. 결과 해시를 대조 |
| 설치할 때 쓰는 곳 | 시스템, 사용자 영역, 부트 이미지, 부팅 설정 | 시스템, 사용자 영역, 부트 이미지 |
| USB가 없을 때(설치 전) | 켜지지 않음 | 순정으로 켜지도록 만듦 (실기 미확인) |
| KT 파일을 TV에서 채우는 자리 | 없음. 부트 이미지가 완성된 상태로 배포됨 | BL31과 Wi-Fi 데이터. 비워서 배포하고 그 TV에서 읽어 채움 |

**BW의 두 파일.** ③이 그 TV의 BL31을 USB의 `kttvboot.img`에 채웁니다. 설치할 때는 `boot-bw.img`를 메모리에서 완성해 TV에 씁니다. USB의 `boot-bw.img`는 바꾸지 않습니다. Wi-Fi 데이터는 순정 시스템 영역, USB의 `wifi.bin`, 이미 설치된 부트 이미지 순으로 찾습니다. 어디에도 없으면 알리고 Wi-Fi 없이 설치합니다. 설치하면 순정 시스템 영역이 지워지므로 그 전에 `wifi.bin`으로 남깁니다.

**순정 백업.** [파일 형식](#순정-백업-ct1105-stock-id)은 위에 있습니다. 백업은 TV 읽기 → USB로 복사 → USB를 다시 읽어 확인의 세 단계입니다. 끊기면 이미 맞게 복사한 조각은 건너뛰고 이어서 합니다. 복원은 백업 전체 확인 → [복원 중 표시](#복원-중-표시) → 시스템과 데이터 → 부트 이미지 자리 → 다시 읽어 확인 → 표시 지우기 → 부팅 설정 순입니다. SPI는 직접 쓰지 않고 부트로더가 옮기게 합니다.

**USB 구동.** USB의 `ct1105-run.txt`에 `lineage`나 `ha`가 적혀 있으면 8초 뒤 시작합니다. 설치 프로그램이 USB를 놓고 내장 저장소의 드라이버를 떼어 낸 다음 `/ct1105/run-lineage`나 `/ct1105/run-ha`를 PID 1로 실행합니다. 인자는 USB 파티션 이름(예: `sda1`) 하나입니다. 두 프로그램은 `mmcblk` 장치가 보이면 시작하지 않습니다. 시작하지 못하면 `/init --run-failed "이유"`로 돌아와 화면에 이유를 보여 줍니다. BW에서는 넘겨주기 전에 그 TV의 Wi-Fi 데이터를 램디스크에 쓰고 드라이버를 다시 부릅니다.

## v1.1.7 모델 검사 및 앱 업데이트

[설치와 검증 범위](../../docs/TV_UPDATE_1.1.7_KO.md) · [논리 영역별 명세](roles/layout.json)

순정 도우미는 `Build.MODEL`의 `CT1105-SB`, `CT1105_SB`, `CT1105-LW`, `CT1105_LW`, `CT1105`를 정확히 대조합니다. USB 부팅 뒤에는 커널의 기기 트리에서 `Kaonmedia <모델> (Hi3798CV200)` 전체를 대조합니다. 모델명 부분은 SB·LW의 하이픈 표기와 접미사 없는 CT1105입니다. Android가 보고하는 짧은 이름을 기기 트리 값으로 대신 쓰지 않습니다. 기존 파티션 검사와 USB 외의 작업 조건은 유지합니다.

초기화용 `userdata.pack`은 복원 시 6,017,777,664바이트이며 100개 항목을 검사했습니다. 미디어 앱 7개를 구성하는 APK 22개 중 넷플릭스 모바일판 5개를 이번에 추가했습니다. [첫 부팅 코드](roles/ct1105_voice_boot.sh)가 5개를 확인해 한 번에 설치합니다. 계정과 로그인 데이터는 포함하지 않습니다. 설정 유지 설치는 p19를 건너뛰므로 [추가 설치 방법](../../docs/MEDIA_APPS_KO.md)을 참고하세요.

v1.1.7의 호스트 검증은 다음과 같습니다. 각 배포본을 별도 디렉터리에 풀고 v1.1.7 태그의 소스에서 실행합니다. 지금 소스의 명령은 위의 [시험](#시험)에 있습니다.

    python3 -B roles/verify.py /path/to/1.1.7/ct1105/system.img
    python3 -B upgrade/verify_114.py /path/to/1.1.4 /path/to/1.1.7
    python3 -B upgrade/verify_114.py /path/to/1.1.5 /path/to/1.1.7
    python3 -B upgrade/verify_114.py /path/to/1.1.6 /path/to/1.1.7

아래 이전 버전 예시는 해당 태그에서 실행합니다.

## v1.1.6 시스템 업데이트

[6개 파티션과 부팅 경로](roles/README.md) · [사용자 안내](../../docs/TV_UPDATE_1.1.6_KO.md)

1.1.4와 1.1.5의 단일 시스템을 같은 크기의 LP 이미지로 교체합니다. 사용자 영역을 유지하는 분기를 실제 USB 파일과 임시 저장소에서 검증할 수 있습니다. 원본 파일과 작업용 임시 폴더는 분리하세요.

    python3 -B roles/verify.py /path/to/1.1.6/ct1105/system.img
    python3 -B upgrade/verify_114.py /path/to/1.1.4 /path/to/1.1.6
    python3 -B upgrade/verify_114.py /path/to/1.1.5 /path/to/1.1.6

## v1.1.5 커널 업데이트

[1.1.4에서 업데이트](../../docs/TV_UPDATE_1.1.5_KO.md) · [딸깍툴 빌드](../../tools/usb-oneclick/README.md)

`usb_model.h`는 두 기종의 장치 트리 문자열을 정확히 대조합니다. `usb_layout.h`는 USB 부팅 후의 파티션 번호, 시작 주소와 용량을 확인합니다. 순정 부팅 시의 파티션 번호를 사용하지 않습니다. 출시 빌드는 `CT1105_MANIFEST_SHA256`으로 여섯 파일의 목록을 고정하고, 순정 앱의 `UsbInstallerRelease.java`는 이 목록과 완성된 설치 이미지의 해시와 크기를 대조합니다. 별도로 다시 빌드하면 새 목록을 만든 뒤 C의 목록 해시, 설치 이미지, 앱에 넣은 해시와 크기, 최종 설치 ZIP 및 딸깍툴의 `payload.json` 순으로 갱신해야 합니다.

`system.img`에는 아래 v1.1.4 파일에 더해 `ct1105_cpu21.sh`와 갱신한 `start.sh`가 들어갑니다. `upgrade/panel.sh`와 `upgrade/wifi.sh`는 램디스크와 초기화용 사용자 영역의 `voice_boot.sh`에 모두 반영합니다. 배포본 두 개를 각각 푼 뒤 아래 명령으로 호스트에서 파일 기반 시험을 실행할 수 있습니다.

위치와 해시는 버전에 종속됩니다. 이전 조합을 재시험할 때는 해당 태그의 검증기를 사용합니다.

    python3 -B -m unittest discover -s upgrade

이 시험은 임시 일반 파일을 대상으로 `install_run(0)`을 실행합니다. 화면과 장치, 캐시 비우기, 초기화 쓰기는 대역으로 교체합니다. 메모리 카드나 TV가 필요하지 않습니다.

## v1.1.4 구성

설정 유지 설치에서는 사용자 영역을 풀지 않습니다. 그래서 새 홈패널과 입력기, 브라우저, TV 설정 앱을 시스템 이미지에 반영하고 해당 앱의 이전 ART 캐시와 프로필을 제외합니다. 기존 파일의 소유자·권한·SELinux 레이블을 유지합니다. 전면 키와 IR 키 배치, 리모컨 연결 안내를 건너뛰는 시스템 설정도 여기에 포함합니다.

시스템 이미지의 `/system/etc/ct1105`에는 아래 항목을 둡니다.

- CT1105Player.apk
- Ct1105TvSettingsDietRuntime.apk
- WifiRetry.apk와 서명된 W6 서비스 업데이트 w6.apex
- libgallium_dri.so
- Ct1105MicCorner.apk와 기존 음성 앱 갱신용 VoiceServiceTV.apk
- ct1105_hdmid, ct1105_lcd_clock, ct1105_usb_music, ct1105_pqd, ct1105_qbsd, ct1105_ir, ct1105_ird, ntfs3.ko, start.sh

[wifi.sh](upgrade/wifi.sh)는 커널, 기존 서비스와 기본 CAPEX, 업데이트 해시를 확인한 뒤 다른 대기 작업이 없으면 Android에 설치를 예약합니다. 기본 모듈은 그대로 유지하며 롤백 후에는 같은 업데이트를 자동으로 다시 요청하지 않습니다. [W6 서비스](../lineage-port/targets/android-16-tv/host/wifi-w6/README.md)

GPU 통계 수정은 `/system/lib/libmeminfo.so`에 직접 반영합니다. 부팅할 때 [panel.sh](upgrade/panel.sh)가 패널 파일을 대조하고 변경된 파일을 갱신합니다. 홈패널, 리모컨 서비스, TV 설정과 설정 오버레이는 별도의 v1.1.4 설치 기록을 사용해 설정 유지 설치에서도 갱신합니다. 기존 창 크기 설정과 입력기, 사용자 데이터는 초기화하지 않습니다.

[prepare_sync.py](upgrade/prepare_sync.py)는 BT2·AV1 부팅 이미지에서 분리한 동기화 폴더와 서명을 검증한 APK 폴더를 입력으로 받습니다. 새 출력 폴더에는 램디스크와 초기화용 사용자 영역 양쪽에 반영할 파일 17개가 들어갑니다.

    python3 -B upgrade/prepare_sync.py original-sync apps new-sync
    python3 -B -m unittest discover -s upgrade

[early.sh](upgrade/early.sh)는 화면 초기화 전에 그래픽 드라이버를 갱신합니다. [apps.sh](upgrade/apps.sh)는 패키지 관리자가 준비된 뒤 설정 앱, 패널 메뉴, 무선랜 설정, 시험 플레이어를 차례로 확인합니다. 업데이트는 Android 패키지 관리자의 서명과 버전 검사를 따릅니다.

v1.0.1의 부팅 이미지에는 개발용 ADB 공개키와 자동 등록 코드가 들어 있었습니다. v1.1.0에서는 두 항목을 제거했습니다. 설정 유지 설치 시 첫 부팅에서 이전 버전이 등록한 줄과 정확히 일치하는 항목만 정리합니다. 해당 PC를 다시 연결할 때는 TV에서 디버깅을 승인해야 할 수 있습니다.

배포 전에는 램디스크 최상위의 adb_keys 파일도 제외하고, 부팅 이미지를 다시 풀어 키가 없는지 검사합니다. 시스템 이미지는 읽기 전용으로 다시 마운트해 계획한 변경 외의 파일 내용과 메타데이터가 모두 일치하는지 확인합니다. 초기화용 묶음은 ext4 검사와 전체 복원 비교를 거칩니다. 실기 설치 검증 범위는 [USB 설치 매뉴얼](../../docs/USB_INSTALL_KO.md)에 기록합니다.

## v1.1.4 앱 빌드용 리소스

배포 ZIP의 `ct1105/system.img`에서 추출한 아래 두 APK를 기준으로 합니다. 저장소에는 바이너리 리소스를 넣지 않습니다. APK를 ZIP으로 열고 표의 항목만 복사합니다. 대상은 `hardware/lineage-port/targets/android-16-tv/apps` 기준입니다.

| 시스템 이미지의 APK | APK 안의 경로 | 소스 트리의 경로 | 리소스 SHA-256 |
|---|---|---|---|
| `/system/etc/ct1105/VoiceServiceTV.apk` | `assets/genie.gtw` | `VoiceServiceTV/assets/genie.gtw` | `eedb467fc88b9a22ce8480eeb135af7c51167802371fd8601ca6c5d342f62d8a` |
| `/system/product/app/HomePanelTV/HomePanelTV.apk` | `res/drawable-nodpi-v4/soop_launcher.webp` | `HomePanelTV/res/drawable-nodpi/soop_launcher.webp` | `e40b5e755f2036d2c1f43e1fe79ee6de9fe740528589136e803d37a5ddcfbd0f` |

음성 앱의 빌드 스크립트는 공용 호출어 모델을 사용합니다. 홈패널에서 별도 SOOP 이미지가 없으면 설치된 앱의 아이콘을 사용합니다.
