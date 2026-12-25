# CT1105-SB USB 설치 프로그램 (개발 중)

분해·납땜·UART 없이 USB만으로 설치하기 위한 프로그램입니다. 아직 **1단계**이며, 이 단계는 기기를 읽기만 하고 아무것도 쓰지 않습니다.

## 동작 방식

1. 순정 부트로더는 misc 파티션에 `boot-kernel` / `install-success-2` 명령이 있으면 `bootargs2`(p2)의 부팅 설정을 SPI로 스스로 옮깁니다. 체크섬만 확인합니다.
2. 그 설정의 부팅 명령을 "USB의 `ct1105.img`를 먼저 읽고, 없으면 내장 저장소로 부팅"으로 두면 USB에서 설치 프로그램이 뜹니다.
3. 설치 프로그램은 부트 이미지의 램디스크에 `/init`으로 들어 있는 정적 실행 파일 하나입니다. 화면(DRM)과 리모컨(`/dev/input`)을 직접 다룹니다.

1~3은 CT1105-SB 실기(부트로더 `3.3.0-00119`) 한 대에서 확인했습니다. 순정 Android에서 시작하는 경로와 다른 기기는 아직 확인하지 않았습니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `installer.c` | 설치 프로그램. `installer --render 파일.ppm`은 실행 중인 시스템에서 화면을 그림으로만 그려 보는 시험 모드입니다. |
| `gen_font.py` | 화면에 쓰는 글자만 뽑아 `font_data.h`를 만듭니다 (Pillow 필요). |
| `build.sh` | Android NDK로 AArch64 정적 실행 파일을 만듭니다. |
| `make_boot_image.py` | 기존 부트 이미지의 램디스크만 설치 프로그램으로 바꿔 `ct1105.img`를 만듭니다. |

## 빌드

```bash
ANDROID_NDK_HOME=/path/to/android-ndk FONT=/path/to/NotoSansKR-Regular.ttf ./build.sh out
```

```bash
./make_boot_image.py 기존_부트_이미지.img out/installer ct1105.img
```

글꼴은 빌드할 때만 읽습니다. 글리프가 실행 파일에 들어가므로 배포본에는 Noto Sans KR(OFL 1.1)처럼 임베딩이 허용된 글꼴을 쓰세요.
