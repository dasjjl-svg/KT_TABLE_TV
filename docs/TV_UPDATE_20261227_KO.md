# CT1105-SB 홈패널 0.61과 Android 16 변경 사항

2026년 12월 27일 기준 소스 변경입니다. 기존 USB 설치 묶음 v1.0.1은 그대로입니다.

## 홈과 리모컨

- [홈패널](../hardware/lineage-port/targets/android-16-tv/apps/HomePanelTV/README.md)에는 유튜브, 라프텔, 치지직, SOOP, 유튜브 뮤직, 인터넷이 표시됩니다. 이전 버전에서 순서를 바꿨다면 삭제된 바로가기만 빼고 나머지 순서를 유지합니다.
- 앱에서 확인을 한 번 누르면 오른쪽 16:9 영역에 열리고 두 번 누르면 전체 화면으로 열립니다. 길게 누르면 위치 편집이 시작됩니다. 방 안의 버튼을 길게 누르면 거실과 안방의 순서도 바꿀 수 있습니다.
- 두 방의 **온도 ▲▼**에서 확인을 누르고 위아래로 1°C씩 바꿉니다. 확인으로 적용하고 뒤로가기로 취소합니다. CT1105-SB에서 두 방 모두 24°C → 25°C → 24°C 이동과 취소를 확인했습니다. 시험 중 에어컨에 설정을 보내지는 않았습니다.
- [리모컨](../hardware/lineage-port/targets/android-16-tv/apps/RemoteKeysTV/README.md)의 설정 버튼과 홈 화면의 톱니바퀴는 먼저 빠른 설정을 엽니다. 한 번 더 누르면 [전체 설정](../hardware/lineage-port/targets/android-16-tv/apps/TvSettingsPanel/README.md)으로 이동합니다.
- 한글·영문·특수문자 입력은 유지합니다. 키보드 연습 화면과 별도 입력기 메뉴를 제거하고 리모컨 방향키 처리와 특수문자 키 표시를 조정했습니다.

## 연결과 영상

| 항목 | 반영한 내용 | 확인 범위 |
|---|---|---|
| Wi-Fi | [첫 연결 판정](../hardware/lineage-port/targets/android-16-tv/apps/TvSettingsFirstJoin/README.md)과 [접속점 일시 거절 재시도](../hardware/lineage-port/targets/android-16-tv/apps/TvWifiOverlay/README.md) | 첫 연결 호스트 시험 102건 통과. 새 공유기에서 처음 연결되는지 실기 확인이 남았습니다. |
| 블루투스 | 네트워크 및 인터넷 화면의 검색·페어링 UI와 v7 전용 USB 초기화 순서 변경 | 시험한 기기에서 BT2 초기화는 실행됐지만 내장 HCI 컨트롤러는 감지되지 않았습니다. 기기 검색·연결 성공은 확인하지 못했습니다. |
| AV1 | [dav1d 디코더](../hardware/lineage-port/targets/android-16-tv/host/dav1d/README.md)와 [Media3 시험 플레이어](../hardware/lineage-port/targets/android-16-tv/apps/CT1105Player/README.md) | 앞선 1080p60 무음 샘플 시험에서 5,040프레임 표시 완료를 확인했습니다. 오디오 동기화와 스트리밍 앱별 성능은 별도 확인이 필요합니다. |
| HEVC·VP9 | [HEVC 빌드 경로](../hardware/lineage-port/targets/android-16-tv/host/hevc-vdec/README.md), 영상 버퍼 변환과 VP9 병렬 처리 | 보드 전용 HEVC 입력 파일은 포함하지 않습니다. 해당 입력을 생략하면 FFmpeg 소프트웨어 경로를 사용합니다. |

전체 ROM을 이 커밋에서 다시 빌드해 설치한 결과는 아직 없습니다. 기기에서 확인한 항목과 개발 환경에서 검사한 항목은 위 표에 구분했습니다. [외부 소프트웨어 고지](../THIRD_PARTY_NOTICES.md)에서 코덱과 TV 앱의 라이선스를 확인할 수 있습니다.
