package net.quber.afactorymode;

import java.nio.charset.Charset;
import java.util.Arrays;
import java.util.zip.CRC32;

/**
 * Makes the USB-first boot settings of a CT1105-BW from the TV's own stock settings. Two variables
 * change; every other one and the order stay. The caller compares the result with a pinned hash.
 */
final class BwEnvironment {
    private static final Charset LATIN1 = Charset.forName("ISO-8859-1");
    private static final int BYTES = UsbInstallArmPolicy.ENV_BYTES;
    private static final String TRUSTED_CORE = "mmc read 0 0x7E700000 0xE6800 0x5000;bootm 0x7E700000;";
    private static final String STOCK_KERNEL = "mmc read 0 0x1FFBFC0 0x2C6800 0x5000; bootm 0x1FFBFC0";
    private static final String LOAD = "usb start;fatload usb 0:1 0x1FFBFC0 kttvboot.img;";
    static final String STOCK_COMMAND = TRUSTED_CORE + STOCK_KERNEL;
    /** USB stick, then the installed system in fastplay, then the stock kernel. */
    static final String USB_COMMAND = TRUSTED_CORE
            + "mw.l 0x1FFBFC0 0 0x2000;setenv filesize;" + LOAD + LOAD
            + "usb stop;setenv bootargs $(bootargs) kttv_fs=$(filesize);bootm 0x1FFBFC0;"
            + "mmc read 0 0x1FFBFC0 0x1E000 0x4000;mmc read 0 0x27FBFC0 0x22000 0x4000;"
            + "mmc read 0 0x2FFBFC0 0x26000 0x4000;mmc read 0 0x37FBFC0 0x2A000 0x4000;bootm 0x1FFBFC0;"
            + STOCK_KERNEL;
    /** The signed copy that the bootloader checks is the second SPI area, so "bootargs" moves there. */
    static final String STOCK_MTD = "mtdparts=hi_sfc:1M(fastboot),1M(bootargs) ";
    static final String USB_MTD = "mtdparts=hi_sfc:1M(fastboot),1M(spare),1M(bootargs) ";
    static final String FLAG = " kttv_env=2";

    private BwEnvironment() {}

    static byte[] usbFirst(byte[] stock) {
        return edit(stock, STOCK_COMMAND, USB_COMMAND, true);
    }

    /** The exact stock settings back from ours, for a TV that is armed but whose saved copy is gone. */
    static byte[] stock(byte[] usbFirst) {
        return edit(usbFirst, USB_COMMAND, STOCK_COMMAND, false);
    }

    private static byte[] edit(byte[] env, String command, String newCommand, boolean toUsb) {
        require(env != null && env.length == BYTES, "bw_env_size_invalid");
        require(Arrays.equals(crc(env), Arrays.copyOf(env, 4)), "bw_env_crc_invalid");
        byte[] out = new byte[BYTES];
        int at = 4, used = 4, commands = 0, arguments = 0;
        while (used < BYTES && env[used] != 0) {
            int end = used;
            while (end < BYTES && env[end] != 0) end++;
            String entry = new String(env, used, end - used, LATIN1);
            if (entry.startsWith("bootcmd=")) {
                require(entry.equals("bootcmd=" + command), "bw_env_bootcmd_unexpected");
                entry = "bootcmd=" + newCommand;
                commands++;
            } else if (entry.startsWith("bootargs=")) {
                entry = arguments(entry, toUsb);
                arguments++;
            }
            byte[] bytes = entry.getBytes(LATIN1);
            require(at + bytes.length + 1 < BYTES, "bw_env_too_long");
            System.arraycopy(bytes, 0, out, at, bytes.length);
            at += bytes.length + 1;
            used = end + 1;
        }
        require(commands == 1, "bw_env_bootcmd_unexpected");
        require(arguments == 1, "bw_env_bootargs_unexpected");
        for (int i = used; i < BYTES; i++) require(env[i] == 0, "bw_env_tail_unexpected");
        System.arraycopy(crc(out), 0, out, 0, 4);
        return out;
    }

    private static String arguments(String entry, boolean toUsb) {
        String from = toUsb ? STOCK_MTD : USB_MTD;
        int at = entry.indexOf(from);
        require(at >= 0 && entry.indexOf(from, at + 1) < 0 && entry.endsWith(FLAG) != toUsb, "bw_env_bootargs_unexpected");
        String edited = entry.substring(0, at) + (toUsb ? USB_MTD : STOCK_MTD) + entry.substring(at + from.length());
        return toUsb ? edited + FLAG : edited.substring(0, edited.length() - FLAG.length());
    }

    private static byte[] crc(byte[] env) {
        CRC32 crc = new CRC32();
        crc.update(env, 4, BYTES - 4);
        long value = crc.getValue();
        return new byte[]{(byte) value, (byte) (value >>> 8), (byte) (value >>> 16), (byte) (value >>> 24)};
    }

    private static void require(boolean ok, String code) {
        if (!ok) throw new IllegalArgumentException(code);
    }
}
