# CT1105 Android TV 플레이어 소스

[v1.1.8](../../../../../../docs/TV_UPDATE_1.1.8_KO.md)에는 v1.1.7과 같은 앱이 들어 있습니다. AV1은 [dav1d](../../host/dav1d/README.md) 소프트웨어 경로로 처리합니다. 64비트 작업 프로세스의 CPU 시간은 별도입니다. [개발기 4K·PIP 검증](../../../../../../docs/WORK_IN_PROGRESS_KO.md#영상-코덱과-화면-속-화면)은 HEVC와 AVC의 동시 재생 기록입니다.

Android 16용 ARMv7 앱입니다. CT1105의 AV1 디코더와 연동하며 시스템 HAL은 포함하지 않습니다.

1. JDK 25, Gradle 9.9.2, Android SDK 37.2와 Build Tools 37.0.0, NDK r30을 준비합니다.
2. `JAVA_HOME`, `ANDROID_HOME`, `ANDROID_NDK_HOME`을 설정합니다.
3. 이 폴더에서 `gradle -p app assembleRelease`를 실행합니다. 의존성이 캐시되어 있으면 `--offline`을 붙일 수 있습니다.

NDK는 API 36을 사용합니다. 생성 파일은 `app/build/outputs/apk/release/CT1105Player-release.apk`입니다.
시험용 APK에는 빌드한 컴퓨터의 개발 서명이 적용됩니다. 서명 키, 빌드 캐시와 실행 파일은 소스 압축본에서 제외했습니다.
