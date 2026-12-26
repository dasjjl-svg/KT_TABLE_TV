package net.quber.afactorymode;

import java.nio.charset.Charset;
import java.util.Arrays;
import java.util.zip.CRC32;

public final class UsbInstallArmPolicyTest {
    private static final Charset ASCII = Charset.forName("US-ASCII");
    private static final String USB = "mw.l 0x01000000 0 0x2000;usb start;fatload usb 0:1 0x01000000 ct1105.img;usb stop;bootm 0x01000000;";
    private static final String EMMC = "mmc read 0 0x01000000 0x1E000 0x11000;bootm 0x01000000";

    public static void main(String[] args) {
        byte[] good = env("bootdelay=0", "bootcmd=" + USB + EMMC, "stdin=serial");
        UsbInstallArmPolicy.validateEnv(good);
        check((USB + EMMC).equals(UsbInstallArmPolicy.variable(good, "bootcmd")), "bootcmd_read");
        check(UsbInstallArmPolicy.variable(good, "bootargs") == null, "missing_variable");

        byte[] staged = UsbInstallArmPolicy.staged(good);
        check(staged.length == 131072 && Arrays.equals(Arrays.copyOf(staged, 65536), good), "staged_head");
        for (int i = 65536; i < staged.length; i++) check(staged[i] == 0, "staged_tail_zero");

        rejected("env_size_invalid", Arrays.copyOf(good, 65535));
        byte[] flipped = good.clone();
        flipped[100] ^= 1;
        rejected("env_crc_invalid", flipped);
        rejected("env_bootcmd_missing", env("bootdelay=0"));
        rejected("env_usb_boot_missing", env("bootcmd=" + EMMC));
        rejected("env_emmc_fallback_missing", env("bootcmd=" + USB));
        rejected("env_emmc_fallback_missing", env("bootcmd=" + EMMC + ";" + USB));

        byte[] bcb = UsbInstallArmPolicy.bootControlBlock();
        check(bcb.length == 64, "bcb_size");
        check("boot-kernel".equals(new String(bcb, 0, 11, ASCII)) && bcb[11] == 0, "bcb_command");
        check("install-success-2".equals(new String(bcb, 32, 17, ASCII)) && bcb[49] == 0, "bcb_status");

        String sha = "c1ba50ce0a701c9dc72b7288425728fcfa6ee9e4372a92af351e1cd08f82c82a";
        UsbInstallArmPolicy.requireListed("# sha256, bytes, file, partition\n" + sha + " 65536 env.bin bootargs2\n", sha);
        listedRejected("# x\n" + sha + " 65536 env.bin misc\n", sha);
        listedRejected(sha.replace('c', 'd') + " 65536 env.bin bootargs2\n", sha);
        listedRejected(null, sha);

        check("misc".equals(UsbInstallArmPolicy.partitionName("MAJOR=179\nDEVTYPE=partition\nPARTNAME=misc\n")), "partname");
        check(UsbInstallArmPolicy.partitionName("MAJOR=179\n") == null, "partname_missing");
        UsbInstallArmPolicy.requireGeometry("bootargs2", 2048, 2048);
        UsbInstallArmPolicy.requireGeometry("misc", 286720, 40960);
        geometryRejected("bootargs2", 4096, 2048);
        geometryRejected("misc", 286720, 20480);
        geometryRejected("system", 2048, 2048);
        System.out.println("UsbInstallArmPolicyTest ok");
    }

    private static byte[] env(String... variables) {
        byte[] out = new byte[65536];
        int at = 4;
        for (String v : variables) {
            byte[] b = v.getBytes(ASCII);
            System.arraycopy(b, 0, out, at, b.length);
            at += b.length + 1;
        }
        CRC32 crc = new CRC32();
        crc.update(out, 4, out.length - 4);
        long value = crc.getValue();
        for (int i = 0; i < 4; i++) out[i] = (byte) (value >>> (8 * i));
        return out;
    }

    private static void rejected(String code, byte[] env) {
        try {
            UsbInstallArmPolicy.validateEnv(env);
        } catch (IllegalArgumentException expected) {
            check(code.equals(expected.getMessage()), code + " got " + expected.getMessage());
            return;
        }
        throw new AssertionError(code + " accepted");
    }

    private static void listedRejected(String manifest, String sha) {
        try {
            UsbInstallArmPolicy.requireListed(manifest, sha);
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError("manifest accepted");
    }

    private static void geometryRejected(String name, long start, long sectors) {
        try {
            UsbInstallArmPolicy.requireGeometry(name, start, sectors);
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError("geometry accepted");
    }

    private static void check(boolean ok, String what) {
        if (!ok) throw new AssertionError(what);
    }
}
