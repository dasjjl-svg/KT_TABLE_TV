# `v6` 통합 아키텍처: `Mesa3D Panfrost` GPU · 통합 `Audio/BT/USB` HAL · IR 리모컨/USB 입력 · `RTD2313E` 백라이트 · `Hi3798CV200` 온도/DVFS

> **보존용 기록**　이 문서는 초기 Live-USB에 GPU·소리·입력·밝기·온도 제어를 통합한 v6의 개발 기록입니다. 현재 버전은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)이고 설치는 [USB 설치 매뉴얼](USB_INSTALL_KO.md)을 따릅니다.
>
> **지금과 다른 점**　지금 쓰는 [CPU26](../hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/README.md)은 전압 쓰기를 잠그고 보호 조건 충족 시 600~1,596 MHz와 10 ms를 적용합니다. [13분 측정](port-status/benchmarks.md#cpu26-자동-클럭과-온도)과 [실물 버튼·표시등](WORK_IN_PROGRESS_KO.md#본체-버튼과-표시등)을 별도로 확인하세요. 내장 스피커의 음량·QBS를 확인했으며 HDMI 소리, 전면 조명과 마이크는 남았습니다.
>
> [버전별 기록](README.md#이전-버전)

본 문서는 **KT 기가지니 테이블 TV (`Kaonmedia CT1105-SB`, `HiSilicon Hi3798CV200`)** 의 LineageOS 23.2 (Android 16 TV) 무플래싱(`0 B` 내장 플래시 쓰기) Live-USB 포팅에서 **`2-1` ~ `2-5` 차세대 하드웨어/유저스페이스 통합(`candidate-20261130-full-v6`)** 의 역공학 근거, 설계 및 오프라인 검증 결과를 기술합니다.

---

## 1. 요약 (`2-1` ~ `2-5` 달성 항목)

| 항목 | 구성요소 | 핵심 구현 내용 |
| --- | --- | --- |
| **`2-1` 유저스페이스 GPU 가속** | ARM32 `Mesa3D 25.3` `Panfrost` (`Mali-T720 MP3`, `shader_present=0x7`, Midgard `PAN_ARCH=4`) + `hisilicon,hi3798cv200-gpu-clk` | 순정 `hiclk_enable_gpu`/`hiclk_set_rate_gpu` 역공학 기반 `PERI_CRG53`(`0xf8a220d4`) 게이트/리셋 + `PERI_CRG73`(`0xf8a22124`) `200~500 MHz` 정격전압 클럭 프로바이더 연결, `/soc@f0000000` 1 GiB `dma-ranges` 제한 해제로 2 GiB DDR4 전역 1:1 IOMMU 페이지 테이블 매핑, `libEGL_mesa.so` · `libGLESv1_CM_mesa.so` · `libGLESv2_mesa.so` · `libgallium_dri.so` 직접 `cros_gralloc_handle`(`0xABCDDCBA`) DMA-BUF 임포트, `/dev/dri/renderD128` 유무에 따라 `Panfrost` ↔ `ANGLE + Pastel` 자동 전환(`overlay_ro_allns.c`) |
| **`2-2` 통합 오디오 & 블루투스 오디오 HAL** | ARM32 `android.hardware.audio.service-aidl` | 단일 데몬 내 `Audio Core V4 ABI`(`current` C++ vtable `createMmapBuffer` 정합 + frozen V3 Binder 신원 `IConfig/default`, `IModule/{default,usb,bluetooth,r_submix}`) + `Bluetooth Audio V5`(`IBluetoothAudioProviderFactory/default`) 통합 및 APEX `vendor.audio-effect-hal-aidl` 존재 시 `IFactory/default` 자동 위임(중복 등록 제거), `ct1105-display`에서 `/apex/com.android.hardware.{audio,wifi}/bin/hw/*` 읽기 전용 `bind_ro` 적용으로 `init` 서비스 중복 정의 `0`건 달성 (**내장 스피커 앰프 `0x3e` 자동 언뮤트 절대 미수행**) |
| **`2-3` KT IR 리모컨 & 외장 USB HID 입력** | `rc-kt-ct1105.c` 62키 `.kl` 키레이아웃 + 외장 USB HID 드라이버 | `CT1105-SB`는 11.6" 비터치 패널 기기이므로 주 입력 수단인 순정 KT IR 리모컨 62개 전 키를 매핑한 `Vendor_0001_Product_0001_Version_0100.kl` 자동 배치, 순정 `rtk_ctl` 초기화 시퀀스(`VCP 0xE0` `tsppower 1`) 재현 및 외장 USB 마우스·키보드·입력기기용 표준 HID 드라이버 내장(`=y`) |
| **`2-4` 패널 백라이트 & 절전(`ILights` V2)** | `ct1105_rtk_ctl` + `android.hardware.light-service.ct1105` | Realtek `RTD2313E` 스케일러 DDC/CI 프로토콜(`/dev/i2c-3`, 7비트 `0x37`, `VCP 0x10/0xE0/0xE1`) 클린룸 재구현, 깨어있는 상태에서 최소 듀티(`PWM >= 34`, `>= 1%`) 보장으로 슬라이더 최저점 블랙아웃 원천 방지 |
| **`2-5` SoC 온도 센서 · CPUFreq DVFS · 내장 1Gbps 유선랜 & USB 유선랜** | `hisi_ct1105_pm_thermal.c` + `hix5hd2_gmac.c`/`realtek.c` + DT `eth_dma_pool` + `USB_NET` | `PMC`(`0xf8a23028`/`0x30..0x3c` + `SC_GEN27` 트림) 온도 센서 + `PERI_CRG18`(`0xf8a22048`) 무글리치 클럭 먹스 DVFS(`400/600/800/1200 MHz` + 부트 APLL) + 내장 기가비트 유선랜(`eth0`, `RTL8211E` 하드웨어 RGMII 지연 핀 보존 + 순정 `higmac_set_macif` 리셋 순서 + `< 1 GiB` `16 MiB` `restricted-dma-pool` `[0x37000000..0x37ffffff]` 및 `DMA_BIT_MASK(30)`로 2 GiB `Mali-T720`과 무충돌 동시 구동) + USB 유선랜(`=y`) 내장 (`recovery.img <= 32 MiB` 유지) |

---

## 2. 세부 기술 설계

### 2-1. `Mesa3D 25.3 Panfrost` (`Mali-T720 MP3`, `shader_present=0x7`) + `ANGLE` 이중 안전 폴백

1. **SPHAL 네임스페이스 호환 인메모리 Gralloc 브리지 (`u_gralloc_cros_api.c`) 및 2 GiB DDR4 IOMMU 1:1 매핑**:
   - 업스트림 `hi3798cv200.dtsi`의 `/soc@f0000000` 노드에 설정된 1 GiB 레퍼런스 보드용 `dma-ranges = <0x0 0x0 0x0 0x40000000>` 제한을 해제(`/delete-property/ dma-ranges;`)하여, 2 GiB DDR4(`0x0..0x7befffff`) 전역에서 SWIOTLB 바운스 없이 `io-pgtable-arm` 1:1 물리==DMA 페이지 테이블 할당이 이루어지도록 수정했습니다(실기 `SurfaceFlinger`: `GLES: Mesa, Mali-T720 (Panfrost), OpenGL ES 2.0 Mesa 25.3.0-devel`, `shader_present=0x7` 확인 완료).
   - Android 16의 `sphal` 링커 네임스페이스에서 `/vendor/lib/egl/libEGL_mesa.so`는 시스템 전용 `libui.so`나 레거시 `gralloc0` 모듈을 로드할 수 없습니다.
   - 본 프로젝트에서 바인드 마운트하는 `libminigbm_gralloc.so`(`m.so`)의 `cros_gralloc_handle`(`magic = 0xABCDDCBA`) 메모리 레이아웃에서 `fds[]`, `strides[]`, `offsets[]`, `format`, `format_modifier`를 직접 읽어 DMA-BUF를 임포트하도록 `u_gralloc_cros_api.c`를 패치하여 외부 비공개 심볼 의존성 `0개`(순수 LL-NDK + `/vendor/lib` 내장 `libdrm.so`/`libc++.so`/`libcutils.so`)를 달성했습니다.
2. **다중 마운트 네임스페이스 읽기 전용 `overlayfs` (`overlay_ro_allns.c`)**:
   - `display_v6_prepare.sh` 실행 시 `/dev/dri/renderD128`(`panfrost`) 디바이스 노드가 존재하면(`recovery-panfrost.img` 부팅 시), `lowerdir=/data/local/tmp/mesa_vendor_lib:/system/vendor/lib` 구성의 읽기 전용(`MS_RDONLY`) `overlayfs`를 `/system/vendor/lib` 위에 마운트하고 모든 `/proc/*/ns/mnt` 피어 네임스페이스에서 `ST_RDONLY == 1`을 검증한 뒤 `persist.graphics.egl=mesa`를 설정합니다.
   - 기본 `recovery.img`(GPU 비활성 `simpledrm` 모드)로 부팅하거나 오버레이 마운트 실패 시 즉시 `persist.graphics.egl=angle` + `bind_ro` 경로로 자동 폴백하여 화면 출력 실패 가능성을 차단했습니다.

### 2-2. Android 16 통합 오디오 HAL (`Core V4 ABI / frozen V3 identity` + `Effect V3` + `Bluetooth Audio V5`)

- Android 16 `libaudiohal@aidl.so`(`FactoryHal.cpp`)는 VINTF 매니페스트에 `android.hardware.audio.core.IModule/default`와 `android.hardware.audio.effect.IFactory/default`가 **동시에** 선언되어 있어야 AIDL 오디오 경로를 활성화합니다.
- 시스템 이미지의 `android.hardware.audio.core-V4-ndk.so`는 `RELEASE_AIDL_USE_UNFROZEN=false` 규칙에 따라 `current`(`V4`, `IStreamCommon::createMmapBuffer` 포함) C++ vtable 레이아웃과 frozen `V3`(`version=3`, `hash = eb5f1f5af402830af56b50eb66bdd60fd8cc774e`) Binder 신원으로 빌드되어 있으므로, `build_ct1105_v6_hals.sh`에서도 `aidl_api/android.hardware.audio.core/current`에 `-v 4 --hash=notfrozen --previous_api_dir=.../3`을 적용해 20개 전 vtable 크기를 `android.hardware.audio.core-V4-ndk.so`와 바이트 단위로 일치시켰습니다.
- `ct1105_audio_main.cpp`는 단일 프로세스 내에서:
  1. `IBluetoothAudioProviderFactory/default` (`V5`, `hash = 3ac4a1539dc76abf25f2ade699ee17ba036d7729`) — 인메모리 `BluetoothAudioSession` FMQ를 `ModuleBluetooth`와 직접 공유하여 A2DP 소프트웨어 코덱(`SBC`, `AAC`, `LDAC`, `aptX`) 및 BLE Audio 입출력 지원
  2. `IFactory/default` (`Audio Effect V3`, `hash = bfeb16c941085370dc6b68bcd7aec2dbb9435f49`) — 경량 무효과 팩토리 구현
  3. `IConfig/default` 및 `IModule/{default,usb,bluetooth,r_submix}` (`Audio Core V4 ABI / frozen V3`, `hash = eb5f1f5af402830af56b50eb66bdd60fd8cc774e`) — `Card 0, Device 0`(`snd_ct1105_aiao`) 프라이머리 출력 및 `CONFIG_SND_USB_AUDIO=y` 기반 USB DAC/헤드셋/마이크 자동 라우팅(`audio_policy_configuration_v6.xml`)
- **스피커 안전 불변식**: 부팅 스크립트, 오디오 HAL, 백라이트 HAL 어느 곳에서도 `/dev/i2c-3` `0x3e` 내장 스피커 앰프를 언뮤트하지 않습니다.

### 2-3 & 2-4. `RTD2313E` DDC/CI 역공학 (백라이트 · 순정 초기화 제어) 및 KT IR 키레이아웃

1. **순정 `rtk_ctl` 및 `lights.default.so` 역공학 결과**:
   - CT1105-SB의 11.6" FHD(1920×1080) 비터치 IPS 패널 보드에 탑재된 Realtek `RTD2313E` 스케일러는 `/dev/i2c-3`의 7비트 주소 `0x37`(8비트 쓰기 `0x6E`)에서 DDC/CI `Set VCP` 7바이트 패킷을 수신합니다:
     `[0x51, 0x84, 0x03, opcode, val_hi, val_lo, checksum]` (`checksum = 0x87 ^ opcode ^ val_hi ^ val_lo`)
   - 주요 VCP 명령:
     - `0x10` (`backlight`): `0..255` (`0..33` = `0%` 소등, `34` = `1%` 최소 점등, `185` = 순정 기본 최대값 `Default Max`, `255` = `100%`)
     - `0xE0` (`tsppower`): `RTD2313E` 범용 펌웨어의 보조 전원 레지스터(`CT1105-SB` 본체 액정은 물리 터치 디지타이저가 없는 **11.6" 비터치 패널**이나, 순정 부팅 시퀀스와의 호환성을 위해 `1` 인가 유지)
     - `0xE1` (`lcdpower`): `0` = LCD 스케일러 절전, **`1` = LCD 스케일러 켜짐**
2. **입출력 구성 및 외장 USB HID 지원 (`2-3`)**:
   - `CT1105-SB` 내장 11.6" 패널은 터치 미지원(비터치)이므로 모든 UI 조작은 순정 KT 적외선(IR) 리모컨(및 후면 USB에 연결한 마우스·키보드·블루투스 입력기기)으로 수행합니다.
   - `v6`에서는 부팅 초기(`display_v6_prepare.sh`)에 순정 초기화 순서와 동일하게 `ct1105_rtk_ctl --nonfatal lcdpower 1`, `tsppower 1`, `backlight 185`를 실행하고, 후면 USB 포트에 외장 마우스·키보드·외장 USB HID 입력기기를 연결할 수 있도록 `CONFIG_HID_MULTITOUCH=y` 등 표준 USB HID 드라이버를 내장했습니다.
3. **KT 기가지니 IR 리모컨 키레이아웃 (`2-3`)**:
   - Android 16 기본 `Generic.kl`에 누락된 `KEY_OK(352) -> DPAD_CENTER`, `KEY_EXIT(174) -> BACK`, `KEY_HOME(102) -> HOME`, `KEY_HANGEUL(122) -> LANGUAGE_SWITCH`, `KEY_EPG(365) -> GUIDE` 등 `rc-kt-ct1105.c`의 62개 전 키를 매핑한 `Vendor_0001_Product_0001_Version_0100.kl`을 `InputDevice`가 기본 탐색하는 `/data/system/devices/keylayout/`에 설치합니다.
4. **Android 16 `ILights` V2 HAL (`2-4`)**:
   - `ct1105_light_service.cpp`는 Android 밝기 `1..255`를 항상 `PWM 34..max`(`max` 기본 `185`, `persist.ct1105.backlight.max`로 조정 가능)로 선형 매핑하여 사용자가 밝기 슬라이더를 끝까지 낮춰도 화면이 완전히 꺼지지 않도록 보호하며, Android 절전(`lum == 0`) 시에만 소등 후 기상(`0 -> >0`) 시 `lcdpower 1` + `tsppower 1`을 자동 복구합니다.

### 2-5. `Hi3798CV200` PMC 온도 센서 · 무글리치 CPUFreq DVFS · 내장 USB 유선랜

1. **PMC 온도 센서 (`hisilicon,hi3798cv200-tsensor`)**:
   - 순정 커널 `mpu_get_temperature` 역공학 수식을 그대로 구현하여 `PMC + 0x28`(`0xf8a23028`)에 `0x72` 설정 후 `PMC + 0x30..0x3c`의 8개 10비트 ADC 샘플 평균값과 `SC_GEN27`(`0xf80000ec`) 팩토리 보정 오프셋으로 밀리섭씨(`m°C`) 온도를 산출합니다.
   - 샘플 평균이 `0`(미초기화/클럭 차단)이거나 `0x3ff`(포화 오류)인 경우 가짜 정상 온도를 반환하지 않고 즉시 `-EIO`를 반환하여 센서 오류를 정확히 보고합니다.
2. **전압 고정형 무글리치 CPUFreq DVFS (`hisilicon,hi3798cv200-cpufreq`)**:
   - 부트로더가 설정한 안전한 CPU 코어 PWM 전압(`vdd-cpu`)은 일절 건드리지 않고(저전압 브라운아웃 원천 차단), `PERI_CRG18`(`0xf8a22048`) 글리치리스 클럭 먹스(`400 / 600 / 800 / 1200 MHz` + 부트 APLL 최고 클럭)만 전환하여 유휴 발열을 낮추고 `95°C`(passive) / `105°C`(cooling) / `120°C`(critical) 열 제어를 수행합니다.
3. **USB 기가비트/고속 유선랜 드라이버 내장 (`=y`)**:
   - `CONFIG_USB_RTL8152=y`, `CONFIG_USB_NET_AX88179_178A=y`, `CONFIG_USB_NET_CDCETHER=y`, `CONFIG_USB_NET_CDC_NCM=y`, `CONFIG_USB_NET_RNDIS_HOST=y`, `CONFIG_USB_NET_SMSC95XX=y`를 커널에 내장하면서도 최종 `Image` 크기를 `31,148,544 B`(SelfBoot `32 MiB` 한도 대비 약 `836 KiB` 여유)로 유지했습니다.
