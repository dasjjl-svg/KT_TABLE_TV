# v1.1.7 미디어 앱과 로그인

[USB 설치 절차](USB_INSTALL_KO.md) · [앱별 파일 크기·서명·SHA-256](../hardware/usb-installer/roles/media-apps.json) · [외부 구성 요소 고지](../THIRD_PARTY_NOTICES.md) · [전체 문서](README.md)

## 설치 방식에 따라 달라지는 점

- **순정 전환·초기화 설치**　초기 사용자 영역에 아래 앱 7개의 설치용 APK 22개가 들어 있습니다. 첫 부팅에서 설치를 준비합니다. 홈에 들어가 앱 설치가 끝난 뒤 약 3분을 기다리고 직접 다시 시작합니다. 설치한 앱을 열고 각자 로그인하세요.
- **기존 v1.1.4~v1.1.6의 설정 유지 설치**　기존 사용자 영역(p19)을 유지하므로 초기화용 묶음을 새로 쓰지 않습니다. 넷플릭스가 이미 있으면 그대로 사용하세요. 앱이 없으면 [추가 설치](#기존-사용자용-넷플릭스-추가-설치)를 선택할 수 있습니다. **앱을 추가하려고 TV를 초기화하지 마세요.**

## 초기화용 USB에 포함한 앱

| 앱 | 버전 | APK 수 | 설치 대상 |
| --- | --- | ---: | --- |
| 넷플릭스 모바일 | 9.93.0 build 8 74808 | 5 | `com.netflix.mediaclient` |
| SmartTube | 32.80 | 1 | `org.smarttube.stable` |
| 라프텔 TV | 2.1.11 | 4 | `net.laftel.tvapp.gts` |
| 치지직 TV | 1.5.1 | 5 | `com.navercorp.game.android.community` |
| SOOP TV | 2.21.2 | 5 | `kr.co.afreecatv.atv` |
| Metrolist TV | 14.1.0 | 1 | `com.metrolist.music.ct1105` |
| Metrolist | 14.1.0 | 1 | `com.metrolist.music` |

v1.1.6에서 제공한 6개 앱에 넷플릭스 모바일판을 추가했습니다. USB에 실린 설치 파일의 버전입니다. 앱 제공자가 배포하는 최신 버전과 다를 수 있습니다. Metrolist 두 버전은 패키지와 설정이 분리됩니다.

**개발기에서 확인한 범위**　CT1105-SB에서 넷플릭스 모바일판의 960×540 영상 확대 재생과 홈 복귀를 확인한 기록이 있습니다. 이후 Google 시험 앱을 정리한 뒤에는 프로필 선택 화면까지 다시 확인했습니다. 이번 USB의 첫 부팅에서 실제 로그인·재생과 해상도는 아직 확인하지 않았습니다. 넷플릭스 TV판과 KT 시험판, Google Play 스토어와 Google Play 서비스는 제외했습니다. 쿠팡플레이는 기기 호환성 경고로 로그인 전에 중단돼 앱을 포함하지 않았습니다. 홈과 리모컨에는 별도 설치 앱의 방향키 동작이 남아 있습니다.

## 기존 사용자용 넷플릭스 추가 설치

이미 설치한 Android 16 TV에만 적용합니다. 순정 USB의 ②·③이나 초기화 절차를 실행하지 않습니다.

1. [추가 설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/CT1105-Netflix-Mobile-v1.1.7.zip)을 내려받아 [SHA256SUMS](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/SHA256SUMS)와 대조한 뒤 새 폴더에 풉니다.
2. PC에서 Python 3과 [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools)를 준비합니다. 압축을 푼 폴더에서 `python3 install.py`를 실행하면 기기에 연결하지 않고 파일 5개의 해시만 검사합니다. Windows에서는 `python3` 대신 `py -3`을 사용할 수 있습니다.
3. 소유한 TV 한 대의 ADB 연결을 승인하고 `adb devices`에서 대상 한 대가 `device` 상태인지 확인합니다. 여러 기기가 연결된 상태에서는 진행하지 마세요. [추가 설치 스크립트](../tools/usb-oneclick/extra/install.py)를 확인하고 `python3 install.py --install`을 실행합니다. 연결을 사용하지 않을 때는 디버깅을 끄세요.
4. 설치가 끝나면 홈의 앱 목록에서 넷플릭스를 열고 본인 계정으로 로그인하세요. 기본 APK 한 개만 열면 CPU·화면·언어 파일이 빠져 설치할 수 없습니다.

도구는 CT1105 제품과 Android 16 TV용 기기 이름을 대조합니다. 이미 앱이 있으면 교체하지 않습니다. 재서명·강제 버전 낮추기·앱 데이터 삭제를 하지 않습니다. 추가 설치 도구는 파일 대조와 모의 명령으로 검증했으며 실제 TV에서의 설치는 확인 전입니다.

## 로그인 데이터 처리

- 개발 TV에서 사용하던 넷플릭스 설치 파일 5개의 해시를 보관 중인 원본과 대조했습니다. 원본의 기본 APK, ARMv7, xhdpi, 한국어, 영어만 사용했습니다. 각 분할 파일의 서명과 버전 코드를 확인했습니다.
- 초기화용 이미지는 이전 공개 배포용 초기 파일시스템으로 만들었습니다. 사용하던 TV의 저장소, 계정 데이터베이스, 프로필, 웹 쿠키, 로그인 토큰, 시청 기록, Wi-Fi 설정과 앱별 저장 폴더는 가져오지 않았습니다.
- 배포본에 개인 데이터를 넣지 않는 작업과 사용 중인 기기의 로그아웃은 별개입니다. 설정 유지 설치는 기존 기기의 앱 데이터를 보존합니다. 일반 USB 백업이나 개인 TV에서 추출한 파일을 다른 사람에게 전달하지 마세요.

[개인정보 점검 방법](PRIVACY_KO.md) · [실기와 개발 단계별 확인 결과](WORK_IN_PROGRESS_KO.md)
