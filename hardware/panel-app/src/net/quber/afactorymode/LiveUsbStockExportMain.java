package net.quber.afactorymode;

import android.os.Build;
import android.os.Process;
import android.util.Base64;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.Charset;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Map;
import org.json.JSONObject;

public final class LiveUsbStockExportMain {
    private static final Charset UTF8 = Charset.forName("UTF-8");
    private static final String EXPORT_DIR_NAME = "CT1105_STOCK_INPUTS";
    private static final String PRIVATE_MOUNT_DIR = "/data/local/tmp/ct1105_usb_export_mnt";

    private LiveUsbStockExportMain() {}

    public static void main(String[] args) {
        int callerUid = Process.myUid();
        String status = "error";
        String reason = "export_failed";
        String evidence = "caller_uid=" + callerUid + "\n";
        byte[] summaryBytes = new byte[0];
        try {
            if (args == null || args.length != 0) {
                reason = "helper_args_invalid";
            } else if (callerUid != 0) {
                reason = "helper_uid_invalid";
            } else if (!UsbInstallerModels.supports(Build.MODEL)) {
                reason = "unsupported_device_model";
            } else {
                StockTv tv = new StockTv();
                byte[] spi = null;
                String problem = "ok";
                try { spi = tv.spi(); }
                catch (IOException failed) { problem = sanitizeCode(failed.getMessage(), "spi_backup_failed"); }
                String spiReason = problem;
                BoardProfiles.Decision board = null;
                if (spi != null) {
                    evidence += BoardProfiles.describeFastboot(spi);
                    try { board = BoardProfiles.KNOWN.decide(spi, tv.serviceSha256()); }
                    catch (IllegalArgumentException unknown) { problem = "bootloader_unreviewed"; }
                }
                if (board != null) evidence += "profile=" + board.profile.id + "\n";
                // Button 3 stops at any other settings and asks for the diagnostic folder.
                String settings = spi == null ? "unreadable" : StockDiagnostics.activeSettings(tv, spi);
                evidence += "active_settings=" + settings + "\n";
                // The full export is made for the CT1105-SB software. Other TVs get the diagnostic folder.
                if (board != null && board.profile.bw()) problem = "export_not_for_bw";
                else if (board != null && tv.otherLibraries()) problem = "export_other_software";
                boolean expected = !"ok".equals(problem) && (spi != null || "kernel_mismatch".equals(problem));
                if ("ok".equals(problem)) {
                    try {
                        JSONObject exported = performExport(tv.usb, spi);
                        status = "ok";
                        reason = "stock_inputs_exported_to_usb";
                        summaryBytes = exported.toString().getBytes(UTF8);
                        evidence += "bootid=" + exported.optInt("bootid_detected", 2)
                                + "\nusb_mount=" + exported.optString("usb_target", "verified") + "\n";
                    } catch (IllegalArgumentException bad) {
                        problem = sanitizeCode(bad.getMessage(), "validation_failed");
                    } catch (IOException io) {
                        problem = sanitizeCode(io.getMessage(), "io_failed");
                    }
                }
                if (!"ok".equals(status)) reason = problem;
                evidence += tv.spiSummary();
                if (!"ok".equals(status) || !board.bootloaderReviewed || !UsbInstallFlow.expectedSettings(settings)) {
                    evidence += "export_reason=" + problem + "\n";
                    try {
                        StockDiagnostics.write(tv, BoardProfiles.KNOWN, spi, spiReason, problem);
                        evidence += "diagnostics=saved\n";
                        if (expected) {
                            status = "ok";
                            reason = "diagnostics_saved_to_usb";
                        }
                    } catch (IOException failed) {
                        // Where the folder is all that this button can make, its failure is the answer, not the kind of TV.
                        String code = sanitizeCode(failed.getMessage(), "io_failed");
                        evidence += "diagnostics=" + code + "\n";
                        if (expected) reason = code;
                    }
                }
            }
        } catch (IllegalArgumentException bad) {
            reason = sanitizeCode(bad.getMessage(), "validation_failed");
        } catch (IOException io) {
            reason = sanitizeCode(io.getMessage(), "io_failed");
        } catch (Throwable error) {
            status = "error";
            reason = "unexpected_export_exception";
            summaryBytes = new byte[0];
        }
        // The app accepts 2048 characters.
        if (evidence.length() > 2000) evidence = evidence.substring(0, 2000) + "\n";
        try {
            JSONObject reply = new JSONObject()
                    .put("version", 1)
                    .put("status", status)
                    .put("reason", reason)
                    .put("data", Base64.encodeToString(summaryBytes, Base64.NO_WRAP))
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

    private static JSONObject performExport(LiveUsbStockExportPolicy.UsbMount usb, byte[] spi) throws Exception {
        int bootId = LiveUsbStockExportPolicy.detectBootId(spi);
        byte[] fastboot = LiveUsbStockExportPolicy.extractFastboot(spi);
        byte[] bootargs = LiveUsbStockExportPolicy.extractBootargs(spi);

        String[] kernelDevs = bootId == 2
                ? new String[]{"/dev/block/mmcblk0p18", "/dev/block/mmcblk0p15"}
                : new String[]{"/dev/block/mmcblk0p15", "/dev/block/mmcblk0p18"};
        byte[] bl31 = null;
        String bl31Source = "";
        for (String dev : kernelDevs) {
            File node = new File(dev);
            if (!node.exists()) continue;
            try {
                byte[] head = readPrefix(dev, 262144);
                bl31 = LiveUsbStockExportPolicy.extractBl31(head);
                bl31Source = node.getName();
                break;
            } catch (Exception tryNext) {
            }
        }
        if (bl31 == null) throw new IOException("bl31_partition_unreadable");

        byte[] rampatch = readBoundedFile("/system/lib/firmware/btfw32.tlv", 262144);
        byte[] nvm = readBoundedFile("/system/lib/firmware/btnv32.bin", 65536);
        byte[] boardCal = readBoundedFile("/system/lib/firmware/fakeboar.bin", 32768);
        LiveUsbStockExportPolicy.validateQcaRampatch(rampatch);
        LiveUsbStockExportPolicy.validateQcaNvm(nvm);
        LiveUsbStockExportPolicy.validateWifiBoardCal(boardCal);

        Map<String, byte[]> payload = new LinkedHashMap<String, byte[]>();
        payload.put("fastboot.bin", fastboot);
        payload.put("boot.bin", fastboot);
        payload.put("bootargs.bin", bootargs);
        payload.put("bl31.bin", bl31);
        payload.put("firmware/qca/rampatch_usb_00000302.bin", rampatch);
        payload.put("firmware/qca/nvm_usb_00000302.bin", nvm);
        payload.put("firmware/ath10k/QCA6174/hw3.0/board.bin", boardCal);

        JSONObject artifacts = new JSONObject();
        artifacts.put("fastboot.bin", new JSONObject()
                .put("source", "spi_nor_4MiB")
                .put("bytes", fastboot.length)
                .put("sha256", LiveUsbStockExportPolicy.sha256Hex(fastboot)));
        artifacts.put("bl31.bin", new JSONObject()
                .put("source", bl31Source)
                .put("bytes", bl31.length)
                .put("sha256", LiveUsbStockExportPolicy.sha256Hex(bl31)));
        artifacts.put("qca_bluetooth_firmware", new JSONObject()
                .put("rampatch_bytes", rampatch.length)
                .put("rampatch_sha256", LiveUsbStockExportPolicy.sha256Hex(rampatch))
                .put("nvm_bytes", nvm.length)
                .put("nvm_sha256", LiveUsbStockExportPolicy.sha256Hex(nvm)));
        artifacts.put("qca6174_wifi_board_cal", new JSONObject()
                .put("bytes", boardCal.length)
                .put("sha256", LiveUsbStockExportPolicy.sha256Hex(boardCal)));

        JSONObject manifest = new JSONObject()
                .put("schema", 2)
                .put("device_modified", false)
                .put("exported_by", "SmartFactory_LiveUsbStockExport")
                .put("bootid_detected", bootId)
                .put("artifacts", artifacts);
        byte[] manifestBytes = (manifest.toString(2) + "\n").getBytes(UTF8);
        payload.put("STOCK_INPUTS_MANIFEST.json", manifestBytes);

        String targetMount = writeAndVerifyOnUsb(usb, payload);
        return new JSONObject()
                .put("ok", true)
                .put("bootid_detected", bootId)
                .put("usb_target", targetMount)
                .put("fastboot_bytes", fastboot.length)
                .put("bl31_bytes", bl31.length);
    }

    private static String writeAndVerifyOnUsb(LiveUsbStockExportPolicy.UsbMount usb, Map<String, byte[]> payload) throws Exception {
        boolean remountedExisting = false;
        boolean mountedPrivate = false;
        File rootDir;
        if (!usb.readOnly) {
            rootDir = new File(usb.mountPoint);
        } else if (runCmd(new String[]{"/system/bin/mount", "-o", "remount,rw", usb.mountPoint}) == 0) {
            remountedExisting = true;
            rootDir = new File(usb.mountPoint);
        } else {
            File priv = new File(PRIVATE_MOUNT_DIR);
            if (!priv.exists() && !priv.mkdirs()) throw new IOException("usb_mount_dir_failed");
            if (runCmd(new String[]{"/system/bin/mount", "-t", "vfat", "-o", "rw,dirsync,utf8", usb.device, PRIVATE_MOUNT_DIR}) != 0) {
                throw new IOException("usb_rw_mount_failed");
            }
            mountedPrivate = true;
            rootDir = priv;
        }
        try {
            File outBase = new File(rootDir, EXPORT_DIR_NAME);
            if (!outBase.exists() && !outBase.mkdirs()) throw new IOException("usb_mkdir_failed");
            for (Map.Entry<String, byte[]> entry : payload.entrySet()) {
                File dest = new File(outBase, entry.getKey());
                File parent = dest.getParentFile();
                if (parent != null && !parent.exists() && !parent.mkdirs()) throw new IOException("usb_subdir_failed");
                try (FileOutputStream fos = new FileOutputStream(dest)) {
                    fos.write(entry.getValue());
                    fos.flush();
                    fos.getFD().sync();
                }
            }
            runCmd(new String[]{"/system/bin/sync"});
            for (Map.Entry<String, byte[]> entry : payload.entrySet()) {
                File dest = new File(outBase, entry.getKey());
                byte[] readback = readBoundedFile(dest.getAbsolutePath(), 1024 * 1024);
                if (!Arrays.equals(entry.getValue(), readback)) {
                    throw new IOException("usb_readback_mismatch");
                }
            }
            return usb.mountPoint + "/" + EXPORT_DIR_NAME;
        } finally {
            runCmd(new String[]{"/system/bin/sync"});
            if (remountedExisting) {
                runCmd(new String[]{"/system/bin/mount", "-o", "remount,ro", usb.mountPoint});
            }
            if (mountedPrivate) {
                runCmd(new String[]{"/system/bin/umount", PRIVATE_MOUNT_DIR});
            }
        }
    }

    private static int runCmd(String[] cmd) {
        try {
            java.lang.Process p = new ProcessBuilder(cmd).redirectErrorStream(true).start();
            try { p.getInputStream().close(); } catch (Exception ignored) {}
            return p.waitFor();
        } catch (Exception e) {
            return -1;
        }
    }

    private static byte[] readPrefix(String path, int count) throws IOException {
        byte[] out = new byte[count];
        int pos = 0;
        try (FileInputStream fis = new FileInputStream(path)) {
            while (pos < count) {
                int r = fis.read(out, pos, count - pos);
                if (r <= 0) break;
                pos += r;
            }
        }
        if (pos < 65536) throw new IOException("short_block_read");
        return pos == count ? out : Arrays.copyOf(out, pos);
    }

    private static byte[] readBoundedFile(String path, int maxBytes) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        try (FileInputStream fis = new FileInputStream(path)) {
            int r;
            while ((r = fis.read(buf)) != -1) {
                if (bos.size() + r > maxBytes) throw new IOException("file_too_large");
                bos.write(buf, 0, r);
            }
        }
        return bos.toByteArray();
    }
}
