# CT1105-SB USB v1.1.0 · 홈패널 0.61과 Android 16

> **보존용 기록**　이 문서는 v1.1.0의 변경 내역입니다. 현재 버전은 [v1.1.8](TV_UPDATE_1.1.8_KO.md)이고 설치는 [USB 설치 매뉴얼](USB_INSTALL_KO.md)을 따릅니다.
>
> **지금과 다른 점**　릴리스 목록에서 v1.1.0 다운로드는 빠졌습니다. 당시에는 단일 EROFS와 홈패널 0.61을 썼고, 지금은 p15의 논리 영역 6개와 홈패널 0.88을 씁니다. 설정을 유지하는 업데이트는 v1.1.4~v1.1.7에서 올리는 과정만 파일로 재현했고 실제 TV에서는 확인하지 않았습니다. 이 버전에서 바로 올리는 경로는 시험하지 않았습니다.
>
> [버전별 기록](README.md#이전-버전)

[USB 설치 매뉴얼](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.0/docs/USB_INSTALL_KO.md) · [v1.1.0 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/tree/v1.1.0) · 2026년 12월 27일

**v1.1.0 전체를 TV에 설치하는 시험은 아직 하지 않았습니다.** 기존 배포본 v1.0.1의 시스템 이미지(EROFS)를 검증한 뒤 TV 설정 앱과 키 배치 등을 반영해 다시 패키징했습니다. 순정에서 설치를 시작하는 `SmartFactory.apk`와 설치 절차는 v1.0.1과 같습니다.

기존 사용자도 중요한 데이터를 먼저 백업하세요. 설치 후 홈 화면에서 앱 설치가 끝날 때까지 기다린 다음 **TV를 직접 한 번 더 다시 시작하세요.** 오른쪽 앱 창과 Wi-Fi 재시도 설정을 새로 읽어 들이는 단계입니다.

## 홈과 리모컨

- [홈패널](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.0/hardware/lineage-port/targets/android-16-tv/apps/HomePanelTV/README.md)에는 유튜브, 라프텔, 치지직, SOOP, 유튜브 뮤직, 인터넷이 표시됩니다. 이전 버전에서 순서를 바꿨다면 삭제된 바로가기만 빼고 나머지 순서를 유지합니다.
- 앱에서 확인을 한 번 누르면 오른쪽 16:9 영역에 열리고 두 번 누르면 전체 화면으로 열립니다. 길게 누르면 위치 편집이 시작됩니다. 방 안의 버튼을 길게 누르면 거실과 안방의 순서도 바꿀 수 있습니다.
- 두 방의 **온도 ▲▼**에서 확인을 누르고 위아래로 1°C씩 바꿉니다. 확인으로 적용하고 뒤로가기로 취소합니다. CT1105-SB에서 두 방 모두 24°C → 25°C → 24°C 이동과 취소를 확인했습니다. 시험 중 에어컨에 설정을 보내지는 않았습니다.
- [리모컨](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.0/hardware/lineage-port/targets/android-16-tv/apps/RemoteKeysTV/README.md)의 설정 버튼과 홈 화면의 톱니바퀴는 먼저 빠른 설정을 엽니다. 한 번 더 누르면 [전체 설정](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.0/hardware/lineage-port/targets/android-16-tv/apps/TvSettingsPanel/README.md)으로 이동합니다.
- 한글·영문·특수문자 입력은 유지합니다. 키보드 연습 화면과 별도 입력기 메뉴를 제거하고 리모컨 방향키 처리와 특수문자 키 표시를 조정했습니다.
- 브라우저와 TV 설정 앱, 설정 메뉴 필터 2.2를 갱신했습니다. 리모컨과 본체 전면 키의 배치를 반영하고 첫 부팅 때 페어링 안내를 건너뛰도록 했습니다. 전면 키 동작은 보장되지 않습니다. 본체 음성인식 키를 누르면 재부팅될 수 있어 리모컨 사용을 권합니다.

## 연결과 영상

커널은 앞서 실기에서 부팅을 확인한 Linux 6.12.96 `#35-vdec-bt2`를 사용합니다. 그래픽은 Panfrost, AV1 영상은 dav1d로 처리합니다.

| 항목 | 반영한 내용 | 확인 범위 |
|---|---|---|
| Wi-Fi | [첫 연결 판정](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.0/hardware/lineage-port/targets/android-16-tv/apps/TvSettingsFirstJoin/README.md)과 [접속점 일시 거절 재시도](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.0/hardware/lineage-port/targets/android-16-tv/apps/TvWifiOverlay/README.md). 재시도 설정은 기본적으로 꺼져 있으며 부팅 스크립트가 활성화한 뒤 다음 재시작부터 적용됩니다. | 첫 연결 호스트 시험 102건 통과. 새 공유기에서 처음 연결되는지 실기 확인이 남았습니다. |
| 블루투스 | 네트워크 및 인터넷 화면의 검색·페어링 UI와 v7 전용 USB 초기화 순서 변경 | 시험한 기기에서 BT2 초기화는 실행됐지만 내장 HCI 컨트롤러는 감지되지 않았습니다. 기기 검색·연결 성공은 확인하지 못했습니다. |
| AV1 | [dav1d 디코더](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.0/hardware/lineage-port/targets/android-16-tv/host/dav1d/README.md)와 [Media3 시험 플레이어](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.0/hardware/lineage-port/targets/android-16-tv/apps/CT1105Player/README.md) | 앞선 1080p60 무음 샘플 시험에서 5,040프레임 표시 완료를 확인했습니다. 오디오 동기화와 스트리밍 앱별 성능은 별도 확인이 필요합니다. |
| HEVC·VP9 | [HEVC 빌드 경로](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.0/hardware/lineage-port/targets/android-16-tv/host/hevc-vdec/README.md), 영상 버퍼 변환과 VP9 병렬 처리 | 소스 저장소에는 보드 전용 HEVC 빌드 입력 파일이 없습니다. 소스에서 이 입력을 생략해 빌드하면 FFmpeg 소프트웨어 경로를 사용합니다. |

[외부 소프트웨어 고지](../THIRD_PARTY_NOTICES.md)에서 코덱과 TV 앱의 라이선스를 확인할 수 있습니다.
