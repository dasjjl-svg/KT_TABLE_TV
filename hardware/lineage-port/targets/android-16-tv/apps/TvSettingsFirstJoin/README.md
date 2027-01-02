# CT1105-SB TV 설정의 첫 Wi-Fi 연결

**v1.1.8** (v1.1.7과 같은 앱)　이 변경은 [TV 설정 1.0 개정판](../TvSettingsPanel/README.md)에 포함됩니다. 첫 연결 화면과 [무선 서비스의 재시도](../../host/wifi-w6/README.md)는 구분합니다. 초기 앱 설치 후 약 3분을 기다렸다가 한 번 더 재시작해야 W6가 적용됩니다. CT1105-BW에는 W6가 적용되지 않습니다. [첫 부팅 안내](../../../../../../docs/USB_INSTALL_KO.md#5단계--첫-부팅)

기준은 [LineageOS 23.2의 ConnectState.java](https://github.com/LineageOS/android_packages_apps_TvSettings/blob/4c6b6b8363344ae10ef210e4266d72e97ef706fa/Settings/src/com/android/tv/settings/connectivity/setup/ConnectState.java)다. 앱 버전은 Android 16 API 36용 TvSettingsTwoPanel 1.0이다. 이 디렉터리는 TvSettings에 통합할 소스와 호스트 테스트를 제공한다. 독립 설치용 앱과 서명 자료는 포함하지 않는다.

## 근거

- 원본은 save 성공 콜백 직후 WifiEntry에 새 설정이 반영됐는지 확인하지 않고 연결을 시도한다. 연결 실패 진단 중에도 getWifiConfiguration()이 null일 때 처리하지 않는다.
- 연결 콜백이 실패하면 실제 네트워크를 확인하지 않고 실패 화면을 띄운다. DHCP 실패 분기에는 실패 알림이 두 번 있다. 종료 시 성공 플래그가 없으면 다른 AP까지 끊을 수 있다.
- 첫 연결 기기 로그에서 위 경로의 실행을 직접 입증하지 못했다. Wi-Fi 라디오나 공유기에 대한 진단 결과는 아니다.

## 수정 동작

저장된 항목과 미저장 항목이 함께 보이면 선택한 네트워크 ID와 일치하는 항목을 우선한다. 아직 ID가 없으면 같은 SSID·보안 유형에 유효한 ID가 있는 항목을 우선한다. 저장 직후 목록 갱신 전에도 Android의 저장 목록과 활성 네트워크에서 SSID, 보안 유형, ID가 일치하고 연결이 완료됐으면 바로 성공 처리한다. 성공 콜백과 화면 복귀 시 모두 현재 네트워크 ID와 실제 Wi-Fi 연결 상태를 다시 확인한다. 화면을 닫을 때는 상태 관찰만 중단한다. 인터넷 접속 검증은 요구하지 않는다. 저장 실패와 명시적으로 비활성화된 인증 실패·AP 거절은 실패로 처리한다. 일시적 오류는 최대 15초 동안 매초 다시 확인한다. 전체 60초 한도는 화면 일시정지나 반복 콜백으로 연장되지 않는다. 결과는 현재 연결 화면에 한 번만 보낸다.

## 재현

LineageOS 소스 빌드에서는 `packages/apps/TvSettings/Settings/src/com/android/tv/settings/connectivity/setup/ConnectState.java`를 이 폴더의 수정본으로 교체한다. 이 경우 아래 단독 APK 패키징 도구와 모의 서비스는 필요 없다.

이 폴더에서 Python 3.9 이상과 JDK 17 이상으로 호스트 테스트를 실행한다. 테스트에는 TV와 APK가 필요 없다.

```sh
python3 -B test.py
```

기존 APK에서 연결 화면만 다시 빌드하려면 Android SDK Build Tools 36.0.0과 jadx 1.5.6의 dexlib2가 추가로 필요하다. 입력 APK, 빌드 도구 디렉터리, jadx 라이브러리, 새 미서명 APK 경로를 순서대로 넘긴다.

```sh
python3 -B build.py "$INPUT_APK" "$BUILD_TOOLS" "$JADX_ALL_JAR" "$OUTPUT_APK"
```

- 입력 SHA-256은 `acd7b8fc7cb0663ba36d2d76789d815a36251e6c23f32a8590d206982378dc13`으로 고정했다. 다른 버전은 중단한다.
- 호스트 테스트 102건을 실행했다. fixtures.py는 컴파일과 테스트에만 쓰고 APK에는 포함하지 않는다. 변경한 내부 클래스의 앱 및 AndroidX 메서드 참조 113건, ZIP 정렬, DEX 체크섬, 서명 파일과 classes.dex를 제외한 모든 항목의 동일 여부를 확인했다.
- 미서명 APK는 동일한 시스템 서명과 기존 프로필·사전 컴파일 산출물 재생성이 필요하다. 시스템 통합 후 실제 새 네트워크 연결, 잘못된 비밀번호, DHCP 지연, 뒤로 가기와 재시도를 TV에서 확인해야 한다. 실기기 검증 전에는 증상 해소를 확정할 수 없다.

미서명 v3 APK를 두 번 빌드해 바이트 단위 일치를 확인했다. SHA-256은 `a410666cbe76763ddd4e311effc08d1c9bb0323c72693712265b531b620f7a6d`이다.

## API 36 WPA2/WPA3 동시 지원

v3는 저장이 끝났지만 WifiTracker가 아직 네트워크 ID를 모르는 구간에서만 PSK와 SAE의 전환을 인정한다. 활성 네트워크의 ID와 선택한 SSID가 모두 일치하는 저장 항목에서 두 방식이 각각 활성화됐는지 확인한다. 서로 다른 ID나 SSID, 비활성 상태, 미지원 방식, 암호 없는 네트워크는 PSK 또는 SAE로 간주하지 않는다. 두 방식이 실제로 같은 경우 기존의 일치 조건을 유지한다. 이미 ID를 확인한 연결의 판정은 v2와 같다.

Android 16의 Wi-Fi 구현에서 확인한 동작은 다음과 같다.

- service-wifi.jar의 WifiConfigurationUtil.addPskUpgradableSecurityTypeIfNecessary는 PSK 프로필에 SAE를 자동 추가할 수 있다. shouldOmitAutoUpgradeParams는 업그레이드 비활성 시 자동 추가 항목을 생략할 수 있다.
- WifiServiceImpl.getConfiguredNetworks의 convertMultiTypeConfigsToLegacyConfigs 호출은 한 설정을 같은 ID의 보안 방식별 항목으로 분리할 수 있다. 따라서 단일 항목과 분리된 두 항목을 모두 검사한다.
- framework-wifi.jar의 WifiConfiguration.getSecurityParams(int)는 해당 방식의 사본 또는 null을 반환한다. SecurityParams.isEnabled()는 자동 추가 여부와 별개로 현재 활성 상태를 나타낸다. 기존 TvSettings는 플랫폼 비공개 API를 쓰는 시스템 앱이며 매니페스트와 권한은 변경하지 않았다. 일반 SDK 앱에서 호출할 수 있는 공개 API는 아니다.

실제 WPA2/WPA3 전환 공유기에서의 첫 저장은 확인하지 못했다.
