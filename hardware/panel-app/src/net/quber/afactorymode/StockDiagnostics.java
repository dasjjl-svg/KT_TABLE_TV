package net.quber.afactorymode;

import java.io.File;
import java.io.IOException;
import java.nio.charset.Charset;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Button 2 on a TV that is not a plain CT1105-SB: writes ct1105-diag-&lt;id&gt; to the USB stick.
 *
 * info.txt is made to be posted in public. It has sizes, hashes and check results, and every value
 * that holds the MAC address or the serial number of the TV is left out. The raw data goes to
 * private/, which the owner is told not to post.
 */
final class StockDiagnostics {
    private static final Charset UTF8 = Charset.forName("UTF-8");
    private static final Charset LATIN1 = Charset.forName("ISO-8859-1");
    private static final int BLOCK = 65536, MIB = 1048576;
    private static final String WITHHELD = "withheld_identifier";
    static final String PRIVATE_NOTE = "이 폴더(private)의 파일에는 이 TV의 MAC 주소나 일련번호 같은 기기 식별 정보가 들어 있을 수 있습니다.\n"
            + "인터넷에 올리지 마세요. 공개해도 되는 파일은 바로 위 폴더의 info.txt뿐입니다.\n"
            + "상위 폴더 이름의 마지막 12자리도 이 TV를 구별하는 값이므로 함께 올리지 마세요.\n";

    interface Source extends UsbInstallFlow.Unit {
        String kernel() throws IOException;
        String serial();
        Map<String, File> libraries();
        String partitions();
        String spiSummary();
    }

    private final Source tv;
    private final BoardProfiles profiles;
    private final List<byte[]> identifiers = new ArrayList<byte[]>();
    /** The bytes an identifier can start with, so that 4 MiB can be searched quickly. */
    private final boolean[] starts = new boolean[256];
    private final StringBuilder info = new StringBuilder();

    private StockDiagnostics(Source tv, BoardProfiles profiles) {
        this.tv = tv;
        this.profiles = profiles;
    }

    /**
     * Writes the folder and returns its name. spi is null if the flash could not be read and
     * spiReason then says why. exportReason is why there is no full export, or "ok".
     */
    static String write(Source tv, BoardProfiles profiles, byte[] spi, String spiReason, String exportReason) throws IOException {
        return new StockDiagnostics(tv, profiles).write(spi, spiReason, exportReason);
    }

    private String write(byte[] spi, String spiReason, String exportReason) throws IOException {
        String id = "unknown";
        byte[] deviceinfo = head("deviceinfo", 4096);
        if (deviceinfo != null) {
            try { id = StockFolder.id(deviceinfo); } catch (IllegalArgumentException unknownFormat) {}
            collect(new String(deviceinfo, LATIN1));
        }
        collect(tv.serial());
        byte[] bootargs1 = head("bootargs1", MIB), bootargs2 = head("bootargs2", MIB);
        byte[] misc = head("misc", UsbInstallArmPolicy.MISC_HEAD_BYTES);
        describe(spi, spiReason, exportReason, bootargs1, bootargs2, misc);

        String name = "ct1105-diag-" + id;
        File stick = tv.openStick();
        try {
            File folder = new File(stick, name), secret = new File(folder, "private");
            if (!secret.isDirectory() && !secret.mkdirs()) throw new IOException("usb_mkdir_failed");
            save(secret, "README.txt", PRIVATE_NOTE.getBytes(UTF8));
            save(secret, "spi-nor.bin", spi);
            save(secret, "bootargs1-first-1m.bin", bootargs1);
            save(secret, "bootargs2-first-1m.bin", bootargs2);
            save(secret, "misc-head.bin", misc);
            File library = tv.libraries().get("libhisysmanagerservice");
            if (library != null && library.isFile() && library.length() <= HiSysManagerBuilds.MAX_BYTES) {
                save(secret, library.getName(), HelperFiles.whole(library, (int) HiSysManagerBuilds.MAX_BYTES, "read_failed"));
            }
            save(folder, "info.txt", info.toString().getBytes(UTF8));
        } finally {
            tv.closeStick();
        }
        return name;
    }

    private void describe(byte[] spi, String spiReason, String exportReason, byte[] bootargs1, byte[] bootargs2, byte[] misc) {
        line("ct1105-diag", "1");
        line("helper", UsbInstallerRelease.VERSION);
        line("model", tv.model());
        line("firmware", tv.firmware());
        try { line("kernel", tv.kernel()); } catch (IOException failed) { line("kernel", "unreadable"); }
        String slot = "unknown";
        try { slot = String.valueOf(UsbInstallArmPolicy.bootSlot(tv.cmdline())); }
        catch (IOException failed) {} catch (IllegalArgumentException unknownSlot) {}
        line("slot", slot);
        line("full_export", exportReason);
        for (Map.Entry<String, File> library : tv.libraries().entrySet()) {
            long bytes = library.getValue().length();
            String sha256 = "unreadable";
            try { sha256 = HelperFiles.sha256(library.getValue(), 0, 0); } catch (IOException failed) {}
            HiSysManagerBuilds.Build build = HiSysManagerBuilds.find(bytes, sha256);
            line("library_" + library.getKey(), bytes + " " + sha256 + (build == null ? "" : " " + build.name));
        }
        line("spi", spiReason);
        for (String line : tv.spiSummary().split("\n")) {
            int split = line.indexOf('=');
            if (split > 0) line(line.substring(0, split), line.substring(split + 1));
        }
        if (spi != null) describeSpi(spi);
        environment("bootargs1", bootargs1);
        environment("bootargs2", bootargs2);
        line("misc_head", misc == null ? "unreadable" : UsbInstallArmPolicy.isZero(misc) ? "zero" : "not_zero");
        byte[] fastplay = head("fastplay", UsbInstallArmPolicy.STAGED_BYTES);
        line("fastplay_head", fastplay == null ? "unreadable" : UsbInstallArmPolicy.isZero(fastplay) ? "zero" : "not_zero");
        try {
            line("kernel_bl31_range", hash(HelperFiles.part(tv.area("kernel"), BoardProfiles.BL31_KERNEL_OFFSET, BoardProfiles.BL31_BYTES)));
        } catch (IOException failed) { line("kernel_bl31_range", "unreadable"); }
        catch (IllegalArgumentException failed) { line("kernel_bl31_range", "unreadable"); }
        checks(spi, bootargs1, bootargs2);
        for (String partition : tv.partitions().split("\n")) if (partition.length() > 0) line("partition", partition);
    }

    private void describeSpi(byte[] spi) {
        byte[] fastboot = null;
        try { fastboot = LiveUsbStockExportPolicy.extractFastboot(spi); } catch (IllegalArgumentException unknownFormat) {}
        line("fastboot", fastboot == null ? "format_unknown" : fastboot.length + " " + hash(fastboot));
        for (BoardProfiles.Profile profile : new BoardProfiles.Profile[]{profiles.sb, profiles.bw}) {
            line("fastboot_is_" + profile.id, profile.fastbootSha256.equals(LiveUsbStockExportPolicy.sha256Hex(
                    Arrays.copyOf(spi, profile.fastbootBytes))) ? "1" : "0");
        }
        for (int at = 0; at < spi.length; at += BLOCK) {
            byte[] block = Arrays.copyOfRange(spi, at, at + BLOCK);
            // An identifier may also lie across the edge of a block.
            byte[] around = Arrays.copyOfRange(spi, Math.max(0, at - 32), Math.min(spi.length, at + BLOCK + 32));
            line(String.format(Locale.US, "spi_block_%02d", at / BLOCK), identifying(around) ? WITHHELD : hash(block));
        }
    }

    private void environment(String name, byte[] area) {
        if (area == null) { line(name, "unreadable"); return; }
        line(name + "_first_128k", hash(Arrays.copyOf(area, UsbInstallArmPolicy.STAGED_BYTES)));
        line(name + "_env_64k", hash(Arrays.copyOf(area, BLOCK)));
        line(name + "_signature_64k", hash(Arrays.copyOfRange(area, BLOCK, 2 * BLOCK)));
        line(name + "_usb_first", UsbInstallArmPolicy.isUsbFirst(area) ? "1" : "0");
    }

    private void checks(byte[] spi, byte[] bootargs1, byte[] bootargs2) {
        if (spi == null) { line("check", "not_possible_without_spi"); return; }
        StockSignatures signatures;
        try { signatures = new StockSignatures(spi); }
        catch (IllegalArgumentException invalid) { line("check", invalid.getMessage()); return; }
        line("active_settings", activeSettings(tv, spi));
        check("spi_1m", signatures.environmentProblem(Arrays.copyOfRange(spi, MIB, MIB + StockSignatures.SIGNED_ENV_BYTES)));
        check("spi_2m", signatures.environmentProblem(Arrays.copyOfRange(spi, 2 * MIB, 2 * MIB + StockSignatures.SIGNED_ENV_BYTES)));
        check("bootargs1", bootargs1 == null ? "unreadable" : signatures.environmentProblem(bootargs1));
        check("bootargs2", bootargs2 == null ? "unreadable" : signatures.environmentProblem(bootargs2));
        for (String name : new String[]{"trustedcore", "kernel"}) {
            String problem;
            try { problem = UsbInstallFlow.imageProblem(signatures, tv.area(name)); }
            catch (IOException failed) { problem = "unreadable"; }
            catch (IllegalArgumentException failed) { problem = "unreadable"; }
            check(name, problem);
        }
    }

    /** What button 3 goes by on a TV that it has not changed yet. */
    static String activeSettings(UsbInstallFlow.Unit tv, byte[] spi) {
        try {
            int slot = UsbInstallArmPolicy.bootSlot(tv.cmdline());
            return UsbInstallFlow.activeSettings(spi, HelperFiles.part(tv.area(slot == 1 ? "bootargs1" : "bootargs2"), 0,
                    UsbInstallArmPolicy.STAGED_BYTES), slot);
        } catch (IOException failed) { return "unreadable"; }
        catch (IllegalArgumentException failed) { return "unreadable"; }
    }

    private void check(String name, String problem) { line("check_" + name, problem == null ? "ok" : problem); }

    private byte[] head(String area, int count) {
        try { return HelperFiles.part(tv.area(area), 0, count); }
        catch (IOException failed) { return null; }
        catch (IllegalArgumentException failed) { return null; }
    }

    private String hash(byte[] data) {
        if (UsbInstallArmPolicy.isZero(data)) return "zero";
        boolean blank = true;
        for (byte b : data) if (b != (byte) 0xff) { blank = false; break; }
        if (blank) return "blank";
        return identifying(data) ? WITHHELD : LiveUsbStockExportPolicy.sha256Hex(data);
    }

    private void line(String name, String value) {
        String clean = value == null ? "" : value.replaceAll("[^ -~]", "_");
        if (clean.length() > 160) clean = clean.substring(0, 160);
        info.append(name).append('=').append(identifying(clean.getBytes(LATIN1)) ? WITHHELD : clean).append('\n');
    }

    /** Every long word of the stock device data and the serial number, in the forms they may appear in. */
    private void collect(String text) {
        for (String word : text == null ? new String[0] : text.split("[^0-9A-Za-z:]+")) {
            String plain = word.replace(":", "");
            if (plain.length() < 8 || plain.replaceAll("[^0-9]", "").length() < 3) continue;
            for (String form : new String[]{word, plain}) {
                add(form.toUpperCase(Locale.US).getBytes(LATIN1));
                add(form.toLowerCase(Locale.US).getBytes(LATIN1));
            }
            add(word.getBytes(LATIN1));
            if (plain.matches("[0-9A-Fa-f]{12}")) {
                byte[] raw = new byte[6];
                for (int i = 0; i < raw.length; i++) raw[i] = (byte) Integer.parseInt(plain.substring(2 * i, 2 * i + 2), 16);
                add(raw);
            }
        }
    }

    private void add(byte[] identifier) {
        for (byte[] known : identifiers) if (Arrays.equals(known, identifier)) return;
        identifiers.add(identifier);
        starts[identifier[0] & 255] = true;
    }

    private boolean identifying(byte[] data) {
        for (int at = 0; at < data.length; at++) {
            if (!starts[data[at] & 255]) continue;
            for (byte[] identifier : identifiers) {
                int i = 0;
                while (i < identifier.length && at + i < data.length && data[at + i] == identifier[i]) i++;
                if (i == identifier.length) return true;
            }
        }
        return false;
    }

    private void save(File folder, String name, byte[] data) throws IOException {
        if (data == null) return;
        File file = new File(folder, name);
        HelperFiles.save(file, data);
        tv.sync();
        if (!HelperFiles.sameContent(file, data)) throw new IOException("usb_readback_mismatch");
    }
}
