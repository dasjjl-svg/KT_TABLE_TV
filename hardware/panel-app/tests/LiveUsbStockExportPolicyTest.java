package net.quber.afactorymode;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.Charset;
import java.util.Arrays;

public final class LiveUsbStockExportPolicyTest {
    private static final Charset ASCII = Charset.forName("US-ASCII");
    private static int checks;

    public static void main(String[] args) {
        byte[] spi = new byte[LiveUsbStockExportPolicy.SPI_FULL_BYTES];
        Arrays.fill(spi, (byte) 0xFF);
        byte[] advca = "Hisilicon_ADVCA_ImgHead_MagicNum".getBytes(ASCII);
        System.arraycopy(advca, 0, spi, 0, advca.length);
        spi[300031] = 0x5A;
        byte[] bootid1 = "bootid=1\0".getBytes(ASCII);
        System.arraycopy(bootid1, 0, spi, 0x100040, bootid1.length);

        check(LiveUsbStockExportPolicy.detectBootId(spi) == 1, "bootid_1");
        byte[] fb = LiveUsbStockExportPolicy.extractFastboot(spi);
        check(fb.length == 300032, "fastboot_aligned_len");
        check((fb[300031] & 0xFF) == 0x5A, "fastboot_tail_byte");
        byte[] bootargs = LiveUsbStockExportPolicy.extractBootargs(spi);
        check(bootargs.length == 65536 && bootargs[0x40] == 'b', "bootargs_slice");

        Arrays.fill(spi, 0x100000, 0x110000, (byte) 0xFF);
        byte[] bootid2 = "bootid=2\0".getBytes(ASCII);
        System.arraycopy(bootid2, 0, spi, 0x200010, bootid2.length);
        check(LiveUsbStockExportPolicy.detectBootId(spi) == 2, "bootid_2_fallback_env");
        check(LiveUsbStockExportPolicy.extractBootargs(spi)[0x10] == 'b', "bootargs_fallback_env");

        byte[] badSpi = new byte[LiveUsbStockExportPolicy.SPI_FULL_BYTES];
        Arrays.fill(badSpi, (byte) 0xFF);
        reject(new Runnable() { public void run() { LiveUsbStockExportPolicy.extractFastboot(badSpi); } }, "missing_advca");

        byte[] realStyleSpi = new byte[LiveUsbStockExportPolicy.SPI_FULL_BYTES];
        ByteBuffer rsb = ByteBuffer.wrap(realStyleSpi).order(ByteOrder.LITTLE_ENDIAN);
        rsb.putInt(0x0214, 0x3000);
        rsb.putInt(0x0218, 0x3400);
        rsb.putInt(0x0408, 0x43000);
        byte[] auxId = "\0Hi3798CV200_20150730_001".getBytes(ASCII);
        System.arraycopy(auxId, 0, realStyleSpi, 0x3000, auxId.length);
        realStyleSpi[300031] = (byte) 0xA8;
        byte[] realFb = LiveUsbStockExportPolicy.extractFastboot(realStyleSpi);
        check(realFb.length == 300032 && (realFb[300031] & 0xFF) == 0xA8, "hi3798_aux_zero_padded_fastboot");

        ByteBuffer kern = ByteBuffer.allocate(131072).order(ByteOrder.LITTLE_ENDIAN);
        kern.position(8192);
        kern.put("ANDROID!".getBytes(ASCII));
        kern.position(8192 + 36);
        kern.putInt(16384);
        int fipOff = 8192 + 16384;
        kern.position(fipOff);
        kern.putInt(0xAA640001);
        kern.putInt(0x12345678);
        kern.putLong(0L);
        byte[] uuidBl31 = new byte[]{
            0x47, (byte) 0xd4, 0x08, 0x6d, 0x4c, (byte) 0xfe, (byte) 0x98, 0x46,
            (byte) 0x9b, (byte) 0x95, 0x29, 0x50, (byte) 0xcb, (byte) 0xbd, 0x5a, 0x00
        };
        kern.put(uuidBl31);
        kern.putLong(136L);
        kern.putLong(36904L);
        kern.putLong(0L);
        byte[] expectedBl31 = new byte[36904];
        for (int i = 0; i < expectedBl31.length; i++) expectedBl31[i] = (byte) ((i * 7 + 3) & 0xFF);
        kern.position(fipOff + 136);
        kern.put(expectedBl31);

        byte[] extractedBl31 = LiveUsbStockExportPolicy.extractBl31(kern.array());
        check(Arrays.equals(expectedBl31, extractedBl31), "bl31_exact_bytes");

        byte[] rp = new byte[64];
        rp[0] = 0x01;
        LiveUsbStockExportPolicy.validateQcaRampatch(rp);
        byte[] nvm = new byte[16];
        nvm[0] = 0x02;
        LiveUsbStockExportPolicy.validateQcaNvm(nvm);
        LiveUsbStockExportPolicy.validateWifiBoardCal(new byte[8124]);
        reject(new Runnable() { public void run() { LiveUsbStockExportPolicy.validateWifiBoardCal(new byte[8120]); } }, "bad_board_cal");

        String realMounts = "/dev/block/platform/soc/by-name/system /system ext4 ro,relatime 0 0\n"
                + "/dev/block/vold/8:1 /mnt/sda/sda1 vfat ro,dirsync,nosuid 0 0\n"
                + "/dev/block/sda1 /mnt/usb1 vfat ro,dirsync,nosuid,nodev 0 0\n";
        LiveUsbStockExportPolicy.UsbMount m = LiveUsbStockExportPolicy.findUsbVfatMount(realMounts);
        check("/dev/block/sda1".equals(m.device) && "/mnt/usb1".equals(m.mountPoint) && m.readOnly, "prefer_block_sda1");

        String voldOnly = "/dev/block/vold/8:1 /mnt/sda/sda1 vfat rw,dirsync 0 0\n";
        LiveUsbStockExportPolicy.UsbMount mv = LiveUsbStockExportPolicy.findUsbVfatMount(voldOnly);
        check("/dev/block/vold/8:1".equals(mv.device) && "/mnt/sda/sda1".equals(mv.mountPoint) && !mv.readOnly, "vold_fallback");

        reject(new Runnable() {
            public void run() {
                LiveUsbStockExportPolicy.findUsbVfatMount("/dev/block/mmcblk0p22 /data ext4 rw 0 0\n");
            }
        }, "no_usb_mount");

        check(LiveUsbStockExportPolicy.sha256Hex(new byte[0]).equals(
                "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"), "empty_sha256");
        System.out.println("LiveUsbStockExportPolicyTest passed: " + checks + " checks");
    }

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError("Failed check: " + label);
        checks++;
    }

    private static void reject(Runnable action, String label) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            checks++;
            return;
        }
        throw new AssertionError("Expected rejection: " + label);
    }
}
