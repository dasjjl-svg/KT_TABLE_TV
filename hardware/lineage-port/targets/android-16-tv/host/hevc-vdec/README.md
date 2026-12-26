# CT1105-SB HEVC 디코더

Codec2 구성요소는 기본으로 FFmpeg를 사용한다. 이 저장소에는 기기 전용 CABAC MN 파일이 없으며, 파일을 지정하지 않으면 하드웨어 디코더 세션을 열지 않는다. HEVC 이외의 코덱은 이 파일에 의존하지 않는다.

## 빌드 입력

[공통 빌드 스크립트](../../kernel/ct1105-sb/build_ct1105_v7_hals.sh)와 [macOS 빌드](../../kernel/ct1105-sb/build_ct1105_v7_hals_mac.sh)는 아래 변수를 사용한다. 다른 디렉터리로 이동하는 하위 작업에도 동일한 파일을 전달할 수 있도록 환경변수에는 절대 경로를 사용한다.

| 변수 | 용도 |
|---|---|
| `PROJECT_ROOT` | 이 프로젝트의 루트. 생략하면 스크립트 위치에서 결정한다. |
| `ANDROID_NDK_HOME` | Android NDK r30 설치 디렉터리. ARMv7 및 AArch64 API 31 도구를 사용한다. |
| `CT1105_HWC_SYNC` | 별도로 준비한 Android 소스와 HAL 빌드 입력 디렉터리 |
| `FFMPEG_TAR` | [FFmpeg 7.1.1](https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz) 소스. 기본 위치는 `$CT1105_HWC_SYNC/archives/ffmpeg-7.1.1.tar.xz`이다. |
| `DAV1D_TARBALL` | [AV1 구성요소](../dav1d/)에서 사용하는 dav1d 1.6.0 소스 |
| `CT1105_HEVC_MN_FILE` | 선택 입력. 해당 보드에서 사용 권한이 있고 동작이 확인된 1,024바이트 CABAC MN 파일 |
| `CT1105_HEVC_MN_SHA256` | 파일 공급자가 제공한 SHA-256 검증값. 위 파일을 지정할 때 함께 지정한다. |

스크립트는 두 선택 변수가 모두 비어 있으면 소프트웨어 경로를 사용한다. 하나만 설정하거나 파일의 길이, 패딩 또는 체크섬이 잘못되면 빌드를 중단한다. 체크섬은 입력 일치 여부만 확인한다. 생성된 헤더와 출력물에는 지정한 입력이 포함될 수 있으므로 빌드 디렉터리를 공개 저장소에 추가하지 않는다.

하드웨어 경로는 [커널 드라이버](../../kernel/ct1105-sb/drivers/hisi_ct1105_vdec.c)가 연속 HEVC 처리를 지원해야 한다. 지원 범위는 1920×1080 Main 프로필의 일부 스트림이다. [메타데이터 빌드](metadata/build.sh)는 FFmpeg 7.1.1 소스의 별도 작업 사본을 사용한다. [스테이징 스크립트](stage_codec2.sh)는 드라이버에서 입출력 선언을 읽어 HAL의 헤더를 생성한다.

## 로컬 검사

이 디렉터리에서 `python3 -B test_detile.py`로 커널의 타일 변환 결과와 사용자 영역의 변환을 비교한다. `python3 -B test_cabac.py`는 파일 누락과 오류 처리를 검사한다. 기기나 사용자 동영상은 필요하지 않다.
