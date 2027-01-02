# KAON CT110X 시리즈 파티션 구조 · 순정 입력 추출 · 타 모델 확장 가이드

KT 기가지니 CT110X(`HiSilicon Hi3798CV200`, Kaonmedia 제조)의 저장소 배치와 부팅 방식을 정리한 개발용 문서입니다. 설치하거나 순정으로 되돌리려는 분은 [USB 설치 매뉴얼](USB_INSTALL_KO.md)과 [순정 백업과 복원](STOCK_RESTORE_KO.md)을 보세요.

**USB v1.1.8 적용 범위**　[설치 매뉴얼의 기종별 차이](USB_INSTALL_KO.md#기종별-차이)를 따릅니다. CT1105-SB를 지원하고 CT1105-BW를 실험적으로 지원합니다. CT1105-LW와 접미사 없는 CT1105는 확인 중입니다. 아래 펌웨어 내부 이름 구분만으로 기판 호환성을 판정하지 않습니다.

> **아래 표를 보고 파티션을 직접 쓰지 마세요.** 순정과 설치한 뒤의 파티션 번호가 다르고, 순정에서는 쓰는 슬롯에 따라 이름까지 바뀝니다. 같은 번호가 전혀 다른 자리를 가리킬 수 있습니다.

| 알고 싶은 것 | 볼 곳 |
| --- | --- |
| 기종마다 다른 점 | [1장](#1-ct110x-시리즈-하드웨어-비교) · [7장 BW](#7-ct1105-bw가-다른-점) |
| 순정 저장소의 배치와 두 슬롯 | [2장](#2-순정-저장소-배치) · [3장](#3-두-슬롯과-바뀌는-이름) |
| ③과 순정 복원이 부팅 설정을 바꾸는 방법 | [4장](#4-부팅-설정-자리-두-곳과-misc-명령) |
| LineageOS를 설치한 뒤의 배치 | [5장](#5-설치한-뒤의-배치) |
| `ct1105-stock-…` 폴더에 든 것 | [6장](#6-순정-백업-폴더) |
| 과거 Live-USB의 입력 파일 추출 | [8장](#8-순정-덤프에서-live-usb-입력-파일-추출-extract_stock_inputspy) |
| 다른 기종을 추가할 때 | [9장](#9-다른-기종을-추가할-때-확인할-값) |

---

## 1. CT110X 시리즈 하드웨어 비교

마지막 줄의 CT1105-BW는 실물 없이 [공개된 자료](https://github.com/nabi-chan/kt-tv-table)를 참고해 적었습니다. v1.1.8 USB가 지원하는 것은 이름이 `CT1105`로 시작하는 기종뿐입니다. CT1100·CT1101·CT1102는 지원하지 않습니다.

| 모델 | 코드네임 | eMMC | 디스플레이 / 비디오 출력 | 순정 `baseparam` / `logo` 계보 | Live-USB 포팅 호환성 |
|---|---|---:|---|---|---|
| `CT1100` | `G-BOX` | 8 GB | 거치형 HDMI 출력 | `CT1100/1101/1102` 공통 HDMI `baseparam` | 동일 `Hi3798CV200` + `SPI NOR` 부트 체인 |
| `CT1101` | `CT1101` | 16 GB | 거치형 HDMI 출력 | `CT1100/1101/1102` 공통 HDMI `baseparam` | 동일 `Hi3798CV200` + `SPI NOR` 부트 체인 |
| `CT1102` | `CT1102` | 8 GB | 거치형 HDMI 출력 | `CT1100/1101/1102` 공통 HDMI `baseparam` | 동일 `Hi3798CV200` + `SPI NOR` 부트 체인 |
| `CT1105` | `CT1105` | 8 GB | 11.6" 내장 패널 테이블TV (비터치) | `CT1105/CT1105_SB` 공통 `logo` (`baseparam` 분리) | v1.1.7부터 구형 KT 소프트웨어의 `CT1105` 표시를 공통 USB에서 허용. v1.1.8에서 2020-09-14 KT 라이브러리를 추가로 인식. **확인 중:** 제보된 한 대의 부트로더가 SB·BW와 달라 ③이 멈춤([이슈 #6](https://github.com/dasjjl-svg/KT_TABLE_TV/issues/6)) |
| `CT1105_SB` | `CT1105_SB` | 8 GB | 11.6" `1920x1080@60Hz` 내장 패널 (비터치) | `CT1105_SB` 전용 `baseparam` | 개발기 기준 모델. v1.1.8 통합 설치는 미검증 |
| `CT1105_LW` | `CT1105_LW` | 미확인 | 미확인 | 미확인 | **확인 중.** SB와 외장 색상만 다르다는 이전 설명은 확인한 근거가 없어 지웠습니다 |
| `CT1105-BW` | 미확인 | 미확인 | 내장 패널, 터치 있음. LCD 드라이버가 SB와 다름 | 미확인 | v1.1.8부터 [별도 부트 이미지](../hardware/lineage-port/targets/android-16-tv/kernel/ct1105-bw/README.md)로 실험 지원. 실물 미검증. [다른 점](#7-ct1105-bw가-다른-점) |

`CT1105-BB`는 모델명만 인식합니다. 기판에 대해 확인한 값이 없어 표에 넣지 않았습니다.

[USB 설치 v1.1.8](TV_UPDATE_1.1.8_KO.md)은 SB와, 부트로더가 SB와 같은 LW·CT1105에 [공통 제품 빌드](../hardware/lineage-port/targets/android-16-tv/supported-models.json)를 사용합니다. 기종은 모델명이 아니라 TV에서 읽은 **부트로더 해시**로 정합니다.

---

## 2. 순정 저장소 배치

저장소는 두 개입니다. 전원을 넣으면 작은 플래시(SPI NOR)의 부트로더가 먼저 실행되고, 그 부트로더가 큰 저장소(eMMC)의 커널을 읽습니다. eMMC 안의 `emmc_boot0`·`emmc_boot1`은 비어 있고 쓰지 않습니다.

### SPI NOR (`hi_sfc`, 4 MiB)

| 위치 | 내용 |
| --- | --- |
| `0x000000`부터 1 MiB | 부트로더(fastboot). 이 프로젝트는 여기를 쓰지 않음 |
| `0x100000` | 지금 쓰는 부팅 설정 |
| `0x200000` | 서명된 부팅 설정 사본. USB 우선 설정으로 바꾼 뒤 부트로더가 서명을 확인하는 자리 |

### eMMC (22개 파티션)

순정 커널의 명령줄이 아래 배치를 정합니다. 크기 단위는 MiB입니다. 개발기의 eMMC는 7,818,182,656바이트입니다. 슬롯 1·2의 이름은 [3장](#3-두-슬롯과-바뀌는-이름)에서 설명합니다.

| 번호 | 이름 | 시작 | 크기 | 비고 |
| ---: | --- | ---: | ---: | --- |
| p1 | bootargs1 | 0 | 1 | 슬롯 1의 부팅 설정 |
| p2 | bootargs2 | 1 | 1 | 슬롯 2의 부팅 설정. **③이 앞부분을 바꿈.** SB·LW·CT1105는 128 KiB, BW는 64 KiB |
| p3 | deviceinfo | 2 | 2 | MAC 주소 등 기기 정보. 공개 금지 |
| p4 | baseparam | 4 | 8 | 화면 출력 기본값 |
| p5 | pqparam | 12 | 8 | 화질 값 |
| p6 | logo | 20 | 20 | |
| p7 | securestore | 40 | 20 | |
| p8 | fastplay | 60 | 40 | 설치한 뒤 LineageOS 커널이 들어가는 자리 |
| p9 | fastplaybak | 100 | 40 | |
| p10 | misc | 140 | 20 | 부트로더에 주는 명령. **③이 앞 64바이트를 바꿈** |
| p11 | qbboot | 160 | 1 | |
| p12 | qbdata | 161 | 300 | |
| p13 | trustedcore | 461 | 40 | BW의 순정 부팅에 필요 |
| p14 · p15 · p16 | 슬롯 1의 recovery · kernel · system | 501 · 541 · 581 | 40 · 40 · 800 | |
| p17 · p18 · p19 | 슬롯 2의 recovery · kernel · system | 1381 · 1421 · 1461 | 40 · 40 · 800 | |
| p20 | cache | 2261 | 800 | |
| p21 | tmpdata | 3061 | 32 | |
| p22 | userdata | 3093 | 나머지 | 순정 앱과 계정 |

---

## 3. 두 슬롯과 바뀌는 이름

순정 저장소에는 시스템이 들어갈 자리가 두 벌(슬롯 1·2) 있습니다. 어느 쪽으로 켜는지는 부팅 설정의 `bootid`에 있습니다. OTA 업데이트를 거친 단말(예: `CT1105_SB` `1.0.2430`)은 SPI의 부팅 설정이 `bootid=2`를 가리켰습니다. 이때 최신 순정 커널(BL31 포함)은 p18, 순정 `/system`은 p19에 있습니다.

**번호와 위치는 그대로지만 이름은 슬롯에 따라 바뀝니다.** 쓰는 슬롯의 세 영역이 `recovery`·`kernel`·`system`이 되고, 쓰지 않는 슬롯은 `reserved1`·`reserved2`·`reserved3`이 됩니다.

| 번호 | `bootid=1`일 때의 이름 | `bootid=2`일 때의 이름 |
| ---: | --- | --- |
| p14 | recovery | reserved1 |
| p15 | kernel | reserved2 |
| p16 | system | reserved3 |
| p17 | reserved1 | recovery |
| p18 | reserved2 | kernel |
| p19 | reserved3 | system |

- 이름만 보고 덤프를 비교하면 서로 다른 슬롯을 비교할 수 있습니다. 번호나 시작 위치로 확인하세요.
- v1.1.8의 도우미와 순정 백업·복원은 이름이 아니라 **시작 위치와 크기**로 영역을 찾습니다. 설치는 [5장](#5-설치한-뒤의-배치)의 이름으로 찾은 뒤 번호, 시작 위치, 크기까지 모두 맞아야 씁니다.
- CT1105-SB는 두 슬롯 모두, CT1105-BW는 확인된 값이 슬롯 2뿐이라 슬롯 2로 켜진 TV만 진행합니다.

---

## 4. 부팅 설정 자리 두 곳과 `misc` 명령

부팅 설정은 eMMC의 두 자리와 SPI에 있습니다. 부트로더가 실제로 쓰는 것은 SPI `0x100000`의 설정입니다.

| 자리 | 쓰임 |
| --- | --- |
| `bootargs1` (p1) | 슬롯 1의 설정 원본 |
| `bootargs2` (p2) | 슬롯 2의 설정 원본 |
| SPI `0x100000` | 지금 쓰는 설정 |

- 각 자리는 앞 **128 KiB**를 씁니다. 앞 64 KiB는 부팅 명령이 든 설정이고 맨 앞 4바이트가 CRC32입니다. 뒤 64 KiB는 서명 블록(`Hisilicon_ADVCA_ImgHead_MagicNum`)입니다.
- `misc`(p10) 맨 앞에 `boot-kernel`, 32바이트 위치에 `install-success-1` 또는 `install-success-2`가 있으면 부트로더가 다음에 켜질 때 그 번호의 `bootargs`를 SPI로 옮기고 명령을 지웁니다.
- ③, SB·LW·CT1105의 설치, 순정 복원은 이 동작을 이용합니다. **이 프로젝트는 SPI를 직접 쓰지 않습니다.**

| 동작 | `bootargs2` | `misc` 앞 64바이트 | 다음에 켜질 때 |
| --- | --- | --- | --- |
| 설치 도우미 ③, SB·LW·CT1105 | 앞 128 KiB. USB를 먼저 찾는 설정 64 KiB와 0 | `install-success-2` | USB의 설치 프로그램이 뜸 |
| 설치 도우미 ③, BW | 앞 64 KiB. USB를 먼저 찾는 설정. 서명 블록은 그대로 둠 | `install-success-2` | 위와 같음 |
| 설치, SB·LW·CT1105 | 앞 64 KiB. 묶음의 `env.bin` | `install-success-2` | USB를 빼면 설치한 LineageOS가 켜짐 |
| 설치, BW | 쓰지 않음 | 쓰지 않음 | 위와 같음 |
| 순정 복원 | 앞 128 KiB. ③을 누르기 전의 원본 | 원래 쓰던 슬롯의 `install-success-1` 또는 `-2` | 순정으로 켜짐 |

③은 TV가 슬롯 1로 켜져 있어도 항상 `bootargs2`에 씁니다. `bootargs1`은 어느 쪽도 바꾸지 않습니다. 부트로더가 설정을 옮기는 동안 전원이 끊기면 안 되므로 ③·설치·복원 뒤 **처음 켜질 때는 화면이 나올 때까지 전원을 뽑지 마세요.**

---

## 5. 설치한 뒤의 배치

USB의 설치 프로그램과 설치한 LineageOS는 같은 배치를 씁니다. **앞의 13개(501 MiB까지)는 순정과 같고 그 뒤가 다릅니다.** 모두 19개입니다.

| 번호 | 이름 | 시작 | 크기 | 내용 |
| ---: | --- | ---: | ---: | --- |
| p1~p13 | 순정과 같음 | 0 | 501 | p8 fastplay의 앞 32 MiB에 LineageOS 커널 |
| p14 | tmpdata | 501 | 80 | 메타데이터 |
| p15 | system | 581 | 800 | [논리 영역 6개](../hardware/usb-installer/roles/README.md) |
| p16 | recovery | 1381 | 40 | 설치할 때 쓰지 않음 |
| p17 | kernel | 1421 | 40 | 설치할 때 쓰지 않음. 순정 슬롯 2의 커널이 남아 있음 |
| p18 | cache | 1461 | 256 | |
| p19 | userdata | 1717 | 나머지 | 계정과 앱 |

설치 프로그램이 쓰는 곳은 다음과 같습니다.

| | CT1105-SB · LW · CT1105 | CT1105-BW |
| --- | --- | --- |
| 시스템 | p15 | p15 |
| 초기화할 때만 | p14 · p18 · p19 | p14 · p18 · p19 |
| 커널 | p8 (`boot.img`) | p8 (`boot-bw.img`) |
| 부팅 설정 | p2 · p10 | 쓰지 않음. ③이 쓴 설정을 그대로 씀 |

- p9(fastplaybak)는 위치만 확인하고 쓰지 않습니다.
- 순정의 p8·p14\~p16·p19\~p22 자리가 새 시스템과 사용자 영역으로 덮입니다. 그래서 설치한 뒤에는 **미리 만든 순정 백업 없이 되돌릴 수 없습니다.**
- 설치한 TV에서 만든 `ct1105-backup-…`은 이 배치의 시스템 영역이므로 순정 백업이 아닙니다.

---

## 6. 순정 백업 폴더

[순정 백업](STOCK_RESTORE_KO.md)은 파티션을 따지지 않고 eMMC 전체를 처음부터 끝까지 읽습니다. USB의 `ct1105-stock-<번호>`에 저장하며, 번호는 그 TV의 MAC 주소를 SHA-256으로 바꾼 값의 앞 12자리입니다.

| 파일 | 만드는 때 | 내용 |
| --- | --- | --- |
| `bootargs2.bin` | ③ | 바꾸기 전 `bootargs2`의 앞 128 KiB |
| `misc.bin` | ③ | 바꾸기 전 `misc`의 앞 64바이트 |
| `spi-nor.bin` | ③ | SPI 전체 4 MiB |
| `bl31.bin` | ③ (BW만) | 그 TV의 BL31 36,904바이트 |
| `stock-boot.txt` | ③의 마지막 | 기종, 슬롯, 모델명, 순정 버전, `bootargs2.bin`과 `misc.bin`의 SHA-256 |
| `emmc.000`, `emmc.001`, … | 백업 | eMMC를 16 MiB씩 나눈 조각. 모두 0인 조각은 파일을 만들지 않음 |
| `stock.txt` | 백업의 마지막 | 전체 크기, ③이 남긴 파일 네 개(`bl31.bin` 제외)와 모든 조각의 SHA-256 |
| `wifi.bin` | 설치 (BW만) | 그 TV의 Wi-Fi 데이터 8,124바이트 |

- **`stock.txt`가 없으면 끝나지 않은 백업**입니다. 같은 USB로 백업을 다시 누르면 이어서 합니다. 복원에는 쓸 수 없습니다.
- 복원은 모든 조각의 해시를 먼저 확인한 뒤 씁니다. 부팅 설정은 마지막에 씁니다. 도중에 끊긴 TV를 순정으로 착각하지 않도록 쓰는 동안 fastplay 맨 앞에 표시를 남깁니다.
- `bootargs1`, `trustedcore`(461\~501 MiB), 슬롯 2의 커널(1421\~1461 MiB)은 설치가 건드리지 않는 자리입니다. 복원할 때 쓰지 않고 백업과 같은지만 확인합니다. 다르면 복원을 시작하지 않습니다.
- 크기는 개발기 한 대에서 약 4.5 GB였고 많으면 8 GB입니다. 계정과 기기 번호가 들어 있으므로 공개하지 마세요.

파일 형식은 [stock.h](../hardware/usb-installer/stock.h), PC에서 만들고 검사하는 도구는 [make_stock_backup.py](../hardware/usb-installer/make_stock_backup.py)에 있습니다. 예전에 떠 둔 덤프를 바꾸는 방법은 [순정 백업과 복원](STOCK_RESTORE_KO.md#예전에-떠-둔-전체-덤프가-있다면)을 보세요. `--partitions`에는 위 표의 번호대로 `mmcblk0p1.img`부터 `mmcblk0p22.img`까지 든 폴더를 지정합니다. 기록에 남는 모델명은 덤프의 부트로더에 따라 `CT1105_SB`나 `CT1105_BW`로 정해집니다. LW나 모델명이 `CT1105`인 TV의 덤프라면 `--model CT1105_LW`처럼 직접 적습니다.

---

## 7. CT1105-BW가 다른 점

**CT1105-BW 실기에서 확인한 것은 없습니다.** 이 프로젝트에는 BW가 없습니다. 보드 값은 BW에서 측정해 공개한 [nabi-chan/kt-tv-table](https://github.com/nabi-chan/kt-tv-table)의 사실만 참고했습니다.

| | CT1105-SB · LW · CT1105 | CT1105-BW |
| --- | --- | --- |
| 부트로더 크기 | 300,032바이트 | 299,520바이트 |
| 확인된 슬롯 | 1 · 2 | 2 |
| USB에서 읽는 파일 | `ct1105.img` | `kttvboot.img` |
| ③이 쓰는 부팅 설정 | 묶음의 `env.bin` | 그 TV의 순정 설정에서 부팅 명령(`bootcmd`)과 커널 인자(`bootargs`) 두 항목만 바꾼 것 |
| 켜지는 순서 | USB → p8의 LineageOS | TrustedCore(p13) → USB → p8의 LineageOS → 순정 슬롯 2 커널(p18) |
| ③ 뒤, 설치 전에 USB를 빼면 | **켜지지 않음** | 순정으로 켜지도록 만듦. 실기 미확인 |
| 커널 이름 | `#51x1-lp6-cpu26ro` | `#51x1-lp6-cpu26ro-bw1` |
| KT 파일 | 없음 | BL31과 Wi-Fi 데이터 자리를 비워 배포 |

- BL31은 순정 슬롯 2 커널(1421 MiB)의 24,712바이트 지점에서, Wi-Fi 데이터는 슬롯 2 시스템(1461 MiB)에서 읽어 해시가 맞을 때만 채웁니다.
- **이미 설치한 BW TV는** 순정이 더는 켜지지 않아 ③으로 새 USB의 BL31 자리를 채울 수 없습니다. 그래서 새로 만든 USB만으로는 설치 프로그램이 켜지지 않습니다. `ct1105-stock-…` 폴더를 넣고 딸깍툴로 만든 USB가 필요합니다. [USB를 다시 만들거나 바꿀 때](USB_INSTALL_KO.md#usb를-다시-만들거나-바꿀-때)
- 장치별 차이(eMMC 수신 위상, 터치, 본체 키, Wi-Fi)와 확인하지 못한 것은 [BW 커널 문서](../hardware/lineage-port/targets/android-16-tv/kernel/ct1105-bw/README.md)에 있습니다.

---

## 8. 순정 덤프에서 Live-USB 입력 파일 추출 (`extract_stock_inputs.py`)

> [v0.33 외장 부팅](UART_AND_LIVEUSB_INSTALL_GUIDE_KO.md) 때 쓰던 도구입니다. **v1.1.8의 설치, 순정 복원, USB 구동에는 필요하지 않습니다.**

저장소에 제조사 바이너리를 포함하지 않는 대신, 본인 기기의 읽기 전용 백업(또는 압축 해제한 순정 덤프 폴더)에서 필요한 입력만 추출합니다. 원본 파일은 바꾸지 않으며, 출력 폴더가 이미 있으면 멈춥니다.

```bash
python3 hardware/lineage-port/targets/android-16-tv/host/extract_stock_inputs.py \
  --stock-dir /path/to/unpacked-stock-dump \
  --out-dir /path/to/extracted-inputs
```

추출 및 자동 검증 항목:
1. `fastboot.bin` — `spi_flash_4MiB.img` 선두 `fastboot` 파티션에서 추출 (`ADVCA` 헤더 및 `bootid` 자동 판별; `CT1105_SB` `1.0.2430` 기준 `300,032 B`, SHA-256 일치 여부 기록)
2. `bl31.bin` — 활성 슬롯 커널 파티션(슬롯 2는 `reserved2.img`·`mmcblk0p18.img`, 슬롯 1은 `kernel.img`·`mmcblk0p15.img`를 먼저 찾음) 내부 ATF FIP ToC에서 `UUID_BL31` 엔트리 추출 (`36,904 B`)
3. `firmware/qca/{rampatch_usb_00000302.bin, nvm_usb_00000302.bin}` — 활성 `/system` 이미지의 `/lib/firmware/{btfw32.tlv, btnv32.bin}` 읽기 전용 추출 및 Rome 3.2 헤더(`0x00000302`) 검증. 이미지를 직접 읽지 못하면 `debugfs`를 사용

이 도구의 파일 이름은 **슬롯 1 기준**입니다. 그래서 슬롯 2의 커널을 `reserved2.img`에서 찾습니다. 슬롯 2로 켜진 TV에서 파티션 이름대로 저장한 덤프는 이름이 반대이므로([3장](#3-두-슬롯과-바뀌는-이름)) 번호로 된 이름(`mmcblk0p18.img`, `mmcblk0p19.img`)을 쓰세요.

---

## 9. 다른 기종을 추가할 때 확인할 값

기종 이름이 비슷해도 기판이 다를 수 있습니다. 아래 값이 확인된 것과 다르면 ③과 설치를 진행하지 않습니다. 도우미의 **②**를 누르면 장치 트리 이름을 뺀 나머지가 `ct1105-diag-<번호>/info.txt`에 저장됩니다. 다만 모델명이 목록에 없거나 KT 서비스 라이브러리를 모르는 TV에서는 ②도 실행되지 않습니다. 라이브러리를 모르는 경우에는 이슈에 올릴 모델명, 라이브러리의 크기와 SHA-256이 화면에 나옵니다.

| 확인할 값 | 이유 | 코드 |
| --- | --- | --- |
| 모델명 | 검사를 시작할지만 정함. 이것만으로 지원하지 않음 | [UsbInstallerModels.java](../hardware/panel-app/src/net/quber/afactorymode/UsbInstallerModels.java) |
| KT 서비스 라이브러리의 크기와 SHA-256 | 버전마다 명령 번호가 다름. 번호가 틀리면 MAC 주소를 바꾸는 명령이 실행될 수 있음 | [HiSysManagerBuilds.java](../hardware/panel-app/src/net/quber/afactorymode/HiSysManagerBuilds.java) |
| SPI의 부트로더 크기와 SHA-256 | 기종 판정의 기준 | [BoardProfiles.java](../hardware/panel-app/src/net/quber/afactorymode/BoardProfiles.java) |
| eMMC 파티션의 시작과 크기 | 배치가 다르면 엉뚱한 곳에 쓰게 됨 | [UsbInstallArmPolicy.java](../hardware/panel-app/src/net/quber/afactorymode/UsbInstallArmPolicy.java) |
| 부팅 설정, 서명 블록, 슬롯 | 되돌릴 수 있는 상태인지 확인 | 위와 같음 |
| 장치 트리의 이름 | USB로 켜진 설치 프로그램이 기판을 다시 확인 | [usb_model.h](../hardware/usb-installer/usb_model.h) |
| 기종별 지원 상태 | 문서와 도구가 함께 쓰는 목록 | [supported-models.json](../hardware/lineage-port/targets/android-16-tv/supported-models.json) |

이슈에는 **`info.txt`만** 올려 주세요. `private` 폴더와 폴더 이름의 번호에는 그 TV를 구별하는 값이 들어 있습니다.

[USB 설치 프로그램의 구조](../hardware/usb-installer/README.md) · [문서 목록](README.md)
