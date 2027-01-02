# 1.1.7과 1.1.8의 부팅과 시스템

[v1.1.8 변경 내용](../../../docs/TV_UPDATE_1.1.8_KO.md) · [v1.1.7 검증 결과](../../../docs/TV_UPDATE_1.1.7_KO.md) · [미디어 앱 목록](media-apps.json)

**v1.1.8의 `system.img`와 `boot.img`는 v1.1.7과 한 바이트도 다르지 않습니다.** CT1105-SB, CT1105-LW, CT1105, CT1105-BW가 같은 `system.img`를 씁니다. BW는 부트 이미지만 [따로](../../lineage-port/targets/android-16-tv/kernel/ct1105-bw/README.md) 있습니다.

이 구성은 v1.1.7에서 정했습니다. p15에 포함한 시스템 앱 4개를 갱신했습니다. 새 넷플릭스 모바일판의 5개 APK는 초기화용 p19 묶음에만 추가했습니다. 설치할 때 기존 p19를 보존하면 이 파일들이 들어가지 않습니다. [기존 사용자용 추가 설치](../../../docs/MEDIA_APPS_KO.md#기존-사용자용-넷플릭스-추가-설치)를 참고하세요.

기존 7단계에서 만든 800 MiB 시스템 이미지에 UI9와 홈 0.88, 리모컨 1.37, 설정 1.0 개정판 및 오버레이 2.11을 반영했습니다. `changes` 7건은 7단계 원본과 비교한 결과이며, v1.1.6 대비 달라진 APK는 4개입니다. [layout.json](layout.json)에 이미지와 영역별 SHA-256, 바이트 위치, 길이 및 APK 변경 기록을 담았습니다. `source`는 7단계 검증 명세의 SHA-256입니다. [제외된 앱](removed-apps.json)은 이 구성을 만들 때 빠진 시스템 패키지입니다. 설치기가 이 이름으로 사용자 데이터를 삭제하는 기능은 없습니다.

| 논리 영역 | p15 내부 시작 위치 | 길이 | 경로 | 형식 |
| --- | ---: | ---: | --- | --- |
| system | 1 MiB | 425 MiB | /system | F2FS |
| vendor | 426 MiB | 119 MiB | /vendor | F2FS |
| product | 545 MiB | 131 MiB | /product | ext4 |
| system_ext | 676 MiB | 70 MiB | /system_ext | ext4 |
| system_app | 746 MiB | 7 MiB | /system/app | ext4 |
| system_priv | 753 MiB | 13 MiB | /system/priv-app | ext4 |

앞 1 MiB에 LP 메타데이터가 있습니다. 뒤쪽 2 MiB는 미할당이며 마지막 32 MiB는 기존 내용을 유지합니다. 7단계 원본의 전체 SHA-256은 `a15d47b4b770ff038692caa62d4311e113a55dcccfe88f98e8756ae59e4058ca`입니다. `product`와 `system_ext`에만 변경이 있습니다. ext4에 남은 공간은 해당 논리 파티션 안에서만 쓸 수 있습니다.

## 부팅

- 아래는 SB·LW·CT1105의 부팅입니다. p8의 32 MiB 부팅 파일에는 기존 BL31과 CPU26 기반 6.12.96-4k 커널, 기기 트리, 7단계 램디스크가 들어 있습니다. [커널 구성](../../lineage-port/targets/android-16-tv/kernel/ct1105-sb/cpu26/README.md)에서 모듈 설정과 정확한 빌드 이름을 확인할 수 있습니다.
- [초기화 변경](preinit.patch)은 개발용 R7 초기화 소스 기준입니다. 이전 램디스크의 프로그램 복사 절차를 빼고 Android에 마운트를 맡깁니다. `androidboot.super_partition=system`을 사용하고 `dynamic_partitions`와 `dynamic_partitions_retrofit`을 활성화합니다. Android 초기 마운트 단계가 모두 읽기 전용인 여섯 장치를 구성합니다.
- [모듈 로딩](ct1105-modules.rc)과 패널 프로그램은 vendor에 있습니다. [부팅 스크립트](ct1105_voice_boot.sh)는 system_ext에서 실행합니다. 이 파일에는 [서명된 앱 업데이트](../upgrade/apps.sh)와 [CPU 보호 조건](../../lineage-port/targets/android-16-tv/host/panel-helpers/ct1105_cpu21.sh)이 포함됩니다. 앱 갱신만으로 초기 설정을 다시 적용하지 않습니다.
- 부팅 스크립트는 커널의 빌드 이름을 확인해 W6 Wi-Fi 서비스와 CPU 기본 클럭 정책을 적용합니다. CT1105-BW의 커널은 이름이 달라 둘 다 적용되지 않습니다.
- 일반 백업은 USB 설치기에서 실행합니다. 별도의 리커버리 설치·복원 기능이나 p9 쓰기는 포함하지 않습니다.

## 이미지 검증

v1.1.7이나 v1.1.8의 배포 ZIP을 풀고 저장소 맨 위에서 다음 명령을 실행합니다. Python 3의 표준 라이브러리를 사용하며 이미지 파일만 읽습니다.

```sh
python3 hardware/usb-installer/roles/verify.py /path/to/ct1105/system.img
```

검사기는 두 지오메트리 사본과 네 메타데이터 사본의 체크섬을 확인하고, 각 구성 요소가 지정된 위치에서 시작하는지 확인합니다. 이어서 각 파일시스템의 식별자, 영역별 해시, 패딩과 예약 영역, 전체 해시를 확인합니다. 부팅 이미지와 설치 ZIP의 해시는 배포 태그의 [딸깍툴 명세](../../../tools/usb-oneclick/payload.json)에 있습니다.
