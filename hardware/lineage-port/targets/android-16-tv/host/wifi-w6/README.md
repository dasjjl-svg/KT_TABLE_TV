# CT1105 Android Wi-Fi 서비스 W6

v1.1.3에서 도입해 [v1.1.8](../../../../../../docs/TV_UPDATE_1.1.8_KO.md)까지 같은 서비스를 유지합니다. **CT1105-BW에는 적용되지 않습니다.** [부팅 스크립트](../../../../../usb-installer/roles/ct1105_voice_boot.sh)가 확인하는 커널 빌드 이름에 BW 커널이 없어 Android의 기본 Wi-Fi 서비스를 그대로 씁니다. 초기 앱 설치가 끝나면 약 3분 뒤 직접 재시작하세요. [재연결 시험](../../../../../../docs/port-status/benchmarks.md#wi-fi-재연결)은 이전 개발기 기록입니다. 후속 `#55w1`의 [절전 복귀](../../../../../../docs/WORK_IN_PROGRESS_KO.md#전원과-wi-fi)는 이번 USB에 포함하지 않았습니다.

v1.1.3에서 W6는 [W8 커널](../../kernel/ct1105-sb/w8-lcd/README.md)과 함께 사용합니다. 인증 요청이 일시적으로 거절된 경우(status 30) 커널 기록과 직전 연결의 AP·주파수가 일치하고 Android의 연결 정책이 허용할 때만 직전 채널을 한 번 우선 검색합니다. 조건을 충족하지 않거나 우선 검색이 실패하면 Android의 기본 검색 절차를 따릅니다. 공유기가 지정한 재시도 제한은 유지합니다.

## 소스 적용

1. Android 16의 원본 `service-wifi.jar`에서 [입력 파일 해시](framework/smali-base.json)와 일치하는 smali 파일을 준비합니다.
2. 원본 smali 트리 최상위에서 [W6 패치](patches/w6-framework.patch)를 `patch -p1`로 한 번 적용합니다. W5 변경분도 포함하므로 W5 패치와 중복 적용하지 마세요.
3. [정책 클래스](framework/Ct1105W5.java)를 같은 서비스에 포함합니다. 기존 호출부와 호환되도록 W6에서도 클래스 이름은 `Ct1105W5`를 유지합니다. AOSP Wi-Fi의 기존 코드에는 Apache-2.0이 적용됩니다.

## 설치본 식별

Wi-Fi APEX의 Android 버전 코드는 W5와 W6 모두 `361099999`입니다. 설치본은 다음 SHA-256으로 구분할 수 있습니다.

| 파일 | SHA-256 |
| --- | --- |
| 원본 `service-wifi.jar` | `9c42a3cbf224e5c4436c2b20a92c334899273ecaeaf3f91238b80a9baf05cf93` |
| W6 `service-wifi.jar` | `7c56dcd14d94af52c9c6eef3c8fe77b390ea6153478c66c569900533d5511fc5` |
| W6 Wi-Fi APEX | `1c0f73ae7f377cc774e6e82594c566bb43de4c6283b3079496a9580427ee1431` |
