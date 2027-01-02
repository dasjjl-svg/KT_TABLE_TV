# CT1105-SB · CT1105-LW v1.1.6 업데이트

> **보존용 기록**　이 문서는 v1.1.6의 변경 내역과 당시 설치 순서입니다. 현재 버전은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)이고 설치는 [USB 설치 매뉴얼](USB_INSTALL_KO.md)을 따릅니다.
>
> **지금과 다른 점**　이 버전에서 v1.1.8로 설정을 유지하고 올리는 과정은 파일로만 재현했습니다. 실제 TV에서는 확인하지 않았습니다. **설정 유지하고 설치**가 화면에 없으면 취소하세요. 아래의 “백업으로 자동 복원할 수 없다”는 이미 설치한 TV의 시스템 백업 이야기이며 지금도 같습니다. 그와 별도로 v1.1.8부터 설치 전에 순정 백업을 만든 TV는 [USB로 순정을 복원](STOCK_RESTORE_KO.md)할 수 있습니다. CT1105-BW는 v1.1.8에서 실험적으로 지원합니다. **CT1105-LW는 [확인 중](USB_INSTALL_KO.md#기종별-차이)으로 바꿨으니 이 버전을 설치하지 마세요.**
>
> [버전별 기록](README.md#이전-버전)

[설치 파일](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.6) · [USB 만드는 법](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/docs/USB_INSTALL_KO.md) · [1.1.5 변경 사항](TV_UPDATE_1.1.5_KO.md)

**1.1.4와 1.1.5에서 중간 버전 없이 업데이트하는 경로를 제공합니다.** 설치 화면에서 **설정 유지하고 설치**를 선택하세요. 이 경로는 사용자 영역을 초기화하지 않습니다. 빠진 시스템 앱이나 Android가 갱신하는 개별 설정까지 보존되지는 않을 수 있습니다. 이번 통합판은 두 모델 모두 실제 USB 설치와 첫 부팅을 검증하기 전입니다.

## 기존 사용자의 설치 순서

1. 계정 복구 수단과 중요한 파일을 따로 백업하세요. 설치기의 USB 백업에는 민감한 정보가 포함될 수 있습니다. 파일을 공개하지 마세요. **이 버전에는 TWRP가 없으며 설치기에서 이 백업으로 자동 복원할 수 없습니다.**
2. [딸깍툴](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/tag/v1.1.6)로 빈 MBR·FAT32 USB에 1.1.6 전체를 준비하세요. 수동 설치 시 `CT1105-SB-LW-USB-Installer-v1.1.6.zip`을 USB 최상위에 풉니다. 이전 버전의 부팅 파일, 시스템 또는 설치 프로그램이 섞이면 설치가 중단됩니다.
3. 이미 이 프로젝트의 LineageOS를 사용한다면 순정용 `SmartFactory.apk` 실행은 건너뜁니다. [매뉴얼 4단계](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/docs/USB_INSTALL_KO.md)에서 **설치 → 설정 유지하고 설치**를 선택하세요. 유지 항목이 없으면 **취소**하세요. **초기화하고 설치**는 계정·앱·설정을 지웁니다.
4. 설치가 진행되는 동안 전원과 USB를 유지하세요. 완료 안내가 뜨면 USB를 빼고 재부팅합니다. 첫 부팅 때 앱 최적화가 진행되므로 시간이 더 걸릴 수 있습니다. 홈 화면에서 앱 설치가 끝난 뒤 매뉴얼의 Wi-Fi 초기 설정 절차를 따르세요.

순정 TV는 [매뉴얼 3단계](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/docs/USB_INSTALL_KO.md)부터 진행합니다. 순정에서 전환할 때는 초기화가 필요합니다. CT1105-BW와 CT1100은 지원하지 않습니다. LW도 공통 기기 트리 때문에 SB로 표시될 수 있습니다.

## 저장 구조

1.1.4와 1.1.5에서 쓰던 p15 한 곳을 여섯 논리 파티션으로 나눴습니다. **물리 파티션 19개와 p19의 위치·용량은 같습니다.** 새 시스템과 부팅 파일은 한 쌍으로 써야 합니다.

| 위치 | 1.1.6에서 하는 일 |
| --- | --- |
| p8 · fastplay | 40 MiB 중 앞 32 MiB에 새 부팅 파일을 기록합니다. 7단계의 초기화 프로그램과 램디스크를 그대로 사용합니다. |
| p9 · fastplaybak | 위치를 확인하고 쓰지 않습니다. 기존 보조 부팅 영역만으로 복구를 보장하지 않습니다. |
| p15 · system | 581 MiB 지점에서 시작하는 800 MiB 영역입니다. Android의 장치 매퍼가 부팅할 때 여섯 영역을 읽기 전용으로 연결합니다. |
| p14 · p18 · p19 | 설정 유지 설치에서 메타데이터·캐시·사용자 영역을 쓰지 않습니다. 설치 직전 사용자 영역을 다시 확인하며 검사가 실패하면 중단합니다. |
| p2 · p10 | 기존 부팅 설정과 내장 커널 부팅 명령을 기록합니다. |

| 논리 파티션 | 파일시스템 | 용량 | 기존 7단계와 비교 |
| --- | --- | ---: | --- |
| system | 압축 F2FS | 425 MiB | 동일 |
| vendor | 압축 F2FS | 119 MiB | 동일 |
| product | ext4 | 131 MiB | 홈, 브라우저, 입력기, 음성 앱과 설정 오버레이 |
| system_ext | ext4 | 70 MiB | 리모컨과 부팅 스크립트 |
| system_app | ext4 | 7 MiB | 동일 |
| system_priv | ext4 | 13 MiB | 동일 |

논리 영역 합계는 765 MiB입니다. 나머지는 메타데이터 1 MiB, 미할당 2 MiB, 기존 예약 영역 32 MiB입니다. [오프라인 이미지 검사](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/hardware/usb-installer/roles/README.md) · [영역별 SHA-256](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/hardware/usb-installer/roles/layout.json)

### 앱 호환성

7단계 구성의 APK 53개를 유지했습니다. 분리 전 기준본에서 앱 18개와 오버레이 2개를 제외한 구성입니다. [제외된 20개 APK와 패키지명](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/hardware/usb-installer/roles/removed-apps.json)을 확인하세요. TV 채널 목록, 연락처, 사용자 사전, 설정 검색, 백업이나 관리 프로필에 의존하는 기능은 제한될 수 있습니다. 이미 설치한 앱의 사용자 데이터가 남아도 필요한 시스템 서비스가 없으면 앱이 제대로 동작하지 않을 수 있습니다.

## UI9

| 앱 | 버전 | 사용자가 확인할 수 있는 변화 |
| --- | --- | --- |
| HomePanelTV | 0.80 | 홈 하단에 음성 팝업을 띄우고 닫으면 이전 항목으로 돌아갑니다. |
| VoiceServiceTV | 1.11 | 음성 입력 레벨과 처리 상태를 표시합니다. 이미 음성 기능을 설정한 기기만 갱신하고 새 녹음 권한을 부여하지 않습니다. |
| RemoteKeysTV | 1.32 | 음량 키를 길게 눌러 연속 조절하고 작은 영상 창을 확대할 수 있습니다. |
| RemoteHangulIME | 0.16 | 한글·영문·기호 전환과 리모컨 포커스 표시를 다듬었습니다. |
| HomeBrowserTV | 0.14 | 인터넷 아이콘을 바꿨습니다. |
| 설정 오버레이 | 2.8 | 설정과 키보드 메뉴의 아이콘 및 야간 색상을 개선했습니다. |

| 키보드 | 설정 |
| --- | --- |
| ![한글 입력기의 포커스](port-status/images/ui9-keyboard.png) | ![설정의 키보드 메뉴](port-status/images/ui9-settings.png) |

위 화면은 SB 개발기에 UI9 앱을 별도로 적용했을 때 촬영했습니다. 앱 6개의 패키지와 서명, 버전 상승을 대조했습니다. 사용자 영역에 더 높은 버전이 있다면 강제 다운그레이드하거나 데이터를 지우지 않습니다.

## 커널과 검증

[6.12.96-4k 커널과 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/README.md)의 빌드 이름은 `#51x1-lp6-cpu26ro`입니다. CPU 전압 쓰기와 깊은 절전은 차단했습니다. CPU 보호 조건을 충족할 때만 하한 600 MHz, 최대 1,596 MHz, schedutil 전환 간격 10 ms를 적용합니다. [기존 CPU26 측정값](port-status/benchmarks.md#cpu26-자동-클럭과-온도)은 별도 개발기에 해당합니다.

- 딸깍툴로 ZIP과 복사본 11개 파일의 SHA-256을 확인했습니다. [파일 명세](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/tools/usb-oneclick/payload.json)와 [직접 검사 방법](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.6/tools/usb-oneclick/README.md)을 제공합니다.
- 1.1.4·1.1.5 배포 ZIP과 1.1.6 ZIP으로 파일 기반 모의 설치를 진행했습니다. 두 버전 모두 설정 유지 설치와 재설치에서 p9·p14·p18·p19의 시험 데이터가 그대로 남았습니다. 이전 버전 파일 혼용, 이미지 손상, 사용자 영역 식별자 변경은 쓰기 전에 거부했습니다.
- QEMU에서 배포용 커널과 시스템으로 Android `libfs_mgr`의 논리 파티션 6개 연결과 읽기 전용 마운트를 확인했습니다. 파일 및 디렉터리 5,484개 항목과 파일 해시 4,794개를 대조했고 서명 검사를 켠 상태에서 exFAT, UVC, NTFS3 모듈을 불러왔습니다. 이 시험은 Android 프레임워크와 홈 화면까지 구동하지 않습니다.
- 실제 USB 부팅, 앱별 계정·설정 복원, 설치 도중 전원 차단, Wi-Fi·절전 복귀, LW 실기 안정성은 별도 확인이 필요합니다. 설정 유지 설치도 부팅 파일과 시스템을 순서대로 기록하므로 중간에 전원이 끊기면 재설치가 필요할 수 있습니다.
