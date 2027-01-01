package net.quber.afactorymode;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** Match the stock helper to the v1.1.7 USB image before changing the next boot. */
final class UsbInstallerRelease {
    private UsbInstallerRelease() {}

    static final String MANIFEST = "1a535f4e2f17c484b3617be182352c40caf0b08a343291ba64be84ce9bc96ea0";
    static final String INSTALLER = "7d384cf0b68c41d4c3470cadc9f823306ec2c2555162512ce1cb5570d154b251";

    static void check(File root, byte[] manifest) throws IOException {
        if (!MANIFEST.equals(hex(digest().digest(manifest)))) throw new IOException("installer_version_mismatch");
        // The TV installer verifies all six hashes before committing the system.
        for (String line : new String(manifest, "US-ASCII").split("\n")) {
            if (line.startsWith("#")) continue;
            String[] fields = line.split(" ");
            File file = new File(root, "ct1105/" + fields[2]);
            if (!file.isFile() || file.length() != Long.parseLong(fields[1]))
                throw new IOException("installer_payload_missing");
        }
        File installer = new File(root, "ct1105.img");
        if (!installer.isFile() || installer.length() != 29065216L) throw new IOException("installer_image_missing");
        MessageDigest md = digest();
        byte[] buffer = new byte[65536];
        try (FileInputStream input = new FileInputStream(installer)) {
            int n;
            while ((n = input.read(buffer)) > 0) md.update(buffer, 0, n);
        }
        if (!INSTALLER.equals(hex(md.digest()))) throw new IOException("installer_version_mismatch");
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
