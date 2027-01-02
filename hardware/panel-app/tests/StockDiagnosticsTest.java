package net.quber.afactorymode;

import java.io.File;
import java.io.IOException;
import java.nio.charset.Charset;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.Map;

/** info.txt can be posted: it must say enough about an unknown TV and nothing about whose it is. */
public final class StockDiagnosticsTest {
    public static void main(String[] args) throws Exception {
        FakeTv tv = new FakeTv(true);
        try {
            FakeTv.write(new File(tv.root, "service.so"), FakeTv.random(6, 1000));
            // Put the identifiers where the flash of another board might hold them, in every form.
            FakeTv.put(tv.spi, 5 * 65536 + 100, FakeTv.MAC.toLowerCase().getBytes(FakeTv.ASCII));
            FakeTv.put(tv.spi, 6 * 65536 - 3, new byte[]{0x02, (byte) 0xab, (byte) 0xcd, 0x10, 0x20, 0x3f});
            FakeTv.put(tv.spi, 50 * 65536, FakeTv.SERIAL.getBytes(FakeTv.ASCII));
            Arrays.fill(tv.spi, 60 * 65536, 61 * 65536, (byte) 0xff);
            byte[] p1 = tv.read("bootargs1");
            FakeTv.put(p1, 70000, "02ABCD10203F".getBytes(FakeTv.ASCII));
            tv.area("bootargs1", p1);
            Map<String, String> before = FakeTv.tree(tv.root);
            String name = StockDiagnostics.write(tv, tv.profiles, tv.spi, "ok", "export_not_for_bw");
            check(("ct1105-diag-" + FakeTv.id()).equals(name), "folder");
            File folder = new File(tv.stickDir, name);
            String info = new String(Files.readAllBytes(new File(folder, "info.txt").toPath()), FakeTv.ASCII);
            for (Map.Entry<String, String> old : before.entrySet()) check(old.getValue().equals(FakeTv.tree(tv.root).get(old.getKey())), "changed " + old.getKey());

            for (String line : new String[]{"model=CT1105_BW", "firmware=1.0.2160", "kernel=3.18.24_test", "slot=2",
                    "full_export=export_not_for_bw", "spi=ok", "spi_id1=c29e16c29e16c29e", "fastboot_is_bw=1", "fastboot_is_sb=0",
                    "library_libhisysmanagerservice=1000 " + FakeTv.sha(FakeTv.random(6, 1000)), "misc_head=zero", "fastplay_head=zero",
                    "spi_block_00=" + FakeTv.sha(Arrays.copyOf(tv.spi, 65536)), "spi_block_10=zero", "spi_block_60=blank",
                    "kernel_bl31_range=" + FakeTv.sha(tv.bl31), "bootargs2_env_64k=" + FakeTv.sha(Arrays.copyOf(tv.read("bootargs2"), 65536)),
                    "active_settings=original", "check_spi_1m=ok", "check_spi_2m=ok", "check_bootargs1=ok", "check_bootargs2=ok", "check_trustedcore=ok", "check_kernel=ok",
                    "partition=mmcblk0p2 2048 2048 bootargs2"}) {
                check(info.contains("\n" + line + "\n"), "missing " + line);
            }
            for (String line : new String[]{"spi_block_05", "spi_block_06", "spi_block_50", "bootargs1_first_128k", "bootargs1_signature_64k"}) {
                check(info.contains("\n" + line + "=withheld_identifier\n"), "not withheld " + line);
            }
            clean(info);

            File secret = new File(folder, "private");
            check(Arrays.equals(tv.spi, Files.readAllBytes(new File(secret, "spi-nor.bin").toPath())), "private_spi");
            check(Arrays.equals(tv.read("bootargs1"), Files.readAllBytes(new File(secret, "bootargs1-first-1m.bin").toPath())), "private_p1");
            check(Arrays.equals(tv.read("bootargs2"), Files.readAllBytes(new File(secret, "bootargs2-first-1m.bin").toPath())), "private_p2");
            check(new File(secret, "misc-head.bin").length() == 0x1800 && new File(secret, "service.so").length() == 1000, "private_rest");
            String note = new String(Files.readAllBytes(new File(secret, "README.txt").toPath()), Charset.forName("UTF-8"));
            check(note.contains("올리지 마세요"), "private_note");
            check(Arrays.asList(folder.list()).size() == 2, "only_info_and_private");
        } finally { tv.delete(); }

        // A TV where almost nothing can be read still gives a report.
        tv = new FakeTv(false);
        try {
            tv.areas.clear();
            tv.cmdline = "serial=" + FakeTv.SERIAL;
            tv.model = "CT1105_BB";
            String name = StockDiagnostics.write(tv, BoardProfiles.KNOWN, null, "kernel_mismatch", "kernel_mismatch");
            check("ct1105-diag-unknown".equals(name), "unknown_folder");
            String info = new String(Files.readAllBytes(new File(new File(tv.stickDir, name), "info.txt").toPath()), FakeTv.ASCII);
            check(info.contains("spi=kernel_mismatch\n") && info.contains("slot=unknown\n") && info.contains("bootargs1=unreadable\n")
                    && info.contains("check=not_possible_without_spi\n"), "sparse");
            check(!new File(tv.stickDir, name + "/private/spi-nor.bin").exists(), "no_spi_file");
            clean(info);
        } finally { tv.delete(); }

        // An unknown bootloader and a broken signature are described, not refused.
        tv = new FakeTv(false);
        try {
            tv.spi[1000] ^= 1;
            tv.flip("kernel", 9000);
            tv.cmdline = "bootid=1";
            String name = StockDiagnostics.write(tv, tv.profiles, tv.spi, "ok", "bootloader_unreviewed");
            String info = new String(Files.readAllBytes(new File(new File(tv.stickDir, name), "info.txt").toPath()), FakeTv.ASCII);
            check(info.contains("fastboot_is_sb=0\nfastboot_is_bw=0\n") && info.contains("check_kernel=signature_invalid\n"), "unknown_board");
            check(info.contains("slot=1\n") && info.contains("active_settings=different\n"), "settings_of_the_other_slot");
            clean(info);
        } finally { tv.delete(); }
        System.out.println("StockDiagnosticsTest ok");
    }

    private static void clean(String info) throws IOException {
        String text = info.toLowerCase();
        for (String secret : new String[]{FakeTv.MAC, FakeTv.MAC.replace(":", ""), FakeTv.SERIAL, FakeTv.id(), "192.0.2.1", "ipaddr", "bootcmd", "mtdparts"}) {
            check(!text.contains(secret.toLowerCase()), "info.txt has an identifier or env text");
        }
        for (char c : info.toCharArray()) check(c == '\n' || (c >= ' ' && c <= '~'), "info_ascii");
        check(info.startsWith("ct1105-diag=1\n"), "info_head");
    }

    private static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); }
}
