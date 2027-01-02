# Home Assistant 준비와 기기 연결

홈패널에 나오는 방 온습도, 공기질, 장면과 기기 버튼은 Home Assistant(HA) **서버**에서 가져옵니다. 이 문서는 HA 서버를 준비하고 기기를 연결하는 순서입니다. TV에서 영상·사진·배경화면·빠른 설정만 쓴다면 HA는 필요하지 않습니다.

계정 암호와 인증 코드는 HA 또는 해당 제조사의 로그인 화면에만 입력합니다.

## HA를 어디에서 실행할지 고르기

HA 서버는 한 곳에만 있으면 됩니다. v1.1.8부터 **TV에 USB를 꽂아 그 TV를 HA 서버로 쓰는 방법**이 추가됐습니다. 이미 쓰는 HA가 있으면 그대로 두고 [6단계](#6-방과-대표-센서)로 가세요.

| | 내 서버에 연결 | USB로 HA 구동 (v1.1.8) |
| --- | --- | --- |
| TV가 하는 일 | **홈패널.** 서버의 정보를 보여 주고 조작함 | **HA 서버.** 화면에는 접속 주소와 상태만 나옴 |
| HA가 실행되는 곳 | 집에 있는 PC의 가상 머신 등 다른 기기 | TV에 꽂은 USB 메모리 |
| 대시보드를 보는 곳 | TV의 홈패널, PC와 휴대폰 | PC와 휴대폰의 브라우저. 이 TV에는 나오지 않음 |
| 필요한 것 | HA를 실행할 기기와 [패널 서버](#8-패널-로그인)를 실행할 PC. 둘 다 계속 켜 둠 | TV, 8 GB 이상의 USB(16 GB 권장), **유선 LAN**, USB를 만들 때 PC의 인터넷 연결 |
| 애드온 | HA OS로 준비하면 쓸 수 있음 | **없음.** 슈퍼바이저와 Docker도 없음 |
| 설정 파일(YAML) 직접 고치기 | 가능 | 방법을 제공하지 않음. SSH와 adb를 열지 않음 |
| 무선 | 서버 기기에 따라 다름 | Wi-Fi와 블루투스를 쓰지 않음 |
| TV 내장 저장소 | 홈패널은 TV에 설치한 시스템에서 실행 | 쓰지 않음. 단, KT 순정 TV는 [부팅 설정을 한 번 바꿔야](USB_RUN_KO.md#tv에서-시작하기) 함 |
| 확인한 범위 | 홈패널 화면을 [CT1105-SB에서 캡처](../README.md#실제-tv-화면) | 가상 TV에서 **합성(가짜) HA 이미지**로만 시험. 진짜 HA 이미지와 실제 TV에서는 미검증 |

- **벽면 패널로 쓰고 싶다면** 왼쪽 방법을 고르세요. USB로 HA를 실행하는 TV는 그동안 홈패널을 띄우지 못합니다.
- **남는 TV를 서버로만 쓰고 싶다면** 오른쪽 방법을 고르세요. 만드는 방법, 끄는 방법과 제한은 [USB로 구동](USB_RUN_KO.md#usb로-home-assistant)에 있습니다.
- TV가 두 대라면 한 대의 USB HA에 다른 한 대의 홈패널을 연결하는 구성도 생각할 수 있습니다. 이때도 패널 서버를 실행할 PC가 필요합니다. HA의 주소를 입력하는 방법은 같지만 **이 구성은 시험하지 않았습니다.**

![USB로 구동한 HA의 TV 화면. 접속 주소와 상태, 버전, 남은 공간이 나온다](port-status/images/v118-usb-ha.png)

위 화면은 실제 TV가 아니라 가상 TV(QEMU)에서 찍었습니다. 주소는 가상 네트워크의 것입니다.

## 1. HA 준비

### USB로 구동하는 경우

1. [USB로 구동](USB_RUN_KO.md)에 따라 딸깍툴에서 **[3] USB로 Home Assistant 구동**으로 USB를 만듭니다.
2. **KT 순정 TV라면** 도우미의 [③ 이 USB로 부팅 준비](USB_INSTALL_KO.md#3단계--순정-tv에서-usb로-켜기)를 먼저 한 번 합니다. LW와 접미사 없는 CT1105는 [확인 중](USB_INSTALL_KO.md#기종별-차이)이니 아직 하지 마세요. **CT1105-SB·LW·CT1105는 그 뒤로 USB가 없으면 켜지지 않습니다.** 순정으로 돌아가려면 USB로 켜서 나오는 메뉴에서 **순정 복원**을 고릅니다.
3. TV에 랜선과 USB를 꽂고 켭니다. 화면에 `http://…:8123` 주소가 나오면 PC나 휴대폰 브라우저에서 엽니다.
4. **바로 계정을 만듭니다.** 계정을 만들기 전에는 같은 네트워크의 누구나 먼저 관리자가 될 수 있습니다.
5. 공유기의 DHCP 예약으로 이 TV의 주소를 고정합니다. 패널 설정의 HA 주소에는 TV 화면에 나온 주소를 `http://`부터 `:8123`까지 입력합니다.

아래 2~7단계는 HA 화면에서 하는 일이므로 그대로 따르면 됩니다. 파일을 직접 넣거나 고쳐야 하는 [4단계의 SonoffLAN](#4-ewelink--sonoff-센서-선택)과 [9단계](#9-home-assistant-원격-복귀음성-연동-선택)는 이 방식에서 쓸 수 없습니다.

### 내 서버를 새로 준비하는 경우

기존 HA가 없다면 Home Assistant OS 가상 머신을 사용할 수 있습니다. Windows는 [공식 Windows 안내](https://www.home-assistant.io/installation/windows/), Linux는 [공식 Linux 안내](https://www.home-assistant.io/installation/linux/)를 따릅니다. Windows의 패널용 WSL과 HA OS는 별도로 준비합니다. 아래 순서는 Mac 예시입니다. Docker 설치는 이 프로그램의 필수 조건이 아닙니다. 가상 머신 앱과 HA OS 설치는 자동으로 수행하지 않습니다.

1. [HA 공식 macOS 설치 안내](https://www.home-assistant.io/installation/macos/)에서 Mac의 Intel/Apple Silicon에 맞는 이미지와 가상 머신 구성을 선택합니다. 공식 문서에는 VirtualBox와 UTM 참고 경로가 있습니다.
2. CPU 2개, RAM 2 GB 이상을 배정하고 UEFI 부팅을 사용합니다. 가상 머신 네트워크는 집 네트워크에서 접근 가능한 구성으로 설정합니다.
3. HA OS를 부팅한 뒤 `http://homeassistant.local:8123` 또는 HA 화면에 표시된 실제 주소를 엽니다. 설치 구성에 따라 기본 HTTP 주소로 열릴 수도 있습니다.
4. 본인 관리자 계정을 만들고 실제 집 위치·시간대를 설정합니다. 이 위치가 날씨 통합의 기준이 됩니다.
5. 공유기의 DHCP 예약 기능으로 Mac, HA 가상 머신, CT1105-SB 주소를 고정해 두면 재부팅 후 주소 변경을 줄일 수 있습니다. 세 기기의 IP는 서로 달라야 합니다.

HA 웹 화면이 먼저 정상적으로 열려야 패널 연결을 진행할 수 있습니다. HA OS 업데이트·가상 머신 파일 백업은 HA 공식 안내를 따릅니다. USB로 구동하는 HA는 [딸깍툴을 다시 실행해](USB_RUN_KO.md#usb로-home-assistant) 업데이트합니다.

## 2. SmartThings

HA의 **설정 → 기기 및 서비스 → 통합 구성요소 추가 → SmartThings**에서 본인의 Samsung 계정으로 연결하고, 연결할 위치와 기기 권한을 확인합니다. 연동 방식과 계정/API 이용 조건은 변경될 수 있으므로 [공식 SmartThings 통합 안내](https://www.home-assistant.io/integrations/smartthings/)의 현재 요구사항을 먼저 확인합니다. 패널에는 Samsung 암호를 입력하지 않습니다.

## 3. Tuya Smart / Smart Life

1. 먼저 휴대폰 Tuya Smart 또는 Smart Life 앱에 기기를 등록합니다.
2. HA에서 **통합 구성요소 추가 → Tuya**를 선택합니다.
3. 앱의 **나 → 설정 → 계정 및 보안 → 사용자 코드**(User Code)를 HA 설정 화면에 입력합니다.
4. HA가 표시하는 QR 코드를 해당 앱으로 스캔하고 연결을 승인합니다.
5. 기기나 장면을 추가한 후에는 HA의 Tuya 통합을 다시 불러옵니다.

공식 통합은 앱의 모든 IR 리모컨 기능을 제공하지 않습니다. 에어컨 버튼이 HA에 나타나지 않으면 앱에서 **원터치 실행** 장면을 각각 만듭니다. 방별 기기 탭에 리모컨을 추가하는 것과 원터치 장면 생성은 다릅니다. 예를 들어 원하는 방의 ‘에어컨 켜기’와 ‘에어컨 끄기’를 별도 장면으로 만들고, HA에 나타난 `scene.*` 엔티티 ID를 패널 설정에 지정합니다. IR 전송 성공은 실제 에어컨 상태 확인을 의미하지 않습니다. [공식 Tuya 안내](https://www.home-assistant.io/integrations/tuya/)

## 4. eWeLink / Sonoff 센서 (선택)

eWeLink 앱에서 먼저 센서 값이 보이는지 확인합니다. 필요한 경우 [SonoffLAN 원본 프로젝트](https://github.com/AlexxIT/SonoffLAN)의 설치 방법에 따라 HACS 또는 수동으로 통합을 설치한 뒤 eWeLink 계정으로 연결합니다. SonoffLAN은 별도 커스텀 통합이며 이 저장소에 포함되어 있지 않습니다. HA의 설정 폴더에 파일을 넣어야 하는데, USB로 구동하는 HA에는 그 방법을 제공하지 않습니다. 모델·펌웨어에 따라 지원 엔티티가 다르므로 HA에서 CO₂ 센서가 `ppm` 값으로 나타나는지 확인합니다.

## 5. LG ThinQ 세탁기 (선택)

[HA 공식 LG ThinQ 안내](https://www.home-assistant.io/integrations/lg_thinq/)에 따라 본인의 LG 계정으로 ThinQ Connect용 Personal Access Token을 발급하고, HA의 LG ThinQ 통합 설정에 입력합니다. 현재 공식 문서에서 요구하는 권한 범위를 확인합니다. PAT를 저장소나 이슈에 올리지 않습니다.

세탁기 상태·남은 시간·완료 시각은 모델별로 제공 범위가 다릅니다. HA에서 해당 엔티티가 실제 갱신되는 것을 먼저 확인한 뒤 패널 표시와 완료 알림을 시험합니다. 패널 알림만으로 세탁기가 제어되는 것은 아닙니다.

## 6. 방과 대표 센서

HA의 **설정 → 구역/영역**에서 사용할 방을 만들고 기기와 센서를 해당 방에 배정합니다. 방에 여러 온도·습도 센서가 있다면 영역의 대표 온도·습도 엔티티를 지정합니다. 패널은 HA가 제공하는 영역과 엔티티 정보를 사용합니다. CO₂는 단위가 `ppm`인 이산화탄소 센서를 사용합니다.

온도 값이 다르면 패널을 고치기 전에 HA의 엔티티 상태, 단위, 영역 지정과 대표 센서를 비교합니다. 없는 값은 임의의 측정값으로 채우지 않습니다.

## 7. 날씨

기본 설정은 **서울 기준 네이버 날씨**(`네이버 날씨`, 현재 기온·상태·시간별 예보)를 별도 API 키나 HA 커스텀 통합 없이 바로 표시합니다. 다른 지역을 쓰려면 `Setup` 도우미의 **날씨 지역**에 원하는 지역명(예: `서울`, `부산 해운대구`, `경기 성남시`)을 입력합니다(`node scripts/setup.mjs --weather-location 서울` 형식도 지원).

Home Assistant에 등록한 날씨 통합(`weather.*`)을 대신 쓰고 싶다면 `Setup` 도우미의 날씨 지역에 `ha`를 입력합니다. 네이버 날씨 일시 오류 시에도 HA의 사용 가능한 `weather.*` 엔티티로 자동 대체됩니다. 개인 주소나 위경도는 이 저장소에 들어 있지 않습니다. 24시간 이력과 최근 7일 집계에는 HA Recorder에 실제로 보관된 센서 기록이 필요합니다. USB로 구동하는 HA는 데이터 공간(2·4·8 GB)이 정해져 있으므로 화면의 남은 공간을 확인하세요. 기록이 없으면 과거 값을 만들어 표시하지 않습니다.

## 8. 패널 로그인

홈패널은 HA에 직접 접속하지 않습니다. PC에서 실행하는 **패널 서버**가 HA의 정보를 받아 TV에 전달합니다. 서버가 없다면 [Mac](INSTALL_KO.md)·[Linux](LINUX_KO.md)·[Windows](WINDOWS_KO.md) 문서에서 준비와 설정을 먼저 마칩니다.

### PC에서 HA에 연결

서버에서 패널을 실행한 뒤 해당 컴퓨터의 브라우저로 `http://localhost:4173`을 열고 **Home Assistant 연결**을 선택합니다. 본인의 HA 로그인 화면에서 인증하면 로컬 패널로 돌아옵니다. Windows는 WSL 서버를 켠 상태로 Windows 브라우저에서 같은 localhost 주소를 사용합니다. OAuth 인증정보는 이 설치 폴더의 비공개 `runtime/`에 저장되며 Git에는 포함하지 않습니다.

### LineageOS를 설치한 TV를 서버에 연결

Android 앱을 빌드하거나 USB로 설치하는 단계는 필요하지 않습니다. 홈패널이 이미 들어 있습니다.

1. 패널 서버를 설정할 때 **단말 주소**에 이 TV의 집 내부 IPv4 주소를 입력합니다. 서버는 여기에 적힌 TV의 접속만 받아들입니다. 공유기에서 두 주소를 고정해 두세요.
2. TV에서 **설정 → 홈설정 → 패널 주소 설정**을 엽니다.
3. **홈패널 서버 주소**에 `서버 IPv4:4181`을 입력합니다.
4. **기기 인증 토큰**에는 서버의 `runtime/legacy/device.json`에 있는 `token` 값을 입력합니다. 이 값은 비밀번호와 같으니 공유하지 마세요.
5. **저장**을 누르고 홈설정에서 연결 상태를 확인합니다. [홈패널 사용법](../hardware/lineage-port/targets/android-16-tv/apps/HomePanelTV/README.md)

### 확인

연결 후 다음을 순서대로 확인합니다.

- 패널에 본인 방 이름과 실제 온습도가 보입니다.
- 사용할 장면의 엔티티 ID를 설정했고 해당 장면이 HA에서도 실행됩니다.
- 기기 연결이 끊기면 오래된 값을 실시간 값으로 표시하지 않습니다.
- TV에서도 같은 방과 센서가 보이고 리모컨으로 선택할 수 있습니다.

HA나 제조사 로그인 실패는 해당 HA 통합에서 먼저 해결합니다. 이 프로그램은 계정 인증이나 유료 서비스 가입을 대신하지 않습니다.

## 9. Home Assistant 원격 복귀·음성 연동 (선택)

[순정 Android에 설치한 관리형 패널](INSTALL_KO.md)에만 해당합니다. LineageOS의 홈패널에는 필요하지 않습니다. CT1105-SB가 실수로 KT 홈 화면으로 나갔을 때 Home Assistant 대시보드 버튼이나 음성 명령(`"홈패널로 복귀"`)으로 홈 패널을 다시 불러올 수 있습니다.

HA의 `secrets.yaml`과 `configuration.yaml`을 고쳐야 하므로 USB로 구동하는 HA에서는 설정할 수 없습니다. 그때는 리모컨 `9999`나 [서버 PC의 복귀 버튼](OPERATIONS_KO.md#홈-화면으로-나갔을-때-복귀하기)을 쓰세요.

1. 서버에서 `runtime/panel-maintenance/ha-return.json` 파일의 `token` 값을 확인합니다. 이 토큰은 원격 복귀 전용이며 단말 업데이트 토큰과 분리되어 있습니다. 파일 내용과 토큰은 GitHub이나 외부에 공유하지 않습니다.
2. HA의 `secrets.yaml`에 인증 헤더를 추가합니다:

```yaml
home_panel_return_url: "http://<서버_IP>:4186/v1/return-home"
home_panel_return_header: "Bearer REPLACE_WITH_HA_RETURN_TOKEN"
```

3. HA의 `configuration.yaml`에 `rest_command`를 등록하고 HA를 다시 불러옵니다:

```yaml
rest_command:
  home_panel_return:
    url: !secret home_panel_return_url
    method: post
    content_type: "application/json; charset=utf-8"
    headers:
      Authorization: !secret home_panel_return_header
    payload: '{"source":"ha"}'
  home_panel_return_voice:
    url: !secret home_panel_return_url
    method: post
    content_type: "application/json; charset=utf-8"
    headers:
      Authorization: !secret home_panel_return_header
    payload: '{"source":"voice","command":"홈패널로 복귀"}'
```

4. HA 자동화에 Assist 문장 트리거를 추가하면 음성으로 `"홈패널로 복귀"`를 말했을 때 자동으로 호출됩니다:

```yaml
alias: "홈패널로 복귀"
trigger:
  - platform: conversation
    command:
      - "홈패널로 복귀"
      - "홈 패널로 복귀"
      - "홈패널로 복귀해줘"
action:
  - service: rest_command.home_panel_return_voice
mode: single
```

같은 네트워크(사설 IPv4 LAN)의 HA에서 호출해야 하며, 서버의 4186 포트가 실행 중이면 단말이 약 2~3초 안에 홈 패널 화면으로 복귀합니다.
