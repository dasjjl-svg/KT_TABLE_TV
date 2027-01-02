package net.quber.afactorymode;

import java.io.File;
import java.io.IOException;
import java.nio.charset.Charset;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * ct1105-stock-&lt;id&gt; on the USB stick: what one TV had before it was changed. It is the owner's only
 * way back to the KT software, so a file that is already there is never replaced.
 */
final class StockFolder {
    private static final Charset ASCII = Charset.forName("US-ASCII");
    static final String RECORD = "stock-boot.txt";
    static final String BOOTARGS2 = "bootargs2.bin";
    static final String MISC = "misc.bin";
    static final String SPI = "spi-nor.bin";
    static final String BL31 = "bl31.bin";
    private static final String HASH = "[0-9a-f]{64}";

    private StockFolder() {}

    /** Tells two TVs apart without giving the MAC address away: head is the start of deviceinfo. */
    static String id(byte[] head) {
        String mac = new String(head, 0, Math.min(17, head.length), Charset.forName("ISO-8859-1"));
        if (!mac.matches("[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}")) throw new IllegalArgumentException("deviceinfo_invalid");
        return LiveUsbStockExportPolicy.sha256Hex(mac.toLowerCase(java.util.Locale.US).getBytes(ASCII)).substring(0, 12);
    }

    static File of(File stick, String id) { return new File(stick, "ct1105-stock-" + id); }

    static String firmware(String mainSoftware, String incremental) {
        for (String value : new String[]{mainSoftware, incremental}) {
            String clean = value == null ? "" : value.replaceAll("[^A-Za-z0-9._-]", "");
            if (clean.length() > 0) return clean.length() > 63 ? clean.substring(0, 63) : clean;
        }
        return "unknown";
    }

    static String record(String profile, String id, int slot, String model, String firmware, byte[] bootargs2, byte[] misc) {
        String text = "ct1105-stock-boot 1\n"
                + "profile " + profile + "\n"
                + "id " + id + "\n"
                + "slot " + slot + "\n"
                + "model " + model + "\n"
                + "firmware " + firmware + "\n"
                + "bootargs2 " + LiveUsbStockExportPolicy.sha256Hex(bootargs2) + "\n"
                + "misc " + LiveUsbStockExportPolicy.sha256Hex(misc) + "\n";
        if (!text.matches(pattern(profile, id))) throw new IllegalArgumentException("stock_record_invalid");
        return text;
    }

    private static String pattern(String profile, String id) {
        return "ct1105-stock-boot 1\nprofile " + profile + "\nid " + id + "\nslot [12]\nmodel [A-Za-z0-9_-]{1,31}\n"
                + "firmware [A-Za-z0-9._-]{1,63}\nbootargs2 " + HASH + "\nmisc " + HASH + "\n";
    }

    /** The files in the order they are written. The record comes last and makes the folder valid. */
    static Map<String, byte[]> files(String record, byte[] bootargs2, byte[] misc, byte[] spi, byte[] bl31) {
        Map<String, byte[]> files = new LinkedHashMap<String, byte[]>();
        files.put(BOOTARGS2, bootargs2);
        files.put(MISC, misc);
        files.put(SPI, spi);
        if (bl31 != null) files.put(BL31, bl31);
        files.put(RECORD, record.getBytes(ASCII));
        return files;
    }

    /** True if the folder is complete, fits this TV and really holds stock boot settings. */
    static boolean valid(File folder, BoardProfiles.Profile profile, String id, byte[] unitSpi) {
        try {
            String record = new String(HelperFiles.whole(new File(folder, RECORD), 1024, "missing"), ASCII);
            if (!record.matches(pattern(profile.id, id))) return false;
            byte[] bootargs2 = HelperFiles.whole(new File(folder, BOOTARGS2), UsbInstallArmPolicy.STAGED_BYTES, "missing");
            byte[] misc = HelperFiles.whole(new File(folder, MISC), UsbInstallArmPolicy.BCB_BYTES, "missing");
            if (bootargs2.length != UsbInstallArmPolicy.STAGED_BYTES || misc.length != UsbInstallArmPolicy.BCB_BYTES
                    || UsbInstallArmPolicy.isUsbFirst(bootargs2)
                    || !record.contains("\nbootargs2 " + LiveUsbStockExportPolicy.sha256Hex(bootargs2) + "\n")
                    || !record.contains("\nmisc " + LiveUsbStockExportPolicy.sha256Hex(misc) + "\n")) return false;
            // The bootloader never changes, so the saved SPI copy has to start like this TV's.
            return new File(folder, SPI).length() == LiveUsbStockExportPolicy.SPI_FULL_BYTES
                    && Arrays.equals(HelperFiles.part(new File(folder, SPI), 0, profile.fastbootBytes),
                            Arrays.copyOf(unitSpi, profile.fastbootBytes))
                    && (!profile.bw() || profile.bl31Sha256.equals(HelperFiles.sha256(new File(folder, BL31), 0, 0)));
        } catch (IOException incomplete) {
            return false;
        }
    }

    /**
     * True if a valid folder is about the system the TV runs now. After a KT update it may run from the
     * other slot, and a record of the old one would take it back to the old system. active is the
     * start of the boot settings in use. A folder written on a TV that already started from the stick
     * has those settings instead.
     */
    static boolean current(File folder, int slot, byte[] active) throws IOException {
        String record = new String(HelperFiles.whole(new File(folder, RECORD), 1024, "read_failed"), ASCII);
        byte[] saved = HelperFiles.part(new File(folder, SPI), UsbInstallFlow.ACTIVE_COPY, active.length);
        return record.contains("\nslot " + slot + "\n")
                && (Arrays.equals(saved, active) || UsbInstallArmPolicy.isUsbFirst(saved));
    }

    /** What is still missing. A file with other content is somebody's original, so it stops here. */
    static Map<String, byte[]> missing(File folder, Map<String, byte[]> wanted) throws IOException {
        Map<String, byte[]> missing = new LinkedHashMap<String, byte[]>();
        for (Map.Entry<String, byte[]> entry : wanted.entrySet()) {
            File file = new File(folder, entry.getKey());
            if (!file.exists()) missing.put(entry.getKey(), entry.getValue());
            else if (!HelperFiles.sameContent(file, entry.getValue())) throw new IOException("stock_folder_conflict");
        }
        return missing;
    }

    /** Writes each file under a temporary name and gives it its own name once it reads back right. */
    static void write(File folder, Map<String, byte[]> files, Runnable sync) throws IOException {
        if (!folder.isDirectory() && !folder.mkdirs()) throw new IOException("usb_mkdir_failed");
        for (Map.Entry<String, byte[]> entry : files.entrySet()) {
            File file = new File(folder, entry.getKey()), part = new File(folder, entry.getKey() + ".part");
            HelperFiles.save(part, entry.getValue());
            sync.run();
            if (!HelperFiles.sameContent(part, entry.getValue())) throw new IOException("usb_readback_mismatch");
            if (file.exists() || !part.renameTo(file)) throw new IOException("usb_write_failed");
        }
        sync.run();
        for (Map.Entry<String, byte[]> entry : files.entrySet()) {
            if (!HelperFiles.sameContent(new File(folder, entry.getKey()), entry.getValue())) {
                throw new IOException("usb_readback_mismatch");
            }
        }
    }
}
