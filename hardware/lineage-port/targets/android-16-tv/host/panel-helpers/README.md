# CT1105-SB · CT1105-LW · CT1105 홈패널 서비스

**v1.1.8** (v1.1.7과 같은 파일)　[6개 논리 영역](../../../../../../hardware/usb-installer/roles/README.md)에서 패널 프로그램은 vendor에 있고 공통 [첫 부팅 스크립트](../../../../../../hardware/usb-installer/roles/ct1105_voice_boot.sh)는 system_ext에 있습니다. 구형 KT의 CT1105 표기도 검사하되 커널과 SoC 확인을 유지합니다.

v1.1.5의 [start.sh](start.sh)는 부팅 완료 시 기본 설정 적용 뒤 [ct1105_cpu21.sh](ct1105_cpu21.sh)를 호출합니다. 이 파일명은 CPU21부터 이어진 정책 이름입니다. CPU26에서 제품·커널·온도·센서 상태와 전압 잠금을 확인하면 하한을 600 MHz, schedutil 제한 간격을 10 ms로 맞춥니다. 조건 불일치 시 변경을 건너뛰고 패널 서비스는 계속 시작합니다. CT1105-BW는 모델과 커널 이름이 조건에 없어 이 변경을 건너뜁니다. CPU 최대 주파수와 전압은 이 스크립트에서 바꾸지 않습니다.

[HomePanelTV 0.88](../../apps/HomePanelTV/README.md)의 화질 모드와 시력 보호는 `ct1105_pqd`를 사용합니다. 이 서비스는 홈 앱의 UID를 확인하고 [W8 LCD 커널](../../kernel/ct1105-sb/w8-lcd/README.md)의 `/dev/ct1105-pq`에 설정을 전달합니다. 화질 장치가 없는 경우에도 HDMI, 대기 시계, USB 미디어 서비스는 시작됩니다.

음향 설정은 `ct1105_qbsd`를 통해 `/dev/ct1105-qbs`에 전달합니다. 처음에는 원음으로 재생합니다.

## 빌드

macOS 또는 Linux에서 `ANDROID_NDK_HOME`을 Android NDK r30 경로로 지정합니다. 이 디렉터리에서 출력 경로를 넘겨 빌드합니다.

```sh
./build_helpers.sh ./out
```

32비트 Android용 실행 파일 일곱 개(`ct1105_usb_music`, `ct1105_lcd_clock`, `ct1105_hdmid`, `ct1105_pqd`, `ct1105_qbsd`, `ct1105_ird`, `ct1105_ir`)와 `start.sh`가 만들어집니다. v1.1.5 단일 시스템을 재현할 때는 `/system/etc/ct1105/`에 이 파일들과 `ct1105_cpu21.sh`를 넣고 기존 `ntfs3.ko`를 유지합니다. [패널 동기화 스크립트](../../../../../usb-installer/upgrade/panel.sh)가 부팅 시 `/data/local/ct1105-panel/`에 복사하고 실행 권한을 설정합니다. 커널 모듈과 `ct1105_cpu21.sh`는 이 빌드의 출력에 포함되지 않습니다. `start.sh`는 `ct1105_cpu21.sh`가 root 소유이고 권한이 0755일 때만 실행합니다.
