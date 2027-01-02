# CT1105-SB W5 Wi-Fi 변경분

**이전 버전 참고용**　W5는 v1.1.1·1.1.2의 서비스 변경입니다. v1.1.1의 USB는 화면 문제로 사용을 중단했습니다. [v1.1.8 설치](../../../../../../docs/USB_INSTALL_KO.md)에는 [W6 서비스](../wifi-w6/README.md)가 들어 있어 W5를 별도로 적용할 필요가 없습니다.

[사용자 안내와 재연결 결과](../../../../../../docs/CT1105_W5_KO.md)

- [커널 패치](kernel/0006-ct1105-auth30.patch)는 W4 변경분이 반영된 Linux 6.12.96의 `net/mac80211`을 대상으로 합니다. 관리 프레임의 처리 순서와 모듈 빌드 목록에 변경이 있습니다. 추가한 커널 코드와 C 시험은 GPL-2.0-only입니다.
- [Android 서비스 정책](framework/Ct1105W5.java)과 [연결 지점 패치](patches/w5-framework.patch)는 Android 16 Wi-Fi 서비스용입니다. 패치는 Android 서비스의 smali 파일을 대상으로 하며 AOSP Wi-Fi의 기존 코드에는 Apache-2.0이 적용됩니다. [입력 파일 해시](framework/smali-base.json)를 먼저 대조합니다. 변경하는 클래스는 3개이며 정책 클래스 1개를 추가합니다.
- 기존 `service-wifi.jar`의 SHA-256은 `9c42a3cbf224e5c4436c2b20a92c334899273ecaeaf3f91238b80a9baf05cf93`입니다. W5 결과는 `1534a0603df2b4688d6dfc0895af4a31e770a2a024ffa7e7f8db625607b92daf`입니다. 업데이트 모듈은 시스템과 호환되는 Wi-Fi APEX 빌드와 서명이 필요합니다. 이 폴더에는 원본 이미지, 서비스 바이너리 또는 서명 자료가 없습니다.

## PC에서 확인하기

Python 3, Clang, JDK 11 이상이 필요합니다. 이 디렉터리에서 실행합니다.

```sh
python3 -B tests/check.py
```

[집계값](tests/reconnect.json)에서 16회의 주소 확인 시간과 인증 일시 거절 5건의 중앙값을 다시 계산합니다. 이전 W3의 중앙값은 비교를 위한 요약값입니다. 커널 패치에서 C 코드와 수신 분기문을 추출해 모의 장치에서 검사한 후, C 출력값을 Java 정책에 전달합니다. 임시 디렉터리 안에서 만든 파일로 커널의 읽기 경로를 대체합니다. 스텁과 합성 주소는 시험 전용입니다.

[분기 검사기](tests/dispatch.py)는 별도로 준비한 W5 적용 후의 smali 디렉터리를 인자로 받습니다. 자동 시험에는 이 파일을 사용하는 서비스 재조립이나 Android 런타임 실행이 포함되지 않습니다.

[프로젝트의 외부 소프트웨어 고지](../../../../../../THIRD_PARTY_NOTICES.md)
