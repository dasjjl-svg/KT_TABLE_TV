# 외부 소프트웨어

이 저장소의 프로젝트 코드에는 루트의 MIT 라이선스를 적용합니다. 제품명과 상표는 각 소유자에게 속하며 KT·가온미디어·Home Assistant의 공식 배포물이 아닙니다.

다음 항목은 별도로 설치하거나 내려받습니다. 해당 프로젝트의 라이선스와 사용 조건을 따릅니다.

- [React](https://github.com/facebook/react): MIT. 패널 UI의 의존성.
- [Vite](https://github.com/vitejs/vite): MIT. 프런트엔드 빌드 도구.
- [Node.js](https://nodejs.org/): 자체 배포 라이선스 및 포함된 의존성 라이선스.
- [Android SDK / NDK](https://developer.android.com/studio): Google 배포 도구. SDK 라이선스는 설치자가 확인하고 동의합니다.
- [AOSP Android 5.1.1 build target security 자료](https://android.googlesource.com/platform/build/+/android-5.1.1_r38/target/product/security/): Android 빌드 호환성 확인에 사용하는 공개 테스트 서명 자료. 설치 도우미에서 원본과 해시를 검증해 별도로 받습니다. 공개 테스트 키는 개인 인증 수단이 아닙니다. 원격 업데이트 승인에는 설치자별로 새로 만드는 별도 서명키와 토큰을 사용합니다.
- [Home Assistant](https://www.home-assistant.io/): 별도의 서버·통합 소프트웨어. 이 저장소에 HA OS 이미지를 넣지 않습니다.
- [SonoffLAN](https://github.com/AlexxIT/SonoffLAN): 선택적인 별도 커스텀 통합. 소스나 계정 데이터를 이 저장소에 재배포하지 않습니다.
- [LineageOS / AOSP](https://github.com/LineageOS) 및 [Linux Kernel](https://www.kernel.org/) / [Mesa3D Panfrost](https://www.mesa3d.org/): `hardware/lineage-port/`의 Live-USB 빌드 도구 및 GitHub Releases의 오픈소스 전용 베이스 번들은 LineageOS 23.2(Apache-2.0)·Linux 6.12(GPL-2.0)·Mesa3D(MIT) 오픈소스 구성요소로만 이루어져 있으며, 해당 커널·드라이버 및 HAL 소스는 모두 이 저장소(`hardware/lineage-port/`)에 공개되어 있습니다. `linux-firmware`(Qualcomm Atheros `ath10k` 재배포 가능 펌웨어)는 사용자 PC에서 공식 `kernel.org` 저장소로부터 직접 내려받습니다.

KT APK, 상용 서드파티 스트리밍 APK, 제조사 서명 부트로더(`fastboot.bin`, `BL31`), 무선 펌웨어 바이너리, eMMC/SPI 펌웨어 이미지, 기기별 인증 저장소, 개인용 APK는 일절 포함하지 않습니다. 재사용하는 기기의 순정 시스템과 외부 소프트웨어에 대한 권리는 이 라이선스가 부여하지 않습니다.

Windows 실행 경로는 [Microsoft WSL2](https://learn.microsoft.com/windows/wsl/)를 사용합니다. Linux 자동 실행은 선택적으로 systemd 사용자 서비스를 사용하며, 이 저장소는 WSL 또는 systemd 자체를 배포하지 않습니다.

## USB 설치 묶음에 들어 있는 것

`hardware/usb-installer`로 만드는 설치 묶음(초기화 설치용 사용자 영역)에는 이 프로젝트가 만들지 않은 다음 파일이 그대로 들어 있습니다. 소스 저장소에는 들어 있지 않습니다. 각 파일의 권리는 해당 권리자에게 있으며, 이 프로젝트의 MIT 라이선스가 적용되지 않습니다. 권리자가 요청하면 묶음에서 뺍니다.

- 무선랜·블루투스 펌웨어 (Qualcomm QCA6174, `ath10k/QCA6174/hw3.0`·`qca/*_usb_00000302.bin`): [linux-firmware](https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git)에 실린 파일입니다. 그 저장소의 `WHENCE`는 재배포 가능(Redistributable)으로 적고 있으며 조건은 `LICENSE.QualcommAtheros-ath10k`와 `NOTICE.qca`에 있습니다.
- [Metrolist](https://github.com/MetrolistGroup/Metrolist): GPL-3.0. 소스는 해당 저장소에 있습니다. 함께 든 `MetrolistTV.apk`는 그 저장소의 공식 빌드로 확인되지 않은 TV용 빌드입니다.
- [SmartTube](https://github.com/yuliskov/SmartTube): MIT. 해당 프로젝트는 공식 배포처를 자기 GitHub 릴리스로 한정하고 있으므로, 최신판은 그곳에서 받으세요.
- `BL31` (HiSilicon ARM Trusted Firmware 빌드): 부트 이미지 안에 들어 있는 제조사 부트 코드입니다. 이 프로젝트는 재배포 허락을 받지 않았습니다.
- 치지직(네이버), 라프텔, SOOP의 Android TV 앱: 각 회사의 상용 앱입니다. 수정하지 않은 원본이며 이 프로젝트는 재배포 허락을 받지 않았습니다.
- Widevine DRM 서비스(Google): Google의 비공개 바이너리이며 이 프로젝트는 재배포 허락을 받지 않았습니다.
