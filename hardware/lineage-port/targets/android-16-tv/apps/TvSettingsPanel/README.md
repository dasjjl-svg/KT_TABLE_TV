# CT1105-SB 패널용 TV 설정

Android 16의 TvSettingsTwoPanel에 전용 화면을 추가합니다. 기존 [첫 Wi-Fi 연결 수정](../TvSettingsFirstJoin/README.md)을 포함한 버전에서만 빌드합니다. 원본의 두 DEX와 리소스를 유지하고 추가 기능은 `classes3.dex`에 넣습니다. 매니페스트에는 비공개 부팅 수신기와 KT 리모컨 등록 화면, AndroidX 컴포넌트 팩토리 확장, 주변 기기 검색 및 연결 권한을 반영합니다. 컴파일에 쓰는 `stubs`는 설치 파일에 포함되지 않습니다.

| 설정 메뉴 | 기능 |
| --- | --- |
| 네트워크 및 인터넷 | Wi-Fi 아래에서 블루투스 연결과 테이블 TV 리모컨을 관리합니다. 리모컨 서비스 상태를 바꾸려면 기존 Android 확인 화면을 거칩니다. |
| 홈설정 | 패널 주소, 연결 상태, 실시간 데이터 새로고침을 관리합니다. |
| 화면 | 밝기 조절, HDMI 출력, 화질 모드, 시력 보호, [배경화면](../HomePanelTV/README.md#홈-배경화면), 화면 보호기, 글자 크기와 굵기, 색상 보정, 고대비 텍스트를 제공합니다. |
| 소리 | [음향 모드](../HomePanelTV/README.md#음향-모드), 시스템 사운드, 오디오 설명, 자막을 제공합니다. |
| 앱 및 저장소 | 맨 위에 내부 데이터 영역 사용량과 총량을 표시합니다. 선택하면 저장소 관리가 열립니다. 아래에는 기본 앱 목록과 앱 관리 및 권한이 있습니다. |
| 시스템 → 키보드 | 키 반복 지연과 바운스 키를 조정합니다. 별도 입력 연습 화면 없이 테이블 TV 키보드로 한글과 영문을 입력합니다. |
| 시스템 → 접근성 | 행동을 취할 시간과 나머지 접근성 서비스를 관리합니다. |

**네트워크 및 인터넷 → 블루투스 연결**에 포커스를 두면 오른쪽에 메뉴가 미리 보입니다. **오른쪽** 또는 **확인**을 누르면 왼쪽 메뉴는 제자리에 있고 오른쪽에 이 기기의 이름, 페어링 가능한 기기, 등록된 기기가 표시됩니다. 위아래로 기기를 찾아 **확인**으로 선택합니다. **왼쪽** 또는 **뒤로**를 누르면 오른쪽 목록을 닫고 블루투스 연결 항목으로 돌아갑니다.

미리보기에서는 검색을 시작하지 않습니다. 오른쪽 목록을 열 때 블루투스가 켜져 있으면 1분간 주변 기기를 검색합니다. Android가 한 차례 검색을 끝내면 남은 시간 동안 목록을 유지하며 자동으로 다시 검색합니다. **이름 없는 기기 보기**에서 이름이 없는 기기를 펼칠 수 있습니다. 검색 행을 다시 선택하거나 목록을 닫으면 검색을 중지합니다. 꺼져 있으면 **블루투스 켜기**를 선택합니다. 검색된 기기를 선택하면 페어링을 시작합니다. 시스템 정책으로 사용이 제한되거나 어댑터를 찾지 못하면 기기 이름과 제한 사유를 표시하고 검색을 시작하지 않습니다.

이름이 없는 기기는 기본적으로 숨깁니다. 해당 기기가 있을 때만 검색 버튼 아래에 **이름 없는 기기 보기**와 기기 수가 표시됩니다. **확인**을 누르면 목록에 포함되고, **이름 없는 기기 숨기기**를 누르면 다시 숨겨집니다. 새로 검색하거나 목록을 다시 열면 기본 상태로 돌아갑니다. 검색 중에 이름이 확인된 기기는 자동으로 표시됩니다.

밝기 미리보기는 설정 창에만 적용됩니다. 확인을 누르면 저장되고, 뒤로가거나 다른 항목으로 이동하면 취소됩니다. 화면이 바뀌면 리모컨과 터치 처리를 원래 설정 화면으로 돌려줍니다.

화면 보호기는 Android의 기본 선택 화면과 시작 시간 설정을 사용합니다. 기존 이미지에서 부팅 스크립트가 `stay_on_while_plugged_in`을 15로 강제하면 `PanelBootReceiver`가 한 번 해제합니다. 설치된 대기 시계가 선택되어 있고 유휴 시 자동 시작이 활성화된 경우에만 동작합니다. 부팅 스크립트가 늦게 실행되는 경우를 위해 최대 2분간 첫 변경을 기다리며, 개발자 옵션에서 선택한 다른 전원 값은 유지합니다.

## KT 리모컨

화면이 켜지고 잠금이 해제된 상태에서 호환 리모컨의 **홈과 확인을 동시에 3초간** 눌렀을 때 리모컨이 보내는 전용 적외선 신호를 사용합니다. TV는 `hix5hd2-ir`의 스캔 237과 `KEYCODE_PAIRING`이 일치할 때 한 번만 등록을 시작합니다. 일반 홈과 확인은 기존 동작을 유지합니다. 다른 장치의 페어링 키와 후면 F11도 기존 화면을 사용합니다.

등록 화면은 KT 이름이 일치하는 리모컨을 찾습니다. 후보가 하나면 자동으로 등록을 요청하고 여러 대면 선택 목록을 엽니다. 기존 등록은 지우지 않습니다. Android의 권한 및 페어링 확인 화면이 나타날 수 있습니다. HID 입력 프로필 연결을 확인한 뒤 배터리를 읽습니다.

**네트워크 및 인터넷 → 블루투스 연결 → 등록된 기기**에서 해당 기기 이름을 선택하면 기존 상세 화면이 열립니다. **리모컨 찾기** 행에는 배터리 잔량이 표시됩니다. 선택하면 찾기 신호를 보내고, 다시 선택하거나 화면에서 나가거나 12초가 지나면 중지를 요청합니다. 배터리 값은 0~100만 표시합니다. 잔량과 찾기 기능은 각각 BLE 특성 `2A19`와 `2A06`을 지원해야 합니다.

## 설정 화면 디자인

TvSettingsDietOverlay 2.11의 패널용 메뉴는 항목 앞의 아이콘을 없애고 카드 안의 제목과 설명에 왼쪽 여백을 25dp 둡니다. 저장소 사용률은 용량 옆에 표시합니다. 스위치, 선택 표시, 리모컨 포커스와 홈 화면의 설정 버튼은 유지합니다.

[패널 전용 리소스](../TvSettingsDietOverlay/panel-res/values/panel_theme.xml)에서 제목, 본문, 토글과 여백을 설정합니다. 설정 목록의 흰색 카드는 현재 리모컨 포커스입니다. 선택한 항목은 포커스가 사라지면 파란 바탕으로 구분됩니다. 기본 화면과 하위 메뉴가 이 스타일을 공유합니다. 두 패널 너비와 이동 거리는 시스템의 기존 값을 유지합니다.

디자인만 바꿀 때는 현재 패널용 설정 APK를 `--panel-settings-apk`로 지정합니다. 설치된 APK의 해시가 빌드 기록과 같으면 `Ct1105TvSettingsDietRuntime.apk`만 교체합니다.

## 빌드

JDK 17 이상과 Android SDK 36을 사용합니다. 이 폴더에서 아래 명령을 실행합니다. `INPUT_APK`는 처음 보관한 호환 APK 또는 TvSettingsFirstJoin v3 미서명본입니다. `ANDROID_SRC`는 대상 이미지와 같은 서명 환경을 가진 Android 소스 경로입니다. `OUT`은 외부 빌드 디렉터리입니다.

```sh
python3 -B tests/test_panel.py
python3 -B tests/test_bluetooth.py
python3 -B tests/test_clock.py
INPUT_APK="$INPUT_APK" BUILD_TOOLS="$BUILD_TOOLS" python3 -B tests/test_manifest.py
python3 -B ../TvSettingsDietOverlay/tests/test_device_preferences.py
mkdir -p "$OUT"
python3 -B build.py "$INPUT_APK" "$BUILD_TOOLS" "$ANDROID_JAR" "$OUT/unsigned.apk"
SEC="$ANDROID_SRC/build/make/target/product/security"
apksigner sign --key "$SEC/platform.pk8" --cert "$SEC/platform.x509.pem" \
  --v4-signing-enabled false --out "$OUT/TvSettingsTwoPanel.apk" "$OUT/unsigned.apk"
apksigner verify --print-certs "$OUT/TvSettingsTwoPanel.apk"
python3 -B ../TvSettingsDietOverlay/build.py --runtime-overlay --panel-settings-apk "$OUT/TvSettingsTwoPanel.apk"
```

`panel_layouts.py`가 패널용 메뉴를 만듭니다. `--panel-settings-apk`를 생략한 빌드와 정적 오버레이는 확장 클래스가 없는 시스템 이미지용으로, 기존 접근성 및 앱 목록 구조와 밝기 대화상자를 사용합니다. 두 패널 전용 메뉴에는 확장된 설정 APK가 필요합니다. `build-result.json`의 `panel_settings_sha256`으로 조합을 확인합니다.

## 설치와 복원

[설치 순서](../HomePanelTV/README.md)를 따릅니다. 설치 전 원래 APK와 오버레이 상태를 보관하고 앱별로 기존 서명이 맞는지 확인합니다. 메뉴보다 설정 앱을 먼저 설치합니다. 설정 앱을 이전 버전으로 되돌리려면 먼저 `adb shell cmd overlay disable --user 0 org.ct1105.tvsettings.diet`로 패널용 메뉴를 끈 후 원래 설정 APK를 복원합니다. 이전 오버레이도 함께 복원한 뒤 기존 활성 상태로 돌립니다. 앱 데이터 초기화는 필요하지 않습니다.
