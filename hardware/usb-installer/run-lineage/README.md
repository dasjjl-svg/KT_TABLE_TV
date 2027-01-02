# run-lineage: 설치하지 않고 USB에서 LineageOS 실행

USB 설치 프로그램(`ct1105.img`의 `/init`)이 eMMC 드라이버를 떼어 낸 뒤 넘겨주는 정적 실행 파일입니다. USB에 있는 파일로 Android를 시작합니다. 사용법은 [USB_RUN_KO.md](../../../docs/USB_RUN_KO.md)에 있습니다.

**실제 TV에서는 실행해 보지 않았습니다.** 아래 결과는 릴리스의 커널·램디스크·`system.img`를 QEMU에서 돌린 것입니다.

## 동작

1. `mmcblk` 장치가 하나라도 보이면 시작하지 않습니다. 인자로 받은 USB 파티션만 열고, USB가 아니면 거절합니다.
2. FAT32를 마운트하고 `ct1105-usb/usb.txt`와 파일 크기, ext4 표시를 확인합니다.
3. 파일마다 loop 장치를 만들고 device-mapper linear로 잇습니다.
   - `ct1105/system.img`(읽기 전용): 앞부분의 liblp 표를 체크섬과 범위까지 검사한 뒤 논리 파티션 6개를 만듭니다. 잘라 낸 끝부분은 0으로 읽힙니다.
   - `ct1105-usb/userdata.000`+`.001`, `metadata.000`, `cache.000`(읽기·쓰기)
4. 논리 파티션을 한 번씩 마운트해 봅니다. 여기까지 실패하면 만든 것을 모두 지우고 `/init --run-failed "<이유>"`로 돌아갑니다.
5. 램디스크의 `fstab.bigfish`를 방금 만든 `/dev/block/dm-N`으로 바꿔 쓰고, 같은 파일을 `/odm` tmpfs에도 둡니다. Android는 `/vendor/etc`보다 `/odm/etc`의 fstab을 먼저 읽으므로 `system.img`를 고칠 필요가 없습니다. `/odm`의 나머지는 원래와 같은 링크입니다.
6. FAT 마운트를 떼고(loop 장치가 파일을 잡고 있어 파일 시스템은 살아 있습니다) `/init.real`을 실행합니다.

- **Direct I/O**　이 커널의 vfat에서 동작합니다. 같은 데이터를 메모리에 두 번 두지 않습니다. 안 되는 USB에서는 커널이 일반 방식으로 씁니다. 어느 쪽인지 커널 로그에 `ct1105-run: loopN: … direct I/O`로 남습니다.
- **로고**　화면 준비 스크립트가 `/dev/.ct1105-release-splash`를 만들 때까지 로고를 띄웁니다.

## USB의 파일

`ct1105/system.img`는 설치용 배포 파일을 그대로 씁니다. 나머지는 PC 도구([lineageusb](../../../tools/usb-oneclick/lineageusb/lineageusb.go))가 배포본의 묶음 세 개를 풀어 `ct1105-usb` 폴더에 만듭니다.

| 파일 | 내용 | v1.1.8의 크기 |
| --- | --- | --- |
| `userdata.000`, `userdata.001` | `/data`. FAT32의 파일 크기 한도 때문에 둘로 나눔 | 6,017,777,664바이트 |
| `metadata.000` | `/metadata` | 83,886,080바이트 |
| `cache.000` | `/cache` | 268,435,456바이트 |
| `usb.txt` | 아래 형식. 마지막에 씁니다. | |

```text
ct1105-usb 1
userdata.000 <바이트 수>
userdata.001 <바이트 수>
metadata.000 <바이트 수>
cache.000 <바이트 수>
```

- 이름은 `userdata`, `metadata`, `cache`에 세 자리 번호를 붙인 것만 됩니다. 번호는 `000`부터 이어져야 하고 파일은 모두 8개까지입니다.
- 크기는 4096의 배수이고 4 GiB보다 작아야 하며 실제 파일 크기와 같아야 합니다.
- `usb.txt`가 없으면 시작하지 않습니다. 이 폴더에는 실행한 뒤의 계정과 설정이 암호화되지 않은 채 들어 있습니다.

## 종료

- Android는 재시작할 때 `/data`, `/metadata`, `/cache`를 언마운트합니다. ext4의 flush는 loop와 FAT 파일의 fsync를 거쳐 USB까지 내려갑니다. 언마운트하지 못하면 init이 ext4를 강제로 닫으며 그때도 먼저 동기화합니다.
- FAT은 언마운트할 기회가 없어 "사용 중" 표시가 남고, Windows가 매번 복구하라고 합니다. 파일 크기와 할당이 실행 중에 바뀌지 않으므로 마운트 직후 그 표시를 지웁니다. 원래 있던 표시는 그대로 둡니다.
- 전원이 끊기면 다음 시작 때 ext4 저널로 복구합니다. USB를 뽑으면 `/data` 쓰기 오류로 커널이 재시작합니다(`errors=panic`, 설치판과 같음).

## 한계

- 16 GB 이상의 USB가 필요합니다. 실행용 파일만 7.2 GB입니다.
- 속도와 수명은 USB에 달려 있습니다. 실기 속도와 첫 시작 시간은 재지 않았습니다.
- 실행 중에는 내장 저장소가 보이지 않습니다.
- USB 음악 재생은 동작하지 않습니다. `ct1105_usb_music`이 `/data`가 `mmcblk0p19`일 때만 실행됩니다.
- 부팅 로그에 `Too many slaves in /sys/block/dm-6/slaves`와 `/dev/block/by-name/system` 열기 실패가 남습니다. 동작에는 영향이 없습니다.

## 파일

| 파일 | 하는 일 |
| --- | --- |
| `run-lineage.c` | 본체. USB 마운트, loop와 device-mapper, `/odm`, 로고, `/init.real` 실행 |
| `lp.h` | `system.img` 앞부분의 liblp 표를 읽고 검사합니다. |
| `setup.h` | `usb.txt`를 읽고 `fstab.bigfish`를 바꿔 씁니다. 시스템 호출이 없어 PC에서 시험합니다. |
| `build.sh` | 정적 실행 파일 빌드 |
| `test/unit.c` | `lp.h`와 `setup.h`의 PC 시험 |
| `test/boot_test.py`, `guest.py`, `hand_over.c` | QEMU 시험. `hand_over.c`는 설치 프로그램 대신 `/init`으로 들어가 `run-lineage`를 부릅니다. |

## 빌드

```sh
ANDROID_NDK_HOME=… PYTHON=<Pillow가 있는 python3> ./build.sh OUT        # OUT/run-lineage
```

램디스크에는 `/ct1105/run-lineage`(0755) 하나만 더합니다. 릴리스 램디스크의 `/init.real`, `/system/etc/fstab.bigfish`, `/dev/kmsg`가 그대로 있어야 합니다. 넣는 명령은 [설치 프로그램의 빌드](../README.md#빌드)에 있습니다.

## 시험

```sh
cc -g -fsanitize=address,undefined -o unit test/unit.c && ./unit test system.img
```

QEMU 시험은 [vm/README.md](../vm/README.md#준비물)의 준비물을 씁니다. `<폴더>`에 `Image`, `initrd`, `initrd.probe`, `stick.img`를 만든 뒤 실행합니다. `HAND_OVER`는 `test/hand_over.c`를 AArch64 정적 실행 파일로 빌드한 것입니다.

```sh
python3 test/boot_test.py stick <릴리스>/ct1105 <ct1105-usb 폴더> <폴더>/stick.img
python3 test/boot_test.py kernel <릴리스>/ct1105/boot.img <폴더>/Image
python3 test/boot_test.py initrd <릴리스>/ct1105/boot.img OUT/run-lineage HAND_OVER <폴더>/initrd
python3 test/boot_test.py initrd <릴리스>/ct1105/boot.img OUT/run-lineage HAND_OVER <폴더>/initrd.probe probe
python3 test/boot_test.py run <폴더> [시나리오 …]                       # 이름이 없으면 far만 빼고 모두
```

시나리오마다 USB 이미지의 복사본을 쓰고, 기록은 `<폴더>/out`에 남습니다.

| 시나리오 | 확인한 것 | v1.1.8에서 통과한 빌드 |
| --- | --- | --- |
| `refusals` | 손상된 파일 7가지: 이유를 돌려주고 마운트·loop·dm을 남기지 않음 | 최종 |
| `emmc` | eMMC가 남아 있으면 시작하지 않음 | 직전 |
| `probe` | 논리 파티션 6개의 SHA-256이 `roles/layout.json`과 같음, 쓰기 거절, 두 파일의 경계에 쓴 값 | 최종 |
| `marked` | 원래 있던 FAT "사용 중" 표시는 그대로 둠 | 최종 |
| `trimmed` | 끝을 자른 `system.img` | 직전 |
| `android` | 2단계 init이 `/data`까지 USB에서 마운트, 재시작 뒤 `e2fsck -fn` 통과, 쓰는 중 전원 차단 뒤 복구 | 최종 |
| `unplug` | 실행 중에 USB를 뽑으면 커널이 재시작 | 직전 |
| `far` | 부팅 완료(`sys.boot_completed=1`)까지 약 14분, `system_server`는 한 번만 시작, 재시작 뒤 세 파일 시스템 모두 `e2fsck -fn` 통과. 오래 걸려 기본 목록에는 없음 | 직전 |

"직전"은 마지막 수정 바로 앞의 빌드입니다. QEMU에는 TV의 표시 장치가 없어 Android 화면은 검게 나왔습니다. **홈 화면, 동영상, 소리는 확인하지 못했습니다.**
