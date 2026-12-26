# CT1105-SB USB 설치 프로그램 (개발 중)

분해·납땜·UART 없이 USB만으로 설치하기 위한 프로그램입니다. USB로 부팅해 기기 검사, 백업, 설치를 합니다.

- **백업**은 TV를 읽기만 하고 USB의 `ct1105-backup-<번호>` 폴더에 씁니다. 사용자 영역(userdata)은 넣지 않습니다. 복사한 뒤 USB를 다시 읽어 해시를 대조하고, 통과해야 `manifest.txt`가 생깁니다.
- **설치**는 USB의 `ct1105` 폴더를 TV에 씁니다. 파일을 모두 확인한 뒤 시스템, (초기화할 때) 메타데이터·캐시·사용자 영역, 부트 이미지, 부팅 설정 순으로 쓰고, 쓴 영역마다 다시 읽어 해시를 대조합니다. 같은 내용인 블록은 건너뛰므로 끊겨도 다시 돌리면 됩니다.
- **초기화 설치**는 세 영역을 지우고 미리 만든 파일시스템(묶음 파일)을 씁니다. USB에 `userdata`, `tmpdata`, `cache` 묶음이 모두 있어야 고를 수 있습니다. TV의 사용자 영역이 이 시스템의 것이 아니면 초기화 설치만 됩니다.

## 동작 방식

1. 순정 부트로더는 misc 파티션에 `boot-kernel` / `install-success-2` 명령이 있으면 `bootargs2`(p2)의 부팅 설정을 SPI로 스스로 옮깁니다. 체크섬만 확인합니다.
2. 그 설정의 부팅 명령을 "USB의 `ct1105.img`를 먼저 읽고, 없으면 내장 저장소로 부팅"으로 두면 USB에서 설치 프로그램이 뜹니다.
3. 설치 프로그램은 부트 이미지의 램디스크에 `/init`으로 들어 있는 정적 실행 파일 하나입니다. 화면(DRM)과 리모컨(`/dev/input`)을 직접 다룹니다.

CT1105-SB 실기(부트로더 `3.3.0-00119`) 한 대에서 확인한 것: 위 1~3, 백업과 Mac에서의 재검증, "설정 유지" 설치 뒤 USB 없이 정상 부팅, 초기화 설치 뒤 첫 부팅이 스스로 끝나는 것. 아직 확인하지 않은 것: 순정 Android에서 시작하는 경로, 다른 기기.

USB 전송 단위(`max_sectors`)를 1 MiB로 올리면 처음에는 빨라지지만 시험한 USB에서 장치가 반복해 재시작하고 데이터가 깨졌습니다. 기본값(120 KiB)을 그대로 씁니다.

## 설치한 뒤 첫 부팅

- 첫 부팅은 2분쯤 걸립니다.
- 부팅이 끝나면 홈 화면 대신 **리모컨 연결(액세서리 추가) 안내 화면**이 먼저 뜹니다. 자동으로 넘어가지 않습니다. 리모컨의 **뒤로 가기**를 한 번 누르면 홈 화면으로 갑니다.
- 초기화 설치를 하면 유선 랜 주소(MAC)가 새로 정해져 공유기가 주는 IP가 바뀔 수 있습니다.

## 초기화 설치용 묶음

이 시스템은 화면·무선랜·블루투스 드라이버와 부팅 스크립트를 `/data/local/tmp`에 두므로, 빈 사용자 영역으로는 화면이 나오지 않습니다. 그래서 초기화 설치는 그 파일들이 든 ext4 이미지(씨앗)를 씁니다.

- 묶음은 이미지에서 0이 아닌 4 MiB 블록만 모은 파일입니다. 설치할 때 영역 전체를 0으로 지운 뒤 그 블록만 씁니다. 5.7 GB 사용자 영역이 280 MB쯤 됩니다.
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
