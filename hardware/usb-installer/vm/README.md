# 가상 TV

실제 USB 설치 프로그램(`installer.c`로 만든 실행 파일)을 기기 없이 처음부터 끝까지 돌려 보는 도구입니다. QEMU 안에서 TV의 커널이 부팅하고, 설치 프로그램은 TV에서와 똑같이 PID 1로 실행됩니다. 실행 파일은 바꾸지 않습니다.

- 내장 저장소: 실제 기기와 같은 7,818,182,656바이트 eMMC. 파티션은 배포 파일의 커널 명령줄에 있는 `blkdevparts` 그대로입니다.
- USB 메모리: MBR과 FAT32 파티션 하나가 있는 이미지. 켠 뒤에 꽂거나 뽑을 수 있습니다.
- 화면: 1920×1080. PNG로 저장해 볼 수 있습니다.
- 리모컨: `keyboard_init.c`가 만든 가상 입력 장치입니다. 시험용 램디스크에만 들어갑니다.
- 전원 차단: 지금, 로그에 어떤 문구가 나올 때, 또는 eMMC나 USB에 정한 만큼 썼을 때.

v1.1.8의 설치, 순정 복원, USB 구동은 이 도구로 시험했습니다. **통과한 것이 실제 TV에서 된다는 뜻은 아닙니다.** [알 수 없는 것](#알-수-없는-것)

이미지의 내용은 전부 지어낸 값입니다. 실제 TV의 데이터, 식별자, 키는 들어 있지 않습니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `virtual_tv.py` | 명령줄 도구와 Python 모듈. 이미지 만들기, 켜기, 키, 화면, 전원 차단 |
| `images.py` | 가짜 eMMC와 USB 이미지. 순정 배치, 부팅 설정, ③의 기록(`helper_folder`) |
| `scenarios.py` | 지금 소스의 설치 프로그램을 시험하는 [시나리오](#시나리오) |
| `release_check.py` | 완성된 배포 파일을 시험하는 [배포 파일 확인](#배포-파일-확인) |
| `selftest.py` | 배포된 v1.1.7로 이 도구를 확인하는 [자체 시험](#자체-시험) |
| `qemu_agent.py` | 가상 머신 안에서 QEMU를 실행하고 명령을 전달합니다. Mac 쪽이 끝나면 QEMU도 끝냅니다. |
| `keyboard_init.c` | 가상 리모컨을 만들고 설치 프로그램으로 넘어갑니다. |
| `build_qemu.sh`, `qemu-emmc.patch` | eMMC를 빠르게 한 QEMU 11.2.0 빌드 |

## 준비물

저장소 밖에 있는 파일을 씁니다. 기본 위치는 이 프로젝트의 `runtime`과 `hardware/tooling`이고, 환경 변수로 바꿀 수 있습니다.

| 변수 | 내용 |
|---|---|
| `LIMA_HOME`, `CT1105_VTV_LIMACTL`, `CT1105_VTV_VM` | Lima 가상 머신 (`abi`) |
| `CT1105_VTV_WORK` | 가상 머신에서 `/work`로 보이는 Mac 폴더. 이미지와 같은 볼륨이어야 합니다 |
| `CT1105_VTV_QEMU` | `qemu-system-aarch64` 11.2와 `lib` 폴더. `build_qemu.sh`로 만듭니다 |
| `CT1105_VTV_KERNEL` | TV 커널에 QEMU용 SDHCI 드라이버를 더한 `Image` |
| `ANDROID_NDK_HOME`, `FONT`, `PYTHON` | `../build.sh`와 같습니다 |
| `CT1105_VTV_IMAGE`, `CT1105_VTV_SOURCE` | `selftest.py`만 씁니다. 배포된 v1.1.7의 `ct1105.img`와 그 태그의 `hardware/usb-installer` |

`brew install e2fsprogs`도 필요합니다.

수정하지 않은 QEMU 11.2.0으로도 되지만 eMMC가 1초에 1MB쯤으로 느립니다. `qemu-emmc.patch`(GPL-2.0-or-later)는 명령 하나의 블록을 한꺼번에 옮겨서, 같은 조건에서 읽기를 1초에 20MB, 쓰기를 11MB로 올립니다. 빌드는 AArch64 Ubuntu 24.04에서 하며 네트워크와 root가 필요 없습니다. 필요한 `.deb` 목록은 스크립트 맨 위에 있습니다.

```sh
./build_qemu.sh qemu-11.2.0.tar.xz <deb 폴더> <출력 폴더>
```

이 QEMU에는 네트워크 장치가 없습니다. `run-ha`의 시험에는 [다른 QEMU](../run-ha/README.md#시험)가 필요합니다.

## 사용법

```sh
./virtual_tv.py installer ct1105.img installer          # 배포 이미지에서 실행 파일 꺼내기
./virtual_tv.py emmc --layout stock --slot 2 emmc.img   # 순정 배치. lineage, empty도 됩니다
./virtual_tv.py stick --size-mib 8192 stick.img ct1105.img 폴더=ct1105
./virtual_tv.py run --emmc emmc.img --stick stick.img --installer installer --out run1 \
    ready shot:main key:right,right,ok shot:install
./virtual_tv.py ls stick.img
```

`run`의 단계는 `./virtual_tv.py run --help`에 있습니다. `run1`에는 `kernel.log`, `run.json`, 화면이 남습니다. eMMC와 USB 이미지에는 쓴 내용이 그대로 남으므로, 같은 이미지로 다시 실행하면 전원을 껐다 켠 것과 같습니다.

시험 코드는 Python으로 쓰는 편이 쉽습니다.

```python
import virtual_tv as vtv

emmc = vtv.Emmc.create("emmc.img", vtv.stock_regions(slot=2))
before = emmc.clone("before.img")                      # 공간을 거의 쓰지 않는 복사본
files = {"ct1105.img": b"x", **vtv.helper_folder(emmc)} # ③이 USB에 남기는 기록
stick = vtv.Stick.create("stick.img", 8 << 30, files)
emmc.write(vtv.MIB, vtv.usb_env())                     # ③이 바꾸는 부팅 설정
installer = vtv.build_installer("build")                # ../installer.c

with vtv.TV(emmc, stick, installer, "run1") as tv:      # 전원 켜기
    tv.ready()
    tv.key("right", "ok", "right")                     # USB에 백업, 커서를 "백업 시작"으로
    tv.cut_when(stick_bytes=30 * vtv.MIB)
    tv.key("ok")
    tv.wait_off()                                       # "power cut"
with vtv.TV(emmc, stick, installer, "run2") as tv:      # 다시 켜서 이어서 백업
    tv.ready()
    tv.key("right", "ok", "right", "ok")
    tv.wait(vtv.SAY + "stock backup complete", 7200)
print(emmc.changed(before), stick.files())              # 바뀐 곳은 ③의 부팅 설정뿐
```

`tv.wait("문구")`는 그 뒤의 로그에서 문구를 기다리고, 설치 프로그램이 `failed:`를 남기면 바로 멈춥니다. 실패를 확인하는 시험이면 `fail=()`를 줍니다.

## 자체 시험

```sh
./selftest.py 출력폴더 [이름 …]     # images boot backup install
```

배포된 v1.1.7 설치 프로그램으로 부팅, 늦게 꽂은 USB, 화면과 키, 재부팅, 백업, 작은 가짜 시스템의 설치를 확인합니다. 백업과 설치는 중간에 전원을 끊고 다시 시작합니다.

## 시나리오

```sh
python3 scenarios.py 출력폴더 stock # backup stock bw undo run. 이름이 없으면 모두
```

지금 소스의 설치 프로그램을 작은 가짜 시스템과 함께 빌드해, 사용자가 하는 일을 화면 메뉴로 처음부터 끝까지 합니다. 시간을 줄이려고 내장 저장소를 3157 MiB로 줄였습니다. 결과는 `출력폴더/result-<이름>.json`에 `installer.c`의 SHA-256과 함께 남습니다.

| 이름 | 하는 일 | v1.1.8에서 통과한 빌드 |
|---|---|---|
| `backup` | 순정 백업 중에 전원을 끊고, 다시 켜서 이어서 마칩니다 | 최종 |
| `stock` | 순정 백업, 설치, 복원을 차례로 합니다. 복원 중에 전원을 끊고, 그 상태에서 백업을 거절하는지 본 다음 다시 복원합니다. 끝난 뒤 모든 바이트를 처음과 비교합니다 | 최종 |
| `bw` | 같은 일을 CT1105-BW로 합니다. 부팅 설정을 바꾸지 않는지, BW용 부트 이미지만 쓰는지도 봅니다 | 최종 |
| `undo` | ③만 거친 TV의 부팅 설정을 슬롯 1과 2에서 되돌립니다 | 최종 |
| `run` | USB 구동의 카운트다운, 메뉴, 내장 저장소 분리, 시작 실패 화면 | 최종 |

모두 v1.1.8에 들어간 `installer.c`로 통과했습니다.

USB에서 구동하는 Home Assistant는 `../run-ha/test/vm_test.py`, LineageOS는 `../run-lineage/test/boot_test.py`가 따로 시험합니다. [run-ha 시험](../run-ha/README.md#시험) · [run-lineage 시험](../run-lineage/README.md#시험)

## 배포 파일 확인

```sh
python3 release_check.py USB_폴더 출력폴더
```

시나리오는 작은 가짜 시스템을 설치하지만 이 도구는 배포할 파일을 그대로 씁니다. `USB_폴더`의 `ct1105.img`에서 설치 프로그램을 꺼내, 실제 크기의 순정 TV에 `백업 없이 설치` → `초기화하고 설치`를 합니다. 그다음 `ct1105` 폴더의 파일이 내장 저장소에 모두 똑같이 들어갔는지 비교합니다. 커널은 배포 이미지가 아니라 가상 TV의 것입니다. CT1105-BW는 KT 파일이 있어야 하므로 확인하지 않습니다. 2분쯤 걸립니다.

## 걸리는 시간

걸리는 시간은 Mac이 얼마나 바쁜지에 따라 크게 달라집니다. 다른 작업으로 매우 바쁠 때(부하 50, 코어 12개) 잰 값입니다.

| 작업 | 시간 |
|---|---|
| 한 번 켜서 첫 화면까지 | 5~11초 |
| `images` | 약 1분 |
| `boot` (2번 켬) | 약 45초 |
| `install` (5번 켬, 시스템 69MB) | 약 3분 |
| `backup` (2번 켬, 1.8GB 전체) | 약 10분 |

가상 머신의 메모리를 한 번에 1GB쯤 쓰고, 이미지 하나는 디스크를 400MB쯤 차지합니다. 통과한 시험의 이미지는 지웁니다.

## 알 수 없는 것

여기서 통과해도 실제 TV에서 된다는 뜻은 아닙니다. 다음은 이 도구로 알 수 없습니다.

- **부트로더.** 서명 검사, `fatload`, misc 명령 처리, `ct1105.img`나 `kttvboot.img`가 켜지는지. 여기서는 QEMU가 커널을 바로 시작합니다.
- **배포하는 커널과 장치 트리.** 시험 커널은 같은 소스에 QEMU용 드라이버를 더해 따로 만든 것입니다.
- **USB 컨트롤러와 메모리의 호환성, 전력, 속도.** 실제 TV의 USB 컨트롤러, 리모컨, IR은 없습니다.
- **패널과 백라이트, HDMI.** 화면은 메모리에만 그려집니다.
- **SPI NOR과 BL31.** 없습니다.
- **eMMC 자체의 성질.** 전원을 끊으면 QEMU를 바로 종료합니다. 커널이 아직 보내지 않은 데이터는 사라지지만, eMMC 안의 캐시가 날아가거나 쓰던 블록이 깨지는 일은 흉내 내지 않습니다. `cut_when(emmc_bytes=…)`는 몇 MB쯤 늦게 끊길 수 있으며, 실제로 쓴 양은 `tv.written`에 있습니다.
