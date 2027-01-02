# CT1105용 Metrolist TV

**v1.1.8** (v1.1.7과 같은 앱)　초기화용 이미지에 Metrolist와 TV 빌드 14.1.0을 별도 패키지로 담았습니다. [미디어 앱 목록](../../../../../../docs/MEDIA_APPS_KO.md)에서 두 패키지의 차이를 확인하세요. 홈 0.88과 리모컨 1.37을 사용합니다. 개인 계정과 보관함은 복사하지 않았습니다.

[Metrolist v14.1.0](https://github.com/MetrolistGroup/Metrolist/tree/v14.1.0) 소스에 `metrolist-tv.patch`를 적용한 Android TV 빌드입니다. 원본과 수정분에는 [GPLv3](LICENSE)가 적용됩니다. 2026년 12월 25일에 CT1105 리모컨 탐색, 아티스트 재생과 셔플, 백그라운드 재생 기본값을 변경했습니다.

- 패키지 이름은 `com.metrolist.music.ct1105`입니다. 원본 `com.metrolist.music`을 유지하므로 로그인, 보관함, 설정은 두 앱이 따로 관리합니다.
- HomePanelTV 0.38부터 유튜브 뮤직 타일과 숫자 5가 TV 빌드를 우선 실행합니다. RemoteKeysTV 1.7은 이전 곡과 다음 곡을 새 앱에도 전달합니다. TV 빌드의 화면을 읽거나 메뉴를 자동 조작하지 않습니다.
- 검색 화면의 아티스트 카드에서 오른쪽으로 셔플과 Mix를 선택할 수 있습니다. 상세 화면에서는 라디오, 셔플, 모두 재생 사이를 좌우로 이동합니다. 확인 키가 현재 선택을 실행합니다.
- 아티스트 곡 목록이 비어 있으면 플레이어가 해당 화면의 발매작 후보를 최대 12개까지 4개씩 조회합니다. 앨범과 곡의 가수 정보를 확인하고 차단곡과 중복을 제거합니다. 전체 음반 목록을 모두 조회하지 않으므로 일부 곡이나 협업곡은 빠질 수 있습니다. 모두 재생은 목록 순서로 시작하고 셔플은 첫 곡부터 임의로 고릅니다.
- 앱을 처음 열 때부터 최근 앱 목록에서 지워도 음악이 계속되도록 설정했습니다. X로 앱을 강제 종료하면 재생이 끝납니다. TV화면 버튼으로 홈에 복귀하면 음악은 계속됩니다.

## 다시 빌드하기

[원본 개발 환경 안내](https://github.com/MetrolistGroup/Metrolist/blob/v14.1.0/docs/development.md)에 맞춰 Temurin JDK 25, Android SDK 37.2, Build Tools 36.0.0, NDK 30.0.16248370, CMake 4.1.2를 준비합니다. Room 스키마 생성기가 공백을 포함한 경로를 처리하지 못하므로 소스 빌드 디렉터리 경로에 공백이 없어야 합니다.

아래 명령은 이 문서가 있는 폴더에서 실행합니다.

```sh
patch_file="$PWD/metrolist-tv.patch"
work_dir="$(mktemp -d)"
git clone --depth 1 --branch v14.1.0 --recurse-submodules https://github.com/MetrolistGroup/Metrolist.git "$work_dir/Metrolist"
cd "$work_dir/Metrolist"
git apply --check "$patch_file"
git apply "$patch_file"
./gradlew --no-scan :androidApp:assembleIzzy
```

`androidApp/build/outputs/apk/izzy/`의 APK를 전용 앱 키로 서명하고 `apksigner verify`로 확인합니다. 이미 설치한 TV 빌드를 업데이트하려면 첫 설치에 사용한 동일한 키로 서명해야 합니다. 키와 비밀번호를 패치나 배포 파일에 포함하지 마세요. 이 빌드는 원본 앱 자동 업데이트 기능과 Sentry 전송을 사용하지 않습니다.

설치 후 홈에서 숫자 5를 눌러 TV 빌드가 열리는지 확인합니다. 검색 셔플과 상세 화면의 모두 재생을 각각 실행해 재생 화면이 자동으로 바뀌지 않는지, 대기열과 실제 재생 상태가 바뀌는지 확인합니다. TV화면을 눌러 홈으로 이동하고 빨강·파랑으로 곡을 바꿉니다.
