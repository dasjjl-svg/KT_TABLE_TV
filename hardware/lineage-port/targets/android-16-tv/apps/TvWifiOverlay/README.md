# CT1105-SB 와이파이 일시 거절 재시도

v1.1.7과 [v1.1.8](../../../../../../docs/TV_UPDATE_1.1.8_KO.md)의 첫 부팅 스크립트는 `org.ct1105.wifi.retry` 오버레이를 활성화합니다. 아래 커널 #35 시험과 이후 [W6 서비스](../../host/wifi-w6/README.md)의 재시도 조건, [절전 후 연결](../../../../../../docs/WORK_IN_PROGRESS_KO.md#전원과-wi-fi)은 구분해서 확인하세요.

LineageOS 23.2 커널 #35에서 `org.ct1105.wifi.retry`를 추가해 사용한다. TV에 포함된 정적 오버레이 `com.android.tv.overlay.wifi.resources`는 변경하지 않는다. 별도 APK는 매니페스트와 정수 리소스 하나로 구성한다.

이 TV의 Wi-Fi 서비스는 상태 30을 받은 경우 `REASON_AP_UNABLE_TO_HANDLE_NEW_STA`를 기록했다. 기존 차단 이력이 없는 접속점에서 이 분류의 초기 차단 기준을 1회에서 3회로 올린다. 정상 연결로 연속 차단 이력이 초기화된다. 이미 연속 차단된 접속점은 더 일찍 차단될 수 있다. 기본 차단 시간은 300초다. 모든 접속점의 같은 오류 분류에 적용된다.

## 빌드와 적용

Android SDK Platform 36, Build Tools 36.0.0, Platform Tools 및 JDK 17 이상이 필요하다. `ANDROID_HOME`에 SDK 루트를 지정하고 프로젝트 루트에서 실행한다. 대상 TV를 `ANDROID_SERIAL`로 지정하고, 이 빌드에 해당하는 로컬 플랫폼 서명 키의 확장자를 제외한 경로를 `KEY_PREFIX`로 지정한다. SDK 36으로 빌드하고 해당 ROM에서 지원하는 플랫폼 서명 호환 오버레이로 설치한다. target SDK 36인 별도 데이터 패키지는 이 환경에서 `STATE_NO_IDMAP`이었으며, 이 빌드는 target SDK 28로 검증했다.

```sh
set -eu
: "${ANDROID_HOME:?set the Android SDK root}"
: "${ANDROID_SERIAL:?select the CT1105-SB}"
: "${KEY_PREFIX:?local platform signing key prefix}"
test "$(adb shell getprop ro.product.device)" = ct1105_sb_android16
app=hardware/lineage-port/targets/android-16-tv/apps/TvWifiOverlay
out="$(mktemp -d)"
adb pull /system/product/overlay/TvWifiOverlay.apk "$out/original.apk"
python3 -B "$app/build.py" "$out/original.apk" "$ANDROID_HOME" \
    "$KEY_PREFIX" "$out/WifiRetry.apk"
adb install -r "$out/WifiRetry.apk"
adb shell cmd overlay enable --user 0 org.ct1105.wifi.retry
adb shell cmd overlay lookup --user 0 com.android.wifi.resources \
    com.android.wifi.resources:integer/config_wifiBssidBlocklistMonitorApUnableToHandleNewStaThreshold
```

적용값이 `3`이면 TV를 재부팅한다. Wi-Fi 서비스가 실패 기준을 처음 읽을 때 메모리에 저장하기 때문이다. 부팅이 끝나면 같은 조회 명령으로 다시 확인한다. 빌드 스크립트는 기존 APK 해시, 서명 일치 여부, 리소스 목록과 실행 코드 부재를 확인한다.

## 원복

별도 패키지만 제거한다. 재부팅 후 위 조회 결과가 `1`로 돌아오는지 확인한다.

```sh
adb uninstall org.ct1105.wifi.retry
adb reboot
```
