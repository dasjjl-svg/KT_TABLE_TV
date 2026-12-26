# CT1105-SB USB 설치 프로그램 (개발 중)

분해·납땜·UART 없이 USB만으로 설치하기 위한 프로그램입니다. USB로 부팅해 기기 검사, 백업, 설치를 합니다.

- **백업**은 TV를 읽기만 하고 USB의 `ct1105-backup-<번호>` 폴더에 씁니다. 사용자 영역(userdata)은 넣지 않습니다. 복사한 뒤 USB를 다시 읽어 해시를 대조하고, 통과해야 `manifest.txt`가 생깁니다.
- **설치**는 USB의 `ct1105` 폴더를 TV에 씁니다. 파일을 모두 확인한 뒤 시스템, (초기화할 때) 사용자·캐시·메타데이터 영역 앞부분, 부트 이미지, 부팅 설정 순으로 쓰고, 쓴 영역마다 다시 읽어 해시를 대조합니다. 같은 내용인 블록은 건너뛰므로 끊겨도 다시 돌리면 됩니다.

## 동작 방식

1. 순정 부트로더는 misc 파티션에 `boot-kernel` / `install-success-2` 명령이 있으면 `bootargs2`(p2)의 부팅 설정을 SPI로 스스로 옮깁니다. 체크섬만 확인합니다.
2. 그 설정의 부팅 명령을 "USB의 `ct1105.img`를 먼저 읽고, 없으면 내장 저장소로 부팅"으로 두면 USB에서 설치 프로그램이 뜹니다.
3. 설치 프로그램은 부트 이미지의 램디스크에 `/init`으로 들어 있는 정적 실행 파일 하나입니다. 화면(DRM)과 리모컨(`/dev/input`)을 직접 다룹니다.

CT1105-SB 실기(부트로더 `3.3.0-00119`) 한 대에서 확인한 것: 위 1~3, 백업과 Mac에서의 재검증, "설정 유지" 설치 뒤 USB 없이 정상 부팅. 아직 확인하지 않은 것: 순정 Android에서 시작하는 경로, 다른 기기.

USB 전송 단위(`max_sectors`)를 1 MiB로 올리면 처음에는 빨라지지만 시험한 USB에서 장치가 반복해 재시작하고 데이터가 깨졌습니다. 기본값(120 KiB)을 그대로 씁니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `installer.c` | 설치 프로그램. `installer --render 파일.ppm`은 실행 중인 시스템에서 화면을 그림으로만 그려 보는 시험 모드입니다. |
| `gen_font.py` | 화면에 쓰는 글자만 뽑아 `font_data.h`를 만듭니다 (Pillow 필요). |
| `build.sh` | Android NDK로 AArch64 정적 실행 파일을 만듭니다. |
| `gen_logo.py` | 우측 상단 로고(`logo.png`)를 헤더로 바꿉니다. |
| `make_payload.py` | 시스템·부트 이미지·부팅 설정으로 설치 파일 폴더(`ct1105`)와 `manifest.txt`를 만듭니다. |
| `make_boot_image.py` | 기존 부트 이미지의 램디스크만 설치 프로그램으로 바꿔 `ct1105.img`를 만듭니다. |

## 빌드

```bash
ANDROID_NDK_HOME=/path/to/android-ndk FONT=/path/to/NotoSansKR-Regular.ttf ./build.sh out
```

```bash
./make_boot_image.py 기존_부트_이미지.img out/installer ct1105.img
```

```bash
./make_payload.py system.img boot.img env.bin USB/ct1105
```

글꼴은 빌드할 때만 읽습니다. 글리프가 실행 파일에 들어가므로 배포본에는 Noto Sans KR(OFL 1.1)처럼 임베딩이 허용된 글꼴을 쓰세요.
