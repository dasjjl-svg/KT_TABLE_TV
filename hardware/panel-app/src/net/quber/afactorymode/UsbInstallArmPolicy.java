package net.quber.afactorymode;

import java.nio.charset.Charset;
import java.util.Arrays;
import java.util.zip.CRC32;

/** Checks for the step that makes a stock TV boot the USB installer on its next start. */
public final class UsbInstallArmPolicy {
    private static final Charset ASCII = Charset.forName("US-ASCII");
    public static final int ENV_BYTES = 65536;
    /** The stock bootloader copies this much of bootargs2 to SPI; the half after the env stays zero. */
    public static final int STAGED_BYTES = 131072;
    public static final int BCB_BYTES = 64;
    public static final long BOOTARGS2_START_SECTOR = 2048L;
    public static final long BOOTARGS2_SECTORS = 2048L;
    public static final long MISC_START_SECTOR = 286720L;
    public static final long MISC_SECTORS = 40960L;
    /** The bootloader reads this much of misc; a stock TV keeps all of it zero between restarts. */
    public static final int MISC_HEAD_BYTES = 0x1800;
    private static final long MIB = 2048L;
    /** {start, size} in sectors. The stock kernel command line gives this layout for both slots. */
    private static final Object[][] AREAS = {
        {"bootargs1", 0L, MIB},
        {"bootargs2", BOOTARGS2_START_SECTOR, BOOTARGS2_SECTORS},
        {"deviceinfo", 2 * MIB, 2 * MIB},
        {"fastplay", 60 * MIB, 40 * MIB},
        {"misc", MISC_START_SECTOR, MISC_SECTORS},
        {"trustedcore", 461 * MIB, 40 * MIB},
        {"kernel", 1421 * MIB, 40 * MIB},
    };
    private static final String USB_BOOT = "fatload usb 0:1 0x01000000 ct1105.img";
    private static final String EMMC_BOOT = "mmc read 0 0x01000000 0x1E000 0x11000";

    private UsbInstallArmPolicy() {}

    /** The env must be intact, try the USB stick first and still fall back to the internal storage. */
    public static void validateEnv(byte[] env) {
        require(env != null && env.length == ENV_BYTES, "env_size_invalid");
        require(crcValid(env), "env_crc_invalid");
        String command = variable(env, "bootcmd");
        require(command != null, "env_bootcmd_missing");
        int usb = command.indexOf(USB_BOOT);
        int emmc = command.indexOf(EMMC_BOOT);
        require(usb >= 0, "env_usb_boot_missing");
        require(emmc > usb, "env_emmc_fallback_missing");
    }

    public static String variable(byte[] env, String name) {
        byte[] prefix = (name + "=").getBytes(ASCII);
        int start = 4;
        while (start < env.length && env[start] != 0) {
            int end = start;
            while (end < env.length && env[end] != 0) end++;
            if (end - start >= prefix.length && matches(env, start, prefix)) {
                return new String(env, start + prefix.length, end - start - prefix.length, ASCII);
            }
            start = end + 1;
        }
        return null;
    }

    /** What is written to bootargs2: the env, then zeros, as on the unit this was checked on. */
    public static byte[] staged(byte[] env) {
        validateEnv(env);
        byte[] out = new byte[STAGED_BYTES];
        System.arraycopy(env, 0, out, 0, ENV_BYTES);
        return out;
    }

    /** The command the stock bootloader reads from misc: copy bootargs2 to SPI and clear misc. */
    public static byte[] bootControlBlock() {
        byte[] out = new byte[BCB_BYTES];
        byte[] command = "boot-kernel".getBytes(ASCII);
        byte[] status = "install-success-2".getBytes(ASCII);
        System.arraycopy(command, 0, out, 0, command.length);
        System.arraycopy(status, 0, out, 32, status.length);
        return out;
    }

    /** The manifest of the install files must list exactly this env for bootargs2. */
    public static void requireListed(String manifest, String envSha256) {
        require(manifest != null && envSha256 != null && envSha256.matches("[0-9a-f]{64}"), "manifest_invalid");
        String wanted = envSha256 + " " + ENV_BYTES + " env.bin bootargs2";
        for (String line : manifest.split("\n")) {
            if (line.trim().equals(wanted)) return;
        }
        throw new IllegalArgumentException("env_not_in_manifest");
    }

    public static String partitionName(String uevent) {
        if (uevent == null) return null;
        for (String line : uevent.split("\n")) {
            if (line.startsWith("PARTNAME=")) return line.substring(9).trim();
        }
        return null;
    }

    /** Where the stock layout puts an area. Its partition number is not known, its name may differ. */
    public static long startSector(String name) { return (Long) area(name)[1]; }

    public static void requireGeometry(String name, long startSector, long sectors) {
        Object[] area = area(name);
        require(startSector == (Long) area[1] && sectors == (Long) area[2], name + "_layout_unexpected");
    }

    private static Object[] area(String name) {
        for (Object[] area : AREAS) if (area[0].equals(name)) return area;
        throw new IllegalArgumentException("partition_not_allowed");
    }

    /** The slot the stock system was started from. */
    public static int bootSlot(String cmdline) {
        int slot = 0;
        for (String word : cmdline == null ? new String[0] : cmdline.trim().split("\\s+")) {
            if (!word.startsWith("bootid=")) continue;
            int found = word.equals("bootid=1") ? 1 : word.equals("bootid=2") ? 2 : 0;
            require(found != 0 && (slot == 0 || slot == found), "boot_slot_unknown");
            slot = found;
        }
        require(slot != 0, "boot_slot_unknown");
        return slot;
    }

    /** True if this boot environment already starts the installer from the USB stick. */
    public static boolean isUsbFirst(byte[] area) {
        if (area == null || area.length < ENV_BYTES || !crcValid(area)) return false;
        String command = variable(Arrays.copyOf(area, ENV_BYTES), "bootcmd");
        return command != null && command.contains("fatload usb 0:1 ");
    }

    /**
     * What is wrong with the stock boot settings of a slot, or null. The installer goes by the same
     * conditions (stock_env_ok in usb-installer/stock.h) and puts back no settings that fail one.
     * The signature block behind them is checked by StockSignatures.
     */
    static String stockProblem(byte[] area, int slot) {
        if (area == null || area.length < ENV_BYTES || !crcValid(area)) return "crc_invalid";
        if (area[ENV_BYTES - 1] != 0) return "end_missing";
        boolean own = false, other = false, boots = false;
        for (String entry : new String(area, 4, ENV_BYTES - 4, Charset.forName("ISO-8859-1")).split("\0")) {
            if (entry.length() == 0) break;
            // A variable of its own, or a word of the kernel command line.
            for (String word : entry.split(" ")) {
                if (word.equals("bootid=" + slot)) own = true;
                else if (word.startsWith("bootid=")) other = true;
            }
            if (entry.startsWith("bootcmd=")) boots = entry.contains("bootm") && !entry.contains("usb");
        }
        return other ? "other_slot" : !own ? "slot_missing" : !boots ? "command_unexpected" : null;
    }

    /** True if misc holds exactly our own command, false if it is empty. Anything else is refused. */
    public static boolean commandPending(byte[] head) {
        require(head != null && head.length == MISC_HEAD_BYTES, "misc_size_invalid");
        if (isZero(head)) return false;
        require(Arrays.equals(head, Arrays.copyOf(bootControlBlock(), MISC_HEAD_BYTES)), "misc_in_use");
        return true;
    }

    public static boolean isZero(byte[] data) {
        for (byte b : data) if (b != 0) return false;
        return true;
    }

    private static boolean crcValid(byte[] env) {
        CRC32 crc = new CRC32();
        crc.update(env, 4, ENV_BYTES - 4);
        long stored = (env[0] & 255L) | (env[1] & 255L) << 8 | (env[2] & 255L) << 16 | (env[3] & 255L) << 24;
        return stored == crc.getValue();
    }

    private static boolean matches(byte[] data, int offset, byte[] prefix) {
        for (int i = 0; i < prefix.length; i++) if (data[offset + i] != prefix[i]) return false;
        return true;
    }

    private static void require(boolean ok, String code) {
        if (!ok) throw new IllegalArgumentException(code);
    }
}
