package net.quber.afactorymode;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

public final class BootReadinessSnapshotPolicyTest {
    private static int count;
    private static byte[] bytes(String value) { return value.getBytes(BootReadinessSnapshotPolicy.UTF8); }
    private static void check(boolean value) { count++; if (!value) throw new AssertionError("check " + count); }
    private static String parse(String kind, String value) { return BootReadinessSnapshotPolicy.sanitize(kind, bytes(value)); }
    private static void reject(String kind, String value) {
        count++; try { parse(kind, value); } catch (IllegalArgumentException expected) { return; }
        throw new AssertionError("accepted " + kind + " input " + count);
    }
    private static void stable(String kind, String input) {
        String normalized = parse(kind, input); check(normalized.equals(parse(kind, normalized)));
    }
    public static void main(String[] args) throws Exception {
        String cmd = "serial=private-value androidboot.serialno=secret bootid=2 mem=1024M vmalloc=512M initrd=0x01000000,0x10000 console=ttyAMA0,115200n8 root=/dev/ram0 rootfstype=ext4\n";
        String safe = parse("cmdline", cmd);
        check(!safe.contains("private") && !safe.contains("serial") && !safe.contains("secret"));
        check(safe.contains("bootid=2") && safe.contains("mem=1024M") && safe.contains("initrd=0x01000000,0x10000"));
        stable("cmdline", cmd); check(parse("cmdline", "serial=private-value\n").equals(""));
        for (String bad : new String[]{"bootid=3\n", "bootid=1 bootid=2\n", "bootid=2\nmem=1M\n", "bootid=2\r\n", "root=/dev/block/../../private\n", "mem=1M;id\n", "console=ttyAMA0,42\n", "vmalloc=token\n", "initrd=0x1\n"}) reject("cmdline", bad);
        String iomem = "00000000-3fffffff : System RAM\n  00008000-00800000 : Kernel code\nf8b00000-f8b00fff : /soc/amba/uart@0xf8b00000\n90000000-900000ff : PRIVATE-ID-012345\n";
        safe = parse("iomem", iomem);
        check(safe.contains("System RAM") && safe.contains("Kernel code") && safe.contains("/soc/amba/uart@0xf8b00000"));
        check(!safe.contains("PRIVATE") && safe.endsWith(" : other\n")); stable("iomem", iomem);
        for (String bad : new String[]{"ffffffff-00000000 : System RAM\n", "00000000-100000000 : System RAM\n", "x0000000-000000ff : x\n", "00000000-000000ff : x", "00000000-000000ff : x\0\n"}) reject("iomem", bad);
        String parts = "major minor  #blocks  name\n\n 179        0    7634944 mmcblk0\n 179 19 819200 mmcblk0p19\n 7 0 256 PRIVATE_ID\n";
        safe = parse("partitions", parts); check(safe.equals("179 0 7634944 mmcblk0\n179 19 819200 mmcblk0p19\n")); stable("partitions", parts);
        for (String bad : new String[]{"179 19 819200 mmcblk0p19\n179 19 819200 mmcblk0p19\n", "4096 0 1 mmcblk0\n", "179 1048576 1 mmcblk0\n", "179 1 1099511627777 mmcblk0\n", "179 x 1 mmcblk0\n"}) reject("partitions", bad);
        String mtd = "dev:    size   erasesize  name\nmtd0: 00400000 00001000 \"fastboot\"\nmtd1: 00010000 00001000 \"private-identifier\"\n";
        safe = parse("mtd", mtd); check(safe.contains("\"fastboot\"") && safe.contains("\"other\"") && !safe.contains("private")); stable("mtd", mtd);
        check(parse("mtd", "dev:    size   erasesize  name\n").equals(""));
        reject("mtd", "mtd0: 00400000 00001000 \"fastboot\"\nmtd0: 00400000 00001000 \"fastboot\"\n");
        reject("mtd", "mtd0: 00400000 bad \"fastboot\"\n");
        String mounts = "rootfs / rootfs ro,relatime 0 0\n/dev/block/platform/soc/by-name/system /system ext4 ro,relatime,token=private 0 0\n/dev/block/mmcblk0p22 /data ext4 rw,nosuid,nodev 0 0\nprivate-device /mnt/private ext4 rw,password=private 0 0\n";
        safe = parse("mounts", mounts); check(!safe.contains("token") && !safe.contains("private") && !safe.contains("nosuid"));
        check(safe.contains("/system ext4 ro 0 0") && safe.contains("/data ext4 rw 0 0")); stable("mounts", mounts);
        String persistentMounts = "/dev/block/platform/soc/by-name/securestore /securestore ext4 rw,nosuid,nodev 0 0\n/dev/block/platform/soc/by-name/tmpdata /mnt/ddd ext4 rw,relatime 0 0\n";
        check(parse("mounts", persistentMounts).contains("/securestore ext4 rw 0 0"));
        check(parse("mounts", persistentMounts).contains("/mnt/ddd ext4 rw 0 0")); stable("mounts", persistentMounts);
        for (String bad : new String[]{"/dev/private /system ext4 ro 0 0\n", "rootfs / rootfs ro,rw 0 0\n", "rootfs / rootfs relatime 0 0\n", "rootfs / rootfs ro 0 0\nrootfs / rootfs ro 0 0\n", "rootfs / rootfs ro 0\n"}) reject("mounts", bad);
        for (String name : BootReadinessSnapshotPolicy.FILES) {
            check(parse(name, "").equals("")); reject(name, "\0"); reject(name, "\u00e9");
            count++; try { BootReadinessSnapshotPolicy.sanitize(name, new byte[16385]); throw new AssertionError("accepted oversize"); } catch (IllegalArgumentException expected) { }
        }
        reject("kernel_log", ""); reject("/proc/iomem", "");
        if (args.length == 1) {
            Path root = Paths.get(args[0]); String[] names = {"proc_iomem", "cmdline", "partitions", "proc_mtd", "mounts"}; int total = 0;
            for (int i = 0; i < names.length; i++) {
                byte[] raw = Files.readAllBytes(root.resolve(names[i] + ".bin")); total += raw.length;
                String normalized = BootReadinessSnapshotPolicy.sanitize(BootReadinessSnapshotPolicy.FILES[i], raw);
                check(normalized.equals(parse(BootReadinessSnapshotPolicy.FILES[i], normalized)));
            }
            check(total <= BootReadinessSnapshotPolicy.MAX_RAW);
        }
        System.out.println("BootReadinessSnapshotPolicy checks=" + count);
    }
}
