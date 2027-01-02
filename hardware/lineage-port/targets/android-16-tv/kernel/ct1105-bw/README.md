# CT1105-BW 커널과 장치 트리

**CT1105-BW 실기에서 확인한 것은 없습니다.** 이 프로젝트에는 CT1105-BW가 없습니다. 아래의 빌드와 검사는 모두 PC와 가상 머신에서 했습니다.

이 커널은 v1.1.8의 `kttvboot.img`(설치 프로그램)와 `ct1105/boot-bw.img`(설치되는 부트 이미지)에 들어 있습니다. 설치 방법은 [USB 설치 매뉴얼](../../../../../../docs/USB_INSTALL_KO.md)에 있습니다.

보드 값(핀 번호, 레지스터, 클럭 위상, 해시)은 CT1105-BW 실기에서 측정한 [nabi-chan/kt-tv-table](https://github.com/nabi-chan/kt-tv-table)의 사실만 참고했습니다. 코드와 설명은 가져오지 않았습니다. 커널 패치와 드라이버는 GPL-2.0입니다.

## CT1105-SB와 다른 점

소스는 하나입니다. 모든 변경은 장치 트리 속성이나 `kaonmedia,ct1105-bw` 이름이 있을 때만 동작하며 CT1105-SB의 동작은 바뀌지 않습니다.

| 부분 | CT1105-BW | 파일 |
|---|---|---|
| eMMC | DDR52 수신 위상 225도, 소스 클럭 100 MHz 고정, 패드 값은 부트로더 설정 유지 | `patches/0001` |
| 터치 | I2C1의 0x38, 400 kHz, 인터럽트가 없어 16 ms마다 읽음. 다섯 번 이어서 실패하면 눌린 점을 놓음 | `patches/0002` |
| 본체 키 | MSP430(GPIO5_0·GPIO5_1, 주소 0x0a, 변화 알림 GPIO5_2), 마이크 GPIO2_6, 블루투스 GPIO2_7 | `patches/0003`, `drivers/` |
| Wi-Fi | 인터럽트 허용 비트 유실 처리를 SB와 같이 켬, 그 TV의 순정 보정 데이터만 사용 | `patches/0004` |
| GPU | 버스 오류 뒤 두 가지 초기화가 모두 실패하면 리셋 신호를 한 번 사용 | `patches/0005` |
| 장치 트리 | 부트로더 화면 메모리 8 MiB 예약, 뒷면 LED 제거, 위 장치 추가 | `build_dtb.py` |

- 본체 키의 입력 장치는 이름과 번호가 SB와 같아서 같은 키 배치 파일과 리모컨 앱을 씁니다. 전원 키를 누르고 있는 동안에는 누른 상태를 그대로 전달합니다.
- CPU 클럭과 전압, 온도, 메모리, 부팅 인수는 SB 장치 트리와 같습니다. `build_dtb.py`는 정해 둔 항목 말고 달라진 것이 있으면 멈춥니다.
- 깊은 절전은 SB 키 드라이버의 준비가 있어야 하므로 CT1105-BW에서는 거절됩니다.

**SB에만 적용되는 것.** `system.img`는 모든 기종이 같고, 그 안의 부팅 스크립트는 커널의 빌드 이름과 모델이 확인된 SB 조합일 때만 아래 두 가지를 적용합니다. BW 커널은 빌드 이름이 달라 둘 다 건너뜁니다.

- [W6 Wi-Fi 서비스](../../host/wifi-w6/README.md): BW는 Android의 기본 Wi-Fi 서비스를 씁니다.
- [CPU 기본 클럭 정책](../ct1105-sb/cpu26/README.md): BW는 커널의 기본 설정을 씁니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `build_kernel.py` | 가상 머신에서 커널을 만들고 결과를 검사합니다. `--check`는 검사만 다시 합니다. |
| `build_bw.sh` | 가상 머신 안에서 실행되는 부분. SB 커널이 배포본과 같은지 확인한 뒤 패치를 적용하고 빌드합니다. |
| `ct1105_bw.fragment` | SB 설정에 더하는 두 줄. I2C GPIO와 본체 키 드라이버 |
| `patches/`, `drivers/` | 커널 변경. 위 표에 적었습니다. |
| `build_dtb.py` | 배포본 `boot.img`의 SB 장치 트리에서 BW 장치 트리를 만듭니다. |
| `test_ct1105_bw.py` | 장치 트리, 이미지, 패치, 본체 키 드라이버의 시험 17건 |
| `boot_qemu.py` | 완성된 이미지의 커널과 램디스크를 QEMU에서 시작합니다. |

## TV에서 채우는 두 자리

KT의 파일은 배포본에 넣지 않습니다. 두 자리는 0으로 채워 배포하고 설치 프로그램이 그 TV의 순정 파일로 채웁니다.

| 자리 | 위치 | 길이 | 순정 파일의 SHA-256 |
|---|---|---|---|
| BL31 | 두 이미지의 16520바이트 | 36904 | `b79b41a2ebc1a3e1ff460da3dff688bbd1e9d4a1aa54d73cba4f90b87cb4c99d` |
| Wi-Fi 보정 | `boot-bw.img`의 29873484바이트 | 8124 | `859b59c501fae66eb8d904b5d68e19d8c4d87970a87919daddd17e58ce615b44` |

Wi-Fi 자리는 램디스크 마지막의 압축하지 않은 cpio에 있는 `lib/firmware/ath10k/QCA6174/hw3.0/board-ct1105-bw.bin`입니다. 이미지에서 이 경로 문자열이 시작하는 곳에 54를 더하면 자료의 시작입니다. 커널을 다시 만들면 위치가 바뀔 수 있으므로 `make_bw_image.py --check`가 출력하는 값을 쓰세요. 자리가 0이면 커널은 Wi-Fi 칩을 건드리지 않고 기다립니다. USB에서 구동할 때는 설치 프로그램이 TV에서 읽은 자료를 이 파일에 쓰고 드라이버를 다시 부릅니다. 다른 보드의 값을 대신 쓰지 않습니다.

이미지의 해시는 두 자리를 모두 0으로 둔 값입니다.

## 빌드

입력 폴더에는 배포한 SB 커널의 소스 묶음과 빌드 순서(`sb-inputs.tar`, `sb-final-build.sh`, `sb-inputs.json`)가 있어야 합니다. 저장소에는 없습니다. 스크립트는 먼저 SB 커널을 다시 만들어 배포본과 한 바이트도 다르지 않은지 확인한 뒤에만 CT1105-BW 변경을 적용합니다.

| 변수 | 내용 |
|---|---|
| `LIMACTL`, `LIMA_HOME` | Lima 프로그램과 가상 머신 폴더. 가상 머신 이름은 `abi`입니다. |
| `VM_WORK` | 가상 머신에서 `/work`로 보이는 Mac 폴더 |
| `QEMU_PREFIX` | `boot_qemu.py`가 쓸 가상 머신 안의 QEMU. `bin`, `lib/aarch64-linux-gnu`, `share/qemu`가 있는 폴더 |

```sh
export LIMACTL=... LIMA_HOME=... VM_WORK=...
python3 build_kernel.py <입력 폴더> <출력 폴더>
python3 build_kernel.py --check <출력 폴더> exfat.ko uvcvideo.ko ntfs3.ko
python3 build_dtb.py <릴리스>/ct1105/boot.img ct1105-bw.dtb
python3 ../../../../../usb-installer/make_bw_image.py <릴리스>/ct1105/boot.img <출력 폴더>/Image ct1105-bw.dtb <ct1105.img> <이미지 폴더>
```

- 출력 폴더에는 `Image`, `System.map`, `config`, `vmlinux.symvers`, `sb.config`, `sb.symvers`, `sources.json`, `build.log`가 생깁니다.
- `make_bw_image.py`의 네 번째 인자는 완성된 SB용 `ct1105.img`입니다. 그 램디스크를 그대로 `kttvboot.img`에 넣습니다. 설치 프로그램 실행 파일만 줄 수도 있지만 그러면 `run-lineage`, `run-ha`와 시리얼 모듈이 빠집니다.
- `<이미지 폴더>`는 미리 만들어 두세요. `boot-bw.img`와 `kttvboot.img`가 생깁니다.

PC에서 USB를 준비할 때는 `make_bw_image.py --fill <순정 파일> <이미지>`가 해시를 확인하고 해당 자리만 씁니다.

## 시험

```sh
CT1105_SB_BOOT=<릴리스>/ct1105/boot.img CT1105_SB_INSTALLER=<릴리스>/ct1105.img \
CT1105_BW_BOOT=<이미지 폴더>/boot-bw.img CT1105_BW_INSTALLER=<이미지 폴더>/kttvboot.img \
    python3 test_ct1105_bw.py
QEMU_PREFIX=... python3 boot_qemu.py <이미지 폴더>/boot-bw.img qemu.log exfat.ko uvcvideo.ko ntfs3.ko
python3 ../../../../../usb-installer/make_bw_image.py --check <이미지 폴더>/boot-bw.img <이미지 폴더>/kttvboot.img
```

`test_ct1105_bw.py`는 변수, `dtc`, C 컴파일러가 없으면 그것이 필요한 시험을 건너뜁니다. 건너뛴 시험이 없는지 확인하세요. 마지막 명령은 모든 자리가 `empty`라고 나와야 합니다. 그렇지 않은 이미지는 KT 파일이 든 것이므로 배포하면 안 됩니다.

설치 프로그램까지 포함한 흐름은 [가상 TV](../../../../../usb-installer/vm/README.md#시나리오)의 `bw` 시나리오가 시험합니다. 그 시험은 이 커널이 아니라 QEMU용 커널을 씁니다.

## 결과

| 항목 | 값 |
|---|---|
| 빌드 이름 | `#51x1-lp6-cpu26ro-bw1 SMP PREEMPT Sat Jan 2 12:00:00 KST 2027` |
| Image SHA-256 | `d52d9807f51f366f48574fd7d926cfd1673325932b01fd0756d804556553a2f0` |
| 장치 트리 SHA-256 | `83ad31a4af5c99df99b2c80127cb4806bb65c8390506158e01253e5d010ad9cf` |
| `boot-bw.img` SHA-256 (두 자리 0) | `0e5dc38d1ed2930ad38c5e7f6590881bee6703fda10d539fe3263d5ed386b37e` |

`kttvboot.img`의 해시는 넣는 설치 프로그램에 따라 달라지므로 적지 않습니다.

- 같은 스크립트로 다시 만든 SB 커널이 v1.1.7 배포본과 한 바이트도 다르지 않습니다(`ec28c08a...`).
- SB 커널의 심볼 CRC 16314개가 모두 그대로이고 3개(`i2c_bit_algo`, `i2c_bit_add_bus`, `i2c_bit_add_numbered_bus`)가 늘었습니다. SB에서 쓰는 `exfat.ko`, `uvcvideo.ko`, `ntfs3.ko`가 가져오는 CRC도 모두 맞습니다. `run-ha`의 USB 시리얼 모듈 다섯 개도 CRC가 맞지만 BW 커널에서 올려 보지는 않았습니다.
- QEMU의 `virt` 보드에서 커널과 램디스크가 시작되고, 서명 검사를 켠 채 위 모듈 세 개가 올라가며, 본체 키 드라이버가 등록됩니다. Wi-Fi 드라이버는 자료가 비어 있는 동안 장치를 놓아두고, 자료를 쓴 뒤 다시 부르면 칩 확인 단계까지 진행합니다. QEMU에는 CT1105-BW의 장치가 없으므로 하드웨어 시험이 아닙니다.

## 확인하지 못한 것

- CT1105-BW에서 부팅, eMMC, 화면, 터치, 키, Wi-Fi, 블루투스, 소리, GPU, 절전이 되는지
- CT1105-BW의 부트로더가 램디스크를 SB와 같이 0x9800000에 올리는지. 참고한 프로젝트는 램디스크를 커널 안에 넣었습니다.
- 순정 BL31에서 IR, I2C3, GPIO5를 쓸 수 있는지. SB의 BL31은 이 장치들을 직접 열지만 CT1105-BW는 먼저 실행하는 TrustedCore에 맡깁니다.
- SB용으로 켜진 HDMI-CEC와 음성 DSP 초기화가 CT1105-BW의 배선에도 맞는지
