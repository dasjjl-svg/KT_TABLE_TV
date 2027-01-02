package net.quber.afactorymode;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** Bounded file access for the root helpers. Every failure is a short reason code. */
final class HelperFiles {
    private HelperFiles() {}

    /** Exactly the first count bytes from offset on. */
    static byte[] part(File file, long offset, int count) throws IOException {
        byte[] out = new byte[count];
        int at = 0;
        try (FileInputStream in = new FileInputStream(file)) {
            for (long left = offset; left > 0; ) {
                long skipped = in.skip(left);
                if (skipped <= 0) throw new IOException("read_failed");
                left -= skipped;
            }
            while (at < count) {
                int got = in.read(out, at, count - at);
                if (got <= 0) break;
                at += got;
            }
        } catch (IOException failed) {
            throw new IOException("read_failed");
        }
        if (at != count) throw new IOException("short_read");
        return out;
    }

    static byte[] whole(File file, int maxBytes, String missingCode) throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        try (FileInputStream in = new FileInputStream(file)) {
            int got;
            while ((got = in.read(buffer)) != -1) {
                if (bytes.size() + got > maxBytes) throw new IOException("file_too_large");
                bytes.write(buffer, 0, got);
            }
        } catch (FileNotFoundException missing) {
            throw new IOException(missingCode);
        }
        return bytes.toByteArray();
    }

    /** SHA-256 of a file with one range read as zero. An empty range gives the plain hash. */
    static String sha256(File file, long zeroStart, long zeroBytes) throws IOException {
        MessageDigest digest = sha256();
        byte[] buffer = new byte[65536];
        long at = 0;
        try (FileInputStream in = new FileInputStream(file)) {
            int got;
            while ((got = in.read(buffer)) > 0) {
                long from = Math.max(at, zeroStart), to = Math.min(at + got, zeroStart + zeroBytes);
                for (long i = from; i < to; i++) buffer[(int) (i - at)] = 0;
                digest.update(buffer, 0, got);
                at += got;
            }
        } catch (IOException failed) {
            throw new IOException("read_failed");
        }
        return hex(digest.digest());
    }

    static boolean sameContent(File file, byte[] wanted) throws IOException {
        return file.isFile() && file.length() == wanted.length
                && LiveUsbStockExportPolicy.sha256Hex(wanted).equals(sha256(file, 0, 0));
    }

    static void save(File file, byte[] data) throws IOException {
        try (FileOutputStream out = new FileOutputStream(file)) {
            out.write(data);
            out.flush();
            out.getFD().sync();
        } catch (IOException failed) {
            throw new IOException("usb_write_failed");
        }
    }

    private static MessageDigest sha256() throws IOException {
        try { return MessageDigest.getInstance("SHA-256"); }
        catch (NoSuchAlgorithmException impossible) { throw new IOException("sha256_unavailable"); }
    }

    static String hex(byte[] bytes) {
        StringBuilder out = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) out.append(Integer.toHexString(256 + (b & 255)).substring(1));
        return out.toString();
    }
}
