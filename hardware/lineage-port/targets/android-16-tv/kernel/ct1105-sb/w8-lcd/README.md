# CT1105-SB 1.1.4 W8 LCD · HiPQ · QBS fix7 · C01/C03 VDEC · R7 커널 변경 소스

아래는 v1.1.4의 기반 소스입니다. [v1.1.8](../../../../../../../docs/TV_UPDATE_1.1.8_KO.md)의 SB·LW·CT1105는 v1.1.6부터 그대로인 [CPU26 6분할용 커널](../cpu26/README.md)을 사용합니다. 이 커널은 W8 LCD·HiPQ·QBS·C01/C03 변경을 이어받았습니다. v1.1.4 부팅 이미지를 새 시스템과 섞지 마세요. [영상 시험과 남은 기능](../../../../../../../docs/WORK_IN_PROGRESS_KO.md#영상-코덱과-화면-속-화면)

Android Common Kernel 6.12.96-4k 기반 CT1105-SB 보드 트리에 적용하는 소스입니다. 설치용 USB에는 복사할 필요가 없습니다. [W6 Android 서비스](../../../host/wifi-w6/README.md)와 함께 사용합니다.

## W5 커널에서 적용

1. 커널 소스 최상위에서 `wifi/0007-*.patch`, `0008-*.patch`, `0009-*.patch`를 번호순으로 각각 `patch -p1 -F 0`에 입력합니다. W5까지 적용한 트리에는 0001~0006을 다시 적용하지 않습니다. 이 여섯 패치는 Wi-Fi 변경 전의 CT1105 기반 트리에서 시작할 경우를 위해 포함했습니다.
2. 이 묶음의 `drivers/soc/hisilicon/` 파일을 커널 트리의 같은 경로에 반영합니다. `ct1105_hdmi.c`는 내장 LCD의 가로 타이밍을 강제로 바꾸던 코드를 제거한 버전입니다. 이전 `ct1105_hdmi_rate.h`는 삭제합니다. `drm_ct1105_vdp.c`와 `ct1105_pq.h`에는 PQ 변경이 이미 반영되어 있습니다. `snd_ct1105_aiao.c`와 `ct1105_qbs.h`, `ct1105_qbs_dsp.h`는 QBS fix7을 지원하며 기본 모드는 원음입니다. `hisi_ct1105_vdec.c`는 64×64~1920×1080 다중 해상도(C01), VP9 세그멘테이션·H.264 다중 슬라이스·VP8 V2 다중 파티션(C03, 기능 비트 `0x3f`), R7 타임아웃 클록 복구를 포함합니다.
3. 기존 보드 드라이버 빌드 항목과 아래 두 줄을 `drivers/soc/hisilicon/Makefile`에 한 번씩만 유지합니다.

```makefile
obj-y += ct1105_hdmi.o ct1105_cec.o
CFLAGS_drm_ct1105_vdp.o += -DCT1105_HDMI_INTEGRATED
```

4. `ct1105-arm64.config`를 빌드 출력 디렉터리의 `.config`로 사용합니다. 기존 CT1105 Android 커널 빌드 환경에서 Clang r536225와 `ARCH=arm64 LLVM=1 KCFLAGS=-D__ANDROID_COMMON_KERNEL__`로 `Image`를 빌드합니다.

커널 표기는 `#35-lcd-c03-qbs7-r7`입니다. 배포한 커널 Image의 SHA-256은 `66521c39890c711782fcd68a14f818b6a9d25cf785b34fdfe9664e6b3960a5b7`입니다.

라이선스는 각 파일의 SPDX 표기와 Linux 소스 트리의 COPYING 및 LICENSES를 따릅니다. 이 묶음에는 커널 변경 소스와 설정만 포함합니다.
