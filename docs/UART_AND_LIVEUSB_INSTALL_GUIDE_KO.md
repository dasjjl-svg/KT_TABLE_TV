# CT1105-SB `UART0` 납땜부터 LineageOS 23.2 (Android 16 TV) Live-USB 구동까지 완전 가이드

이 문서는 **KT 기가지니 테이블 TV (`Kaonmedia CT1105-SB`, `HiSilicon Hi3798CV200`)** 메인보드의 **`3.3V UART0` 시리얼 포트 배선(납땜)** 부터 **순정 입력 추출 → LineageOS 23.2 (Android 16 TV) Live-USB 이미지 조립 및 USB 굽기 → 내장 플래시 무손상(`0 B` 쓰기) 콜드부팅**까지의 전체 절차를 단계별로 정리한 가이드입니다.

> **비파괴(`0 B` Flash Write) 및 저작권·개인정보 원칙**
> - 본 방식은 내장 `SPI NOR`·`eMMC`·`OTP`에 **단 1바이트도 기록하지 않으며**, USB 메모리를 분리하고 전원을 다시 연결하면 언제든 100% 원래 순정 상태로 부팅됩니다.
> - 본 저장소는 제조사 서명 바이너리(`fastboot.bin`, `bl31.bin`, 무선 펌웨어), 상용 서드파티 APK, 개인 키 및 개인 네트워크 정보를 일절 포함하지 않습니다.

---

## 0. 준비물 체크리스트

| 구분 | 준비물 및 권장 사양 | 비고 |
| --- | --- | --- |
| **대상 기기** | KT 기가지니 테이블 TV **`CT1105-SB`** + 순정 DC 전원 어댑터 | `Hi3798CV200`, 2 GB RAM, 15.6" FHD 패널 |
| **USB-to-UART 어댑터** | **`3.3V` CMOS/TTL 전용** 시리얼 어댑터 (`FT232RL`, `CP2102`, `CH340G` 등) | **반드시 신호 전압 점퍼를 `3.3V`로 설정 (`5V` 절대 금지)** |
| **납땜·절연 도구** | 인두기, 실납/플럭스, 2.54mm 핀헤더 또는 `AWG 26~30` 실리콘 단선 3가닥, 멀티미터, **캡톤(폴리이미드) 절연 테이프 / 열수축 튜브** | 카본·금속 성분이 없는 **비전도성 절연재**만 사용 |
| **Live-USB 메모리** | **`16 GB` 이상** USB 2.0 / 3.x 플래시 드라이브 (`32~128 GB` 권장) | 디스크 이미지 약 `3.19 GB` (USB 전체가 초기화됨) |
| **호스트 PC** | macOS, Linux (`Ubuntu 22.04+`), 또는 Windows (`WSL2` + Python 3.11+) | `python3`, `adb`(`platform-tools`), `e2fsprogs`, `erofs-utils` |
| **네트워크** | 기가비트 유선 랜선 (`eth0` 자동 DHCP 권장) 또는 2.4/5 GHz Wi-Fi | 최초 부팅 및 미디어 스트리밍 확인용 |

---

## 1. 메인보드 `UART0` 4핀 포트 확인 및 납땜 방법

### 1.1 작업 전 필수 안전 수칙

1. **전원 완전 분리**: 분해 및 납땜 전 반드시 본체에서 **DC 전원 어댑터 플러그를 분리**하고 전원 버튼을 1~2회 눌러 잔류 전하를 방전합니다.
2. **`3.3V` 신호 레벨 확인**: `Hi3798CV200` SoC의 `UART0` I/O는 **`3.3V` 전용**입니다. USB-TTL 어댑터의 전압 선택 점퍼(또는 스위치)가 `3.3V`에 위치하는지 확인하고, 멀티미터로 어댑터 `TXD`—`GND` 유휴 전압이 약 `3.3V`인지 먼저 측정하십시오 (`5V` 인가 시 SoC 핀이 손상될 수 있습니다).
3. **`VCC`(`3.3V`/`5V`) 핀 절대 미연결**: 본체는 순정 DC 어댑터로 전원을 공급받으므로 **보드 4번 핀(`3.3V`)과 USB-TTL 어댑터의 `VCC`/`3.3V`/`5V` 핀은 절대 연결하지 마십시오(`NC`)**. 양쪽 전원이 충돌하면 역전류로 보드 레귤레이터나 PC USB 포트가 손상됩니다.

### 1.2 `CT1105-SB` 메인보드 `UART0` 4핀 핀맵 (`115200 8N1`)

메인보드상의 4핀 `UART0` 패드(1번 사각 패드 기준) 실측 핀 배열과 USB-TTL 어댑터 연결 관계는 다음과 같습니다:

| 보드 핀 번호 | 패드 형태 / 실측 역할 | 보드 신호명 | 연결할 USB-TTL 어댑터 핀 | 연결 여부 |
| :---: | --- | --- | --- | :---: |
| **Pin 1** | 사각 패드 (샤시 실드와 `0 Ω` 도통) | **`GND`** | **`GND`** | **필수 연결 (`1:1`)** |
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

### 1.3 단계별 납땜 및 절연·검증 절차

1. **멀티미터 사전 확인 (전원 분리 상태)**:
   - 멀티미터를 도통(연속성) 모드로 두고 보드 금속 실드 캔(또는 USB 포트 외피)과 **Pin 1** 사이가 `0 Ω`으로 도통되는지 확인하여 1번 핀 방향을 확정합니다.
2. **배선 납땜 (`Pin 1`, `Pin 2`, `Pin 3` 총 3가닥)**:
   - 패드에 소량의 플럭스를 도포한 뒤 `Pin 1 (GND)`, `Pin 2 (RX)`, `Pin 3 (TX)`에만 실리콘 배선(또는 3핀 헤더)을 납땜합니다 (`320~350°C`, 패드당 2초 이내 권장).
   - **Pin 4 (`3.3V`)** 는 빈 상태로 두거나 핀헤더 사용 시 4번 핀을 니퍼로 제거해 오연결을 원천 차단합니다.
   - 납땜 직후 인접 핀(`Pin 1–2`, `Pin 2–3`, `Pin 3–4`) 사이에 납 브리지(단락)가 없는지 멀티미터 저항 모드로 반드시 확인합니다.
3. **배선 장력 완화(Strain Relief) 및 비전도성 절연 고정**:
   - 배선이 당겨져 동박 패드가 들뜨지 않도록 보드 빈 영역에 **캡톤(폴리이미드) 테이프**로 배선을 한 번 고정합니다.
   - USB-TTL 모듈을 하우징 내부에 배치할 경우, 모듈 기판 뒷면 납땜부가 메인보드 부품·실드와 절대 접촉하지 않도록 **열수축 튜브 또는 캡톤 테이프**로 완전히 감싸 절연하십시오 (전도성 테이프·금속성 패드 사용 금지).
4. **수신 전용(`GND` + `Board TX`) 1차 무결성 테스트 (권장)**:
   - 처음에는 **`Pin 1 (GND) → 어댑터 GND`** 와 **`Pin 3 (Board TX) → 어댑터 RXD`** 두 선만 연결하고(`Pin 2` 분리), PC에서 포트 이름을 확인합니다:
     ```bash
     # macOS 시리얼 포트 목록 확인
     python3 hardware/uart_capture.py --list
     ```
   - 수신 캡처(`115200 8N1`, 흐름제어 `None`)를 켜고 본체 전원을 연결했을 때 `Bootrom start` 및 `Boot Media: SPI` 문자열이 깨짐 없이 수신되면 보드 `TX`와 통신 속도(`115200 8N1`)가 정상입니다:
     ```bash
     mkdir -p /tmp/uart-check
     python3 hardware/uart_capture.py \
       --port /dev/cu.usbserial-XXXX \
       --baud 115200 \
       --output /tmp/uart-check/boot-rx-test.bin \
       --seconds 15
     ```
   - 출력 확인 후 **본체 전원을 다시 분리**하고 **`Pin 2 (Board RX) → 어댑터 TXD`** 선을 마저 연결합니다.

---

## 2. 순정 백업으로부터 부트 입력 파일 추출

본 저장소는 제조사 서명 부트로더 및 펌웨어 바이너리를 직접 배포하지 않습니다. 본인 소유 `CT1105-SB` 단말의 읽기 전용 백업(`hardware/system_backup_receiver.py` 및 `hardware/assemble_system_backup.py`로 수집·조립한 `spi_flash_4MiB.img`, 활성 슬롯 커널/시스템 이미지) 디렉터리에서 아래 스크립트로 필수 입력(`fastboot.bin`, `bl31.bin`, 블루투스/무선 펌웨어)을 추출합니다:

```bash
python3 hardware/lineage-port/targets/android-16-tv/host/extract_stock_inputs.py \
  --stock-dir /path/to/unpacked-stock-dump \
  --out-dir /path/to/workspace/runtime/stock-inputs
```

- 자세한 파티션 구조 및 듀얼 슬롯(`bootid=1` / `bootid=2`) 설명은 [`CT110X_PARTITION_AND_PORTING_GUIDE_KO.md`](CT110X_PARTITION_AND_PORTING_GUIDE_KO.md)를 참고하십시오.

---

## 3. LineageOS 23.2 (Android 16 TV) 빌드 및 Live-USB 이미지 조립

### 3.1 환경 변수 설정

작업 디렉터리(`PROJECT_ROOT`)와 로컬 LineageOS 23.2 / AOSP 소스 트리(`LINEAGE_SOURCE_ROOT`, `ANDROID_SRC`) 경로를 지정합니다:

```bash
export PROJECT_ROOT="/path/to/workspace"
export LINEAGE_SOURCE_ROOT="/path/to/lineage-23.2"
export ANDROID_SRC="$LINEAGE_SOURCE_ROOT/android"
```

### 3.2 커널(`Linux 6.12.96`), `Mesa3D 25.3 Panfrost`, Vendor AIDL HAL 및 TV 앱 빌드

1. **ARM64 Linux 6.12.96 커널 및 디바이스 트리(`v7` VDP KMS + AIAO 오디오 + USB2 480Mbps + IR + Thermal) 빌드**:
   ```bash
   bash hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/build_ct1105_v7_kernel.sh
   ```
2. **`Mesa3D 25.3 Panfrost` (`Mali-T720 MP3` 하드웨어 GLES 3.0) 및 `v7` Vendor AIDL HAL(`hwc3`, `c2_hal`, `m.so`, `audio_hal`, `wifi_hal`, `bt_hci`, `clearkey_hal`, `light_hal`) 빌드**:
   ```bash
   bash hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/build_ct1105_mesa_panfrost.sh
   bash hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/build_ct1105_v6_hals.sh
   bash hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/build_ct1105_v7_hals.sh
   ```
3. **온디바이스 TV 앱 스위트(`HomePanelTV`, `HomeBrowserTV`, `RemoteHangulIME`, `TvSettingsDietOverlay`) 빌드**:
   ```bash
   python3 hardware/lineage-port/targets/android-16-tv/apps/HomePanelTV/build.py
   python3 hardware/lineage-port/targets/android-16-tv/apps/HomeBrowserTV/build.py
   python3 hardware/lineage-port/targets/android-16-tv/apps/RemoteHangulIME/build.py
   python3 hardware/lineage-port/targets/android-16-tv/apps/TvSettingsDietOverlay/build.py
   ```

### 3.3 프로덕트 디렉터리 갱신 및 부팅 가능한 Live-USB `.img` 조립

기존 베이스 프로덕트(또는 `build_candidate_vdp_c2_v7.py`로 생성한 초기 `v7` 프로덕트)에서 최신 앱·부트 스크립트를 반영하고 `strict_mbr` (`0xc1105a16`) Live-USB 디스크 이미지를 생성합니다.

> **개인정보 미포함 설계**: 저장소 기본 빌드는 어떠한 개인 ADB 키나 스마트홈 서버 주소도 내장하지 않습니다. 본인 PC의 ADB 공개키(`~/.android/adbkey.pub`)를 사전 등록하려면 빌드 시 `--adb-pubkey ~/.android/adbkey.pub` 옵션만 로컬에서 지정하십시오.

```bash
# 1) 프로덕트 이미지(EROFS /system + ext4 /data + default/panfrost ramdisk) 조립 및 검증
python3 hardware/lineage-port/targets/android-16-tv/host/build_homepanel_product.py \
  --base "$PROJECT_ROOT/runtime/lineage-23.2/v7-base-product" \
  --output "$PROJECT_ROOT/runtime/lineage-23.2/v7-homepanel-product" \
  --apk "$PROJECT_ROOT/runtime/lineage-23.2/apps/HomePanelTV-system.apk" \
  --sync-companion-apps

# 2) strict_mbr 4파티션 Live-USB 이미지(ct1105-lineage-23.2-candidate.img) 패키징 및 무결성 검증
python3 hardware/lineage-port/targets/android-16-tv/host/build_product_liveusb_candidate.py \
  --product "$PROJECT_ROOT/runtime/lineage-23.2/v7-homepanel-product" \
  --output "$PROJECT_ROOT/runtime/lineage-23.2/boot-ct1105-sb-bringup/candidate-liveusb"
```

생성 완료 시 `candidate-liveusb/` 폴더 내부에 다음 산출물이 준비됩니다:
- `ct1105-lineage-23.2-candidate.img` (약 `3.19 GB`, `STORAGE_VERIFICATION.json` 통과 완료)
- `p1-fat32-root/recovery-panfrost.img` (**권장**: `Mali-T720` 하드웨어 GPU 가속 커널+램디스크)
- `p1-fat32-root/recovery.img` (`ANGLE` 폴백 커널+램디스크)
- `LAUNCH_MANIFEST_PANFROST.json`, `CANDIDATE_MANIFEST.json`, `uart_usb_coldboot.py`

*(선택 사항)* 서드파티 안드로이드 TV 앱(`SmartTube`, `Laftel TV`, `치지직 TV`, `SOOP TV`, `Metrolist`)을 첫 부팅 시 자동 설치하려면 본인 로컬 `$PROJECT_ROOT/runtime/lineage-23.2/media-bundle-20261206/` 아래에 본인이 직접 내려받은 APK/Split APK를 배치한 뒤 `build_homepanel_product.py`를 실행하거나, 부팅 후 `adb install` / `adb install-multiple`로 설치할 수 있습니다.

---

## 4. USB 메모리에 Live-USB 이미지 안전하게 굽기

> **주의**: 선택한 USB 메모리의 기존 데이터는 모두 삭제됩니다. 실수로 호스트 PC의 내장 디스크나 작업 외장 SSD에 덮어쓰지 않도록 반드시 `select_target_usb.py` 검증을 먼저 거치십시오.

### 4.1 macOS 기준

1. USB 메모리를 Mac에 연결하고 디스크 번호(`diskN`)와 USB `VID:PID`를 확인합니다:
   ```bash
   diskutil list external physical
   ```
2. `select_target_usb.py`로 대상 디스크가 외장 USB인지 검증한 뒤 `/dev/rdiskN`에 기록합니다 (`diskN`을 실제 확인한 외장 USB 번호로 변경):
   ```bash
   CAND_DIR="$PROJECT_ROOT/runtime/lineage-23.2/boot-ct1105-sb-bringup/candidate-liveusb"
   IMG="$CAND_DIR/ct1105-lineage-23.2-candidate.img"

   # 호스트 루트(/) 및 작업 경로 보호 검증
   TARGET_DISK=$(python3 hardware/lineage-port/targets/android-16-tv/host/select_target_usb.py \
     --disk /dev/diskN \
     --allow-new-usb \
     --confirm-erase diskN \
     --protect-path "/" \
     --protect-path "$PROJECT_ROOT" \
     --protect-path "$CAND_DIR")

   RDISK="/dev/r${TARGET_DISK#/dev/}"
   diskutil unmountDisk "$TARGET_DISK"
   sudo dd if="$IMG" of="$RDISK" bs=4m status=progress conv=sync
   sync
   diskutil unmountDisk "$TARGET_DISK"
   ```
3. 기록된 MBR 디스크 시그니처(`c1105a16:55aa`)를 리드백으로 확인합니다:
   ```bash
   sudo dd if="$TARGET_DISK" bs=512 count=1 status=none | \
     python3 -c 'import sys,struct; b=sys.stdin.buffer.read(512); print(f"{struct.unpack_from(\"<I\",b,440)[0]:08x}:{b[510:512].hex()}")'
   # 정상 출력: c1105a16:55aa
   ```

### 4.2 Linux 기준

1. `lsblk -d -o NAME,TRAN,SIZE,MODEL`로 `TRAN=usb`인 외장 장치(`/dev/sdX`)를 확인합니다.
2. 마운트 해제 후 이미지를 기록합니다:
   ```bash
   sudo umount /dev/sdX* 2>/dev/null || true
   sudo dd if="$CAND_DIR/ct1105-lineage-23.2-candidate.img" of=/dev/sdX bs=4M status=progress conv=fsync
   sync
   ```

### 4.3 Windows 기준

- **Rufus** (*DD 이미지 모드*) 또는 **Win32DiskImager**에서 `ct1105-lineage-23.2-candidate.img`를 선택하여 대상 USB 드라이브에 Raw 방식으로 기록합니다 (기록 완료 후 Windows의 *"디스크 포맷"* 팝업이 뜨면 반드시 **취소**를 누르고 안전 제거합니다).

---

## 5. `UART0` 콜드부팅으로 LineageOS 23.2 (Android 16 TV) 구동하기

1. **하드웨어 연결 확인**:
   - 본체 **DC 전원이 분리된 상태**인지 확인합니다.
   - 방금 구운 Live-USB 메모리를 `CT1105-SB` 후면 USB 포트에 끝까지 장착합니다.
   - 후면 LAN 포트에 유선 랜선(`eth0`)을 연결합니다 (Wi-Fi만 사용할 경우 부팅 후 `설정 → 네트워크 및 인터넷`에서 연결 가능).
   - `UART0`(`GND`, `RX`, `TX`)와 연결된 `3.3V` USB-TTL 어댑터를 호스트 PC에 연결합니다.
2. **호스트 PC에서 USB 2.0 High-Speed (`480 Mbps`) 콜드부트 런처 실행**:
   `uart_usb_coldboot_usb2hs.py`를 후보 디렉터리(`candidate-liveusb/`)에 복사한 뒤 실행합니다:
   ```bash
   cp hardware/lineage-port/targets/android-16-tv/launcher/uart_usb_coldboot_usb2hs.py "$CAND_DIR/"
   cd "$CAND_DIR"

   # macOS 예시 (/dev/cu.usbserial-XXXX)
   # Linux는 -p /dev/ttyUSB0, Windows는 -p COM3 지정
   python3 -u uart_usb_coldboot_usb2hs.py \
     -p /dev/cu.usbserial-XXXX \
     --image recovery-panfrost.img \
     --keep-ir
   ```
3. **본체 전원 인가**:
   - 터미널에 Bootrom 대기 메시지가 출력되면 **본체에 DC 전원 어댑터를 꽂습니다**.
   - 런처가 자동으로 다음 과정을 수행합니다 (약 25~35초):
     1. `UART0` 초기 부트 핸드셰이크를 캐치해 순정 `fastboot.bin`을 **RAM에만 적재** (`SPI NOR` 쓰기 `0 B`).
     2. `VDP G0` `1920×1080@60Hz` 패널 출력, `RTD2313E` `lcdpower=1` / `tsppower=1`(15.6인치 터치스크린 전원), USB 2.0 `480 Mbps` High-Speed PHY 보정 스텁을 RAM에서 실행.
     3. Live-USB 1번 파티션(`CT1105BOOT`)에서 `recovery-panfrost.img` (`CRC32` 검증 포함)를 RAM으로 로드.
     4. 커널 진입 직전 FDT의 내장 eMMC 컨트롤러(`/soc@f0000000/mmc@9830000`)를 **`status = "disabled"`로 강제 격리하고 리드백 검증**한 뒤 `bootm`으로 Linux `6.12.96` + LineageOS 23.2 부팅 시작!
4. **부팅 완료 (`~1~2분`)**:
   - 최초 콜드부팅 시 약 1~2분 후 15.6인치 화면에 **Android 16 TV 홈 패널(`HomePanelTV`)** 이 나타납니다.
   - 터치스크린, KT 기가지니 적외선(IR) 리모컨, USB 키보드/마우스/블루투스 동글을 즉시 사용할 수 있으며, 한글 입력 시 리모컨 숫자키 기반 **천지인(`3×4`) 키패드(`RemoteHangulIME`)** 가 자동 동작합니다.

---

## 6. 부팅 후 선택 설정 (스마트홈 연동 · ADB 접속 · 순정 복귀)

### 6.1 네트워크 ADB 접속 및 내장 스토리지 격리 확인

유선랜(`eth0`) 또는 Wi-Fi가 연결되면 TCP `5555` 포트로 ADB 접속이 가능합니다 (`192.0.2.10`을 공유기 또는 `설정 → 네트워크 및 인터넷`에서 확인한 실제 기기 IP로 치환):

```bash
adb connect 192.0.2.10:5555

# 1) 내장 eMMC 하드웨어 완전 비활성화(disabled) 확인
adb -s 192.0.2.10:5555 shell 'tr -d "\0" < /proc/device-tree/soc@f0000000/mmc@9830000/status; echo'
# 출력: disabled

# 2) 하드웨어 GPU(Mesa3D 25.3 Panfrost) 및 VDP G0 합성 경로 확인
adb -s 192.0.2.10:5555 shell 'getprop ro.hardware.egl; getprop persist.ct1105.vdp.overlay'
# 출력:
# mesa
# false
```

### 6.2 `KT_TABLE_TV` 스마트홈 패널 서버(Home Assistant) 연동 (선택 사항, 개인정보 분리)

기본 이미지에는 어떠한 개인 서버 주소나 토큰도 포함되어 있지 않으며, 서버 연동 없이도 유튜브·라프텔·치지직·SOOP·유튜브 뮤직·웹 브라우저용 단독 Android 16 TV로 즉시 사용할 수 있습니다.

이 저장소의 **Home Assistant 홈 패널 서버**(`./Setup.command` → `./Start.command`, Linux는 `./Setup.sh` → `./Start.sh`, 상세 설정은 [`INSTALL_KO.md`](INSTALL_KO.md) 및 [`HOME_ASSISTANT_KO.md`](HOME_ASSISTANT_KO.md) 참고)와 연동하려면, 본인 로컬 서버 주소와 토큰을 `/data/local/tmp/ct1105_panel_config.json`에 주입합니다 (`192.0.2.20`을 실제 패널 서버 PC의 LAN IP로 변경):

```bash
cat > /tmp/ct1105_panel_config.json <<'EOF'
{
  "panelUrl": "http://192.0.2.20:4181",
  "deviceToken": "<YOUR_LOCAL_PANEL_TOKEN>"
}
EOF
adb -s 192.0.2.10:5555 push /tmp/ct1105_panel_config.json /data/local/tmp/ct1105_panel_config.json
rm -f /tmp/ct1105_panel_config.json
```

### 6.3 순정 KT 기가지니 테이블 TV OS로 즉시 복귀하기

1. 본체 전원을 끄고(전원 플러그 분리) 후면의 **Live-USB 메모리를 뽑습니다**.
2. 전원 플러그를 다시 꽂으면 내장 플래시(`SPI NOR` / `eMMC`)가 단 1바이트도 변경되지 않았으므로 **즉시 원래 순정 KT OS로 부팅**됩니다.

---

## 7. 자주 묻는 질문 (Troubleshooting)

- **Q. 전원을 꽂아도 UART 터미널에 아무 글자도 뜨지 않거나 외계어(깨진 문자)만 나옵니다.**
  - `Pin 1 (GND)` 공통 접지가 연결되었는지, **`Pin 2 (Board RX) ↔ 어댑터 TXD`**, **`Pin 3 (Board TX) ↔ 어댑터 RXD`** 가 교차 연결되었는지 확인하십시오 (`TX-TX`, `RX-RX`로 직결하면 통신되지 않습니다).
  - 시리얼 속도가 **`115200` baud, `8N1`, 흐름제어 없음(`None`)** 인지, 어댑터 전압 점퍼가 **`3.3V`** 인지 확인하십시오.
- **Q. 부팅 시간이 5분 이상 걸립니다.**
  - 구형 `uart_usb_coldboot.py` 단독 실행 시 USB가 `12 Mbps`(`ohci-platform`)로 폴백될 수 있습니다. 반드시 28nm InnoPHY High-Speed 보정이 포함된 **`uart_usb_coldboot_usb2hs.py --image recovery-panfrost.img --keep-ir`** 로 부팅하십시오(`480 Mbps` `ehci-platform` 활성화, 약 1분대 부팅).
- **Q. 유튜브·치지직·SOOP 동영상 화면 색상이 이상하게 보입니다.**
  - `getprop persist.ct1105.vdp.overlay` 값이 `false`(최신 기본값)인지 확인하십시오. 실험용 `VDP V0` 하드웨어 오버레이(`true`) 대신 **`false` (`Mesa3D 25.3 Panfrost GLES 3.0 → VDP G0 1080p`)** 경로에서 모든 스트리밍 앱이 왜곡·프레임 드롭 없이 출력됩니다.
- **Q. HDMI 입력(외부 모니터 모드)도 사용할 수 있나요?**
  - 하드웨어 분석 결과 `Hi3798CV200`에는 HDMI 수신기(RX)가 없으며, 온보드 `GPIO9_7` 스위치(`hdmi_switch`)는 단일 `HDMI0 TX` 출력을 내장 15.6인치 패널(`RTD2313E`)과 후면 HDMI 출력 단자 중 하나로 분기하는 `1:2` 출력 먹스입니다. 따라서 물리적으로 외부 HDMI 입력은 지원되지 않습니다.
