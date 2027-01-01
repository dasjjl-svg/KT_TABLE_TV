# CT1105-SB · CT1105-LW · CT1105 USB 딸깍툴

**v1.1.7 설치 방식**　초기화용 전체 ZIP은 미디어 앱 7개의 설치 파일을 포함합니다. 기존 사용자 영역을 보존하면 넷플릭스가 자동으로 추가되지 않습니다. [기존 사용자용 ZIP과 추가 설치 절차](../../docs/MEDIA_APPS_KO.md)를 확인하세요. 앱 추가 ZIP은 USB 딸깍툴의 `--verify` 대상에서 제외합니다. [모델별 검증](../../docs/WORK_IN_PROGRESS_KO.md#설치-검증)

[Windows x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-Windows-x64.exe) · [macOS Intel·Apple Silicon](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-macOS.zip) · [Linux x64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-Linux-x64) · [Linux ARM64](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/KT-TableTV-OneClick-Linux-arm64) · [설치 ZIP](https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/v1.1.7/CT1105-USB-Installer-v1.1.7.zip)

1. [설치 매뉴얼](../../docs/USB_INSTALL_KO.md)을 읽고 빈 USB 메모리의 첫 파티션을 MBR·FAT32로 준비합니다. TV 백업이 필요하면 8 GB 이상을 권장합니다.
2. Windows에서는 실행 파일을 열고 Mac은 ZIP을 풀어 `USB 만들기.command`를 실행합니다. Linux에서는 실행 권한을 준 뒤 터미널에서 실행합니다. Windows 상용 서명과 Apple 공증은 없습니다. 실행이 제한되면 설치 ZIP 전체를 USB 맨 위에 직접 풀어도 됩니다.
3. USB 경로와 용량을 확인하고 번호를 선택한 뒤 Y를 입력합니다. 프로그램은 포맷하지 않습니다. USB가 분리됐거나 기존 자료가 있으면 중단합니다. Windows에서는 PowerShell, Linux에서는 lsblk, macOS에서는 diskutil로 마운트 정보를 확인합니다.
4. 다운로드한 설치 ZIP과 내부 파일을 검증합니다. 오프라인에서는 같은 버전의 설치 ZIP을 **실행 파일 옆에** 둡니다. 복사 후 USB에서 읽은 파일 11개의 해시가 일치할 때까지 기다립니다. 오류가 나면 그 USB로 부팅하지 마세요.
5. 안전하게 꺼낸 뒤 TV에서 설치 방식을 선택합니다. 기존 1.1.4·1.1.5·1.1.6은 **설정 유지하고 설치**를 사용합니다. 초기화 설치나 순정에서 설치하면 계정·앱·설정이 지워집니다.

구형 KT 소프트웨어가 `CT1105`만 표시해도 같은 ZIP을 사용합니다. PC에서는 TV 모델을 조회하지 않습니다. 순정 앱과 TV 설치기가 각 단계에서 지원 대상을 확인합니다. `--changes`로 실행하면 USB 연결이나 다운로드 없이 [변경 사항과 검증 범위](changes-ko.txt)를 볼 수 있습니다. [실제 화면과 개발 현황](../../README.md)

소스 폴더의 `KT-TableTV-OneClick.bat`, `KT-TableTV-OneClick.command`, `KT-TableTV-OneClick.sh`도 인수 없이 열면 현재 USB 설치기를 실행합니다. 별도 `Lineage-1/2/3` 스크립트는 과거 UART Live-USB용입니다. 이 릴리스의 내장 설치 절차에 사용하지 마세요.

## 개발 및 확인

Go 1.24 표준 라이브러리로 빌드합니다. 호스트에서 실행하는 검증 모드는 USB를 기록하지 않습니다. `KT_USB_ZIP`을 지정하면 임시 폴더로 전체 복사·재판독까지 시험합니다.

    go vet .
    go test -count=1 .
    KT_USB_ZIP=/path/to/CT1105-USB-Installer-v1.1.7.zip go test -count=1 -v .
    go run . --verify /path/to/CT1105-USB-Installer-v1.1.7.zip
    go run . --verify /path/to/extracted-root

macOS에서 `sh build-macos.sh /path/to/output`으로 Windows x64, Linux x64·ARM64와 macOS 유니버설 실행 파일을 만듭니다. Go 라이선스를 동봉합니다. `payload.json`은 실행 파일에 내장되므로 ZIP, 이름, 파일 개수, 파일 해시가 바뀌면 도구도 다시 빌드해야 합니다. 출시할 때는 각 원본 실행 파일의 `.sha256`도 함께 게시합니다. 저장소 최상위의 `KT-TableTV.sh`와 `KT-TableTV.ps1`은 같은 버전의 파일과 해시를 내려받습니다.
