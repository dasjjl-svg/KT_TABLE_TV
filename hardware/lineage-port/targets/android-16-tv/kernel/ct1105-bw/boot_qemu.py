#!/usr/bin/env python3
"""Start the CT1105-BW kernel with its own ramdisk in the QEMU "virt" machine of the Linux VM.

  boot_qemu.py BOOT_BW.img LOG MODULE.ko ...

This shows that the Image starts, that it unpacks all archives of the ramdisk, that programs run, that
the key driver binds to a GPIO I2C bus and that the modules of the system image load with their
signature enforced. A PCI device without a driver is offered to the Wi-Fi driver, which has to leave it
alone while the file of the TV is empty and to go on, up to its check of the chip, once the file is
there and the device is offered again, as the installer does it. QEMU has none of the CT1105-BW hardware. eMMC, display, touch, Wi-Fi, GPU, keys,
BL31 and the boot loader are NOT tested here.

Environment: LIMACTL, LIMA_HOME, and QEMU_PREFIX, the folder in the VM that holds bin/qemu-system-aarch64.
"""
import io
import os
import struct
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[5] / "hardware/usb-installer"))
import make_bw_image as bw  # noqa: E402

PROBE = r'''
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/utsname.h>
#include <unistd.h>

static void line(const char *path)
{
	char text[256];
	int fd = open(path, O_RDONLY);
	ssize_t n = fd < 0 ? -1 : read(fd, text, sizeof(text) - 1);

	if (n > 0) {
		text[strcspn(text, "\n") < (size_t)n ? strcspn(text, "\n") : (size_t)n] = 0;
		printf("PROBE %s: %s\n", path, text);
	}
	if (fd >= 0)
		close(fd);
}

static void put(const char *path, const void *data, size_t size)
{
	int fd = open(path, O_WRONLY);
	ssize_t n = fd < 0 ? -1 : write(fd, data, size);

	printf("PROBE write %s: %d\n", path, n == (ssize_t)size);
	if (fd >= 0)
		close(fd);
}

static void wifi(void)
{
	static unsigned char data[8124];
	struct dirent *entry;
	char path[300], text[16], device[64] = "";
	DIR *dir = opendir("/sys/bus/pci/devices");

	while (dir && (entry = readdir(dir))) {
		int fd;

		snprintf(path, sizeof(path), "/sys/bus/pci/devices/%s/device", entry->d_name);
		fd = open(path, O_RDONLY);
		if (fd >= 0 && read(fd, text, sizeof(text)) >= 6 && !strncmp(text, "0x0005", 6))
			snprintf(device, sizeof(device), "%s", entry->d_name);
		if (fd >= 0)
			close(fd);
	}
	put("/" WIFI_NAME, data, sizeof(data));
	put("/sys/bus/pci/drivers/ath10k_pci/new_id", "1b36 0005", 9);
	memset(data, 1, sizeof(data));
	put("/" WIFI_NAME, data, sizeof(data));
	printf("PROBE offered again\n");
	put("/sys/bus/pci/drivers_probe", device, strlen(device));
}

int main(int argc, char **argv)
{
	static unsigned char data[16384];
	struct utsname name;
	struct dirent *entry;
	struct stat st;
	char path[300];
	size_t sum = 0;
	ssize_t n, i;
	DIR *dir;
	int fd;

	mkdir("/proc", 0755);
	mkdir("/sys", 0755);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	fd = open("/dev/console", O_RDWR);
	if (fd >= 0) {
		dup2(fd, 1);
		dup2(fd, 2);
	}
	setvbuf(stdout, NULL, _IONBF, 0);
	uname(&name);
	printf("PROBE uname: %s %s %s\n", name.release, name.version, name.machine);
	printf("PROBE system init: %d\n", stat("/init.real", &st) ? 0 : (int)st.st_size);
	fd = open("/" WIFI_NAME, O_RDONLY);
	n = fd < 0 ? -1 : read(fd, data, sizeof(data));
	for (i = 0; i < n; i++)
		sum += data[i];
	printf("PROBE wifi file: %zd bytes sum %zu\n", n, sum);
	line("/proc/bootconfig");
	dir = opendir("/sys/class/input");
	while (dir && (entry = readdir(dir))) {
		snprintf(path, sizeof(path), "/sys/class/input/%s/name", entry->d_name);
		line(path);
		snprintf(path, sizeof(path), "/sys/class/input/%s/id/product", entry->d_name);
		line(path);
	}
	dir = opendir("/modules");
	while (dir && (entry = readdir(dir))) {
		if (entry->d_name[0] == '.')
			continue;
		snprintf(path, sizeof(path), "/modules/%s", entry->d_name);
		fd = open(path, O_RDONLY);
		printf("PROBE module %s: %ld\n", entry->d_name, syscall(SYS_finit_module, fd, "", 0));
	}
	wifi();
	printf("PROBE end\n");
	sync();
	reboot(RB_POWER_OFF);
	return 0;
}
'''

GUEST = r'''
set -euo pipefail
umask 077
dir=$(mktemp -d -p /work ct1105-bwqemu-XXXXXX)
trap 'rm -rf -- "$dir"' EXIT
cd "$dir"
tar -xf -
cc -O2 -static -Wall -Wextra -Wno-unused-parameter -DWIFI_NAME="\"$(cat wifi.name)\"" probe.c -o probe
chmod 755 probe
find probe modules -print | cpio -o --quiet -H newc -R 0:0 > extra.cpio
cat archives extra.cpio bootconfig > initramfs
p=$1
lib=$p/lib/aarch64-linux-gnu
# virtualization=on: the board code makes SMC calls while it starts.
machine=virt,gic-version=2,virtualization=on
emu=(env LD_LIBRARY_PATH="$lib" QEMU_MODULE_DIR="$lib/qemu" "$p/bin/qemu-system-aarch64" -L "$p/share/qemu"
  -no-user-config -nodefaults -accel tcg -cpu cortex-a53 -smp 2 -m 3072M -display none -monitor none -nic none -device pci-testdev
  -no-reboot -kernel Image -initrd initramfs
  -append "console=ttyAMA0,115200 bootconfig rdinit=/probe module.sig_enforce=1 ignore_loglevel panic=1")
timeout 20 "${emu[@]}" -machine "$machine,dumpdtb=virt.dtb"
fdtput -t s virt.dtb / compatible linux,dummy-virt kaonmedia,ct1105-bw
# The kernel writes its first messages to the UART of the board. Ordinary memory takes its place: that is
# why the machine has RAM up to 4 GiB.
fdtput -cp virt.dtb /reserved-memory/uart@f8b00000
fdtput -t x virt.dtb /reserved-memory '#address-cells' 2
fdtput -t x virt.dtb /reserved-memory '#size-cells' 2
fdtput virt.dtb /reserved-memory ranges
fdtput -t x virt.dtb /reserved-memory/uart@f8b00000 reg 0 f8b00000 0 1000
fdtput virt.dtb /reserved-memory/uart@f8b00000 no-map
# The PL061 of the virt machine stands in for the two GPIO banks of the front keys. Nothing answers on
# the bus, so this tests only that the nodes of build_dtb.py have the form that the drivers accept.
gpio=$(fdtget -t x virt.dtb /pl061@9030000 phandle)
fdtput virt.dtb /pl061@9030000 interrupt-controller
fdtput -t x virt.dtb /pl061@9030000 '#interrupt-cells' 2
bus=/i2c-front-panel
fdtput -cp virt.dtb $bus
fdtput -t s virt.dtb $bus compatible i2c-gpio
fdtput -t x virt.dtb $bus scl-gpios $gpio 0 6
fdtput -t x virt.dtb $bus sda-gpios $gpio 1 6
fdtput -t x virt.dtb $bus i2c-gpio,delay-us a
fdtput -t x virt.dtb $bus '#address-cells' 1
fdtput -t x virt.dtb $bus '#size-cells' 0
fdtput -cp virt.dtb $bus/keys@a
fdtput -t s virt.dtb $bus/keys@a compatible kaonmedia,ct1105-bw-keys
fdtput -t x virt.dtb $bus/keys@a reg a
fdtput -t x virt.dtb $bus/keys@a interrupt-parent $gpio
fdtput -t x virt.dtb $bus/keys@a interrupts 2 3
fdtput -t x virt.dtb $bus/keys@a mic-mute-gpios $gpio 6 1
fdtput -t x virt.dtb $bus/keys@a bluetooth-gpios $gpio 7 1
timeout 240 "${emu[@]}" -machine "$machine" -dtb virt.dtb -serial stdio </dev/null
'''


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    image = Path(sys.argv[1]).read_bytes()
    bw.check(image)
    kstart, ksize, rstart, rsize = bw.sections(image)
    at = kstart + bw.BL33_AT
    linux = image[at + 64:at + 64 + struct.unpack_from(">I", image, at + 12)[0]]
    archives, bootconfig = bw.split_bootconfig(image[rstart:rstart + rsize])
    # Mark the empty Wi-Fi range so that the probe proves which bytes reached the file.
    offset = bw.stock_ranges(image)["wifi"] - rstart
    size = bw.STOCK["wifi"][0]
    archives = archives[:offset] + b"\x01" * size + archives[offset + size:]
    files = {"Image": linux, "archives": archives, "bootconfig": bootconfig, "probe.c": PROBE.encode(),
             "wifi.name": bw.WIFI_NAME.encode()}
    modules = [Path(p) for p in sys.argv[3:]]
    files.update({f"modules/{p.name}": p.read_bytes() for p in modules})
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    run = subprocess.run([os.environ["LIMACTL"], "shell", "--workdir", "/", "abi", "--", "bash", "-c", GUEST,
                          "ct1105-bw", os.environ["QEMU_PREFIX"]],
                         input=stream.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    log = run.stdout.decode(errors="replace").replace("\r", "")
    Path(sys.argv[2]).write_text(log)
    print("\n".join(x for x in log.splitlines() if "PROBE" in x or "ct1105" in x))
    want = [f"PROBE wifi file: {size} bytes sum {size}", "PROBE system init: 2534992", 'ct1105-keys',
            "PROBE end"] + [f"PROBE module {p.name}: 0" for p in modules]
    missing = [x for x in want if x not in log]
    bad = [x for x in ("Kernel panic", "Oops", "BUG:", "WARNING: CPU", "Internal error") if x in log]
    # Asked about a chip that it does not know, the driver warns. Here that means: it did not wait any more.
    before, _, after = log.partition("PROBE offered again")
    chip = "ath10k_pci_probe+"
    waits = "waiting for the radio data"
    if (before.count(waits), after.count(waits), chip in before, chip in after) != (1, 0, False, True):
        missing.append("the Wi-Fi driver waits for the file, once")
    if bad == ["WARNING: CPU"] and log.count(bad[0]) == 1 and chip in after:
        bad = []
    if run.returncode or missing or bad:
        sys.exit(f"error: exit {run.returncode}, missing {missing}, found {bad}, see {sys.argv[2]}")
    print("QEMU virt start: passed (this does not test the CT1105-BW hardware)")


if __name__ == "__main__":
    main()
