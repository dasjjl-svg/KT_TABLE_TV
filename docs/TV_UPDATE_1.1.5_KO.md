# KT 테이블TV v1.1.5 업데이트

**CT1105-SB와 CT1105-LW에 같은 설치 파일을 사용합니다.** 외장 색상이 달라도 커널 구조가 같은 두 모델입니다. 기기 라벨을 먼저 확인하세요. 공통 제품명과 장치 트리 때문에 LW에서도 SB로 표시될 수 있습니다. CT1105-BW, 접미사가 없는 CT1105와 CT1100 계열은 대상에서 제외합니다.

[Windows x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/KT-TableTV-OneClick-Windows-x64.exe) · [macOS Intel·Apple Silicon](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/KT-TableTV-OneClick-macOS.zip) · [Linux x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/KT-TableTV-OneClick-Linux-x64) · [Linux ARM64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/KT-TableTV-OneClick-Linux-arm64) · [설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.5/CT1105-SB-LW-USB-Installer-v1.1.5.zip)

## 1.1.4에서 설정을 유지하는 방법

1. 앱 데이터와 계정을 별도로 백업합니다. 설치 화면에서 만드는 백업에는 사용자 영역이 없습니다.
2. 빈 MBR·FAT32 USB에 [딸깍툴](../tools/usb-oneclick/README.md)로 1.1.5 전체를 준비하세요. 예전 USB에 새 커널만 덮어쓰면 안 됩니다. 직접 준비하려면 설치 ZIP 전체를 USB 맨 위에 풉니다.
3. 기존 LineageOS에서는 순정용 SmartFactory 단계를 건너뜁니다. [USB 설치 매뉴얼](USB_INSTALL_KO.md)의 4단계에서 **설정 유지하고 설치**를 고릅니다. 이 항목이 없으면 **취소**합니다. 초기화 설치는 계정·앱·설정을 지웁니다.
4. 설치 도중 USB를 빼거나 전원을 끄지 마세요. 완료 표시 뒤 USB를 빼고 재부팅합니다. 앱 설치가 끝나면 Wi-Fi 서비스 준비를 위해 3분 정도 기다렸다가 수동으로 한 번 더 재시작합니다.

순정 TV는 [설치 매뉴얼](USB_INSTALL_KO.md)을 처음부터 따라야 합니다. 순정에서 설치하면 데이터가 지워집니다. 설치 USB로 순정 복귀는 지원하지 않습니다. 부팅 실패 시 UART 복구가 필요할 수 있습니다.

## 커널과 설치 경로

| 항목 | v1.1.4 | v1.1.5 |
| --- | --- | --- |
| 설치 후 커널 | 6.12.96-4k `#35-lcd-c03-qbs7-r7` | 6.12.96-4k `#51x1-ir4-lk3-cpu26ro` |
| CPU 자동 클럭 | 기본 정책에서 400 MHz 하한과 5 ms | 보호 조건 통과 시 600 MHz 하한과 10 ms |
| 부팅 파일 | Android boot v0, 16 KiB 페이지 | 같은 형식, CPU26과 변경된 장치 트리 및 램디스크 |
| 부팅·시스템 영역 | p8 fastplay 40 MiB, p15 system 800 MiB | 배치 유지, 32 MiB 부팅 파일과 800 MiB 시스템 파일 갱신 |
| 기존 사용자 환경 | p19 userdata | 설정 유지 설치 시 사용자 영역 초기화 생략 |

USB에서 실행하는 `ct1105.img`와 TV에 설치하는 `ct1105/boot.img`는 역할이 다릅니다. 두 버전의 USB·내장 부팅 경로는 같은 19개 파티션을 참조합니다. 환경 파일과 BL31, 초기 부팅 프로그램을 유지했고 장치 트리의 후면 LED 관련 항목과 램디스크 끝 주소를 반영했습니다. 내장 커널 두 빌드의 외부 모듈용 심볼 16,313개와 각 CRC가 일치했습니다.

- PC에서는 ZIP과 내부 파일 11개의 크기 및 SHA-256을 대조합니다. USB에 쓴 뒤 다시 읽습니다.
- 순정용 앱은 설치 프로그램과 파일 목록을 확인하고, TV 설치 프로그램은 고정된 목록과 각 파일의 크기·해시, 대상 파티션 이름·위치·크기를 확인합니다.
- 설정 유지 모드에서는 시스템, 부팅 이미지, 부팅 설정, 설치 명령 순서로 기록하고 각 영역을 다시 읽습니다. 백업용 p9에 기록하지 않습니다. 설치 중 전원 손실에 대한 원자적 복구는 보장하지 않습니다.
- 첫 부팅에서는 동기화 파일 17개 중 바뀐 `voice_boot.sh`가 반영됩니다. 시스템에서 CPU 정책 스크립트를 먼저 복사한 뒤 `start.sh`를 교체합니다. 복사가 실패하면 새 스크립트 실행을 보류하고 다음 호출 때 다시 시도합니다. 기존 W6 갱신 조건에 CPU26을 추가했습니다.
- [v1.1.4 앱과 코덱 구성](TV_UPDATE_1.1.4_KO.md)을 이어갑니다. CPU26 기반 커널에는 전원 관리, USB 복귀, Wi-Fi와 IR 보정이 포함됩니다. 깊은 절전은 차단되어 있고 무선 절전 복귀 안정성은 검증 중입니다.

## CPU 보호와 시험 범위

[온도 그래프와 개발 커널별 비교](port-status/benchmarks.md#cpu26-자동-클럭과-온도) · [13분 실측 표본 3,121개 CSV](port-status/cpu26.csv)

부팅 완료 후 [CPU 정책 스크립트](../hardware/lineage-port/targets/android-16-tv/host/panel-helpers/ct1105_cpu21.sh)가 커널, 전압 잠금, 온도와 센서 상태를 확인합니다. 조건이 맞으면 schedutil에서 600~1,596 MHz와 10 ms 제한 간격을 사용합니다. 10 ms는 주파수 요청 사이의 제한값입니다. 온도 보호가 우선입니다. CPU 전압 쓰기는 잠겨 있으며 표시되는 1.15 V는 레지스터 설정값입니다. 물리 전압은 계측하지 않았습니다. GPU 전압 제어도 활성화하지 않았습니다.

| 시험 | 확인한 결과 |
| --- | --- |
| SB 개발기의 CPU26 커널 | 13분 혼합 부하에서 전환 32,751회, 보호 보류 0회, 한 눈금 불일치 5회 모두 재검사로 복구 |
| 부하 시험 밖의 보호 동작 | 부팅 중 1회와 별도 대기 22초 시점 1회 보류 후 복구. 별도 대기 시험은 그 시점에 중단 |
| PC 모의 업데이트 | 1.1.4와 1.1.5 배포 파일로 [설치 코드](../hardware/usb-installer/upgrade/verify_114.py)를 임시 파일에 실행. 설정 유지 및 같은 버전 재설치 통과. 이전 파일 혼합, 용량 부족, 위치 변경, 대상 외 모델은 쓰기 전 중단 |
| 이번에 시험하지 않은 범위 | 실제 USB 메모리 작성과 새 배포본 전체의 TV 설치·부팅, LW 실기, Windows·Linux에서의 실제 드라이브 선택과 복사 |

설치 프로그램은 장치 트리에서 케이스 색상을 판별할 수 없습니다. 다른 모델에 사용하지 마세요. 위 모의 시험은 각 TV의 데이터 보존이나 실기 부팅을 보장하지 않습니다.
