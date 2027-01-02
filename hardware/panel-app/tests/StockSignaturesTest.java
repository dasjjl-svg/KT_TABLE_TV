package net.quber.afactorymode;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.security.KeyPair;
import java.util.Arrays;

public final class StockSignaturesTest {
    public static void main(String[] args) throws Exception {
        KeyPair pair = FakeTv.key(), other = FakeTv.newKey();
        byte[] spi = new byte[4194304];
        FakeTv.putKey(spi, pair);
        StockSignatures good = new StockSignatures(spi);
        byte[] otherSpi = spi.clone();
        FakeTv.putKey(otherSpi, other);
        StockSignatures wrong = new StockSignatures(otherSpi);

        byte[] env = FakeTv.signedEnv(FakeTv.env(FakeTv.stockVariables(2)), pair);
        check(null, good.environmentProblem(env));
        check(null, good.environmentProblem(Arrays.copyOf(env, 1048576)));
        check("signature_invalid", wrong.environmentProblem(env));
        check("hash_mismatch", good.environmentProblem(flip(env, 5)));
        check("hash_mismatch", good.environmentProblem(flip(env, 65535)));
        check("hash_mismatch", good.environmentProblem(flip(env, StockSignatures.ENV_HASH_OFFSET + 31)));
        check("signature_invalid", good.environmentProblem(flip(env, StockSignatures.ENV_SIGNATURE_OFFSET)));
        check("signature_invalid", good.environmentProblem(flip(env, StockSignatures.ENV_SIGNATURE_OFFSET + 255)));
        check("signature_missing", good.environmentProblem(flip(env, 65536)));
        check("signature_missing", good.environmentProblem(new byte[131072]));
        check("signature_missing", good.environmentProblem(Arrays.copyOf(env, 131071)));
        check("signature_missing", good.environmentProblem(null));
        // A changed env whose hash was fixed but not signed again.
        byte[] rehashed = flip(env, 5);
        FakeTv.put(rehashed, StockSignatures.ENV_HASH_OFFSET, java.security.MessageDigest.getInstance("SHA-256").digest(Arrays.copyOf(rehashed, 65536)));
        check("signature_invalid", good.environmentProblem(rehashed));

        byte[] image = FakeTv.signedImage(FakeTv.random(1, 200003), pair);
        int signature = 0x2000 + 200003;
        check(null, image(good, image));
        check(null, image(good, Arrays.copyOf(image, image.length + 70000)));
        check("signature_invalid", image(wrong, image));
        for (int at : new int[]{0x40, 0x1fff, 0x2000, 70000, signature - 1, signature, signature + 255}) {
            check("signature_invalid", image(good, flip(image, at)));
        }
        check("header_invalid", image(good, flip(image, 0)));
        check("header_invalid", image(good, flip(image, 0x2d)));
        check("header_invalid", image(good, flip(image, 0x34)));
        check("header_invalid", image(good, flip(image, 0x38)));
        check("truncated", image(good, Arrays.copyOf(image, 0x1fff)));
        check("truncated", image(good, Arrays.copyOf(image, signature - 1)));
        check("truncated", image(good, Arrays.copyOf(image, signature + 255)));
        check("size_invalid", image(good, header(image, 40 * 1048576 + 1, signature)));
        check("size_invalid", image(good, header(image, -1, signature)));
        check("size_invalid", image(good, header(image, image.length, -1)));
        check("size_invalid", image(good, header(image, signature + 255, signature)));
        check("size_invalid", image(good, header(image, image.length, 0x2000)));
        check("truncated", image(good, header(image, 40 * 1048576, 40 * 1048576 - 256)));
        // Nothing may be read after the signature, and short reads are fine.
        final int[] total = {0};
        InputStream slow = new ByteArrayInputStream(Arrays.copyOf(image, image.length + 1000000)) {
            @Override public synchronized int read(byte[] b, int off, int len) {
                int got = super.read(b, off, Math.min(len, 1777));
                total[0] += got;
                return got;
            }
        };
        check(null, good.imageProblem(slow));
        check(String.valueOf(signature + 256), String.valueOf(total[0]));

        byte[] noKey = new byte[4194304];
        invalidKey(noKey);
        invalidKey(null);
        invalidKey(flip(spi, 511));
        byte[] shortModulus = spi.clone();
        shortModulus[0] &= 0x7f;
        invalidKey(shortModulus);
        Arrays.fill(noKey, (byte) 0xff);
        invalidKey(noKey);
        captures(System.getenv("CT1105_STOCK_CAPTURES"));
        System.out.println("StockSignaturesTest ok");
    }

    /**
     * Optional check on data read from a real stock CT1105-SB, which is not in the repository.
     * CT1105_STOCK_CAPTURES is a folder with spi_nor_main.bin and mmcblk0p1, 2, 13, 15 and 18.img.
     */
    private static void captures(String folder) throws Exception {
        if (folder == null || folder.length() == 0) {
            System.out.println("Signature checks on real stock data skipped: CT1105_STOCK_CAPTURES is not set");
            return;
        }
        byte[] spi = Files.readAllBytes(new File(folder, "spi_nor_main.bin").toPath());
        StockSignatures unit = new StockSignatures(spi);
        for (int at : new int[]{0x100000, 0x200000}) {
            check(null, unit.environmentProblem(Arrays.copyOfRange(spi, at, at + 131072)));
        }
        for (int number : new int[]{1, 2}) {
            byte[] area = HelperFiles.part(new File(folder, "mmcblk0p" + number + ".img"), 0, 131072);
            check(null, unit.environmentProblem(area));
            check("hash_mismatch", unit.environmentProblem(flip(area, 1000)));
            // This TV ran from slot 2.
            check(number == 2 ? "original" : "different", UsbInstallFlow.activeSettings(spi, area, number));
        }
        for (int number : new int[]{13, 15, 18}) {
            File image = new File(folder, "mmcblk0p" + number + ".img");
            check(null, UsbInstallFlow.imageProblem(unit, image));
            try (FileInputStream in = new FileInputStream(image)) {
                final boolean[] done = {false};
                check("signature_invalid", unit.imageProblem(new java.io.FilterInputStream(in) {
                    @Override public int read(byte[] b, int off, int len) throws IOException {
                        int got = super.read(b, off, len);
                        if (!done[0] && got > 0 && off == 0 && len == 65536) { b[9] ^= 1; done[0] = true; }
                        return got;
                    }
                }));
            }
        }
        BoardProfiles.Decision decision = BoardProfiles.KNOWN.decide(spi, "");
        check("sb", decision.profile.id);
        System.out.println("Signature checks on real stock CT1105-SB data passed: 4 environments, 3 images");
    }

    private static byte[] header(byte[] image, int total, int signature) {
        byte[] out = image.clone();
        FakeTv.le32(out, 0x28, total);
        FakeTv.le32(out, 0x30, signature);
        FakeTv.le32(out, 0x34, signature);
        return out;
    }

    private static String image(StockSignatures signatures, byte[] data) throws IOException {
        return signatures.imageProblem(new ByteArrayInputStream(data));
    }

    private static byte[] flip(byte[] data, int at) {
        byte[] out = data.clone();
        out[at] ^= 1;
        return out;
    }

    private static void invalidKey(byte[] spi) {
        try { new StockSignatures(spi); }
        catch (IllegalArgumentException expected) { check("secure_key_invalid", expected.getMessage()); return; }
        throw new AssertionError("key accepted");
    }

    private static void check(String expected, String actual) {
        if (expected == null ? actual != null : !expected.equals(actual)) throw new AssertionError("expected " + expected + " got " + actual);
    }
}
