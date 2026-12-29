# CT1105-SB 패널용 TV 설정

Android 16의 TvSettingsTwoPanel에 전용 화면을 추가합니다. 기존 [첫 Wi-Fi 연결 수정](../TvSettingsFirstJoin/README.md)을 포함한 버전에서만 빌드합니다. 원본의 두 DEX, 리소스, 권한을 유지하고 패널용 클래스를 `classes3.dex`에 넣습니다. 매니페스트에는 외부 앱에 공개하지 않는 부팅 수신기 하나를 추가합니다. 컴파일에 쓰는 `stubs`는 설치 파일에 포함되지 않습니다.

| 설정 메뉴 | 기능 |
| --- | --- |
| 네트워크 및 인터넷 | Wi-Fi 아래에서 블루투스 연결과 테이블 TV 리모컨을 관리합니다. 리모컨 서비스 상태를 바꾸려면 기존 Android 확인 화면을 거칩니다. |
| 홈설정 | 패널 주소, 연결 상태, 실시간 데이터 새로고침을 관리합니다. |
| 화면 및 소리 | 오른쪽 밝기 조절 패널, 화면 보호기, 글자 크기와 굵기, 색상 보정, 고대비 텍스트, [음향 모드](../HomePanelTV/README.md#음향-모드), 시스템 사운드, 오디오 설명, 자막을 제공합니다. |
| 앱 및 저장소 | 맨 위에 내부 데이터 영역 사용량과 총량을 표시합니다. 선택하면 저장소 관리가 열립니다. 아래에는 기본 앱 목록과 앱 관리 및 권한이 있습니다. |
| 시스템 → 키보드 | 키 반복 지연과 바운스 키를 조정합니다. 별도 입력 연습 화면 없이 테이블 TV 키보드로 한글과 영문을 입력합니다. |
| 시스템 → 접근성 | 행동을 취할 시간과 나머지 접근성 서비스를 관리합니다. |

**네트워크 및 인터넷 → 블루투스 연결**에서 확인을 누르면 같은 화면에 이 기기의 이름과 페어링 가능한 기기, 등록된 기기가 펼쳐집니다. 블루투스가 켜져 있으면 주변 기기를 검색합니다. 꺼져 있으면 **블루투스 켜기**를 선택합니다. 검색된 기기를 선택하면 페어링을 시작합니다. 시스템 정책으로 사용이 제한되거나 어댑터를 찾지 못하면 기기 이름과 제한 사유를 표시하고 검색을 시작하지 않습니다.

밝기 미리보기는 설정 창에만 적용됩니다. 확인을 누르면 저장되고, 뒤로가거나 다른 항목으로 이동하면 취소됩니다. 화면이 바뀌면 리모컨과 터치 처리를 원래 설정 화면으로 돌려줍니다.

화면 보호기는 Android의 기본 선택 화면과 시작 시간 설정을 사용합니다. 기존 이미지에서 부팅 스크립트가 `stay_on_while_plugged_in`을 15로 강제하면 `PanelBootReceiver`가 한 번 해제합니다. 설치된 대기 시계가 선택되어 있고 유휴 시 자동 시작이 활성화된 경우에만 동작합니다. 부팅 스크립트가 늦게 실행되는 경우를 위해 최대 2분간 첫 변경을 기다리며, 개발자 옵션에서 선택한 다른 전원 값은 유지합니다.

## 항목 미리보기

HomePanelTV 0.76과 TvSettingsDietOverlay 2.6을 함께 사용합니다. 화면 출력 및 HDMI, 화질 모드, 시력 보호, 음향 모드, 홈설정의 세 항목과 블루투스 연결에 커서를 놓으면 선택지가 오른쪽에 표시됩니다. **확인**으로 편집하거나 실행합니다. 블루투스 연결은 기존 목록을 펼칩니다.

- `PanelPreviewFragment`는 선택 항목별로 서로 다른 인수를 받아 미리보기를 갱신합니다. `PanelPreviewPreference`는 확인과 오른쪽 키를 홈패널의 편집 화면으로 연결합니다.
- 화질과 음향은 홈패널에서 마지막으로 적용한 상태를 표시합니다. HDMI는 출력 상태만 조회합니다. 기기 검색, 패널 새로고침, 네트워크 연결 확인은 커서를 옮기는 동안 실행되지 않습니다. 주소와 토큰은 미리보기에 표시하지 않습니다.
- 설정 앱을 먼저 설치하고 메뉴를 마지막에 설치합니다. 미리보기 클래스가 없는 설정 APK는 2.6 패널 메뉴와 호환되지 않습니다.

## 설정 화면 디자인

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
