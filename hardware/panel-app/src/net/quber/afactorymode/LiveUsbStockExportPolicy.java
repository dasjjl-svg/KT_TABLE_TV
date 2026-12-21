package net.quber.afactorymode;

import java.nio.charset.Charset;
import java.security.MessageDigest;
import java.util.Arrays;

public final class LiveUsbStockExportPolicy {
    private static final Charset ASCII = Charset.forName("US-ASCII");
    private static final byte[] ADVCA_MAGIC = "Hisilicon_ADVCA_ImgHead_MagicNum".getBytes(ASCII);
    private static final byte[] HI3798_AUX_MAGIC = "Hi3798CV200".getBytes(ASCII);
    private static final byte[] ANDROID_MAGIC = "ANDROID!".getBytes(ASCII);
    private static final int FIP_TOC_NAME = 0xAA640001;
    private static final byte[] UUID_BL31 = hexToBytes("47d4086d4cfe98469b952950cbbd5a00");
    public static final int SPI_FULL_BYTES = 4 * 1024 * 1024;
    public static final int FASTBOOT_PARTITION_BYTES = 1024 * 1024;
    public static final int BOOTARGS_EXTRACT_BYTES = 65536;
    public static final int WIFI_BOARD_CAL_BYTES = 8124;

    private LiveUsbStockExportPolicy() {}

    public static final class UsbMount {
        public final String device;
        public final String mountPoint;
        public final boolean readOnly;

        public UsbMount(String device, String mountPoint, boolean readOnly) {
            this.device = device;
            this.mountPoint = mountPoint;
            this.readOnly = readOnly;
        }
    }

    public static int detectBootId(byte[] spiBytes) {
        require(spiBytes != null && spiBytes.length >= SPI_FULL_BYTES, "spi_size_invalid");
        int[] offsets = new int[]{0x100000, 0x200000};
        byte[] prefix = "bootid=".getBytes(ASCII);
        for (int envOff : offsets) {
            int limit = Math.min(spiBytes.length, envOff + 0x20000);
            for (int i = envOff; i + prefix.length + 2 <= limit; i++) {
                if (matchesAt(spiBytes, i, prefix) && spiBytes[i + prefix.length + 1] == 0) {
                    int ch = spiBytes[i + prefix.length] & 0xFF;
                    if (ch == '1') return 1;
                    if (ch == '2') return 2;
                }
            }
        }
        return 2;
    }

    public static boolean hasValidFastbootHeader(byte[] data) {
        if (data == null || data.length < 0x3400) return false;
        int searchLimit = Math.min(0x4000, data.length);
        for (int i = 0; i + ADVCA_MAGIC.length <= searchLimit; i++) {
            if (matchesAt(data, i, ADVCA_MAGIC)) return true;
        }
        for (int i = 0x3000; i + HI3798_AUX_MAGIC.length <= Math.min(0x3040, data.length); i++) {
            if (matchesAt(data, i, HI3798_AUX_MAGIC)) return true;
        }
        return false;
    }

    public static byte[] extractFastboot(byte[] spiBytes) {
        require(spiBytes != null && spiBytes.length >= FASTBOOT_PARTITION_BYTES, "spi_fastboot_short");
        require(hasValidFastbootHeader(spiBytes), "spi_fastboot_magic_missing");
        boolean isHi3798Aux = false;
        for (int i = 0x3000; i + HI3798_AUX_MAGIC.length <= 0x3040; i++) {
            if (matchesAt(spiBytes, i, HI3798_AUX_MAGIC)) {
                isHi3798Aux = true;
                break;
            }
        }
        if (isHi3798Aux) {
            long auxOff = readLe32(spiBytes, 0x0214) & 0xFFFFFFFFL;
            long auxLen = readLe32(spiBytes, 0x0218) & 0xFFFFFFFFL;
            long bootLen = readLe32(spiBytes, 0x0408) & 0xFFFFFFFFL;
            long total = auxOff + auxLen + bootLen;
            if (total > 0x6400 && total <= FASTBOOT_PARTITION_BYTES) {
                boolean cleanPad = true;
                for (int i = (int) total; i < FASTBOOT_PARTITION_BYTES; i++) {
                    int b = spiBytes[i] & 0xFF;
                    if (b != 0x00 && b != 0xFF) {
                        cleanPad = false;
                        break;
                    }
                }
                if (cleanPad) {
                    return Arrays.copyOfRange(spiBytes, 0, (int) total);
                }
            }
        }
        int end = FASTBOOT_PARTITION_BYTES;
        while (end > 0) {
            int b = spiBytes[end - 1] & 0xFF;
            if (b != 0xFF && b != 0x00) break;
            end--;
        }
        int alignedEnd = (end + 511) & ~511;
        require(alignedEnd > 0 && alignedEnd <= FASTBOOT_PARTITION_BYTES, "spi_fastboot_length_invalid");
        return Arrays.copyOfRange(spiBytes, 0, alignedEnd);
    }

    public static byte[] extractBootargs(byte[] spiBytes) {
        require(spiBytes != null && spiBytes.length >= SPI_FULL_BYTES, "spi_size_invalid");
        int base = 0x100000;
        boolean allFf = true;
        for (int i = 0; i < BOOTARGS_EXTRACT_BYTES; i++) {
            if ((spiBytes[base + i] & 0xFF) != 0xFF) {
                allFf = false;
                break;
            }
        }
        if (allFf) base = 0x200000;
        return Arrays.copyOfRange(spiBytes, base, base + BOOTARGS_EXTRACT_BYTES);
    }

    public static byte[] extractBl31(byte[] partBytes) {
        require(partBytes != null && partBytes.length >= 65536, "kernel_head_short");
        int bootOff = -1;
        int scanLimit = Math.min(32768, partBytes.length - ANDROID_MAGIC.length);
        for (int i = 0; i <= scanLimit; i++) {
            if (matchesAt(partBytes, i, ANDROID_MAGIC)) {
                bootOff = i;
                break;
            }
        }
        require(bootOff >= 0 && bootOff + 40 <= partBytes.length, "android_boot_magic_missing");
        int pageSize = readLe32(partBytes, bootOff + 36);
        require(pageSize == 2048 || pageSize == 4096 || pageSize == 8192 || pageSize == 16384, "boot_page_size_invalid");
        int[] candidates = new int[]{bootOff + pageSize, 24576, 16384, 32768};
        for (int fipOff : candidates) {
            if (fipOff < 0 || fipOff + 136 > partBytes.length) continue;
            if (readLe32(partBytes, fipOff) != FIP_TOC_NAME) continue;
            int pos = fipOff + 16;
            for (int entry = 0; entry < 8 && pos + 40 <= partBytes.length; entry++, pos += 40) {
                if (isAllZero(partBytes, pos, 16)) break;
                if (matchesAt(partBytes, pos, UUID_BL31)) {
                    long off = readLe64(partBytes, pos + 16);
                    long size = readLe64(partBytes, pos + 24);
                    require(off >= 0 && size > 0 && size <= 131072
                            && fipOff + off + size <= partBytes.length, "bl31_bounds_invalid");
                    int start = (int) (fipOff + off);
                    return Arrays.copyOfRange(partBytes, start, start + (int) size);
                }
            }
        }
        throw new IllegalArgumentException("fip_bl31_not_found");
    }

    public static void validateQcaRampatch(byte[] data) {
        require(data != null && data.length > 28 && data.length <= 262144 && (data[0] & 0xFF) == 0x01,
                "qca_rampatch_invalid");
    }

    public static void validateQcaNvm(byte[] data) {
        require(data != null && data.length > 4 && data.length <= 65536 && (data[0] & 0xFF) == 0x02,
                "qca_nvm_invalid");
    }

    public static void validateWifiBoardCal(byte[] data) {
        require(data != null && data.length == WIFI_BOARD_CAL_BYTES, "wifi_board_cal_invalid");
    }

    public static UsbMount findUsbVfatMount(String procMounts) {
        require(procMounts != null && procMounts.length() > 0, "mounts_empty");
        UsbMount fallback = null;
        for (String line : procMounts.split("\n")) {
            String trimmed = line.trim();
            if (trimmed.length() == 0) continue;
            String[] fields = trimmed.split("\\s+");
            if (fields.length < 4) continue;
            String dev = fields[0];
            String mnt = fields[1];
            String fstype = fields[2];
            String opts = fields[3];
            if (!"vfat".equals(fstype)) continue;
            if (!dev.matches("/dev/block/(?:sd[a-z][0-9]{0,2}|vold/8:[0-9]{1,3})")) continue;
            if (!mnt.matches("/mnt/(?:usb[0-9]{0,2}|sd[a-z](?:/sd[a-z][0-9]{0,2})?)|/storage/[A-Za-z0-9_\\-]+")) continue;
            boolean ro = false;
            for (String opt : opts.split(",")) {
                if ("ro".equals(opt)) {
                    ro = true;
                    break;
                }
            }
            UsbMount candidate = new UsbMount(dev, mnt, ro);
            if (dev.startsWith("/dev/block/sd")) {
                return candidate;
            }
            if (fallback == null) fallback = candidate;
        }
        require(fallback != null, "usb_vfat_mount_not_found");
        return fallback;
    }

    public static String sha256Hex(byte[] data) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] digest = md.digest(data);
            StringBuilder sb = new StringBuilder(64);
            for (byte b : digest) {
                sb.append(Character.forDigit((b >> 4) & 0xF, 16));
                sb.append(Character.forDigit(b & 0xF, 16));
            }
            return sb.toString();
        } catch (Exception e) {
            throw new IllegalStateException("sha256_unavailable", e);
        }
    }

    private static void require(boolean cond, String code) {
        if (!cond) throw new IllegalArgumentException(code);
    }

    private static boolean matchesAt(byte[] buf, int off, byte[] needle) {
        if (off < 0 || off + needle.length > buf.length) return false;
        for (int i = 0; i < needle.length; i++) {
            if (buf[off + i] != needle[i]) return false;
        }
        return true;
    }

    private static boolean isAllZero(byte[] buf, int off, int len) {
        for (int i = 0; i < len; i++) {
            if (buf[off + i] != 0) return false;
        }
        return true;
    }

    private static int readLe32(byte[] buf, int off) {
        return (buf[off] & 0xFF)
                | ((buf[off + 1] & 0xFF) << 8)
                | ((buf[off + 2] & 0xFF) << 16)
                | ((buf[off + 3] & 0xFF) << 24);
    }

    private static long readLe64(byte[] buf, int off) {
        long lo = readLe32(buf, off) & 0xFFFFFFFFL;
        long hi = readLe32(buf, off + 4) & 0xFFFFFFFFL;
        return lo | (hi << 32);
    }

    private static byte[] hexToBytes(String hex) {
        byte[] out = new byte[hex.length() / 2];
        for (int i = 0; i < out.length; i++) {
            out[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        }
        return out;
    }
}
