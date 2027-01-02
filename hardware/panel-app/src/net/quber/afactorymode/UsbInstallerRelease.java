package net.quber.afactorymode;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** Match the stock helper to one release of the USB files before changing the next boot. */
final class UsbInstallerRelease {
    private UsbInstallerRelease() {}

    /** The version the texts on the screen name. */
    static final String VERSION = "1.1.8";

    /*
     * The release pins. They are all here: the two hashes below, the size of ct1105.img in check()
     * and the two BW values. Do not edit them by hand. When the files of a release are final, run
     *     python3 hardware/panel-app/pin_release.py <folder with the files of the USB stick>
     * and build SmartFactory.apk again. It reads ct1105/manifest.txt, ct1105.img and kttvboot.img
     * (which must still have zeros where BL31 goes) and writes the values into this file.
     *
     * With empty BW values button 3 refuses a CT1105-BW with release_without_bw.
     */
    static final String MANIFEST = "4c75873883775325fb82669f4a50add50d8666dbf94a9aa57b34ef6aa836a0a3";
    static final String INSTALLER = "c0c7d9fcfcb8a7dba507d9c6affec4e93741eb5dab748a46cd0a33a8812f8eaa";
    /** kttvboot.img, hashed with the BL31 range zero. */
    static final String BW_INSTALLER = "94c8531fb20be290a6bd76f78240033d5858f09ba18c6277cdd9d51e6100d1fd";
    static final long BW_INSTALLER_BYTES = 31555584L;

    static void check(File root, byte[] manifest) throws IOException {
        if (!MANIFEST.equals(hex(digest().digest(manifest)))) throw new IOException("installer_version_mismatch");
        // The TV installer verifies every hash before committing the system.
        for (String line : new String(manifest, "US-ASCII").split("\n")) {
            if (line.startsWith("#")) continue;
            String[] fields = line.split(" ");
            File file = new File(root, "ct1105/" + fields[2]);
            if (!file.isFile() || file.length() != Long.parseLong(fields[1]))
                throw new IOException("installer_payload_missing");
        }
        File installer = new File(root, "ct1105.img");
        if (!installer.isFile() || installer.length() != 31555584L) throw new IOException("installer_image_missing");
        MessageDigest md = digest();
        byte[] buffer = new byte[65536];
        try (FileInputStream input = new FileInputStream(installer)) {
            int n;
            while ((n = input.read(buffer)) > 0) md.update(buffer, 0, n);
        }
        if (!INSTALLER.equals(hex(md.digest()))) throw new IOException("installer_version_mismatch");
    }

    /** kttvboot.img, with or without the TV's BL31 in it. */
    static void checkBw(File image, String bl31Sha256) throws IOException {
        checkBw(image, bl31Sha256, BW_INSTALLER, BW_INSTALLER_BYTES);
    }

    static void checkBw(File image, String bl31Sha256, String expected, long bytes) throws IOException {
        if (!expected.matches("[0-9a-f]{64}") || bytes <= 0) throw new IOException("release_without_bw");
        if (!image.isFile()) throw new IOException("bw_installer_missing");
        if (image.length() != bytes || !expected.equals(Bl31Range.imageSha256(image))) throw new IOException("bw_installer_damaged");
        Bl31Range.filled(image, bl31Sha256);
    }

    private static MessageDigest digest() throws IOException {
        try { return MessageDigest.getInstance("SHA-256"); }
        catch (NoSuchAlgorithmException e) { throw new IOException("sha256_unavailable", e); }
    }

    private static String hex(byte[] bytes) {
        StringBuilder s = new StringBuilder();
        for (byte b : bytes) s.append(Integer.toHexString(256 + (b & 255)).substring(1));
        return s.toString();
    }
}
