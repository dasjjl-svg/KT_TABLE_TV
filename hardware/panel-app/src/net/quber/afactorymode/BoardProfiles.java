package net.quber.afactorymode;

import java.util.Arrays;

/**
 * What is known about each board. The profile of a TV comes from the hash of its own bootloader in
 * the SPI flash, never from the model name.
 *
 * CT1105-BB has no profile: nothing about it has been measured. Such a TV is handled only if its
 * bootloader turns out to be one of these.
 */
final class BoardProfiles {
    /** Stock BL31 of a BW TV: where it is in the stock kernel partition and in both of our BW images. */
    static final int BL31_BYTES = 36904;
    static final int BL31_KERNEL_OFFSET = 24712;
    static final int BL31_IMAGE_OFFSET = 16520;

    static final class Profile {
        final String id;
        final int fastbootBytes;
        final String fastbootSha256;
        /** The only slot this profile was checked on, 0 for both. */
        final int slot;
        /** The hashes below are null where nothing is pinned. */
        final String bootargs1Sha256;
        final String stockEnvSha256;
        final String signatureBlockSha256;
        final String usbFirstEnvSha256;
        final String bl31Sha256;

        Profile(String id, int fastbootBytes, String fastbootSha256, int slot, String bootargs1Sha256,
                String stockEnvSha256, String signatureBlockSha256, String usbFirstEnvSha256, String bl31Sha256) {
            this.id = id;
            this.fastbootBytes = fastbootBytes;
            this.fastbootSha256 = fastbootSha256;
            this.slot = slot;
            this.bootargs1Sha256 = bootargs1Sha256;
            this.stockEnvSha256 = stockEnvSha256;
            this.signatureBlockSha256 = signatureBlockSha256;
            this.usbFirstEnvSha256 = usbFirstEnvSha256;
            this.bl31Sha256 = bl31Sha256;
        }

        /**
         * BW edits its own stock boot settings, keeps their signature block and takes BL31 from its
         * own kernel partition. SB uses ct1105/env.bin and images that are complete.
         */
        boolean bw() { return bl31Sha256 != null; }
    }

    static final class Decision {
        final Profile profile;
        /** False when only the service library says that this is an SB TV. */
        final boolean bootloaderReviewed;

        private Decision(Profile profile, boolean bootloaderReviewed) {
            this.profile = profile;
            this.bootloaderReviewed = bootloaderReviewed;
        }
    }

    static final BoardProfiles KNOWN = new BoardProfiles(
            new Profile("sb", 300032, "c4461947bdeebe3d81dfb0c0162e4d257397c93866518486bd178f8cd139cf26", 0,
                    null, null, null, null, null),
            new Profile("bw", 299520, "67809ec6734468a7b3c0b0e6c76809dbe88f7ceab3f6a4d8f20d545bb91ccd6e", 2,
                    "63c8b7c898b9f8bd78b631deb2389dd1c6f8e94e75ebb958e537af9a5a5e1a39",
                    "f07009aa001ea159ecf4a72cca697824a27e067d8d87728928295ed24f45f525",
                    "c18c500b36b3b6e1d02ceb8007f6eabc599b2e5946f5e1950282a9cbe541cf54",
                    "8bc45eae4ada05877d39143a0f62f8d0282a8acd4bf88a370c183e1327d75d22",
                    "b79b41a2ebc1a3e1ff460da3dff688bbd1e9d4a1aa54d73cba4f90b87cb4c99d"));

    final Profile sb, bw;

    BoardProfiles(Profile sb, Profile bw) {
        this.sb = sb;
        this.bw = bw;
    }

    /**
     * A known bootloader decides. With an unknown one the exact SB service library still says which
     * files belong to this TV, so that a report can be made; button 3 refuses such a TV.
     */
    Decision decide(byte[] spi, String serviceSha256) {
        for (Profile profile : new Profile[]{sb, bw}) {
            if (spi.length >= profile.fastbootBytes && profile.fastbootSha256.equals(
                    LiveUsbStockExportPolicy.sha256Hex(Arrays.copyOf(spi, profile.fastbootBytes)))) {
                return new Decision(profile, true);
            }
        }
        if (HiSysManagerBuilds.SB.sha256.equals(serviceSha256)) return new Decision(sb, false);
        throw new IllegalArgumentException("bootloader_unreviewed");
    }

    /** Size and hash of the bootloader in this SPI copy, for a report about an unknown one. */
    static String describeFastboot(byte[] spi) {
        byte[] fastboot;
        try { fastboot = LiveUsbStockExportPolicy.extractFastboot(spi); }
        catch (IllegalArgumentException unknown) {
            fastboot = Arrays.copyOf(spi, LiveUsbStockExportPolicy.FASTBOOT_PARTITION_BYTES);
        }
        return "fastboot_bytes=" + fastboot.length + "\nfastboot_sha256=" + LiveUsbStockExportPolicy.sha256Hex(fastboot) + "\n";
    }
}
