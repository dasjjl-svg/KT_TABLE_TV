# CT1105-SB · CT1105-LW · CT1105 USB 설치 프로그램

**v1.1.7** · [모델 검사와 오프라인 검증](#v117-모델-검사-및-앱-업데이트) · [설치 묶음의 앱](../../docs/MEDIA_APPS_KO.md) · [실기 검증 현황](../../docs/WORK_IN_PROGRESS_KO.md#설치-검증)

> 설치하려는 분은 **[USB 설치 매뉴얼](../../docs/USB_INSTALL_KO.md)** 을 보세요. 이 문서는 동작 방식과 파일 형식, 빌드 방법을 적은 것입니다.

분해·납땜·UART 없이 USB만으로 설치하기 위한 프로그램입니다. USB로 부팅해 기기 검사, 백업, 설치를 합니다.

- **백업**은 TV를 읽기만 하고 USB의 `ct1105-backup-<번호>` 폴더에 씁니다. 사용자 영역(userdata)은 넣지 않습니다. 복사한 뒤 USB를 다시 읽어 해시를 대조하고, 통과해야 `manifest.txt`가 생깁니다.
- **설치**는 USB의 `ct1105` 폴더를 TV에 씁니다. 파일을 모두 확인한 뒤 시스템, (초기화할 때) 메타데이터·캐시·사용자 영역, 부트 이미지, 부팅 설정 순으로 쓰고, 쓴 영역마다 다시 읽어 해시를 대조합니다. 같은 내용인 블록은 건너뛰므로 끊겨도 다시 돌리면 됩니다.
- **초기화 설치**는 세 영역을 지우고 미리 만든 파일시스템(묶음 파일)을 씁니다. USB에 `userdata`, `tmpdata`, `cache` 묶음이 모두 있어야 고를 수 있습니다. TV의 사용자 영역이 이 시스템의 것이 아니면 초기화 설치만 됩니다.

## 동작 방식

1. 순정 부트로더는 misc 파티션에 `boot-kernel` / `install-success-2` 명령이 있으면 `bootargs2`(p2)의 부팅 설정을 SPI로 스스로 옮깁니다. 체크섬만 확인합니다.
2. 그 설정의 부팅 명령을 "USB의 `ct1105.img`를 먼저 읽고, 없으면 내장 저장소로 부팅"으로 두면 USB에서 설치 프로그램이 뜹니다.
3. 설치 프로그램은 부트 이미지의 램디스크에 `/init`으로 들어 있는 정적 실행 파일 하나입니다. 화면(DRM)과 리모컨(`/dev/input`)을 직접 다룹니다.

이전 버전의 CT1105-SB 실기(부트로더 `3.3.0-00119`) 한 대에서 확인한 것: 위 1~3, 백업과 Mac에서의 재검증, "설정 유지" 설치 뒤 USB 없이 정상 부팅, 초기화 설치 뒤 첫 부팅이 스스로 끝나는 것. 아직 확인하지 않은 것: 순정 Android에서 시작하는 경로를 순정 상태의 실기에서 처음부터 끝까지 돌려 보는 것(아래 "순정 TV에서 시작하기"), 다른 기기.

USB 전송 단위(`max_sectors`)를 1 MiB로 올리면 처음에는 빨라지지만 시험한 USB에서 장치가 반복해 재시작하고 데이터가 깨졌습니다. 기본값(120 KiB)을 그대로 씁니다.

## 순정 TV에서 시작하기

순정(Android 5.1.1) TV는 부팅 설정이 순정용이라 USB를 꽂기만 해서는 설치 프로그램이 뜨지 않습니다. USB 맨 위의 `SmartFactory.apk`가 그 설정을 바꿉니다.

1. USB(FAT32) 맨 위에 `SmartFactory.apk`, `ct1105.img`, `ct1105` 폴더를 둡니다.
2. TV 전원을 끄고 USB를 꽂은 뒤 켭니다. 순정 시스템이 USB의 `SmartFactory.apk`를 스스로 실행합니다.
3. **① 개발자 옵션 열기**에서 개발자 옵션과 USB 디버깅을 켜고 뒤로 돌아옵니다.
4. (권장) **② 순정 부트파일 USB로 추출**로 순정 부트로더·부팅 설정을 USB에 남겨 둡니다.
5. **③ 이 USB로 LineageOS 설치 준비**를 누르고 확인합니다. 끝났다는 창이 뜨면 전원 어댑터를 뽑았다 꽂습니다.
6. 설치 프로그램이 뜨면 **설치**를 고릅니다. 순정에서 올 때는 초기화 설치만 됩니다.

③이 하는 일은 두 가지뿐입니다. USB의 `ct1105/env.bin`(체크섬, `manifest.txt`의 해시, "USB 먼저 · 없으면 내장" 명령을 확인)을 `bootargs2` 앞 128 KiB에 쓰고, misc 앞 64바이트에 `boot-kernel` / `install-success-2`를 씁니다. 쓰기 전의 내용은 USB의 `ct1105-stock-bootargs` 폴더에 저장하고, 쓴 뒤 다시 읽어 대조합니다. 두 파티션이 순정 배치의 그 자리(시작 1 MiB·140 MiB)에 있지 않으면 아무것도 쓰지 않습니다. 다음 부팅 때 순정 부트로더가 이 설정을 SPI로 옮깁니다.

**주의**

- ③을 한 뒤에는 순정 화면으로 켜지지 않습니다. 새 부팅 명령은 USB와 LineageOS의 부트 이미지 자리만 보기 때문입니다. 설치를 끝내기 전에는 USB 없이 켜지지 않습니다.
- 그 TV의 부트로더가 USB 메모리를 읽지 못하면 설치 프로그램도 순정도 뜨지 않고, 그때는 UART로 되돌려야 합니다. 다른 USB 메모리(FAT32, MBR)로 먼저 바꿔 보세요.
- 순정 TV는 파티션 배치가 이 시스템과 다릅니다(앞의 10개만 같음). 설치 프로그램의 백업은 이 시스템의 배치로 읽으므로 순정 TV에서 뜬 백업으로는 순정을 되돌릴 수 없습니다.
- 확인한 것: 루트 도우미가 이 시스템이 돌고 있는 실기에서 실행되어 USB가 없을 때 TV를 건드리지 않고 거절하는 것, 검사 규칙의 단위 테스트, 그리고 같은 내용을 같은 자리에 썼을 때 부트로더가 옮기는 것(위 1). 순정 상태의 실기에서 앱 버튼으로 끝까지 돌려 보지는 못했습니다.

`SmartFactory.apk`는 `hardware/panel-app`에서 만듭니다 (AOSP 5.1.1 공개 플랫폼 테스트 키 서명).

```sh
python3 hardware/panel-app/build.py --standalone-extractor-out SmartFactory.apk --aosp-key-dir <공개 키 폴더>
```

## 설치한 뒤 첫 부팅

- 첫 부팅은 2분쯤 걸립니다.
- v1.1.7에서는 초기 리모컨 연결 안내를 건너뛰도록 구성했습니다. 안내가 뜨면 리모컨의 뒤로 가기를 누릅니다.
- 홈 화면이 뜨면 앱 설치가 끝날 때까지 기다리세요. Wi-Fi 업데이트 준비를 위해 3분 정도 더 기다린 뒤 TV를 직접 한 번 더 다시 시작하세요. 첫 부팅에서 준비한 W6 Wi-Fi 서비스와 오른쪽 앱 창 설정이 다음 부팅부터 적용됩니다. 자동으로 재시작하지 않습니다.
- 초기화 설치를 하면 유선 랜 주소(MAC)가 새로 정해져 공유기가 주는 IP가 바뀔 수 있습니다.
- **알려진 버그**: 무선랜에 처음 연결할 때 연결 창에 "연결 실패"가 뜰 수 있습니다. 잠시 뒤 스스로 다시 연결되며, 그대로 두거나 한 번 더 연결하면 됩니다.

## 초기화 설치용 묶음

이 시스템은 화면·무선랜·블루투스 드라이버와 부팅 스크립트를 `/data/local/tmp`에 두므로, 빈 사용자 영역으로는 화면이 나오지 않습니다. 그래서 초기화 설치는 그 파일들이 든 ext4 이미지(씨앗)를 씁니다.

- 묶음은 이미지에서 0이 아닌 4 MiB 블록만 모은 파일입니다. 설치할 때 영역 전체를 0으로 지운 뒤 그 블록만 씁니다. 5.7 GB 사용자 영역이 300 MB쯤 됩니다.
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

## 파일

| 파일 | 하는 일 |
|---|---|
| `installer.c` | 설치 프로그램. `installer --render 파일.ppm`은 실행 중인 시스템에서 화면을 그림으로만 그려 보는 시험 모드, `installer --pack 이미지 묶음`은 묶음을 만드는 모드입니다. |
| `gen_font.py` | 화면에 쓰는 글자만 뽑아 `font_data.h`를 만듭니다 (Pillow 필요). |
| `build.sh` | Android NDK로 AArch64 정적 실행 파일을 만듭니다. |
| `gen_logo.py` | 우측 상단 로고(`logo.png`)를 헤더로 바꿉니다. |
| `make_payload.py` | 시스템·부트 이미지·부팅 설정으로 설치 파일 폴더(`ct1105`)와 `manifest.txt`를 만듭니다. |
| `make_seed.sh` | 초기화 설치용 묶음 세 개를 TV에서 만듭니다. |
| `make_boot_image.py` | 기존 부트 이미지의 램디스크만 설치 프로그램으로 바꿔 `ct1105.img`를 만듭니다. |

## 빌드

```bash
ANDROID_NDK_HOME=/path/to/android-ndk FONT=/path/to/NotoSansKR-Regular.ttf ./build.sh out
```

```bash
./make_boot_image.py 기존_부트_이미지.img out/installer ct1105.img
```

```bash
./make_payload.py system.img boot.img env.bin USB/ct1105 userdata=userdata.pack tmpdata=tmpdata.pack cache=cache.pack
```

묶음 인자는 선택입니다. 빼면 "설정 유지" 설치만 되는 설치 파일이 됩니다.

글꼴은 빌드할 때만 읽습니다. 글리프가 실행 파일에 들어가므로 배포본에는 Noto Sans KR(OFL 1.1)처럼 임베딩이 허용된 글꼴을 쓰세요.

## v1.1.7 모델 검사 및 앱 업데이트

[설치와 검증 범위](../../docs/TV_UPDATE_1.1.7_KO.md) · [논리 영역별 명세](roles/layout.json)

순정 도우미는 `Build.MODEL`의 `CT1105-SB`, `CT1105_SB`, `CT1105-LW`, `CT1105_LW`, `CT1105`를 정확히 대조합니다. USB 부팅 뒤에는 커널의 기기 트리에서 `Kaonmedia <모델> (Hi3798CV200)` 전체를 대조합니다. 모델명 부분은 SB·LW의 하이픈 표기와 접미사 없는 CT1105입니다. Android가 보고하는 짧은 이름을 기기 트리 값으로 대신 쓰지 않습니다. 기존 파티션 검사와 USB 외의 작업 조건은 유지합니다.

초기화용 `userdata.pack`은 복원 시 6,017,777,664바이트이며 100개 항목을 검사했습니다. 미디어 앱 7개를 구성하는 APK 22개 중 넷플릭스 모바일판 5개를 이번에 추가했습니다. [첫 부팅 코드](roles/ct1105_voice_boot.sh)가 5개를 확인해 한 번에 설치합니다. 계정과 로그인 데이터는 포함하지 않습니다. 설정 유지 설치는 p19를 건너뛰므로 [추가 설치 방법](../../docs/MEDIA_APPS_KO.md)을 참고하세요.

이 릴리스의 호스트 검증은 다음과 같습니다. 각 배포본을 별도 디렉터리에 풀고 실행합니다.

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
