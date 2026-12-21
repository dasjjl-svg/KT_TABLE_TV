# CT1105-SB `UART0` 납땜부터 원클릭('딸깍 3번') LineageOS 23.2 (Android 16 TV) Live-USB 구동까지 완전 가이드

이 문서는 **KT 기가지니 테이블 TV (`Kaonmedia CT1105-SB`, `HiSilicon Hi3798CV200`)** 메인보드의 **`3.3V UART0` 시리얼 포트 3선 납땜**부터 **복잡한 200GB 소스 빌드 없이 '딸깍 3번'으로 LineageOS 23.2 (Android 16 TV) Live-USB를 만들고 부팅하는 전체 절차**를 단계별로 정리한 가이드입니다.

> **비파괴(`0 B` Flash Write) 및 저작권·개인정보 100% 클린 설계**
> - **내장 메모리 쓰기 `0 Byte`**: 내장 `SPI NOR`·`eMMC`·`OTP`에 단 1바이트도 기록하지 않으며, USB 메모리를 빼고 전원을 켜면 언제든 100% 원래 순정 상태로 부팅됩니다.
> - **6시간 소스 빌드 불필요**: 오픈소스 구성요소(`Linux 6.12.96`, `Mesa3D 25.3 Panfrost`, `LineageOS 23.2`, 오픈소스 HAL 및 내장 TV 앱)는 모두 **GitHub Releases에 사전 빌드본으로 올라가 있습니다**.
> - **제조사 바이너리·상용 APK 무배포**: 제조사 서명 부트파일(`fastboot.bin`, `bl31.bin`)과 기기 무선 보정값은 **1단계 추출용 USB를 순정 기기에 꽂아 순정 리모컨으로 버튼만 선택하면 본인 기기에서 직접 추출·합체**되며, 스트리밍 앱(치지직·SOOP·라프텔·SmartTube 등)은 **구운 USB의 `APKS/` 폴더에 드래그 앤 드롭**만 하면 첫 부팅 시 자동 설치됩니다.

---

## 0. 준비물 체크리스트

| 구분 | 준비물 및 권장 사양 | 비고 |
| --- | --- | --- |
| **대상 기기** | KT 기가지니 테이블 TV **`CT1105-SB`** + 순정 DC 전원 어댑터 + 순정 리모컨 | `Hi3798CV200`, 2 GB RAM, 11.6" FHD IPS 패널 (터치 미지원 · 리모컨 조작), 하만카돈 스피커 |
| **USB-to-UART 어댑터** | **`3.3V` CMOS/TTL 전용** 시리얼 어댑터 (`FT232RL`, `CP2102`, `CH340G` 등) | **반드시 신호 전압 점퍼를 `3.3V`로 설정 (`5V` 절대 금지)** |
| **납땜·절연 도구** | 인두기, 실납/플럭스, `AWG 26~30` 실리콘 단선 3가닥, 멀티미터, **캡톤(폴리이미드) 테이프 / 열수축 튜브** | 카본·금속 성분이 없는 **비전도성 절연재**만 사용 |
| **USB 메모리 (1개면 충분)** | **`16 GB` 이상** USB 플래시 드라이브 (`32~128 GB` 권장, 초기 FAT32 상태) | 1단계 추출에 쓴 뒤 2단계에서 그대로 Live-USB로 변환 가능 |
| **호스트 PC** | **Windows 10/11**, **macOS**, 또는 **Linux** (**표준 Python 3.9 이상**만 설치되어 있으면 됨) | **WSL2 · 가상머신 · 컴파일러 · AOSP 소스 일절 불필요!** |
| **네트워크** | 기가비트 유선 랜선 (`eth0` 자동 DHCP 권장) 또는 2.4/5 GHz Wi-Fi | 최초 부팅 및 미디어 스트리밍 확인용 |

---

## 1. 메인보드 `UART0` 4핀 포트 확인 및 3가닥 납땜 방법

### 1.1 작업 전 필수 안전 수칙

1. **전원 완전 분리**: 분해 및 납땜 전 반드시 본체에서 **DC 전원 어댑터 플러그를 뽑고** 전원 버튼을 1~2회 눌러 잔류 전하를 방전합니다.
2. **`3.3V` 신호 레벨 확인**: `Hi3798CV200` SoC의 `UART0` 핀은 **`3.3V` 전용**입니다. USB-TTL 어댑터의 전압 선택 점퍼가 `3.3V`에 꽂혀 있는지 확인하세요 (`5V` 인가 시 SoC 손상 위험).
3. **4번(`3.3V`) 핀 절대 미연결**: 본체는 순정 어댑터로 전원을 공급받으므로 **보드 4번 핀(`3.3V`)과 USB-TTL 어댑터의 `VCC`/`3.3V`/`5V` 핀은 절대 연결하지 마세요(`NC`)**.

### 1.2 `CT1105-SB` 메인보드 `UART0` 4핀 핀맵 (`115200 8N1`)

| 보드 핀 번호 | 패드 형태 / 실측 역할 | 보드 신호명 | 연결할 USB-TTL 어댑터 핀 | 연결 여부 |
| :---: | --- | --- | --- | :---: |
| **Pin 1** | **사각 패드** (샤시 실드와 `0 Ω` 도통) | **`GND`** | **`GND`** | **필수 연결 (`1:1`)** |
| **Pin 2** | 원형 패드 (보드 수신 입력) | **`UART0_RXD` (`RX`)** | **`TXD`** | **필수 연결 (교차)** |
| **Pin 3** | 원형 패드 (부팅 시 `3.3V` 로그 출력) | **`UART0_TXD` (`TX`)** | **`RXD`** | **필수 연결 (교차)** |
| **Pin 4** | 원형 패드 (`3.3V` 전원 레일) | **`3.3V` (`VCC`)** | 연결 안 함 (`NC`) | **절대 연결 금지** |

```mermaid
flowchart LR
    subgraph BOARD["CT1105-SB 메인보드 UART0 (4핀)"]
        P1["Pin 1 : GND (사각 패드)"]
        P2["Pin 2 : Board RX (UART0_RXD)"]
        P3["Pin 3 : Board TX (UART0_TXD)"]
        P4["Pin 4 : 3.3V (절대 미연결 / NC)"]
    end

    subgraph TTL["3.3V USB-to-TTL 시리얼 어댑터"]
        AGND["GND"]
        ATXD["TXD (3.3V)"]
        ARXD["RXD (3.3V)"]
        AVCC["VCC / 3.3V / 5V (미사용)"]
    end

    P1 ---|"공통 접지"| AGND
    P2 <-->|"교차 연결"| ATXD
    P3 <-->|"교차 연결"| ARXD
```

### 1.3 납땜 & 절연 마감 팁

- 멀티미터 도통 모드로 보드 금속 실드 캔과 **Pin 1(사각 패드)** 이 `0 Ω`으로 연결되는지 먼저 확인한 뒤 `Pin 1`, `Pin 2`, `Pin 3` 세 가닥만 납땜하고 인접 핀 쇼트 여부를 확인합니다.
- 배선이 당겨져 동박이 들뜨지 않도록 **캡톤 테이프**로 보드 빈 공간에 한 번 고정하고, 어댑터 기판을 본체 내부에 넣어둘 경우 금속 실드와 닿지 않도록 반드시 **열수축 튜브 또는 캡톤 테이프**로 감싸 절연하세요.
- *(권장 1차 수신 테스트)* 처음엔 `Pin 1 (GND)` + `Pin 3 (Board TX → 어댑터 RXD)` 두 선만 먼저 꽂고 `python3 hardware/uart_capture.py --list` 확인 후 `115200 8N1`에서 전원을 넣었을 때 `Bootrom start` 문자열이 깨짐 없이 뜨면 정상입니다. 확인 후 전원을 뽑고 `Pin 2 (Board RX → 어댑터 TXD)`를 연결합니다.

---

## 2. '딸깍 3번'으로 끝내는 원클릭 Live-USB 제작 및 부팅

 먼저 이 저장소를 PC에 내려받습니다 (**Code → Download ZIP** 후 압축 해제, 또는 `git clone https://github.com/dasjjl-svg/KT_TABLE_TV.git`).

### 딸깍 1단계 · 순정 부트파일 원클릭 추출 (최초 1회, 약 1분)

FAT32로 포맷된 일반 USB 메모리를 PC에 꽂고 운영체제에 맞는 **1단계 실행 파일**을 더블클릭(또는 실행)합니다:

- **macOS**: `Lineage-1-ExtractStock.command` 더블클릭
- **Windows**: `Lineage-1-ExtractStock.bat` 더블클릭
- **Linux**: `bash Lineage-1-ExtractStock.sh`

1. 스크립트가 GitHub Releases에서 오픈소스 단독 추출기(`SmartFactory.apk`)를 내려받아 USB 메모리 최상위에 복사합니다 (USB 포맷 없음).
2. USB를 꺼내서 **전원이 꺼진 순정 기가지니 테이블 TV 후면에 꽂고 전원을 켭니다**.
3. 잠시 후 11.6인치 화면에 **`KT 테이블 TV · Live-USB 순정 부트파일 추출기`** 화면이 자동으로 뜹니다 (순정 리모컨 방향키·확인 버튼으로 조작):
   - 먼저 **`① 개발자 옵션 열기`** 버튼을 순정 리모컨으로 선택해 **`개발자 옵션`** 과 **`USB 디버깅`** 스위치를 켜고 뒤로 돌아옵니다.
   - **`② 순정 부트파일 USB로 추출 시작`** 버튼을 리모컨으로 선택합니다.
   - 약 1분 뒤 **"추출 완료!"** 안내창이 뜨면(내장 플래시는 0바이트도 건드리지 않고 USB의 `CT1105_STOCK_INPUTS/` 폴더에 `fastboot.bin` · `bl31.bin` · 무선 펌웨어가 SHA-256 검증과 함께 저장됨), **본체 전원을 끄고 그 USB를 그대로 뽑아 다시 PC에 꽂습니다**.

---

### 딸깍 2단계 · 리니지OS Live-USB 자동 합체 · 굽기 & 스트리밍 APK 넣기

방금 추출을 마친 USB 메모리를 PC에 꽂은 상태에서 **2단계 실행 파일**을 더블클릭합니다:

- **macOS**: `Lineage-2-MakeLiveUSB.command` 더블클릭
- **Windows**: `Lineage-2-MakeLiveUSB.bat` 더블클릭
- **Linux**: `bash Lineage-2-MakeLiveUSB.sh`

1. 스크립트가 자동으로 다음 작업을 전부 처리합니다:
   - USB를 덮어쓰기 전에 USB 안의 `CT1105_STOCK_INPUTS/`를 먼저 찾아 PC(`runtime/stock-inputs/`)에 안전하게 백업합니다 (다음번엔 1단계 생략 가능!).
   - GitHub Releases에서 사전 빌드된 **오픈소스 LineageOS 23.2 (Android 16 TV) 베이스 번들(`~701 MiB`)** 과 공식 `kernel.org` 무선 펌웨어를 자동으로 내려받아 무결성을 검증합니다.
   - 외부 빌드 도구나 가상머신 없이 **순수 파이썬만으로 약 15~20초 만에** 내 기기 부트파일과 로컬 ADB 공개키(`~/.android/adbkey.pub`, 있을 경우)를 합체하여 검증된 `3.19 GB` Live-USB 디스크 이미지(`ct1105-lineage-23.2-candidate.img`)를 조립합니다.
   - Mac / Linux에서는 번호만 고르면 호스트 디스크 보호 검증 후 바로 USB에 구워주며, Windows에서는 탐색기로 이미지 위치를 바로 열어주어 **Rufus (`DD 이미지 모드`)** 또는 **Win32DiskImager**로 즉시 구울 수 있습니다.

2. **(선택) 원하는 스트리밍 앱 APK 드래그 앤 드롭 (`CT1105BOOT / APKS` 폴더)**
   - USB 굽기가 끝나면 PC 탐색기(또는 Finder)에 **`CT1105BOOT`** 드라이브(약 95MB 여유 공간)가 열리고 그 안에 **`APKS`** 폴더가 들어 있습니다.
   - 원하는 안드로이드 TV용 앱을 **`APKS` 폴더 안에 드래그해서 넣기만 하면** 첫 부팅 시 자동으로 설치됩니다!
     - **단일 APK** (예: `SmartTube.apk`, `Metrolist.apk`): `APKS/SmartTube.apk` 처럼 바로 넣기
     - **분할(Split) APK 묶음** (예: 치지직 TV, SOOP TV, 라프텔 TV): `APKS/chzzk_tv/base.apk`, `config.armeabi_v7a.apk`, `config.ko.apk`, `config.xhdpi.apk` 처럼 앱별 하위 폴더를 만들어 넣기 *(32비트 `armeabi-v7a` 또는 유니버설 APK 사용)*
   - *(선택)* 이 저장소의 Home Assistant 홈 패널 서버와 연동하려면 `CT1105BOOT` 안의 `PANEL_CONFIG.EXAMPLE.JSON`을 `PANEL_CONFIG.JSON`으로 이름만 바꾸고 본인 서버 IP·토큰을 적어두면 부팅 즉시 자동 연동됩니다!

---

### 딸깍 3단계 · `480 Mbps` 무플래싱 콜드부팅 시작!

1. 완성된 Live-USB를 안전하게 꺼내 **전원이 꺼진 기가지니 테이블 TV 후면 USB 포트**에 꽂고, 유선 랜선(권장)을 연결합니다.
2. `UART0` 3가닥과 연결된 **`3.3V` USB-TTL 시리얼 어댑터**를 PC에 꽂고 **3단계 실행 파일**을 더블클릭합니다:
   - **macOS**: `Lineage-3-ColdBoot.command` 더블클릭
   - **Windows**: `Lineage-3-ColdBoot.bat` 더블클릭
   - **Linux**: `bash Lineage-3-ColdBoot.sh`
3. 스크립트가 연결된 시리얼 포트(`COM3`, `/dev/cu.usbserial-*`, `/dev/ttyUSB0` 등)를 **자동으로 찾아** 대기 화면을 띄웁니다.
4. 화면 안내에 따라 **테이블 TV 전원 플러그를 꽂으면**, 약 1분 뒤 11.6인치 FHD 화면에 **LineageOS 23.2 (Android 16 TV)** 가 부팅되고 `APKS/` 폴더에 넣어둔 앱들이 자동으로 설치됩니다!

> **언제든 순정 KT 기가지니로 돌아가기**: 전원을 끄고 후면의 Live-USB 메모리만 뽑은 뒤 전원을 다시 꽂으면 즉시 100% 원래 순정 OS로 부팅됩니다.

---

## 3. 자주 묻는 질문 (Troubleshooting)

- **Q. 전원을 꽂아도 3단계 창에 아무 반응이 없거나 글자가 깨집니다.**
  - `Pin 1 (GND)` 공통 접지 연결 여부와 **`Pin 2 (보드 RX) ↔ 어댑터 TXD`**, **`Pin 3 (보드 TX) ↔ 어댑터 RXD` 교차 연결** 여부를 확인하세요. 어댑터 전압 점퍼는 반드시 **`3.3V`** 여야 합니다.
- **Q. 부팅 후 PC에서 무선/유선 네트워크 ADB로 추가 앱을 설치하고 싶습니다.**
  - `설정 → 네트워크 및 인터넷`에서 기기 IP를 확인한 뒤 `adb connect <기기IP>:5555`로 접속해 `adb install 앱.apk` 또는 `adb install-multiple base.apk config.*.apk`로 용량 제한 없이 자유롭게 설치할 수 있습니다.
- **Q. 후면 HDMI 단자에 PC나 게임기를 연결해 외부 모니터(HDMI 입력)로 쓸 수 있나요?**
  - `Hi3798CV200` 칩셋에는 HDMI 수신기(RX)가 없으며, 보드 `GPIO9_7` 스위치는 단일 내부 출력을 11.6인치 내장 액정 또는 후면 HDMI 출력 단자 중 한쪽으로 보내는 `1:2` 출력 분배기이므로 외부 입력은 물리적으로 지원되지 않습니다.

---

## 4. (개발자용) 오픈소스 커널 · Mesa Panfrost · HAL · 앱 직접 소스 빌드하기

사전 빌드된 베이스 번들 대신 로컬 Linux / AOSP 소스 트리(`LINEAGE_SOURCE_ROOT`)에서 커널(`Linux 6.12.96`), `Mesa3D 25.3 Panfrost`, Vendor AIDL HAL, 내장 TV 앱 4종 및 오픈소스 베이스 번들을 직접 처음부터 컴파일·패키징하려면 아래 스크립트를 순서대로 실행합니다:

```bash
export PROJECT_ROOT="/path/to/workspace"
export LINEAGE_SOURCE_ROOT="/path/to/lineage-23.2"
export ANDROID_SRC="$LINEAGE_SOURCE_ROOT/android"

# 1) 커널 · Mesa3D Panfrost · v6/v7 Vendor AIDL HAL 빌드
bash hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/build_ct1105_v7_kernel.sh
bash hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/build_ct1105_mesa_panfrost.sh
bash hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/build_ct1105_v6_hals.sh
bash hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/build_ct1105_v7_hals.sh

# 2) 온디바이스 TV 앱 4종 빌드
python3 hardware/lineage-port/targets/android-16-tv/apps/HomePanelTV/build.py
python3 hardware/lineage-port/targets/android-16-tv/apps/HomeBrowserTV/build.py
python3 hardware/lineage-port/targets/android-16-tv/apps/RemoteHangulIME/build.py
python3 hardware/lineage-port/targets/android-16-tv/apps/TvSettingsDietOverlay/build.py

# 3) 프로덕트 갱신 및 클린 오픈소스 베이스 번들(.tar.gz) 패키징
python3 hardware/lineage-port/targets/android-16-tv/host/build_homepanel_product.py \
  --base "$PROJECT_ROOT/runtime/lineage-23.2/v7-base-product" \
  --output "$PROJECT_ROOT/runtime/lineage-23.2/v7-homepanel-product" \
  --apk "$PROJECT_ROOT/runtime/lineage-23.2/apps/HomePanelTV-system.apk" \
  --sync-companion-apps

python3 hardware/lineage-port/targets/android-16-tv/host/package_opensource_base_bundle.py \
  --base-product "$PROJECT_ROOT/runtime/lineage-23.2/v7-homepanel-product" \
  --preinit-dir "$PROJECT_ROOT/runtime/lineage-23.2/boot-ct1105-sb-bringup/bootopt-20261204-compiled-v3" \
  --out-dir "$PROJECT_ROOT/runtime/lineage-23.2/release-staging"
```
