# KAON CT110X 시리즈 파티션 구조 · 순정 입력 추출 · 타 모델 확장 가이드

**USB v1.1.7 적용 범위**　[설치 매뉴얼](USB_INSTALL_KO.md)의 CT1105-SB·CT1105-LW와 구형 KT의 CT1105 단독 표기만 지원합니다. 아래 펌웨어 내부 이름 구분만으로 기판 호환성을 판정하지 않습니다.

이 문서는 Kaonmedia KT 기가지니 **CT110X (`HiSilicon Hi3798CV200`)** 6개 기종(`CT1100`, `CT1101`, `CT1102`, `CT1105`, `CT1105_SB`, `CT1105_LW`)의 공통 플래시 레이아웃, 듀얼 슬롯(`bootid`) 구조, 그리고 본인 소유 기기 백업으로부터 Live-USB 조립에 필요한 읽기 전용 입력(`fastboot.bin`, `bl31.bin`, 블루투스 펌웨어)을 추출하는 방법을 정리합니다.

---

## 1. CT110X 시리즈 하드웨어 비교

| 모델 | 코드네임 | eMMC | 디스플레이 / 비디오 출력 | 순정 `baseparam` / `logo` 계보 | Live-USB 포팅 호환성 |
|---|---|---:|---|---|---|
| `CT1100` | `G-BOX` | 8 GB | 거치형 HDMI 출력 | `CT1100/1101/1102` 공통 HDMI `baseparam` | 동일 `Hi3798CV200` + `SPI NOR` 부트 체인 |
| `CT1101` | `CT1101` | 16 GB | 거치형 HDMI 출력 | `CT1100/1101/1102` 공통 HDMI `baseparam` | 동일 `Hi3798CV200` + `SPI NOR` 부트 체인 |
| `CT1102` | `CT1102` | 8 GB | 거치형 HDMI 출력 | `CT1100/1101/1102` 공통 HDMI `baseparam` | 동일 `Hi3798CV200` + `SPI NOR` 부트 체인 |
| `CT1105` | `CT1105` | 8 GB | 11.6" 내장 패널 테이블TV (비터치) | `CT1105/CT1105_SB` 공통 `logo` (`baseparam` 분리) | v1.1.7부터 구형 KT 소프트웨어의 `CT1105` 표시를 공통 USB에서 허용. 실물 검증 전 |
| `CT1105_SB` | `CT1105_SB` | 8 GB | 11.6" `1920x1080@60Hz` 내장 패널 (비터치) | `CT1105_SB` 전용 `baseparam` | 개발기 기준 모델. v1.1.7 통합 설치는 미검증 |
| `CT1105_LW` | `CT1105_LW` | 8 GB | SB와 같은 패널, 외장 색상 차이 | SB와 공통 커널 | v1.1.5부터 공통 USB 지원, LW 실물 미검증 |

[USB 설치 v1.1.7](TV_UPDATE_1.1.7_KO.md#모델-확인-방식)은 SB·LW·구형 KT의 CT1105에 [공통 제품 빌드](../hardware/lineage-port/targets/android-16-tv/supported-models.json)를 사용합니다. 설치한 뒤에는 p15 안에 [논리 영역 6개](../hardware/usb-installer/roles/README.md)를 두고 p19는 사용자 영역으로 사용합니다. 아래 순정 슬롯 번호와 설치 USB 부팅 후의 파티션 번호는 다릅니다. 수동으로 파티션을 지정하지 마세요.

---

## 2. 듀얼 슬롯(`bootid=1` vs `bootid=2`) 및 파티션 매핑 주의점

CT110X 전 기종은 `SPI NOR`(`hi_sfc`, `4 MiB`)에서 1차 부팅하며(`emmc_boot0`/`emmc_boot1`은 비어 있음), eMMC 사용자 영역에 2개의 OS 슬롯을 둡니다:

- **슬롯 1 (`bootid=1`)**: `mmcblk0p15` (`kernel`, `40 MiB`) + `mmcblk0p16` (`system`, `800 MiB`)
- **슬롯 2 (`bootid=2`)**: `mmcblk0p18` (`reserved2`, `40 MiB`) + `mmcblk0p19` (`reserved3`, `800 MiB`)

OTA 업데이트를 거친 단말(예: `CT1105_SB` `1.0.2430`)은 `SPI NOR` 오프셋 `0x100000`/`0x200000` 환경변수가 **`bootid=2`** 를 가리키므로, 최신 순정 커널(`BL31` 포함)과 순정 `/system`은 `reserved2.img`(`mmcblk0p18`) 및 `reserved3.img`(`mmcblk0p19`)에 위치합니다.

---

## 3. 순정 백업에서 Live-USB 입력 파일 자동 추출 (`extract_stock_inputs.py`)

저장소에 제조사 바이너리를 포함하지 않는 대신, 본인 기기의 읽기 전용 백업(또는 압축 해제한 순정 덤프 폴더)에서 필요한 입력만 안전하게 추출하는 도구를 제공합니다:

```bash
python3 hardware/lineage-port/targets/android-16-tv/host/extract_stock_inputs.py \
  --stock-dir /path/to/unpacked-stock-dump \
  --out-dir /path/to/extracted-inputs
```

추출 및 자동 검증 항목:
1. `fastboot.bin` — `spi_flash_4MiB.img` 선두 `fastboot` 파티션에서 추출 (`ADVCA` 헤더 및 `bootid` 자동 판별; `CT1105_SB` `1.0.2430` 기준 `300,032 B`, SHA-256 일치 여부 기록)
2. `bl31.bin` — 활성 슬롯 커널 파티션(`reserved2.img` 또는 `kernel.img`) 내부 ATF FIP ToC에서 `UUID_BL31` 엔트리 추출 (`36,904 B`)
3. `firmware/qca/{rampatch_usb_00000302.bin, nvm_usb_00000302.bin}` — 활성 `/system` 이미지의 `/lib/firmware/{btfw32.tlv, btnv32.bin}` 읽기 전용 추출 및 Rome 3.2 헤더(`0x00000302`) 검증 (`debugfs` 설치 시 자동 수행)
