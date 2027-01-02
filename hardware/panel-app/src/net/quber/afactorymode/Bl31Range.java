package net.quber.afactorymode;

import java.io.File;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.util.Arrays;

/**
 * The BW images leave out the KT bootloader part (BL31) and ship with zeros in its place. The TV's
 * own copy goes there. A pinned hash of such an image is the hash with this range zero.
 */
final class Bl31Range {
    private static final int START = BoardProfiles.BL31_IMAGE_OFFSET;
    private static final int BYTES = BoardProfiles.BL31_BYTES;

    private Bl31Range() {}

    static String imageSha256(File image) throws IOException {
        return HelperFiles.sha256(image, START, BYTES);
    }

    /** False if the range is still zero, true if it holds the expected BL31. Anything else is damage. */
    static boolean filled(File image, String bl31Sha256) throws IOException {
        byte[] range = HelperFiles.part(image, START, BYTES);
        if (UsbInstallArmPolicy.isZero(range)) return false;
        if (!LiveUsbStockExportPolicy.sha256Hex(range).equals(bl31Sha256)) throw new IOException("bw_installer_damaged");
        return true;
    }

    /** Puts BL31 into an image whose range is zero. Nothing else in the file changes. */
    static void fill(File image, byte[] bl31, String bl31Sha256) throws IOException {
        if (bl31.length != BYTES || !LiveUsbStockExportPolicy.sha256Hex(bl31).equals(bl31Sha256)) {
            throw new IOException("bl31_unreviewed");
        }
        if (filled(image, bl31Sha256)) return;
        try (RandomAccessFile out = new RandomAccessFile(image, "rw")) {
            out.seek(START);
            out.write(bl31);
            out.getFD().sync();
        } catch (IOException failed) {
            throw new IOException("usb_write_failed");
        }
        if (!Arrays.equals(bl31, HelperFiles.part(image, START, BYTES))) throw new IOException("usb_readback_mismatch");
    }
}
