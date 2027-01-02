# CT1105-SB · CT1105-LW · CT1105 공통 CPU26 커널 변경 소스

[v1.1.8](../../../../../../../docs/TV_UPDATE_1.1.8_KO.md), v1.1.7, v1.1.6의 내장 `boot.img`는 SHA-256이 같습니다. v1.1.8에 추가한 CT1105-BW는 이 소스에서 만든 [별도 커널](../../ct1105-bw/README.md)을 씁니다. 구형 KT에서 모델명이 CT1105로만 표시되는 경우 순정 도우미와 USB 설치기가 이를 인식합니다. [CPU26 실측](../../../../../../../docs/port-status/benchmarks.md#cpu26-자동-클럭과-온도) · [전력 관리의 남은 시험](../../../../../../../docs/WORK_IN_PROGRESS_KO.md#cpu와-gpu-전력-관리)

## v1.1.6부터 v1.1.8까지의 6개 논리 파티션

빌드 이름은 `#51x1-lp6-cpu26ro`입니다. 아래 CPU26 소스와 패치 순서를 그대로 쓰고 빌드 설정은 [ct1105-lp6-arm64.config](ct1105-lp6-arm64.config)를 사용합니다. 빌드 번호는 `51x1-lp6-cpu26ro`, 시각은 `Thu Dec 31 02:30:00 KST 2026`입니다. 기존 IR·LED·USB·Wi-Fi 변경과 전압 잠금을 유지합니다. F2FS 압축 및 보안 레이블을 내장하고 exFAT과 UVC를 모듈로 구성합니다. `vendor`에는 exFAT, UVC, NTFS3 모듈이 들어갑니다. Android 부팅 시 램디스크의 `fstab.bigfish`와 `androidboot.super_partition` 설정이 필요합니다. **이전 버전의 시스템과 부팅 이미지를 혼합하지 마세요.**

[이미지 구조 및 검증](../../../../../../usb-installer/roles/README.md) · [업데이트 안내](../../../../../../../docs/TV_UPDATE_1.1.6_KO.md)

## v1.1.5 기준 소스

USB v1.1.5에 포함한 Android Common Kernel 6.12.96-4k 변경분입니다. 제품과 장치 트리를 공유합니다. [1.1.4에서 업데이트](../../../../../../../docs/TV_UPDATE_1.1.5_KO.md)할 때 이 소스를 USB에 복사할 필요가 없습니다.

## 소스 적용 순서

1. [v1.1.4 W8 LCD 커널](../w8-lcd/README.md)의 C01·C03, QBS fix7, R7과 Wi-Fi W8을 적용한 보드 트리에서 시작합니다. 이 디렉터리의 `drivers/`와 `include/`를 같은 상대 경로로 복사합니다. PMOC 및 GFXDEC 보드 파일과 USB 헤더를 포함합니다.
2. 커널 최상위에서 [patches/series](patches/series) 순으로 적용합니다. 이전 CPU13용 0021 패치는 이 묶음의 CPU26 최종 소스로 대체했습니다. 같은 번호대의 W8 이전 Wi-Fi 패치와 섞지 마세요.
3. `ct1105-arm64.config`를 출력 디렉터리의 `.config`로 사용합니다. 전달하는 보드 옵션은 `CONFIG_CT1105_PMOC=y`, `CONFIG_CT1105_GFXDEC=y`입니다. `rear.dtsi`는 LED용 추가 노드입니다. 기존 DT의 부팅 인수와 메모리 주소를 유지하고 최종 램디스크에 맞춰 initrd 끝을 갱신합니다.

예시에서 CPU26은 이 폴더의 절대 경로입니다. Android Clang 19.0.1과 빌드 도구가 준비된 Linux에서 실행합니다.

    cp -R "$CPU26/drivers/." drivers/
    cp -R "$CPU26/include/." include/
    while read -r patchfile; do
        patch -p1 --batch --forward -F 0 < "$CPU26/patches/$patchfile" || exit 1
    done < "$CPU26/patches/series"
    mkdir -p "$OUT"
    cp "$CPU26/ct1105-arm64.config" "$OUT/.config"
    export CONFIG_CT1105_PMOC=y CONFIG_CT1105_GFXDEC=y
    make O="$OUT" ARCH=arm64 LLVM=1 KCFLAGS=-D__ANDROID_COMMON_KERNEL__ Image

배포 빌드 식별자는 `#51x1-ir4-lk3-cpu26ro SMP PREEMPT Thu Dec 31 00:58:00 KST 2026`입니다. Image의 SHA-256은 `4b5009ec4f286deb73f6d628c06ab0cf4a7a7c8980b6dcdfaf1667a914df4fab`입니다. 빌드 환경과 식별자가 다른 커널은 [자동 정책](../../../host/panel-helpers/ct1105_cpu21.sh)의 대상이 아닙니다. 예시는 소스 조립과 Image 빌드 범위입니다.

## 잠금과 재판독

`ct1105_c01_locked.mk`는 PWM·DVFS 쓰기 비활성 플래그를 고정합니다. `ct1105_cpu_link.h`는 전압 변경을 허용하지 않습니다. `ct1105_cpu_sensor_hw.h`와 관련 보호 로직은 전환 직전과 직후의 표본, 제어 비트와 시간 제한을 확인합니다. 깊은 절전은 차단됩니다. 여기에는 CPU 전압 변경을 활성화하는 옵션이 없습니다.

    python3 -B tests/test_sensor.py

테스트는 센서 레지스터를 로컬 배열로 대체하고 ASan과 UBSan을 사용합니다. 실제 장치 접근이나 전압 변경은 없습니다.
