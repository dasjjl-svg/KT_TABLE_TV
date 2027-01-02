package net.quber.afactorymode;

import java.io.IOException;
import java.io.InputStream;
import java.math.BigInteger;
import java.nio.charset.Charset;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;

/**
 * The checks the stock bootloader makes on every start, before it runs the boot command. A TV whose
 * signed areas do not pass them resets before it ever reads the USB stick, so button 3 makes the
 * same checks with the TV's own key before it changes anything.
 *
 * RSA-2048 with exponent 3, PKCS#1 v1.5 and SHA-256. The key is at the start of the SPI flash.
 */
final class StockSignatures {
    private static final Charset ASCII = Charset.forName("US-ASCII");
    private static final byte[] MAGIC = "Hisilicon_ADVCA_ImgHead_MagicNum".getBytes(ASCII);
    private static final byte[] DIGEST_INFO = {0x30, 0x31, 0x30, 0x0d, 0x06, 0x09, 0x60, (byte) 0x86, 0x48, 0x01,
            0x65, 0x03, 0x04, 0x02, 0x01, 0x05, 0x00, 0x04, 0x20};
    private static final BigInteger EXPONENT = BigInteger.valueOf(3);
    static final int KEY_BYTES = 256;
    static final int ENV_BYTES = 65536;
    /** The boot settings and the block with their hash and signature. */
    static final int SIGNED_ENV_BYTES = 131072;
    static final int ENV_HASH_OFFSET = ENV_BYTES + 0x50;
    static final int ENV_SIGNATURE_OFFSET = ENV_BYTES + 0x74;
    static final int IMAGE_BODY = 0x2000;
    static final long MAX_IMAGE_BYTES = 40L * 1024L * 1024L;

    private final BigInteger modulus;

    StockSignatures(byte[] spi) {
        if (spi == null || spi.length < 2 * KEY_BYTES) throw new IllegalArgumentException("secure_key_invalid");
        modulus = new BigInteger(1, Arrays.copyOf(spi, KEY_BYTES));
        BigInteger exponent = new BigInteger(1, Arrays.copyOfRange(spi, KEY_BYTES, 2 * KEY_BYTES));
        if (modulus.bitLength() != KEY_BYTES * 8 || !modulus.testBit(0) || !EXPONENT.equals(exponent)) {
            throw new IllegalArgumentException("secure_key_invalid");
        }
    }

    /** What is wrong with signed boot settings, or null. */
    String environmentProblem(byte[] area) {
        if (area == null || area.length < SIGNED_ENV_BYTES || !startsWith(area, ENV_BYTES, MAGIC)) return "signature_missing";
        MessageDigest sha = sha256();
        sha.update(area, 0, ENV_BYTES);
        byte[] hash = sha.digest();
        if (!Arrays.equals(hash, Arrays.copyOfRange(area, ENV_HASH_OFFSET, ENV_HASH_OFFSET + hash.length))) return "hash_mismatch";
        return signed(hash, Arrays.copyOfRange(area, ENV_SIGNATURE_OFFSET, ENV_SIGNATURE_OFFSET + KEY_BYTES))
                ? null : "signature_invalid";
    }

    /** What is wrong with a signed image, or null. The image is read once, in small pieces. */
    String imageProblem(InputStream image) throws IOException {
        byte[] buffer = new byte[65536];
        if (!fill(image, buffer, IMAGE_BODY)) return "truncated";
        long total = le32(buffer, 0x28), signature = le32(buffer, 0x30);
        if (!startsWith(buffer, 0, MAGIC) || le32(buffer, 0x2c) != IMAGE_BODY
                || le32(buffer, 0x34) != signature || le32(buffer, 0x38) != KEY_BYTES) return "header_invalid";
        if (total > MAX_IMAGE_BYTES || signature <= IMAGE_BODY || signature + KEY_BYTES > total) return "size_invalid";
        MessageDigest sha = sha256();
        sha.update(buffer, 0, IMAGE_BODY);
        for (long left = signature - IMAGE_BODY; left > 0; ) {
            int count = (int) Math.min(left, buffer.length);
            if (!fill(image, buffer, count)) return "truncated";
            sha.update(buffer, 0, count);
            left -= count;
        }
        if (!fill(image, buffer, KEY_BYTES)) return "truncated";
        return signed(sha.digest(), Arrays.copyOf(buffer, KEY_BYTES)) ? null : "signature_invalid";
    }

    private boolean signed(byte[] hash, byte[] signature) {
        BigInteger value = new BigInteger(1, signature);
        if (value.compareTo(modulus) >= 0) return false;
        byte[] opened = value.modPow(EXPONENT, modulus).toByteArray();
        byte[] expected = new byte[KEY_BYTES];
        Arrays.fill(expected, (byte) 0xff);
        expected[0] = 0;
        expected[1] = 1;
        int at = KEY_BYTES - DIGEST_INFO.length - hash.length;
        expected[at - 1] = 0;
        System.arraycopy(DIGEST_INFO, 0, expected, at, DIGEST_INFO.length);
        System.arraycopy(hash, 0, expected, at + DIGEST_INFO.length, hash.length);
        // The leading zero byte is not part of toByteArray(); every other byte has to match.
        return opened.length == KEY_BYTES - 1 && Arrays.equals(opened, Arrays.copyOfRange(expected, 1, KEY_BYTES));
    }

    private static boolean fill(InputStream input, byte[] buffer, int count) throws IOException {
        int at = 0;
        while (at < count) {
            int got = input.read(buffer, at, count - at);
            if (got <= 0) return false;
            at += got;
        }
        return true;
    }

    private static boolean startsWith(byte[] data, int offset, byte[] prefix) {
        for (int i = 0; i < prefix.length; i++) if (data[offset + i] != prefix[i]) return false;
        return true;
    }

    private static long le32(byte[] data, int at) {
        return (data[at] & 255L) | (data[at + 1] & 255L) << 8 | (data[at + 2] & 255L) << 16 | (data[at + 3] & 255L) << 24;
    }

    private static MessageDigest sha256() {
        try { return MessageDigest.getInstance("SHA-256"); }
        catch (NoSuchAlgorithmException impossible) { throw new IllegalStateException("sha256_unavailable"); }
    }
}
