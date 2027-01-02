package net.quber.afactorymode;

import android.os.Build;
import android.os.SystemClock;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.channels.FileLock;
import java.nio.charset.Charset;
import java.util.LinkedHashMap;
import java.util.Map;

/** The real TV for the root helpers of buttons 2 and 3: its partitions, its SPI flash and the USB stick. */
final class StockTv implements StockDiagnostics.Source {
    private static final Charset UTF8 = Charset.forName("UTF-8");
    private static final String PRIVATE_MOUNT_DIR = "/data/local/tmp/ct1105_usb_install_mnt";
    private static final String LOCK_FILE = "/data/local/tmp/ct1105_usb_helper.lock";
    private static final int PARTITIONS = 40;
    /** Held until the process ends; the file must not be closed before. */
    private static RandomAccessFile lockFile;
    private static FileLock lock;

    private final long started = SystemClock.elapsedRealtime();
    final LiveUsbStockExportPolicy.UsbMount usb;
    private boolean remounted, mountedPrivate;
    private String spiSummary = "";

    StockTv() throws IOException {
        lockHelper();
        usb = LiveUsbStockExportPolicy.findUsbVfatMount(text("/proc/mounts", 65536));
    }

    /** The app may have given up on an earlier helper that still reads the SPI flash. Never run two. */
    private static void lockHelper() throws IOException {
        try {
            lockFile = new RandomAccessFile(LOCK_FILE, "rw");
            lock = lockFile.getChannel().tryLock();
        } catch (IOException failed) { throw new IOException("helper_lock_failed"); }
        if (lock == null) throw new IOException("helper_already_running");
    }

    public String model() { return Build.MODEL; }

    public String firmware() {
        return StockFolder.firmware(property("ro.mainsoftware.ver"), property("ro.build.version.incremental"));
    }

    public String cmdline() throws IOException { return text("/proc/cmdline", 8192); }

    public String kernel() throws IOException { return text("/proc/sys/kernel/osrelease", 256).trim(); }

    public String serial() { return property("ro.serialno"); }

    public String serviceSha256() throws IOException { return HelperFiles.sha256(new File(HiSysManagerBuilds.LIBRARY), 0, 0); }

    public Map<String, File> libraries() {
        Map<String, File> files = new LinkedHashMap<String, File>();
        for (String name : new String[]{"libhisysmanagerservice", "libhi_common", "libjavacore", "libc"}) {
            files.put(name, new File("/system/lib/" + name + ".so"));
        }
        return files;
    }

    /** Found by where it starts. The number and the name of a slot's partitions change with the slot. */
    public File area(String name) throws IOException {
        for (int number = 1; number <= PARTITIONS; number++) {
            String node = "mmcblk0p" + number;
            if (!new File("/sys/class/block/" + node).isDirectory()) continue;
            long start = number(node, "start");
            if (start != UsbInstallArmPolicy.startSector(name)) continue;
            UsbInstallArmPolicy.requireGeometry(name, start, number(node, "size"));
            File device = new File("/dev/block/" + node);
            if (!device.exists()) throw new IOException(name + "_node_missing");
            return device;
        }
        throw new IOException(name + "_layout_unexpected");
    }

    /** "node start size [name]" in sectors, one partition per line. */
    public String partitions() {
        StringBuilder out = new StringBuilder();
        for (int number = 1; number <= PARTITIONS; number++) {
            String node = "mmcblk0p" + number;
            if (!new File("/sys/class/block/" + node).isDirectory()) continue;
            try {
                String name = UsbInstallArmPolicy.partitionName(text("/sys/class/block/" + node + "/uevent", 4096));
                out.append(node).append(' ').append(number(node, "start")).append(' ').append(number(node, "size"))
                        .append(name == null ? "" : " " + name).append('\n');
            } catch (Exception unreadable) {
                out.append(node).append(" unreadable\n");
            }
        }
        return out.toString();
    }

    private static long number(String node, String field) throws IOException {
        try { return Long.parseLong(text("/sys/class/block/" + node + "/" + field, 64).trim()); }
        catch (NumberFormatException invalid) { throw new IOException("partition_table_unreadable"); }
    }

    public byte[] spi() throws IOException {
        SpiBackupProbe.Result result = SpiBackupProbe.readSynchronousForHelper();
        String reason = result.reason;
        StringBuilder summary = new StringBuilder();
        for (String line : result.evidence.split("\n")) {
            if (line.startsWith("preflight_reason=")) reason = line.substring(17);
            // A register that is not as the bootloader leaves it. Only a power cycle puts it back.
            if (line.startsWith("failure_detail=required_value_")) reason = "controller_state_changed";
            if (line.matches("(stage|preflight_reason|failure_detail|kernel|lib[a-z_]+_sha256|native_duration_ms"
                    + "|id1|sr_before|commands_started|passes_completed)=[!-~]{1,80}")) {
                summary.append("ok".equals(result.status) && line.startsWith("stage=") ? "" : "spi_" + line + "\n");
            }
        }
        spiSummary = summary.toString();
        if (!"ok".equals(result.status)) throw new IOException(reason);
        return result.data;
    }

    /** What the last SPI read reported, without any flash content. */
    public String spiSummary() { return spiSummary; }

    /** True if this is another KT build than the one the register preflight was written for. */
    boolean otherLibraries() { return spiSummary.contains("spi_lib"); }

    public File stick() { return new File(usb.mountPoint); }

    public File openStick() throws IOException {
        if (!usb.readOnly) return stick();
        if (run("/system/bin/mount", "-o", "remount,rw", usb.mountPoint) == 0) {
            remounted = true;
            return stick();
        }
        File mount = new File(PRIVATE_MOUNT_DIR);
        if (!mount.exists() && !mount.mkdirs()) throw new IOException("usb_mount_dir_failed");
        if (run("/system/bin/mount", "-t", "vfat", "-o", "rw,dirsync,utf8", usb.device, PRIVATE_MOUNT_DIR) != 0) {
            throw new IOException("usb_rw_mount_failed");
        }
        mountedPrivate = true;
        return mount;
    }

    public void closeStick() {
        sync();
        if (remounted) run("/system/bin/mount", "-o", "remount,ro", usb.mountPoint);
        if (mountedPrivate) run("/system/bin/umount", PRIVATE_MOUNT_DIR);
        remounted = mountedPrivate = false;
    }

    public void sync() {
        run("/system/bin/sync");
        // Let the next read come from the medium and not from memory. It is only a better check.
        try (FileOutputStream caches = new FileOutputStream("/proc/sys/vm/drop_caches")) { caches.write('1'); }
        catch (IOException ignored) {}
    }

    public long elapsedMillis() { return SystemClock.elapsedRealtime() - started; }

    private static String text(String path, int maxBytes) throws IOException {
        return new String(HelperFiles.whole(new File(path), maxBytes, "read_failed"), UTF8);
    }

    private static String property(String name) {
        try { return (String) Class.forName("android.os.SystemProperties").getMethod("get", String.class).invoke(null, name); }
        catch (Exception unavailable) { return ""; }
    }

    private static int run(String... command) {
        try {
            Process process = new ProcessBuilder(command).redirectErrorStream(true).start();
            try { process.getInputStream().close(); } catch (IOException ignored) {}
            return process.waitFor();
        } catch (Exception failed) {
            return -1;
        }
    }
}
