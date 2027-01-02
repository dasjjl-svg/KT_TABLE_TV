package net.quber.afactorymode;

import java.util.Arrays;

public final class BwEnvironmentTest {
    /** The two boot commands, written out here on their own. */
    static final String STOCK = "mmc read 0 0x7E700000 0xE6800 0x5000;bootm 0x7E700000;"
            + "mmc read 0 0x1FFBFC0 0x2C6800 0x5000; bootm 0x1FFBFC0";
    static final String USB_FIRST = "mmc read 0 0x7E700000 0xE6800 0x5000;bootm 0x7E700000;mw.l 0x1FFBFC0 0 0x2000;"
            + "setenv filesize;usb start;fatload usb 0:1 0x1FFBFC0 kttvboot.img;usb start;"
            + "fatload usb 0:1 0x1FFBFC0 kttvboot.img;usb stop;setenv bootargs $(bootargs) kttv_fs=$(filesize);"
            + "bootm 0x1FFBFC0;mmc read 0 0x1FFBFC0 0x1E000 0x4000;mmc read 0 0x27FBFC0 0x22000 0x4000;"
            + "mmc read 0 0x2FFBFC0 0x26000 0x4000;mmc read 0 0x37FBFC0 0x2A000 0x4000;bootm 0x1FFBFC0;"
            + "mmc read 0 0x1FFBFC0 0x2C6800 0x5000; bootm 0x1FFBFC0";

    public static void main(String[] args) {
        byte[] stock = FakeTv.env(FakeTv.stockVariables(2));
        byte[] edited = BwEnvironment.usbFirst(stock);
        check(Arrays.equals(edited, FakeTv.usbFirst()), "edit");
        check(Arrays.equals(stock, FakeTv.env(FakeTv.stockVariables(2))), "input_untouched");
        check(Arrays.equals(stock, BwEnvironment.stock(edited)), "round_trip");
        check(UsbInstallArmPolicy.isUsbFirst(edited) && !UsbInstallArmPolicy.isUsbFirst(stock), "usb_first");

        rejected("bw_env_bootcmd_unexpected", edited, true);
        rejected("bw_env_bootcmd_unexpected", stock, false);
        rejected("bw_env_size_invalid", new byte[65535], true);
        rejected("bw_env_size_invalid", null, true);
        byte[] broken = stock.clone();
        broken[60] ^= 1;
        rejected("bw_env_crc_invalid", broken, true);
        String[] v = FakeTv.stockVariables(2);
        rejected("bw_env_bootcmd_unexpected", FakeTv.env(v[0], v[4]), true);
        rejected("bw_env_bootcmd_unexpected", FakeTv.env(v[0], v[3], v[3], v[4]), true);
        rejected("bw_env_bootcmd_unexpected", FakeTv.env(v[3] + " ", v[4]), true);
        rejected("bw_env_bootargs_unexpected", FakeTv.env(v[0], v[3]), true);
        rejected("bw_env_bootargs_unexpected", FakeTv.env(v[3], v[4], v[4]), true);
        rejected("bw_env_bootargs_unexpected", FakeTv.env(v[3], "bootargs=quiet"), true);
        rejected("bw_env_bootargs_unexpected", FakeTv.env(v[3], v[4] + FakeTv.MTD), true);
        rejected("bw_env_bootargs_unexpected", FakeTv.env(v[3], v[4] + " kttv_env=2"), true);
        byte[] tail = stock.clone();
        tail[65000] = 1;
        FakeTv.fixCrc(tail);
        rejected("bw_env_tail_unexpected", tail, true);
        char[] filler = new char[65000];
        Arrays.fill(filler, 'x');
        rejected("bw_env_too_long", FakeTv.env("a=" + new String(filler), v[3], v[4]), true);
        System.out.println("BwEnvironmentTest ok");
    }

    private static void rejected(String code, byte[] env, boolean toUsb) {
        try {
            if (toUsb) BwEnvironment.usbFirst(env); else BwEnvironment.stock(env);
        } catch (IllegalArgumentException expected) {
            check(code.equals(expected.getMessage()), code + " got " + expected.getMessage());
            return;
        }
        throw new AssertionError(code + " accepted");
    }

    private static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); }
}
