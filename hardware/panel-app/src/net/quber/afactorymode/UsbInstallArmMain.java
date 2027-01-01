package net.quber.afactorymode;

import android.os.Build;
import android.os.Process;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.charset.Charset;
import java.util.Arrays;
import org.json.JSONObject;

/**
 * Root helper for a stock CT1105-SB, CT1105-LW or CT1105: makes the next start boot ct1105.img from the USB stick.
 *
 * It writes the USB-first boot settings from the stick to bootargs2 and a command to misc. On the
 * next start the stock bootloader copies those settings to its SPI flash and clears misc. Nothing
 * else on the TV is written, and the bytes that are replaced are first saved to the stick.
 */
public final class UsbInstallArmMain {
    private static final Charset UTF8 = Charset.forName("UTF-8");
    private static final String BACKUP_DIR_NAME = "ct1105-stock-bootargs";
    private static final String PRIVATE_MOUNT_DIR = "/data/local/tmp/ct1105_usb_install_mnt";

    private UsbInstallArmMain() {}

    public static void main(String[] args) {
        int callerUid = Process.myUid();
        String status = "error";
        String reason = "arm_failed";
        String evidence = "caller_uid=" + callerUid + "\n";
        try {
            if (args == null || args.length != 0) {
                reason = "helper_args_invalid";
            } else if (callerUid != 0) {
                reason = "helper_uid_invalid";
            } else if (!UsbInstallerModels.supports(Build.MODEL)) {
                reason = "unsupported_device_model";
            } else {
                evidence += arm();
                status = "ok";
                reason = "usb_installer_armed";
            }
        } catch (IllegalArgumentException bad) {
            reason = sanitizeCode(bad.getMessage(), "validation_failed");
        } catch (IOException io) {
            reason = sanitizeCode(io.getMessage(), "io_failed");
        } catch (Throwable error) {
            reason = "unexpected_arm_exception";
        }
        try {
            JSONObject reply = new JSONObject()
                    .put("version", 1)
                    .put("status", status)
                    .put("reason", reason)
                    .put("data", "")
                    .put("evidence", evidence);
            System.out.print(reply.toString());
            System.out.flush();
        } catch (Exception ignored) {
        }
    }

    private static String sanitizeCode(String raw, String fallback) {
        if (raw != null && raw.matches("[a-z][a-z0-9_]{1,63}")) return raw;
        return fallback;
    }

    private static String arm() throws Exception {
        String mounts = new String(readFile("/proc/mounts", 65536), UTF8);
        LiveUsbStockExportPolicy.UsbMount usb = LiveUsbStockExportPolicy.findUsbVfatMount(mounts);

        // Everything is checked before the TV is touched.
        File stick = new File(usb.mountPoint);
        byte[] env = readFile(new File(stick, "ct1105/env.bin").getPath(), UsbInstallArmPolicy.ENV_BYTES);
        UsbInstallArmPolicy.validateEnv(env);
        byte[] payload = readFile(new File(stick, "ct1105/manifest.txt").getPath(), 16384);
        UsbInstallerRelease.check(stick, payload);
        String manifest = new String(payload, UTF8);
        UsbInstallArmPolicy.requireListed(manifest, LiveUsbStockExportPolicy.sha256Hex(env));
        byte[] magic = readPrefix(new File(stick, "ct1105.img").getPath(), 8);
        if (!"ANDROID!".equals(new String(magic, UTF8))) throw new IOException("installer_image_missing");

        String bootargs2 = partition("bootargs2");
        String misc = partition("misc");
        byte[] staged = UsbInstallArmPolicy.staged(env);
        byte[] command = UsbInstallArmPolicy.bootControlBlock();
        byte[] oldBootargs = readPrefix(bootargs2, UsbInstallArmPolicy.STAGED_BYTES);
        byte[] oldMisc = readPrefix(misc, UsbInstallArmPolicy.BCB_BYTES);

        saveToStick(usb, oldBootargs, oldMisc);

        writeChecked(bootargs2, staged, oldBootargs, "bootargs2_write_failed");
        try {
            writeChecked(misc, command, oldMisc, "misc_write_failed");
        } catch (IOException failed) {
            // Without the command the bootloader never reads bootargs2, but leave it as it was.
            try { writeChecked(bootargs2, oldBootargs, oldBootargs, "bootargs2_restore_failed"); } catch (IOException ignored) {}
            throw failed;
        }
        run(new String[]{"/system/bin/sync"});
        return "env_sha256=" + LiveUsbStockExportPolicy.sha256Hex(env)
                + "\nold_bootargs2_sha256=" + LiveUsbStockExportPolicy.sha256Hex(oldBootargs) + "\n";
    }

    /**
     * Finds a partition by where the stock layout puts it. The stock kernel may not report
     * partition names, so the name is compared only when it is there.
     */
    private static String partition(String name) throws IOException {
        long wantedStart = "bootargs2".equals(name) ? UsbInstallArmPolicy.BOOTARGS2_START_SECTOR : UsbInstallArmPolicy.MISC_START_SECTOR;
        for (int number = 1; number <= 40; number++) {
            String node = "mmcblk0p" + number;
            File sys = new File("/sys/class/block/" + node);
            if (!sys.isDirectory()) continue;
            long start = Long.parseLong(new String(readFile(new File(sys, "start").getPath(), 64), UTF8).trim());
            if (start != wantedStart) continue;
            long sectors = Long.parseLong(new String(readFile(new File(sys, "size").getPath(), 64), UTF8).trim());
            UsbInstallArmPolicy.requireGeometry(name, start, sectors);
            String reported = UsbInstallArmPolicy.partitionName(new String(readFile(new File(sys, "uevent").getPath(), 4096), UTF8));
            if (reported != null && !reported.equals(name)) throw new IOException(name + "_layout_unexpected");
            String device = "/dev/block/" + node;
            if (!new File(device).exists()) throw new IOException(name + "_node_missing");
            return device;
        }
        throw new IOException(name + "_layout_unexpected");
    }

    private static void writeChecked(String device, byte[] data, byte[] before, String code) throws IOException {
        try (RandomAccessFile out = new RandomAccessFile(device, "rw")) {
            out.seek(0);
            out.write(data);
            out.getFD().sync();
        } catch (IOException failed) {
            throw new IOException(code);
        }
        run(new String[]{"/system/bin/sync"});
        if (!Arrays.equals(data, readPrefix(device, data.length))) {
            try (RandomAccessFile out = new RandomAccessFile(device, "rw")) {
                out.seek(0);
                out.write(before);
                out.getFD().sync();
            } catch (IOException ignored) {
            }
            throw new IOException(code);
        }
    }

    private static void saveToStick(LiveUsbStockExportPolicy.UsbMount usb, byte[] bootargs, byte[] misc) throws IOException {
        boolean remounted = false;
        boolean mountedPrivate = false;
        File root;
        if (!usb.readOnly) {
            root = new File(usb.mountPoint);
        } else if (run(new String[]{"/system/bin/mount", "-o", "remount,rw", usb.mountPoint}) == 0) {
            remounted = true;
            root = new File(usb.mountPoint);
        } else {
            File priv = new File(PRIVATE_MOUNT_DIR);
            if (!priv.exists() && !priv.mkdirs()) throw new IOException("usb_mount_dir_failed");
            if (run(new String[]{"/system/bin/mount", "-t", "vfat", "-o", "rw,dirsync,utf8", usb.device, PRIVATE_MOUNT_DIR}) != 0) {
                throw new IOException("usb_rw_mount_failed");
            }
            mountedPrivate = true;
            root = priv;
        }
        try {
            File dir = new File(root, BACKUP_DIR_NAME);
            if (!dir.exists() && !dir.mkdirs()) throw new IOException("usb_mkdir_failed");
            save(new File(dir, "bootargs2-first-128k.bin"), bootargs);
            save(new File(dir, "misc-first-64.bin"), misc);
            run(new String[]{"/system/bin/sync"});
            if (!Arrays.equals(bootargs, readFile(new File(dir, "bootargs2-first-128k.bin").getPath(), bootargs.length))
                    || !Arrays.equals(misc, readFile(new File(dir, "misc-first-64.bin").getPath(), misc.length))) {
                throw new IOException("usb_readback_mismatch");
            }
        } finally {
            run(new String[]{"/system/bin/sync"});
            if (remounted) run(new String[]{"/system/bin/mount", "-o", "remount,ro", usb.mountPoint});
            if (mountedPrivate) run(new String[]{"/system/bin/umount", PRIVATE_MOUNT_DIR});
        }
    }

    private static void save(File file, byte[] data) throws IOException {
        try (FileOutputStream out = new FileOutputStream(file)) {
            out.write(data);
            out.flush();
            out.getFD().sync();
        } catch (IOException failed) {
            throw new IOException("usb_write_failed");
        }
    }

    private static int run(String[] command) {
        try {
            java.lang.Process process = new ProcessBuilder(command).redirectErrorStream(true).start();
            try { process.getInputStream().close(); } catch (Exception ignored) {}
            return process.waitFor();
        } catch (Exception failed) {
            return -1;
        }
    }

    private static byte[] readPrefix(String path, int count) throws IOException {
        byte[] out = new byte[count];
        int at = 0;
        try (FileInputStream in = new FileInputStream(path)) {
            while (at < count) {
                int got = in.read(out, at, count - at);
                if (got <= 0) break;
                at += got;
            }
        } catch (IOException failed) {
            throw new IOException("read_failed");
        }
        if (at != count) throw new IOException("short_read");
        return out;
    }

    private static byte[] readFile(String path, int maxBytes) throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        try (FileInputStream in = new FileInputStream(path)) {
            int got;
            while ((got = in.read(buffer)) != -1) {
                if (bytes.size() + got > maxBytes) throw new IOException("file_too_large");
                bytes.write(buffer, 0, got);
            }
        } catch (java.io.FileNotFoundException missing) {
            throw new IOException("install_files_missing");
        }
        return bytes.toByteArray();
    }
}
