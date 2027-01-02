# `v5` 통합 기술 문서: 내장 `QCA6174A` PCIe Wi-Fi + `I2C0..4` CRG 수정 + `Mali-T720` (`Panfrost`) GPU

> **보존용 기록**　이 문서는 초기 Live-USB에 Wi-Fi·I2C·GPU를 통합한 v5의 개발 기록입니다. 현재 버전은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)이고 설치는 [USB 설치 매뉴얼](USB_INSTALL_KO.md)을 따릅니다.
>
> **지금과 다른 점**　지금은 CPU26 커널과 W6 Android 서비스를 씁니다. [W6의 재연결](../hardware/lineage-port/targets/android-16-tv/host/wifi-w6/README.md)과 [후속 개발기의 절전 복귀](WORK_IN_PROGRESS_KO.md#전원과-wi-fi)는 서로 다른 시험입니다. GPU 전압 제어와 AVS는 검증이 남았습니다. CT1105-BW의 Wi-Fi는 [별도 커널](../hardware/lineage-port/targets/android-16-tv/kernel/ct1105-bw/README.md)을 쓰며 실기에서 확인하지 않았습니다.
>
> [버전별 기록](README.md#이전-버전)

본 문서는 `candidate-20261130-wifi-bt-usb2hs-v5`에 반영된 순정 커널(`mmcblk0p18.analysis.elf`) 역공학 분석 결과 및 커널·Android 16 AIDL 통합 내역을 정리합니다.

---

## 1. 메인라인 `crg-hi3798cv200.c` `I2C0..4` 클럭 비트 오프셋 버그 및 `CRG27` 소프트 리셋 원인 규명

### 1.1 실기 증상 (`bootopt-v3`)
- `/dev/i2c-3`(`0xf8b13000`, 순정 채널 3: 사운드바 앰프 `0x3e`, 디지털 리시버 `0x10`, RTD2313E 스케일러 `0x37`)에서 읽기 전용 트랜잭션 수행 시:
  - `hix5hd2-i2c f8b13000.i2c: tx timeout=250`
  - `/proc/interrupts`의 `GIC-0 73 Level f8b13000.i2c` 인터럽트 카운트 **`0`회**

### 1.2 순정 `HI_DRV_I2C_Init` (`@0xa06a72d8`) & `I2C_EnableClock` (`@0xa06a71f0`) 디스어셈블리 대조
- 순정 물리 주소 테이블(`@0xa0c44bbc`) 및 IRQ 테이블(`@0xa0c44be0`)은 메인라인 DTB와 1:1 일치:
  - `ch[0..4]` = `0xf8b10000` .. `0xf8b14000`, GIC IRQ = `70..74` (`SPI 38..42`)
- **결정적 원인 2가지 (`PERI_CRG27` = `0xf8a2206c`)**:
  1. **메인라인 Linux `drivers/clk/hisilicon/crg-hi3798cv200.c`의 +4비트 오프셋 오타**:
     - 순정 `I2C_EnableClock`은 `(CRG27 & 0xffdddddd) | 0x00111111`을 기록하여 `I2C0..4` 클럭 게이트로 비트 `0, 4, 8, 12, 16`을 사용합니다.
     - 반면 업스트림 `crg-hi3798cv200.c`는 `HISTB_I2C0_CLK..HISTB_I2C4_CLK`를 비트 `4, 8, 12, 16, 20`으로 4비트 밀려서 정의하고 있어, `i2c2`가 런타임 서스펜드될 때 비트 `12`(`i2c3`의 실제 클럭!)를 꺼버렸습니다.
  2. **`CRG27` 소프트 리셋 비트(`1, 5, 9, 13, 17` = `0x00222222`) 미해제**:
     - Fastboot는 I2C를 사용하지 않으므로 전원 인가 직후 `CRG27`의 소프트 리셋 비트들이 `1`(리셋 유지) 상태이며, 메인라인 `i2c-hix5hd2.c`에는 `reset_control_deassert` 호출이 없습니다.

### 1.3 `v5` 해결책 및 안전 지향 `ct1105_amp_ctl`
- `build_ct1105_wifi_bt_usb2hs_kernel.sh`에서 `crg-hi3798cv200.c`의 `HISTB_I2C0..4_CLK` 게이트를 `0, 4, 8, 12, 16`으로 정정하고, `hisi_ct1105_usb_init.c`의 `ct1105_init_i2c_clocks()`에서 `(CRG27 & 0xffdddddd) | 0x00111111`로 소프트 리셋을 해제합니다.
- **오디오 안전 수칙 준수(`ct1105_amp_ctl`)**:
  - 부팅 시 자동 앰프 초기화/언뮤트는 절대 수행하지 않습니다.
  - 검증된 상태 머신(`experimental-aiao-amp/amp_core.c`)을 그대로 링크한 수동 진단 도구 `/data/local/tmp/ct1105_amp_ctl`을 포함하며, `probe-rx`(리시버 상태 1바이트 읽기), `prepare-muted --profile {analog|digital}`(항상 `0x0e=0x0f` 소프트 뮤트로 종료), `off`(전원 차단 시퀀스)만 제공하고 언뮤트 명령은 의도적으로 배제되어 있습니다.

---

## 2. 내장 `QCA6174A` PCIe Wi-Fi (`ath10k_pci`) + Android 16 Wi-Fi AIDL 스택

### 2.1 PCIe 링크 미수립(`Phy link never came up`) 및 인바운드 DMA 윈도우 해결
1. **PCIe CEM 스펙 순서 보장 (`hiclk_enable_pcie` `@0xa053ac80..0xa053b108`)**:
   - `COMBPHY1`(`0xf8a20858`) `100 MHz` 기준 클럭 출력(`COMBPHY_CLKREF_OUT_OEN = BIT(0)`)을 **먼저 활성화**한 뒤, 무선 모듈 전원 레일(`GPIO6_4`, `GPIO7_3`, `GPIO7_0`, `GPIO3_0`) 인가 및 `PERST#`(`GPIO3_4`: `0 -> 1`) 펄스, `nano_register_write`(`0x01=0x08`, `0x0c=0x09`, `0x1a=0x04`)를 순서대로 수행합니다.
2. **비공개 Hi3798CV200 PCIe 인바운드 DDR AXI 윈도우 설정 (`hipcie_pltm_probe` `@0xa1063b68..0xa1063ba0`)**:
   - 메인라인 `pcie-histb.c`에 매크로만 정의되고 호출되지 않던 `PCIE_SYS_CTRL15`(`0x3c`), `PCIE_SYS_CTRL16`(`0x40`), `PCIE_SYS_CTRL17`(`0x44`)에 순정과 동일하게 `0x80000000`, `0x80000000`, `0x00000011`을 기록하여 `QCA6174A` Copy Engine DMA 및 MSI가 전체 2 GiB DDR에 정상 도달하도록 패치했습니다.
3. **펌웨어 리프로브 (`display_wifi_prepare.sh`)**:
   - `/data/local/tmp/firmware/ath10k/QCA6174/hw3.0/`에 업스트림 `firmware-6.bin`·`board-2.bin` 및 단말 고유 RF 보정 데이터 `board.bin`(순정 `fakeboar.bin`, `8,124 B`)을 배치하고, `post-fs-data`에서 `firmware_class.path` 설정 직후 `0000:01:*` 엔드포인트를 자동 리프로브하여 `wlan0`을 등록합니다.

### 2.2 Android 16 (`target-level="202504"`) 동결 AIDL 호환성 검증
- `com.android.wifi.capex` 내 `service-wifi.jar` 및 `compatibility_matrix.202504.xml` 대조 결과:
  - `android.hardware.wifi.IWifi/default`: **V3** (`hash = 3b3e31a62743eb034a5332d3bea9839eef301be1`)
  - `android.hardware.wifi.supplicant.ISupplicant/default`: **V4** (`hash = b6b6f91847316363ec67aa204f584aa141692277`)
- 두 데몬(`android.hardware.wifi-service`, `wpa_supplicant`) 및 `wpa_cli`를 정확한 동결 해시(V3/V4)와 Android 16 Keystore2(V5)/KeyMint(V4) NDK 바인딩으로 빌드하고, EROFS의 미사용 레거시 HIDL 인라인 슬롯(`cas@1.2`, `configstore@1.1`)에 VINTF 매니페스트 및 `init` 서비스를 무결성 패치(`fsck.erofs --extract` `0`)했습니다.

---

## 3. 컴패니언 `Mali-T720 MP2` (`Panfrost`) GPU 하드웨어 가속 (`recovery-panfrost.img`)

- 순정 `hiclk_enable_gpu`(`@0xa053a740`) 및 `hiclk_set_rate_gpu`(`@0xa053a5f8`) 분석을 통해, DTB에서 `gpu@9200000`(`arm,mali-t720`)이 `status = "okay"`일 때에만 `hisi_ct1105_usb_init.c`가 다음 시퀀스를 수행합니다:
  1. `CRG53`(`0xf8a220d4`): 클럭 게이트(`bit 0`) 활성화 및 소프트 리셋(`bit 4`) 펄스 해제
  2. `CRG73_GPU_LP`(`0xf8a22124`): `400 MHz` 먹스(`0x1`) 선택 및 스트로브(`0x200 -> 0x600`), `CRG85`(`0xf8a22154`) `[7:5]` 스위치 완료 폴링
- 하나의 Live-USB(`p1-fat32-root/`) 안에 기본 `recovery.img`(`simpledrm`)와 `recovery-panfrost.img`(`simpledrm` `card0` + `panfrost` `card1`/`renderD128`)가 함께 수록되어 재플래싱 없이 런처 옵션(`--image recovery-panfrost.img --payload-manifest LAUNCH_MANIFEST_PANFROST.json`)만으로 전환 부팅할 수 있습니다.
