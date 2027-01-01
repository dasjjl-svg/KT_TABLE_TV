# KT 테이블TV v1.1.2

> **v1.1.2 기록**　내장 LCD 타이밍을 수정한 당시 기록입니다. 이후 Wi-Fi 서비스는 W5에서 W6로, 설치 구조는 6개 논리 영역으로 바뀌었습니다. v1.1.7의 설정 유지 시험은 v1.1.4~v1.1.6을 대상으로 했습니다.
>
> [v1.1.7 변경 사항](TV_UPDATE_1.1.7_KO.md) · [현재 설치 절차](USB_INSTALL_KO.md) · [버전별 기록](README.md#이전-버전)

**v1.1.1의 설치 파일과 기존에 만든 v1.1.1 USB는 사용하지 마세요.** KT 로고 뒤 내장 화면이 검게 남을 수 있어 v1.1.2에서 LCD 타이밍을 강제로 바꾸던 코드를 제거했습니다.

W8 커널과 기존 W5 Android Wi-Fi 서비스를 사용합니다. GPU 메모리 통계 수정, HDMI·CEC, V0 확대와 앱은 유지합니다.

## 설치 후 Wi-Fi 적용

**홈 화면이 뜨면 앱 설치가 끝날 때까지 기다리세요. Wi-Fi 업데이트 준비를 위해 3분 정도 더 기다린 뒤 TV를 직접 한 번 더 다시 시작하세요.** 첫 부팅에서 준비한 W5 Wi-Fi 서비스와 오른쪽 앱 창 설정이 다음 부팅부터 적용됩니다. 자동으로 재시작하지 않습니다.

[커널 변경 소스](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.2/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/w8-lcd/README.md) · [USB 설치 안내](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.2/docs/USB_INSTALL_KO.md)

## 미니패널 리모컨

홈에서 확인을 한 번 누르면 오른쪽 16:9 창에 열리고, 두 번 누르면 전체화면으로 열립니다. 길게 누르면 바로가기 위치를 편집합니다.

| 대상 | `<`와 `>` | 재생·일시정지 |
| --- | --- | --- |
| 치지직 TV 1.5.1 | 생방송 이동 불가 안내 | 화면과 소리를 가렸다가 현재 생방송으로 복귀 |
| SOOP 생방송 | 생방송 이동 불가 안내 | 같은 방식으로 현재 방송에 복귀 |
| SOOP 다시보기 | 5초씩 두 단계 이동 요청 | 광고 종료 후에도 재생 막대에 초점이 맞으면 동작 |
| 라프텔 | 10초 이동 요청 | 일시정지 상태에서 이동하면 정지 상태 복원 |
| 유튜브와 USB 동영상 | 재생 세션을 통해 10초 이동 요청 | 재생과 일시정지 전환 |
| 모바일 넷플릭스 | 왼쪽·오른쪽 방향키와 같은 이동 요청 | 확인 버튼으로도 재생과 일시정지 전환 |

**치지직은 생방송만 지원합니다.** 다시보기·클립은 지원하지 않습니다. 생방송을 가릴 때도 방송 수신은 계속되므로 멈춘 시점으로 돌아갈 수 없습니다. 다시보기와 동영상의 실제 이동량은 플레이어와 키프레임에 따라 달라집니다.

## 변경 사항

- [홈패널 0.72](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.2/hardware/lineage-port/targets/android-16-tv/apps/HomePanelTV/README.md)에서 앱 목록과 숨김, USB 음악·사진·동영상, LCD 대기 시계와 HDMI 설정을 제공합니다. NTFS는 읽기 전용입니다. 설정 메뉴 2.4에서 음향 모드를 고를 수 있고 저장한 선택이 없을 때 하만카돈 밸런스를 사용합니다.
- [리모컨 1.29](https://github.com/dasjjl-svg/KT_TABLE_TV/blob/v1.1.2/hardware/lineage-port/targets/android-16-tv/apps/RemoteKeysTV/README.md)와 키보드 0.14를 함께 반영했습니다. 특수문자 키 왼쪽 아래의 검은 모서리와 SOOP 다시보기 광고 종료 후 입력 지연을 수정했습니다.
- 별도로 설치한 모바일 넷플릭스 앱이 실행 가능할 때 라프텔과 치지직 사이에 바로가기가 나타납니다. 가로 창과 리모컨 프로필 선택, 작품 탐색과 재생을 지원합니다. 녹화나 저장 기능은 없습니다. 넷플릭스 APK는 포함하지 않습니다. 넷플릭스 TV판과 원본 1080p 스트리밍은 지원 범위에서 제외됩니다. 540p 영상을 1080p로 확대해도 원본 해상도는 같습니다.
- HDMI·CEC, V0 확대 필터, Codec2와 AV1 재생, 오디오 출력, GPU 통계 처리 수정을 반영했습니다. 시험용 미디어 프레임워크와 별도 인증 구성은 포함하지 않았습니다.
- 마이크 사용 표시 1.1을 반영합니다. 음성 앱 1.9는 이미 설치한 경우에만 갱신합니다. 음성 인식 환경과 연결된 컴퓨터는 별도로 구성해야 합니다.

## 검증 범위

이번 USB 설치본은 별도 테스트를 거치지 않았습니다. 위 앱별 설명은 기존 버전의 동작을 바탕으로 합니다. 다른 버전의 설치 파일과 섞어 쓰지 마세요.

## 배포 파일 확인

[SHA256SUMS](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.2/SHA256SUMS)에는 ZIP과 개별 파일의 해시가 있습니다. ZIP 내부의 `ct1105/manifest.txt`에서 설치 대상별 크기와 SHA-256을 확인할 수 있습니다.

| 파일 | SHA-256 |
| --- | --- |
| `CT1105-SB-USB-Installer-v1.1.2.zip` | `90c7406b0a7471aca866d9aec7ea8fe66e5ac2fab056c8bdd88c8133cb759ca8` |
| `system.img` | `de6a74d65f12dc669300a04c6e48460059aa5d8c0b2388e07f4086d20b7b974c` |
| `boot.img` | `4823a602f3dfdfe2edb19268043aadb1027b267d8f1564a9eb0bf38872049ba2` |
| `env.bin` | `c1ba50ce0a701c9dc72b7288425728fcfa6ee9e4372a92af351e1cd08f82c82a` |
| `userdata.pack` | `77bec7c5174c314ed2b965d5259e38e7eba111a68e6d6e76f84fac96601d40b7` |
| `cache.pack` | `57d1be0523b1cd09266ed80b59035635ec110ba7e862b540198703ed7cb7908f` |
| `tmpdata.pack` | `19f4ff5903eb7780baf55626bb59f99905a07248d1033fea62a77f8d031ab668` |
