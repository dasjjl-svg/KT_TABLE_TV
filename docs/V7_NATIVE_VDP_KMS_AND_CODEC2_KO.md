# CT1105-SB Android 16 TV — `v7` 구조적·성능적 한계 돌파 보고서 (`candidate-20261130-vdp-c2-v7`)

> **보존용 기록**　이 문서는 화면 출력과 영상 처리를 바꾼 v7의 개발 기록입니다. 현재 버전은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)이고 설치는 [USB 설치 매뉴얼](USB_INSTALL_KO.md)을 따릅니다.
>
> **지금과 다른 점**　지금은 C01·C03으로 H.264·HEVC 8비트·VP8·VP9을 가속하며 AV1은 dav1d를 씁니다. [4K Main10과 시스템 PIP](WORK_IN_PROGRESS_KO.md#영상-코덱과-화면-속-화면)는 별도 SB 개발기에서 확인했습니다. [해상도와 스트림별 측정](port-status/benchmarks.md)
>
> [버전별 기록](README.md#이전-버전)

본 문서는 `v6` 완료 이후 남아 있던 두 가지 핵심 구조적·성능적 병목(**1. 비디오 디코딩 병목**, **2. `simpledrm` 단일 버퍼 `memcpy` 스캔아웃 병목**)을 메인라인 ACK `6.12.96` 커널 및 Android 16 (LineageOS 23.2) 유저스페이스에서 해결한 `v7` 아키텍처와 검증 결과를 정리합니다.

---

## 1. 해결한 두 가지 구조적·성능적 한계

### 항목 1: 전용 Vendor Codec2 V1 AIDL HAL (`c2_hal`) — 4코어 Cortex-A53 ARMv8-A SIMD + Direct-to-`NV12` 디코딩
기존 Android 기본 `com.android.media.swcodec` APEX는 범용 호환성을 위해 다음과 같은 심각한 오버헤드를 안고 있었습니다.
1. `external/libhevc/Android.bp`에서 **`-UKEEP_THREADS_ACTIVE`** 가 강제되어 매 프레임마다 4개 워커 스레드가 futex sleep/wakeup 문맥 교환을 반복함.
2. 모든 디코더에 **`-fsanitize=cfi,signed-integer-overflow,unsigned-integer-overflow`** 및 Thumb2(`armv7-a`) 코드 생성이 적용되어 핫 루프마다 오버플로 트랩 분기가 삽입됨.
3. `C2SoftAvcDec` / `C2SoftHevcDec` 내부 참조 프레임(DPB)은 본래 **`NV12` (`420SP_UV`)** 인데도 출력 포맷이 `HAL_PIXEL_FORMAT_YV12` (`IV_YUV_420P`) + CPU 전용 버퍼로 고정되어, 매 프레임 `NV12 -> YV12` 평면 분리 후 다시 GPU/CPU가 `YV12 -> RGBA8888` 색공간 변환을 수행함.

**`v7` 해결책 (`android.hardware.media.c2.IComponentStore/default`, `/data/local/tmp/c2_hal`)**:
- **4개 전용 디코더 (`rank="8"`, `swcodec` `rank="32"` 대비 최우선 선택)**:
  - `c2.ct1105.avc.decoder` (`video/avc`): `-DKEEP_THREADS_ACTIVE=1 -DPTHREAD_AFFINITY` + `IV_YUV_420SP_UV` 네이티브 멀티코어 NEON `NV12` 직접 출력
  - `c2.ct1105.hevc.decoder` (`video/hevc`): `-UKEEP_THREADS_ACTIVE` 제거 및 `-DKEEP_THREADS_ACTIVE=1 -DPTHREAD_AFFINITY` 활성화 + `IV_YUV_420SP_UV` 네이티브 `NV12` 직접 출력
  - `c2.ct1105.vp9.decoder` (`video/x-vnd.on2.vp9`): 4스레드 NEON 디코딩 + `libyuv::I420ToNV12` NEON 인터리브 직접 출력
  - `c2.ct1105.av1.decoder` (`video/av01`): 4스레드 `libgav1` ARMv8 NEON DSP (`-O3`) + `libyuv::I420ToNV12` 직접 출력
- **컴파일 최적화**: `-march=armv8-a+crc -mtune=cortex-a53 -mfpu=crypto-neon-fp-armv8 -marm -O3 -fno-sanitize=all -DNDEBUG` 및 `init` 서비스 `ioprio rt 4` + `task_profiles ProcessCapacityHigh`.
- **Zero-Copy CMA 연동**: `HAL_PIXEL_FORMAT_YCBCR_420_888` + `HW_COMPOSER_READ | HW_TEXTURE_READ` 플래그로 `hisi-vdp`의 `< 1 GiB` 물리 연속 CMA 버퍼(`DRM_FORMAT_NV12`)에 직접 디코딩하여 VDP `V0` 하드웨어 스캔아웃으로 즉시 전달.

---

### 항목 2: `Hi3798CV200` 네이티브 `VDP` Atomic KMS (`hisi-vdp`) + `V0` 하드웨어 비디오 언더레이 `HWC3` / `minigbm`
기존 `simpledrm` 경로는 부트로더가 남긴 단일 고정 프레임버퍼(`0x3e000000`)에 매 프레임 약 `8.3 MB`(60fps 기준 **`~500 MB/s`**)를 CPU `memcpy`로 복사해야 했고, 하드웨어 VSync 플립 및 YUV 오버레이가 불가능했습니다.

**`v7` 해결책**:
1. **커널 드라이버 (`drivers/drm_ct1105_vdp.c`, `CONFIG_DRM_CT1105_VDP=y`)**:
   - 정적 역어셈블리(`mmcblk0p18.analysis.elf`)로 100% 검증된 `Hi3798CV200 VDP` (`0xf8cc0000`) 레지스터 규격 구현:
     - **Primary Plane (`G0`, `+0x7000` / `GP0`, `+0x8000`)**: 멀티버퍼 무복사(Zero-Copy) 페이지 플립, 네이티브 하드웨어 `ABGR8888`/`XBGR8888` (`0xef`), `ARGB8888`/`XRGB8888` (`0x68`), `RGB565` (`0x42`), 16바이트 단위 스트라이드, 부트로더 720p ZME 스케일러 자동 해제(1:1 `1920x1080` 픽셀 매칭).
     - **Overlay Plane (`V0`, `+0x0800` / `VP0`, `+0x6000`)**: 하드웨어 `NV12` (`uv_order=1`) / `NV21` (`uv_order=0`) 세미플래너 직접 스캔아웃, 바이트 단위 `P0STRIDE`, 하드웨어 `ZME` 업/다운스케일링(`1/8x ~ 8x`), 하드웨어 BT.709/BT.601 10-bit `YUV444` 파이프라인.
     - **CBM 하드웨어 믹서 (`VDP_CBM_MIX1`, `+0xb008`)**:
       - UI 단독 시 `GP0` 단독 출력 (`0x02`)
       - 비디오 + 자막/컨트롤러 OSD 시 `VP0` 하드웨어 언더레이 + `G0` 픽셀 알파(`0x31ff`) 10-bit 하드웨어 합성 (`0x21`)
       - 전체화면 순수 비디오 재생 시 **`G0` 플레인 자동 비활성화 (`0x01`) + 스튜디오 블랙 레터박스 배경 (`CBM_BKG1`)** → **GPU 합성 부하 `0%`, UI DDR 대역폭 `0 MB/s`** 달성.
     - **하드웨어 VSync IRQ + 무중단 폴백**: `DHD0` 수직 동기 인터럽트(`GIC_SPI 90`) 및 60 Hz `hrtimer` 자동 백업으로 `SurfaceFlinger` VSync 타임라인 보장.
   - **전용 `< 1 GiB` 재사용 가능 CMA 풀 (`hi3798cv200-ct1105-sb-v7-usb2hs.dts`)**:
     - `0x28000000..0x35ffffff` (`224 MiB`, `reusable`, `linux,cma-default`): 다중 풀스크린 액티비티(`SetupWizard` + `SurfaceFlinger` + 브라우저/미디어 앱 전환) 동시 실행 시에도 그래픽 버퍼 고갈이 발생하지 않도록 `96 MiB`에서 `224 MiB`로 확장했으며, `reusable` 속성으로 평상시 일반 Linux 페이지 캐시로 자유롭게 활용됩니다. `hisi-gmac` 전용 `16 MiB` `restricted-dma-pool`(`0x37000000..0x37ffffff`)과도 완전히 분리되어 2 GiB `Mali-T720` 가속과 1Gbps 유선랜이 무충돌 공존합니다.
     - `/delete-node/ framebuffer@3e000000;` 로 기존 `simpledrm` 제거.
2. **업그레이드된 `minigbm` (`m.so`) 및 `HWC3` (`hwc3`)**:
   - `m.so`: `"hisi-vdp"` (최우선) + `"simpledrm"` 백엔드 등록, `DRM_FORMAT_NV12`/`NV21`에 `BO_USE_SCANOUT | BO_USE_HW_VIDEO_DECODER` 활성화. Companion Panfrost 모드에서도 모든 Gralloc 버퍼를 `hisi-vdp` CMA 풀에서 할당하여 VDP 스캔아웃과 Mali-T720 PRIME 임포트가 동시에 무복사로 동작.
   - `hwc3`: `1..3` 플레인 멀티플레인 `drmModeAddFB2` 임포트(동일 GEM 핸들 중복 `GEM_CLOSE` 방지), DMA-BUF `st_ino` 기반 24슬롯 프레임버퍼 캐시(매 프레임 `AddFB2`/`RmFB` 오버헤드 제거), 최하단 `NV12`/`NV21` 비디오 레이어 `Composition::DEVICE` 하드웨어 `V0` 언더레이 자동 오프로드(`persist.ct1105.vdp.overlay` 프로퍼티로 실시간 토글 가능).

---

## 2. 안전성 및 호환성 원칙 준수

- **내장 플래시 쓰기 `0 B`**: SPI NOR, eMMC, OTP 어디에도 단 1바이트도 기록하지 않으며 외장 USB 스틱만으로 구동됩니다.
- **내장 스피커 앰프(`0x3e`) 자동 언뮤트 금지 유지**: 부팅 스크립트(`display_v7_prepare.sh`)와 오디오 HAL 어디에서도 `0x3e`를 언뮤트하지 않습니다.
- **듀얼 부트 이미지 모두 `32 MiB` SelfBoot 한도 이내**:
  - 기본 `recovery.img`: Native VDP KMS + ANGLE + Codec2 V1 + `v6` 전체 기능
  - 보조 `recovery-panfrost.img`: Native VDP KMS + Mali-T720 Panfrost (Mesa3D 25.3) + Codec2 V1 + `v6` 전체 기능
- 기존 `v3`~`v6` 후보 디렉터리 전체 보존 완료.

---

## 3. 실기기 부팅 후 확인 명령어 (ADB / 콘솔)

```sh
# 1. 네이티브 Hi3798CV200 VDP KMS 드라이버 및 V0/G0 플레인 확인
cat /sys/class/drm/card*/device/uevent
dmesg | grep -E "hisi-vdp|ct1105-display|ct1105-media"

# 2. 전용 4코어 Direct-NV12 Codec2 V1 서비스 및 디코더 등록 확인
dumpsys media.player | grep -E "c2\.ct1105\.(avc|hevc|vp9|av1)\.decoder"

# 3. 비디오 재생 중 VDP V0 하드웨어 언더레이(DEVICE 합성) 동작 확인
dumpsys SurfaceFlinger | grep -A 12 "Composition"
```
