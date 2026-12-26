package net.quber.afactorymode;

import java.nio.charset.Charset;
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
    private static final String USB_BOOT = "fatload usb 0:1 0x01000000 ct1105.img";
    private static final String EMMC_BOOT = "mmc read 0 0x01000000 0x1E000 0x11000";

    private UsbInstallArmPolicy() {}

    /** The env must be intact, try the USB stick first and still fall back to the internal storage. */
    public static void validateEnv(byte[] env) {
        require(env != null && env.length == ENV_BYTES, "env_size_invalid");
        CRC32 crc = new CRC32();
        crc.update(env, 4, ENV_BYTES - 4);
        long stored = (env[0] & 255L) | (env[1] & 255L) << 8 | (env[2] & 255L) << 16 | (env[3] & 255L) << 24;
        require(stored == crc.getValue(), "env_crc_invalid");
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

    public static void requireGeometry(String name, long startSector, long sectors) {
        if ("bootargs2".equals(name)) {
            require(startSector == BOOTARGS2_START_SECTOR && sectors == BOOTARGS2_SECTORS, "bootargs2_layout_unexpected");
        } else if ("misc".equals(name)) {
            require(startSector == MISC_START_SECTOR && sectors == MISC_SECTORS, "misc_layout_unexpected");
        } else {
            throw new IllegalArgumentException("partition_not_allowed");
        }
    }

    private static boolean matches(byte[] data, int offset, byte[] prefix) {
        for (int i = 0; i < prefix.length; i++) if (data[offset + i] != prefix[i]) return false;
        return true;
    }

    private static void require(boolean ok, String code) {
        if (!ok) throw new IllegalArgumentException(code);
    }
}
