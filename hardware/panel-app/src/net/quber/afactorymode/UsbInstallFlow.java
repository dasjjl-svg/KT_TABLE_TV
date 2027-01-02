package net.quber.afactorymode;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.charset.Charset;
import java.util.Arrays;
import java.util.Collections;
import java.util.Map;

/**
 * Everything button 3 checks and writes. It works on plain files, so the tests run it without a TV.
 *
 * All checks come first. A failed check throws its reason code and has changed neither the TV nor
 * the stick. Then the originals go to the stick and are read back, and only after that the two
 * places on the TV are written: bootargs2 and misc.
 */
final class UsbInstallFlow {
    /** The app waits longer than this, so nothing is changed after it has given up. */
    static final long WRITE_DEADLINE_MS = 720000L;
    static final String BW_IMAGE = "kttvboot.img";
    static final String LEGACY_FOLDER = "ct1105-stock-bootargs";
    private static final int AREA_BYTES = UsbInstallArmPolicy.STAGED_BYTES;
    private static final int ENV_BYTES = UsbInstallArmPolicy.ENV_BYTES;
    private static final String USB_FIRST = "usb_first", ORIGINAL = "original";
    /** The boot settings in use, and the signed copy the bootloader checks once ours are in use. */
    static final int ACTIVE_COPY = 0x100000, SIGNED_COPY = 0x200000;

    interface Unit {
        String model();
        String firmware();
        String cmdline() throws IOException;
        /** SHA-256 of libhisysmanagerservice.so on this TV. */
        String serviceSha256() throws IOException;
        /** The device node of a stock area, found by where it starts. */
        File area(String name) throws IOException;
        /** The whole SPI flash, read twice and compared. */
        byte[] spi() throws IOException;
        File stick();
        File openStick() throws IOException;
        void closeStick();
        void sync();
        long elapsedMillis();
    }

    interface Release {
        void check(File root, byte[] manifest) throws IOException;
        void checkBw(File image, String bl31Sha256) throws IOException;
    }

    static final Release PINNED = new Release() {
        public void check(File root, byte[] manifest) throws IOException { UsbInstallerRelease.check(root, manifest); }
        public void checkBw(File image, String bl31Sha256) throws IOException { UsbInstallerRelease.checkBw(image, bl31Sha256); }
    };

    private final BoardProfiles profiles;
    private final Release release;
    private final Unit unit;
    private final StringBuilder evidence = new StringBuilder();

    UsbInstallFlow(BoardProfiles profiles, Release release, Unit unit) {
        this.profiles = profiles;
        this.release = release;
        this.unit = unit;
    }

    String evidence() { return evidence.toString(); }

    private void note(String name, Object value) { evidence.append(name).append('=').append(value).append('\n'); }

    void arm() throws IOException {
        // The quick checks: the stick, where the areas are and whether the two places are free.
        int slot = UsbInstallArmPolicy.bootSlot(unit.cmdline());
        note("slot", slot);
        byte[] env = checkStick();
        File bootargs2 = unit.area("bootargs2"), misc = unit.area("misc"), deviceinfo = unit.area("deviceinfo");
        File fastplay = unit.area("fastplay"), trustedcore = unit.area("trustedcore"), kernel = unit.area("kernel");
        byte[] oldArea = HelperFiles.part(bootargs2, 0, AREA_BYTES);
        byte[] oldMisc = HelperFiles.part(misc, 0, UsbInstallArmPolicy.MISC_HEAD_BYTES);
        boolean armed = UsbInstallArmPolicy.isUsbFirst(oldArea);
        note("armed_before", armed ? 1 : 0);
        UsbInstallArmPolicy.commandPending(oldMisc);
        if (!armed) require(UsbInstallArmPolicy.isZero(HelperFiles.part(fastplay, 0, AREA_BYTES)), "fastplay_in_use");
        String id = StockFolder.id(HelperFiles.part(deviceinfo, 0, 17));

        // The slow ones: the bootloader decides what this board is, and its own key checks the rest.
        byte[] spi = unit.spi();
        require(spi.length == LiveUsbStockExportPolicy.SPI_FULL_BYTES, "spi_size_invalid");
        evidence.append(BoardProfiles.describeFastboot(spi));
        BoardProfiles.Decision decision = profiles.decide(spi, unit.serviceSha256());
        BoardProfiles.Profile profile = decision.profile;
        note("profile", profile.id);
        note("bootloader", decision.bootloaderReviewed ? "reviewed" : "unreviewed");
        // What an unknown bootloader does with the command is not known, whatever the library says.
        require(decision.bootloaderReviewed, "bootloader_unreviewed");
        require(profile.slot == 0 || profile.slot == slot, "boot_slot_unsupported");
        byte[] bl31 = profile.bw() ? checkBw(profile, armed, oldArea, kernel) : null;
        checkSignatures(spi, trustedcore, kernel);

        byte[] prefix = profile.bw() ? bwEnvironment(profile, armed, oldArea) : UsbInstallArmPolicy.staged(env);
        byte[] newArea = oldArea.clone();
        System.arraycopy(prefix, 0, newArea, 0, prefix.length);
        note("env_sha256", LiveUsbStockExportPolicy.sha256Hex(Arrays.copyOf(newArea, ENV_BYTES)));
        note("old_bootargs2_sha256", LiveUsbStockExportPolicy.sha256Hex(oldArea));

        File saved = StockFolder.of(unit.stick(), id);
        boolean kept = StockFolder.valid(saved, profile, id, spi);
        // An armed TV no longer has its original in bootargs2.
        byte[] original = !armed ? oldArea : kept ? HelperFiles.part(new File(saved, StockFolder.BOOTARGS2), 0, AREA_BYTES)
                : recoverOriginal(profile, oldArea, spi);
        // The installer takes a TV back only to the settings it was running on. If those are not the
        // original of this slot, there is no way back, and nothing may be changed.
        String settings = activeSettings(spi, slot == 1 ? HelperFiles.part(unit.area("bootargs1"), 0, AREA_BYTES) : original, slot);
        note("active_settings", settings);
        require(expectedSettings(settings), "stock_settings_not_in_use");
        if (kept && !(HelperFiles.sameContent(new File(saved, StockFolder.BOOTARGS2), original)
                && (settings.equals(USB_FIRST) || StockFolder.current(saved, slot, active(spi))))) {
            throw new IOException("stock_folder_conflict");
        }
        Map<String, byte[]> originals = kept ? Collections.<String, byte[]>emptyMap()
                : originals(saved, profile, id, slot, original, spi, bl31);
        note("stock_folder", kept ? "kept" : "written");

        // From here on something is written: first the stick, then the TV.
        File stick = unit.openStick();
        try {
            if (!kept) StockFolder.write(StockFolder.of(stick, id), originals, syncStep());
            if (!armed) saveLegacy(new File(stick, LEGACY_FOLDER), oldArea);
            if (bl31 != null) Bl31Range.fill(new File(stick, BW_IMAGE), bl31, profile.bl31Sha256);
            unit.sync();
            if (bl31 != null) {
                File image = new File(stick, BW_IMAGE);
                release.checkBw(image, profile.bl31Sha256);
                if (!Bl31Range.filled(image, profile.bl31Sha256)) throw new IOException("usb_readback_mismatch");
            }
        } finally {
            unit.closeStick();
        }
        require(Arrays.equals(oldArea, HelperFiles.part(bootargs2, 0, AREA_BYTES))
                && Arrays.equals(oldMisc, HelperFiles.part(misc, 0, oldMisc.length)), "tv_changed_during_checks");
        require(unit.elapsedMillis() < WRITE_DEADLINE_MS, "arm_deadline_passed");

        byte[] newMisc = Arrays.copyOf(UsbInstallArmPolicy.bootControlBlock(), oldMisc.length);
        writeChecked(bootargs2, newArea, oldArea, prefix.length, "bootargs2_write_failed");
        try {
            writeChecked(misc, newMisc, oldMisc, UsbInstallArmPolicy.BCB_BYTES, "misc_write_failed");
        } catch (IOException failed) {
            // Without the command the bootloader never reads bootargs2, but leave it as it was.
            restore(bootargs2, oldArea, prefix.length);
            throw failed;
        }
        unit.sync();
    }

    private byte[] checkStick() throws IOException {
        File stick = unit.stick();
        byte[] env = HelperFiles.whole(new File(stick, "ct1105/env.bin"), ENV_BYTES, "install_files_missing");
        UsbInstallArmPolicy.validateEnv(env);
        byte[] manifest = HelperFiles.whole(new File(stick, "ct1105/manifest.txt"), 16384, "install_files_missing");
        release.check(stick, manifest);
        UsbInstallArmPolicy.requireListed(new String(manifest, Charset.forName("UTF-8")), LiveUsbStockExportPolicy.sha256Hex(env));
        File installer = new File(stick, "ct1105.img");
        if (!installer.isFile()) throw new IOException("installer_image_missing");
        byte[] magic = HelperFiles.part(installer, 0, 8);
        if (!"ANDROID!".equals(new String(magic, Charset.forName("US-ASCII")))) throw new IOException("installer_image_missing");
        return env;
    }

    /** What only a BW has to pass. Returns its BL31. */
    private byte[] checkBw(BoardProfiles.Profile profile, boolean armed, byte[] area, File kernel) throws IOException {
        release.checkBw(new File(unit.stick(), BW_IMAGE), profile.bl31Sha256);
        reviewed("bootargs1", HelperFiles.part(unit.area("bootargs1"), 0, AREA_BYTES), profile.bootargs1Sha256);
        reviewed("bootargs2", Arrays.copyOf(area, ENV_BYTES), armed ? profile.usbFirstEnvSha256 : profile.stockEnvSha256);
        reviewed("bootargs2_signature", Arrays.copyOfRange(area, ENV_BYTES, AREA_BYTES), profile.signatureBlockSha256);
        byte[] bl31 = HelperFiles.part(kernel, BoardProfiles.BL31_KERNEL_OFFSET, BoardProfiles.BL31_BYTES);
        reviewed("bl31", bl31, profile.bl31Sha256);
        return bl31;
    }

    private void reviewed(String name, byte[] data, String expected) {
        String found = LiveUsbStockExportPolicy.sha256Hex(data);
        if (expected.equals(found)) return;
        note("found_" + name + "_sha256", found);
        throw new IllegalArgumentException(name + "_unreviewed");
    }

    /** The three areas the stock bootloader verifies on every start once the new settings are active. */
    private static void checkSignatures(byte[] spi, File trustedcore, File kernel) throws IOException {
        StockSignatures signatures = new StockSignatures(spi);
        good("spi_env", signatures.environmentProblem(
                Arrays.copyOfRange(spi, SIGNED_COPY, SIGNED_COPY + StockSignatures.SIGNED_ENV_BYTES)));
        good("trustedcore", imageProblem(signatures, trustedcore));
        good("kernel", imageProblem(signatures, kernel));
    }

    static String imageProblem(StockSignatures signatures, File area) throws IOException {
        try (FileInputStream in = new FileInputStream(area)) {
            return signatures.imageProblem(in);
        } catch (IOException failed) {
            throw new IOException("read_failed");
        }
    }

    private static void good(String name, String problem) {
        if (problem != null) throw new IllegalArgumentException(name + "_" + problem);
    }

    private static byte[] bwEnvironment(BoardProfiles.Profile profile, boolean armed, byte[] area) {
        byte[] env = Arrays.copyOf(area, ENV_BYTES);
        if (!armed) env = BwEnvironment.usbFirst(env);
        require(profile.usbFirstEnvSha256.equals(LiveUsbStockExportPolicy.sha256Hex(env)), "bw_env_result_mismatch");
        return env;
    }

    private static byte[] active(byte[] spi) { return Arrays.copyOfRange(spi, ACTIVE_COPY, ACTIVE_COPY + ENV_BYTES); }

    /**
     * Which boot settings the TV runs on: "usb_first" after an earlier use of this button, "original"
     * if they are those of its slot, or else what is wrong. Going back copies the original with its
     * signature block, and the bootloader then checks that signature on every start.
     */
    static String activeSettings(byte[] spi, byte[] original, int slot) {
        byte[] active = active(spi);
        if (UsbInstallArmPolicy.isUsbFirst(active)) return USB_FIRST;
        String problem = UsbInstallArmPolicy.stockProblem(original, slot);
        if (problem == null) problem = new StockSignatures(spi).environmentProblem(original);
        return (Arrays.equals(active, Arrays.copyOf(original, ENV_BYTES)) ? ORIGINAL : "different")
                + (problem == null ? "" : "_" + problem);
    }

    static boolean expectedSettings(String settings) { return settings.equals(USB_FIRST) || settings.equals(ORIGINAL); }

    /** The files still to be written to the folder of this TV. */
    private Map<String, byte[]> originals(File folder, BoardProfiles.Profile profile, String id, int slot,
            byte[] original, byte[] spi, byte[] bl31) throws IOException {
        // misc is empty or holds our own command here, so its original is always empty.
        byte[] misc = new byte[UsbInstallArmPolicy.BCB_BYTES];
        String record = StockFolder.record(profile.id, id, slot, unit.model(), unit.firmware(), original, misc);
        return StockFolder.missing(folder, StockFolder.files(record, original, misc, spi, bl31));
    }

    /**
     * An armed TV no longer has its original in bootargs2. On a BW the edit can be undone exactly.
     * On an SB the copy that v1.1.7 saved will do, if this TV's own key signed it.
     */
    private byte[] recoverOriginal(BoardProfiles.Profile profile, byte[] area, byte[] spi) throws IOException {
        if (profile.bw()) {
            byte[] env = BwEnvironment.stock(Arrays.copyOf(area, ENV_BYTES));
            require(profile.stockEnvSha256.equals(LiveUsbStockExportPolicy.sha256Hex(env)), "stock_originals_missing");
            byte[] original = area.clone();
            System.arraycopy(env, 0, original, 0, ENV_BYTES);
            return original;
        }
        File saved = new File(new File(unit.stick(), LEGACY_FOLDER), "bootargs2-first-128k.bin");
        if (saved.length() != AREA_BYTES) throw new IOException("stock_originals_missing");
        byte[] original = HelperFiles.part(saved, 0, AREA_BYTES);
        require("2".equals(UsbInstallArmPolicy.variable(original, "bootid")) && !UsbInstallArmPolicy.isUsbFirst(original)
                && new StockSignatures(spi).environmentProblem(original) == null, "stock_originals_missing");
        return original;
    }

    /** The folder v1.1.7 wrote. It is not per TV, so another TV's files in it get a name of their own. */
    private void saveLegacy(File folder, byte[] area) throws IOException {
        if (!folder.isDirectory() && !folder.mkdirs()) throw new IOException("usb_mkdir_failed");
        saveLegacy(folder, "bootargs2-first-128k", area);
        saveLegacy(folder, "misc-first-64", new byte[UsbInstallArmPolicy.BCB_BYTES]);
    }

    private void saveLegacy(File folder, String name, byte[] data) throws IOException {
        File file = new File(folder, name + ".bin");
        if (file.exists()) {
            if (HelperFiles.sameContent(file, data)) return;
            File other = new File(folder, name + "-" + HelperFiles.sha256(file, 0, 0).substring(0, 12) + ".bin");
            if (!other.exists() && !file.renameTo(other)) throw new IOException("usb_write_failed");
        }
        HelperFiles.save(file, data);
        unit.sync();
        if (!HelperFiles.sameContent(file, data)) throw new IOException("usb_readback_mismatch");
    }

    /** Writes the first count bytes and checks the whole area. On a failure the old bytes go back. */
    private void writeChecked(File device, byte[] wanted, byte[] before, int count, String code) throws IOException {
        if (Arrays.equals(wanted, before)) return;
        try {
            write(device, wanted, count);
            if (Arrays.equals(wanted, HelperFiles.part(device, 0, wanted.length))) return;
        } catch (IOException failed) {
            // Put the old bytes back below.
        }
        restore(device, before, count);
        throw new IOException(code);
    }

    private void restore(File device, byte[] before, int count) throws IOException {
        try {
            if (!Arrays.equals(before, HelperFiles.part(device, 0, before.length))) write(device, before, count);
            if (Arrays.equals(before, HelperFiles.part(device, 0, before.length))) return;
        } catch (IOException failed) {
            // Reported below.
        }
        throw new IOException("tv_rollback_failed");
    }

    private void write(File device, byte[] data, int count) throws IOException {
        try (RandomAccessFile out = new RandomAccessFile(device, "rw")) {
            out.write(data, 0, count);
            out.getFD().sync();
        }
        unit.sync();
    }

    private Runnable syncStep() {
        return new Runnable() { public void run() { unit.sync(); } };
    }

    private static void require(boolean ok, String code) {
        if (!ok) throw new IllegalArgumentException(code);
    }
}
