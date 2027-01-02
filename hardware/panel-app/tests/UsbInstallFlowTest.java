package net.quber.afactorymode;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.Map;

/** Button 3 from start to end on files instead of a TV. */
public final class UsbInstallFlowTest {
    private static int refusals;

    private interface Change { void apply(FakeTv tv) throws Exception; }

    public static void main(String[] args) throws Exception {
        armsSb();
        armsBw();
        refusesSb();
        refusesBw();
        settingsInUse();
        armedAgain();
        stockFolder();
        folderOfEarlierUse();
        legacyFolder();
        failedWrites();
        bl31();
        System.out.println("UsbInstallFlowTest ok: " + refusals + " refusals changed nothing");
    }

    private static void armsSb() throws Exception {
        for (int slot = 1; slot <= 2; slot++) {
            FakeTv tv = new FakeTv(false);
            try {
                tv.runFrom(slot);
                byte[] before = tv.read("bootargs2"), env = Files.readAllBytes(new File(tv.stickDir, "ct1105/env.bin").toPath());
                Map<String, String> tvBefore = tvTree(tv);
                byte[] image = Files.readAllBytes(new File(tv.stickDir, "kttvboot.img").toPath());
                UsbInstallFlow flow = tv.flow();
                flow.arm();
                byte[] wanted = before.clone();
                Arrays.fill(wanted, 0, 131072, (byte) 0);
                FakeTv.put(wanted, 0, env);
                check(Arrays.equals(wanted, tv.read("bootargs2")), "sb_bootargs2");
                commandWritten(tv);
                onlyTwoAreasChanged(tvBefore, tvTree(tv));
                check(Arrays.equals(image, Files.readAllBytes(new File(tv.stickDir, "kttvboot.img").toPath())), "sb_leaves_bw_image");
                originals(tv, "sb", slot, before);
                check(!new File(tv.folder(), "bl31.bin").exists(), "sb_no_bl31");
                check(flow.evidence().contains("profile=sb\nbootloader=reviewed\n"), "sb_evidence");
                check(flow.evidence().contains("active_settings=original\nstock_folder=written\n"), "settings_in_use");
                check(tv.spiReads == 1, "one_spi_read");
            } finally { tv.delete(); }
        }
        // The name of the model does not matter.
        FakeTv tv = new FakeTv(false);
        try { tv.model = "CT1105_BW"; tv.flow().arm(); originals(tv, "sb", 2, null); } finally { tv.delete(); }
    }

    private static void armsBw() throws Exception {
        for (String model : new String[]{"CT1105_BW", "CT1105_BB"}) {
            FakeTv tv = new FakeTv(true);
            try {
                tv.model = model;
                byte[] before = tv.read("bootargs2");
                byte[] image = Files.readAllBytes(new File(tv.stickDir, "kttvboot.img").toPath());
                Map<String, String> tvBefore = tvTree(tv);
                UsbInstallFlow flow = tv.flow();
                flow.arm();
                byte[] wanted = before.clone();
                FakeTv.put(wanted, 0, FakeTv.usbFirst());
                check(Arrays.equals(wanted, tv.read("bootargs2")), "bw_bootargs2");
                check(!UsbInstallArmPolicy.isZero(Arrays.copyOfRange(wanted, 65536, 131072)), "bw_signature_block_kept");
                commandWritten(tv);
                onlyTwoAreasChanged(tvBefore, tvTree(tv));
                FakeTv.put(image, BoardProfiles.BL31_IMAGE_OFFSET, tv.bl31);
                check(Arrays.equals(image, Files.readAllBytes(new File(tv.stickDir, "kttvboot.img").toPath())), "bw_image_filled");
                originals(tv, "bw", 2, before);
                check(Arrays.equals(tv.bl31, Files.readAllBytes(new File(tv.folder(), "bl31.bin").toPath())), "bl31_saved");
                check(flow.evidence().contains("profile=bw\n") && flow.evidence().contains("active_settings=original\n"), "bw_evidence");
            } finally { tv.delete(); }
        }
    }

    private static void refusesSb() throws Exception {
        refuse(false, "boot_slot_unknown", new Change() { public void apply(FakeTv tv) { tv.cmdline = "quiet"; } });
        refuse(false, "boot_slot_unknown", new Change() { public void apply(FakeTv tv) { tv.cmdline = "bootid=3"; } });
        for (final String area : new String[]{"bootargs2", "misc", "deviceinfo", "fastplay", "trustedcore", "kernel"}) {
            refuse(false, area + "_layout_unexpected", new Change() { public void apply(FakeTv tv) { tv.areas.remove(area); } });
        }
        refuse(false, "misc_in_use", new Change() { public void apply(FakeTv tv) throws Exception { tv.flip("misc", 0); } });
        refuse(false, "misc_in_use", new Change() { public void apply(FakeTv tv) throws Exception { tv.flip("misc", 0x17ff); } });
        refuse(false, "misc_in_use", new Change() { public void apply(FakeTv tv) throws Exception {
            tv.area("misc", Arrays.copyOf("boot-recovery".getBytes(FakeTv.ASCII), 65536)); } });
        refuse(false, "fastplay_in_use", new Change() { public void apply(FakeTv tv) throws Exception { tv.flip("fastplay", 131071); } });
        refuse(false, "deviceinfo_invalid", new Change() { public void apply(FakeTv tv) throws Exception { tv.area("deviceinfo", new byte[4096]); } });
        refuse(false, "controller_state_changed", new Change() { public void apply(FakeTv tv) { tv.spiFailure = "controller_state_changed"; } });
        refuse(false, "spi_size_invalid", new Change() { public void apply(FakeTv tv) { tv.spi = Arrays.copyOf(tv.spi, 1048576); } });
        for (final HiSysManagerBuilds.Build build : new HiSysManagerBuilds.Build[]{HiSysManagerBuilds.SB, HiSysManagerBuilds.CT1105_20200914, HiSysManagerBuilds.BW_1_0_2160}) {
            refuse(false, "bootloader_unreviewed", new Change() { public void apply(FakeTv tv) { tv.spi[1000] ^= 1; tv.service = build.sha256; } });
        }
        signatures(false);
        // The key is a part of the bootloader.
        refuse(false, "bootloader_unreviewed", new Change() { public void apply(FakeTv tv) { Arrays.fill(tv.spi, 256, 512, (byte) 0); } });
        refuse(false, "install_files_missing", new Change() { public void apply(FakeTv tv) { new File(tv.stickDir, "ct1105/env.bin").delete(); } });
        refuse(false, "install_files_missing", new Change() { public void apply(FakeTv tv) { new File(tv.stickDir, "ct1105/manifest.txt").delete(); } });
        refuse(false, "installer_image_missing", new Change() { public void apply(FakeTv tv) { new File(tv.stickDir, "ct1105.img").delete(); } });
        refuse(false, "installer_image_missing", new Change() { public void apply(FakeTv tv) throws Exception { tv.stick("ct1105.img", new byte[100]); } });
        refuse(false, "env_crc_invalid", new Change() { public void apply(FakeTv tv) throws Exception {
            byte[] env = Files.readAllBytes(new File(tv.stickDir, "ct1105/env.bin").toPath()); env[30] ^= 1; tv.stick("ct1105/env.bin", env); } });
        refuse(false, "env_not_in_manifest", new Change() { public void apply(FakeTv tv) throws Exception { tv.stick("ct1105/manifest.txt", new byte[]{'x'}); } });
        // The pins of this source tree are those of a real release, so a made-up stick is refused.
        FakeTv tv = new FakeTv(false);
        try { refused(tv, new UsbInstallFlow(tv.profiles, UsbInstallFlow.PINNED, tv), "installer_version_mismatch"); } finally { tv.delete(); }
        // A wrong stick is found before the slow flash read.
        tv = new FakeTv(false);
        try { new File(tv.stickDir, "ct1105.img").delete(); refused(tv, tv.flow(), "installer_image_missing"); check(tv.spiReads == 0, "stick_first"); }
        finally { tv.delete(); }
    }

    private static void refusesBw() throws Exception {
        refuse(true, "boot_slot_unsupported", new Change() { public void apply(FakeTv tv) { tv.cmdline = "bootid=1"; } });
        refuse(true, "bootloader_unreviewed", new Change() { public void apply(FakeTv tv) { tv.spi[1000] ^= 1; } });
        refuse(true, "bootargs1_layout_unexpected", new Change() { public void apply(FakeTv tv) { tv.areas.remove("bootargs1"); } });
        refuse(true, "bootargs1_unreviewed", new Change() { public void apply(FakeTv tv) throws Exception { tv.flip("bootargs1", 131071); } });
        refuse(true, "bootargs2_unreviewed", new Change() { public void apply(FakeTv tv) throws Exception { tv.flip("bootargs2", 65535); } });
        refuse(true, "bootargs2_signature_unreviewed", new Change() { public void apply(FakeTv tv) throws Exception { tv.flip("bootargs2", 131071); } });
        refuse(true, "bl31_unreviewed", new Change() { public void apply(FakeTv tv) throws Exception { tv.flip("kernel", BoardProfiles.BL31_KERNEL_OFFSET); } });
        refuse(true, "bw_env_result_mismatch", new Change() { public void apply(FakeTv tv) { tv.profiles = tv.profiles(FakeTv.sha(new byte[0])); } });
        refuse(true, "release_without_bw", new Change() { public void apply(FakeTv tv) { tv.bwImageSha256 = ""; } });
        refuse(true, "release_without_bw", new Change() { public void apply(FakeTv tv) { tv.bwImageBytes = 0; } });
        refuse(true, "bw_installer_missing", new Change() { public void apply(FakeTv tv) { new File(tv.stickDir, "kttvboot.img").delete(); } });
        for (final int at : new int[]{0, BoardProfiles.BL31_IMAGE_OFFSET - 1, BoardProfiles.BL31_IMAGE_OFFSET,
                BoardProfiles.BL31_IMAGE_OFFSET + BoardProfiles.BL31_BYTES - 1, BoardProfiles.BL31_IMAGE_OFFSET + BoardProfiles.BL31_BYTES}) {
            refuse(true, "bw_installer_damaged", new Change() { public void apply(FakeTv tv) throws Exception {
                byte[] image = Files.readAllBytes(new File(tv.stickDir, "kttvboot.img").toPath()); image[at] ^= 1; tv.stick("kttvboot.img", image); } });
        }
        signatures(true);
        // The source tree has no BW pin yet, so a BW cannot be armed with it.
        if (UsbInstallerRelease.BW_INSTALLER.length() == 0) {
            FakeTv tv = new FakeTv(true);
            try { refused(tv, new UsbInstallFlow(tv.profiles, new UsbInstallFlow.Release() {
                public void check(File root, byte[] manifest) {}
                public void checkBw(File image, String bl31) throws IOException { UsbInstallerRelease.checkBw(image, bl31); }
            }, tv), "release_without_bw"); } finally { tv.delete(); }
        }
    }

    /** The three areas the bootloader checks, each with its own reason. */
    private static void signatures(boolean bw) throws Exception {
        refuse(bw, "spi_env_hash_mismatch", new Change() { public void apply(FakeTv tv) { tv.spi[0x200000 + 9000] ^= 1; } });
        refuse(bw, "spi_env_signature_invalid", new Change() { public void apply(FakeTv tv) { tv.spi[0x200000 + 65536 + 0x74] ^= 1; } });
        refuse(bw, "spi_env_signature_missing", new Change() { public void apply(FakeTv tv) { Arrays.fill(tv.spi, 0x200000, 0x300000, (byte) 0xff); } });
        refuse(bw, "trustedcore_signature_invalid", new Change() { public void apply(FakeTv tv) throws Exception { tv.flip("trustedcore", 9000); } });
        refuse(bw, "trustedcore_header_invalid", new Change() { public void apply(FakeTv tv) throws Exception { tv.area("trustedcore", new byte[400000]); } });
        refuse(bw, "kernel_signature_invalid", new Change() { public void apply(FakeTv tv) throws Exception { tv.flip("kernel", 9000); } });
        refuse(bw, "kernel_truncated", new Change() { public void apply(FakeTv tv) throws Exception { tv.area("kernel", Arrays.copyOf(tv.read("kernel"), 100000)); } });
        refuse(bw, "kernel_size_invalid", new Change() { public void apply(FakeTv tv) throws Exception {
            byte[] kernel = tv.read("kernel"); FakeTv.le32(kernel, 0x28, 41 * FakeTv.MIB); tv.area("kernel", kernel); } });
    }

    /** A TV that could not be taken back to its own settings is not changed in the first place. */
    private static void settingsInUse() throws Exception {
        for (final int slot : new int[]{1, 2}) {
            for (boolean bw : new boolean[]{false, true}) {
                if (bw && slot == 1) continue;
                // The TV runs on something else than the original of its slot: one byte, another signed copy, nothing.
                for (final int at : new int[]{0, 9000, 65535}) {
                    refuseSettings(bw, slot, "different", new Change() { public void apply(FakeTv tv) { tv.spi[FakeTv.MIB + at] ^= 1; } });
                }
                refuseSettings(bw, slot, "different", new Change() { public void apply(FakeTv tv) throws Exception {
                    String[] v = FakeTv.stockVariables(slot); v[0] = "bootdelay=1"; tv.useSettings(FakeTv.signedEnv(FakeTv.env(v), FakeTv.key())); } });
                refuseSettings(bw, slot, "different", new Change() { public void apply(FakeTv tv) throws Exception {
                    tv.useSettings(Arrays.copyOf(tv.read("bootargs" + (3 - slot)), 131072)); } });
                refuseSettings(bw, slot, "different", new Change() { public void apply(FakeTv tv) {
                    Arrays.fill(tv.spi, FakeTv.MIB, 2 * FakeTv.MIB, (byte) 0xff); } });
                // Going back takes the signature block from the original, so the one in use does not matter.
                FakeTv tv = new FakeTv(bw);
                try {
                    tv.runFrom(slot);
                    Arrays.fill(tv.spi, FakeTv.MIB + 65536, 2 * FakeTv.MIB, (byte) 0xff);
                    tv.flow().arm();
                    commandWritten(tv);
                } finally { tv.delete(); }
            }
            // The TV runs on its original, but that is not what the installer and the bootloader accept.
            final String own = "bootid=" + slot, foreign = "bootid=" + (3 - slot), boot = "bootcmd=" + BwEnvironmentTest.STOCK;
            refuseOriginal(slot, "crc_invalid", new Edit() { public byte[] apply(byte[] e) { e[9000] ^= 1; return e; } });
            refuseOriginal(slot, "end_missing", new Edit() { public byte[] apply(byte[] e) throws Exception {
                byte[] env = Arrays.copyOf(e, 65536); env[65535] = 1; FakeTv.fixCrc(env); return FakeTv.signedEnv(env, FakeTv.key()); } });
            refuseOriginal(slot, "signature_missing", new Edit() { public byte[] apply(byte[] e) { e[65536] ^= 1; return e; } });
            refuseOriginal(slot, "hash_mismatch", new Edit() { public byte[] apply(byte[] e) { e[65536 + 0x50] ^= 1; return e; } });
            refuseOriginal(slot, "signature_invalid", new Edit() { public byte[] apply(byte[] e) { e[65536 + 0x74] ^= 1; return e; } });
            refuseOriginal(slot, "other_slot", variables(foreign, boot));
            refuseOriginal(slot, "other_slot", variables(own, boot, "bootargs=quiet " + foreign));
            refuseOriginal(slot, "other_slot", variables(own, boot, "bootargs=quiet " + own + "0"));
            refuseOriginal(slot, "slot_missing", variables(boot));
            refuseOriginal(slot, "slot_missing", variables(boot, "x=" + own));
            refuseOriginal(slot, "command_unexpected", variables(own));
            refuseOriginal(slot, "command_unexpected", variables(own, "bootcmd=reset"));
            refuseOriginal(slot, "command_unexpected", variables(own, "bootcmd=usb start;bootm 0x1000"));
            check(UsbInstallArmPolicy.stockProblem(variables(boot, "bootargs=quiet " + own + " x").apply(null), slot) == null, "bootid_in_bootargs");
        }
    }

    private interface Edit { byte[] apply(byte[] settings) throws Exception; }

    private static Edit variables(final String... variables) {
        return new Edit() { public byte[] apply(byte[] unused) throws Exception { return FakeTv.signedEnv(FakeTv.env(variables), FakeTv.key()); } };
    }

    private static void refuseOriginal(final int slot, String problem, final Edit edit) throws Exception {
        refuseSettings(false, slot, "original_" + problem, new Change() { public void apply(FakeTv tv) throws Exception {
            String area = "bootargs" + slot;
            tv.area(area, Arrays.copyOf(edit.apply(Arrays.copyOf(tv.read(area), 131072)), FakeTv.MIB));
            tv.useSettings(Arrays.copyOf(tv.read(area), 131072));
        } });
    }

    private static void refuseSettings(boolean bw, int slot, String settings, Change change) throws Exception {
        FakeTv tv = new FakeTv(bw);
        try {
            tv.runFrom(slot);
            change.apply(tv);
            UsbInstallFlow flow = tv.flow();
            refused(tv, flow, "stock_settings_not_in_use");
            check(flow.evidence().endsWith("\nactive_settings=" + settings + "\n"), settings + " evidence: " + flow.evidence());
            check(!flow.evidence().contains(FakeTv.id()) && !flow.evidence().toUpperCase().contains(FakeTv.MAC), "evidence_has_no_identifier");
            check(settings.equals(StockDiagnostics.activeSettings(tv, tv.spi)), "diagnostics_say_the_same");
        } finally { tv.delete(); }
    }

    /** Nothing may be written for a TV that is armed already, except what is missing on the stick. */
    private static void armedAgain() throws Exception {
        for (boolean bw : new boolean[]{false, true}) {
            FakeTv tv = new FakeTv(bw);
            try {
                byte[] original = tv.read("bootargs2");
                tv.flow().arm();
                Map<String, String> tvAfter = tvTree(tv), stickAfter = FakeTv.tree(tv.stickDir);
                UsbInstallFlow flow = tv.flow();
                flow.arm();
                check(flow.evidence().contains("active_settings=original\nstock_folder=kept\n"), "not_restarted_evidence");
                check(tvAfter.equals(tvTree(tv)) && stickAfter.equals(FakeTv.tree(tv.stickDir)), "armed_again");
                // Before the restart the TV still runs on other settings than the saved ones.
                byte[] spi = tv.spi.clone();
                tv.spi[FakeTv.MIB + 9000] ^= 1;
                refused(tv, tv.flow(), "stock_settings_not_in_use");
                tv.spi = spi;
                // The bootloader took the command and cleared misc; p8 may hold an installed system by now.
                tv.powerCycle();
                tv.area("fastplay", FakeTv.random(5, 262144));
                flow = tv.flow();
                flow.arm();
                check(flow.evidence().contains("armed_before=1\n")
                        && flow.evidence().contains("active_settings=usb_first\nstock_folder=kept\n"), "armed_evidence");
                check(stickAfter.equals(FakeTv.tree(tv.stickDir)), "originals_kept");
                commandWritten(tv);

                if (bw) {
                    // Another stick: the originals of a BW can be computed back.
                    FakeTv.delete(tv.folder());
                    FakeTv.delete(new File(tv.stickDir, "ct1105-stock-bootargs"));
                    tv.flow().arm();
                    originalFiles(tv, "bw", 2, original);
                    check(!new File(tv.stickDir, "ct1105-stock-bootargs").exists(), "armed_legacy_untouched");
                } else {
                    // The folder v1.1.7 left is enough for an SB, if this TV signed it.
                    FakeTv.delete(tv.folder());
                    tv.flow().arm();
                    originalFiles(tv, "sb", 2, original);
                    FakeTv.delete(tv.folder());
                    File legacy = new File(tv.stickDir, "ct1105-stock-bootargs/bootargs2-first-128k.bin");
                    byte[] foreign = FakeTv.signedEnv(FakeTv.env(FakeTv.stockVariables(2)), FakeTv.newKey());
                    for (byte[] bad : new byte[][]{foreign, tv.read("bootargs2"), new byte[131072], new byte[5]}) {
                        FakeTv.write(legacy, Arrays.copyOf(bad, Math.min(bad.length, 131072)));
                        refused(tv, tv.flow(), "stock_originals_missing");
                    }
                    FakeTv.delete(legacy);
                    refused(tv, tv.flow(), "stock_originals_missing");
                }
            } finally { tv.delete(); }
        }
    }

    private static void stockFolder() throws Exception {
        byte[] area = FakeTv.random(1, 131072), misc = new byte[64];
        String record = StockFolder.record("bw", "0123456789ab", 2, "CT1105_BW", "1.0.2160", area, misc);
        check(("ct1105-stock-boot 1\nprofile bw\nid 0123456789ab\nslot 2\nmodel CT1105_BW\nfirmware 1.0.2160\nbootargs2 "
                + FakeTv.sha(area) + "\nmisc " + FakeTv.sha(misc) + "\n").equals(record), "record");
        check("1.0.2430".equals(StockFolder.firmware("1.0.2430", "eng")), "firmware_main");
        check("eng.20200828.125606".equals(StockFolder.firmware("", "eng.20200828.125606\n")), "firmware_incremental");
        check("unknown".equals(StockFolder.firmware(null, " /:")), "firmware_unknown");
        check(StockFolder.firmware(new String(new char[200]).replace('\0', 'a'), "").length() == 63, "firmware_long");
        check(FakeTv.id().equals(StockFolder.id(FakeTv.MAC.getBytes(FakeTv.ASCII))), "id");
        check(StockFolder.id(FakeTv.MAC.getBytes(FakeTv.ASCII)).equals(StockFolder.id(FakeTv.MAC.toLowerCase().getBytes(FakeTv.ASCII))), "id_case");
        for (String bad : new String[]{"", "02:AB:CD:10:20:3", "02-AB-CD-10-20-3F", "0G:AB:CD:10:20:3F"}) {
            try { StockFolder.id(bad.getBytes(FakeTv.ASCII)); throw new AssertionError("id accepted"); }
            catch (IllegalArgumentException expected) { check("deviceinfo_invalid".equals(expected.getMessage()), "id_reason"); }
        }

        // Files of an interrupted run are completed, never replaced.
        FakeTv tv = new FakeTv(false);
        try {
            tv.flow().arm();
            byte[] before = Files.readAllBytes(new File(tv.folder(), "bootargs2.bin").toPath());
            tv.area("bootargs2", Arrays.copyOf(before, FakeTv.MIB));
            tv.area("misc", new byte[65536]);
            new File(tv.folder(), "stock-boot.txt").delete();
            new File(tv.folder(), "misc.bin").delete();
            FakeTv.write(new File(tv.folder(), "stock-boot.txt.part"), new byte[3]);
            tv.flow().arm();
            originalFiles(tv, "sb", 2, before);
        } finally { tv.delete(); }

        for (final String name : new String[]{"bootargs2.bin", "misc.bin", "spi-nor.bin", "stock-boot.txt"}) {
            refuse(false, "stock_folder_conflict", new Change() { public void apply(FakeTv tv) throws Exception {
                FakeTv.write(new File(tv.folder(), name), new byte[]{1, 2, 3}); } });
        }
        // A complete folder of this TV that holds other stock settings.
        tv = new FakeTv(false);
        try {
            tv.flow().arm();
            tv.area("misc", new byte[65536]);
            String[] v = FakeTv.stockVariables(2);
            v[0] = "bootdelay=1";
            tv.area("bootargs2", Arrays.copyOf(FakeTv.signedEnv(FakeTv.env(v), FakeTv.key()), FakeTv.MIB));
            tv.runFrom(2);
            refused(tv, tv.flow(), "stock_folder_conflict");
        } finally { tv.delete(); }
    }

    /** The folder of an earlier use is good only for the system the TV runs now. */
    private static void folderOfEarlierUse() throws Exception {
        for (boolean bw : new boolean[]{false, true}) {
            for (int slot = bw ? 2 : 1; slot <= 2; slot++) {
                // Changed back and used again without a KT update in between.
                FakeTv tv = new FakeTv(bw);
                try {
                    tv.runFrom(slot);
                    byte[] original = tv.read("bootargs2"), spi = tv.spi.clone();
                    tv.flow().arm();
                    Map<String, String> stick = FakeTv.tree(tv.stickDir);
                    for (int again = 0; again < 2; again++) {
                        tv.powerCycle();
                        check(UsbInstallArmPolicy.isUsbFirst(Arrays.copyOfRange(tv.spi, FakeTv.MIB, 2 * FakeTv.MIB)), "starts_from_stick");
                        tv.undo();
                        check(Arrays.equals(original, tv.read("bootargs2")) && Arrays.equals(spi, tv.spi), "back_to_stock");
                        UsbInstallFlow flow = tv.flow();
                        flow.arm();
                        check(flow.evidence().contains("active_settings=original\nstock_folder=kept\n"), "used_again");
                        check(stick.equals(FakeTv.tree(tv.stickDir)), "used_again_stick");
                        commandWritten(tv);
                    }
                } finally { tv.delete(); }
            }
        }
        // A KT update went to the other slot and left bootargs2 as it was.
        for (int slot = 1; slot <= 2; slot++) {
            FakeTv tv = new FakeTv(false);
            try {
                tv.runFrom(slot);
                tv.flow().arm();
                tv.powerCycle();
                tv.undo();
                tv.runFrom(3 - slot);
                refused(tv, tv.flow(), "stock_folder_conflict");
                // The old folder went to the PC.
                FakeTv.delete(tv.folder());
                byte[] before = tv.read("bootargs2");
                tv.flow().arm();
                originals(tv, "sb", 3 - slot, before);
            } finally { tv.delete(); }
        }
        // Slot 1 again, but with other settings than in the saved flash.
        FakeTv tv = new FakeTv(false);
        try {
            tv.runFrom(1);
            tv.flow().arm();
            tv.powerCycle();
            tv.undo();
            String[] v = FakeTv.stockVariables(1);
            v[0] = "bootdelay=1";
            tv.area("bootargs1", Arrays.copyOf(FakeTv.signedEnv(FakeTv.env(v), FakeTv.key()), FakeTv.MIB));
            tv.runFrom(1);
            refused(tv, tv.flow(), "stock_folder_conflict");
        } finally { tv.delete(); }
        // A folder written on a TV that already started from the stick holds those settings in its flash copy.
        for (boolean bw : new boolean[]{false, true}) {
            tv = new FakeTv(bw);
            try {
                tv.flow().arm();
                tv.powerCycle();
                FakeTv.delete(tv.folder());
                tv.flow().arm();
                check(UsbInstallArmPolicy.isUsbFirst(HelperFiles.part(new File(tv.folder(), "spi-nor.bin"), FakeTv.MIB, 65536)), "saved_usb_first");
                tv.powerCycle();
                tv.undo();
                UsbInstallFlow flow = tv.flow();
                flow.arm();
                check(flow.evidence().contains("active_settings=original\nstock_folder=kept\n"), "saved_usb_first_kept");
                if (bw) continue;
                tv.powerCycle();
                tv.undo();
                tv.runFrom(1);
                refused(tv, tv.flow(), "stock_folder_conflict");
            } finally { tv.delete(); }
        }
    }

    private static void legacyFolder() throws Exception {
        FakeTv tv = new FakeTv(false);
        try {
            byte[] another = FakeTv.random(77, 131072);
            tv.stick("ct1105-stock-bootargs/bootargs2-first-128k.bin", another);
            byte[] before = tv.read("bootargs2");
            tv.flow().arm();
            File folder = new File(tv.stickDir, "ct1105-stock-bootargs");
            check(Arrays.equals(Arrays.copyOf(before, 131072), Files.readAllBytes(new File(folder, "bootargs2-first-128k.bin").toPath())), "legacy_new");
            check(Arrays.equals(another, Files.readAllBytes(new File(folder,
                    "bootargs2-first-128k-" + FakeTv.sha(another).substring(0, 12) + ".bin").toPath())), "legacy_kept");
        } finally { tv.delete(); }
    }

    private static void failedWrites() throws Exception {
        for (boolean bw : new boolean[]{false, true}) {
            for (String area : new String[]{"bootargs2", "misc"}) {
                FakeTv tv = new FakeTv(bw);
                try {
                    Map<String, String> before = tvTree(tv);
                    check(tv.areas.get(area).setWritable(false), "read_only");
                    reason(tv.flow(), area + "_write_failed");
                    check(before.equals(tvTree(tv)), area + "_rolled_back");
                } finally { tv.delete(); }
            }
        }
        // The stick cannot be written: the TV is not touched.
        FakeTv tv = new FakeTv(false);
        try {
            Map<String, String> before = tvTree(tv);
            FakeTv.write(new File(tv.stickDir, "ct1105-stock-bootargs"), new byte[]{1});
            reason(tv.flow(), "usb_mkdir_failed");
            check(before.equals(tvTree(tv)), "stick_failure");
        } finally { tv.delete(); }
        // The app stopped waiting long ago.
        tv = new FakeTv(false);
        try {
            Map<String, String> before = tvTree(tv);
            tv.elapsed = UsbInstallFlow.WRITE_DEADLINE_MS;
            reason(tv.flow(), "arm_deadline_passed");
            check(before.equals(tvTree(tv)), "deadline");
        } finally { tv.delete(); }
        // The TV wrote something itself while the checks ran.
        final FakeTv busy = new FakeTv(false);
        try {
            busy.onOpen = new Runnable() { public void run() {
                try { busy.flip("misc", 5); } catch (IOException failed) { throw new AssertionError(failed); } } };
            byte[] before = busy.read("bootargs2");
            reason(busy.flow(), "tv_changed_during_checks");
            check(Arrays.equals(before, busy.read("bootargs2")), "changed_during_checks");
        } finally { busy.delete(); }
    }

    private static void bl31() throws Exception {
        File folder = Files.createTempDirectory("ct1105-bl31-test").toFile();
        try {
            byte[] bl31 = FakeTv.random(2, BoardProfiles.BL31_BYTES);
            for (int bytes : new int[]{53424, 53425, 65536, 65537, 200000}) {
                byte[] image = FakeTv.random(bytes, bytes);
                byte[] zero = image.clone();
                Arrays.fill(zero, 16520, 53424, (byte) 0);
                File file = new File(folder, "image");
                FakeTv.write(file, image);
                check(FakeTv.sha(zero).equals(Bl31Range.imageSha256(file)), "zero_range_hash");
                check(FakeTv.sha(image).equals(HelperFiles.sha256(file, 0, 0)), "plain_hash");
                try { Bl31Range.filled(file, FakeTv.sha(bl31)); throw new AssertionError("foreign range"); }
                catch (IOException expected) { check("bw_installer_damaged".equals(expected.getMessage()), "foreign_reason"); }
                FakeTv.write(file, zero);
                check(!Bl31Range.filled(file, FakeTv.sha(bl31)), "empty_range");
                try { Bl31Range.fill(file, new byte[BoardProfiles.BL31_BYTES], FakeTv.sha(bl31)); throw new AssertionError("wrong bl31"); }
                catch (IOException expected) { check("bl31_unreviewed".equals(expected.getMessage()), "bl31_reason"); }
                Bl31Range.fill(file, bl31, FakeTv.sha(bl31));
                FakeTv.put(zero, 16520, bl31);
                check(Arrays.equals(zero, Files.readAllBytes(file.toPath())) && Bl31Range.filled(file, FakeTv.sha(bl31)), "filled");
                Bl31Range.fill(file, bl31, FakeTv.sha(bl31));
            }
            FakeTv.write(new File(folder, "short"), new byte[53423]);
            try { Bl31Range.filled(new File(folder, "short"), ""); throw new AssertionError("short"); }
            catch (IOException expected) { check("short_read".equals(expected.getMessage()), "short_reason"); }
        } finally { FakeTv.delete(folder); }
    }

    // ---- helpers ----
    private static void refuse(boolean bw, String code, Change change) throws Exception {
        FakeTv tv = new FakeTv(bw);
        try {
            change.apply(tv);
            refused(tv, tv.flow(), code);
        } finally { tv.delete(); }
    }

    /** The reason is right and no byte on the TV or the stick has changed. */
    private static void refused(FakeTv tv, UsbInstallFlow flow, String code) throws Exception {
        Map<String, String> tvBefore = tvTree(tv), stickBefore = FakeTv.tree(tv.stickDir);
        int opened = tv.opened;
        reason(flow, code);
        check(tvBefore.equals(tvTree(tv)) && stickBefore.equals(FakeTv.tree(tv.stickDir)) && tv.opened == opened, code + " wrote something");
        refusals++;
    }

    private static void reason(UsbInstallFlow flow, String code) {
        try { flow.arm(); }
        catch (IOException expected) { check(code.equals(expected.getMessage()), code + " got " + expected.getMessage()); return; }
        catch (IllegalArgumentException expected) { check(code.equals(expected.getMessage()), code + " got " + expected.getMessage()); return; }
        throw new AssertionError(code + " accepted");
    }

    private static Map<String, String> tvTree(FakeTv tv) throws IOException {
        Map<String, String> out = FakeTv.tree(tv.root);
        for (java.util.Iterator<String> names = out.keySet().iterator(); names.hasNext(); ) if (names.next().startsWith("stick/")) names.remove();
        return out;
    }

    private static void onlyTwoAreasChanged(Map<String, String> before, Map<String, String> after) {
        for (String name : before.keySet()) {
            check(before.get(name).equals(after.get(name)) != (name.equals("bootargs2") || name.equals("misc")), "area " + name);
        }
        check(before.keySet().equals(after.keySet()), "areas");
    }

    private static void commandWritten(FakeTv tv) throws IOException {
        byte[] wanted = new byte[65536];
        FakeTv.put(wanted, 0, "boot-kernel".getBytes(FakeTv.ASCII));
        FakeTv.put(wanted, 32, "install-success-2".getBytes(FakeTv.ASCII));
        check(Arrays.equals(wanted, tv.read("misc")), "command");
    }

    private static void originals(FakeTv tv, String profile, int slot, byte[] bootargs2) throws IOException {
        originalFiles(tv, profile, slot, bootargs2);
        File legacy = new File(tv.stickDir, "ct1105-stock-bootargs");
        check(Arrays.equals(new byte[64], Files.readAllBytes(new File(legacy, "misc-first-64.bin").toPath())), "legacy_misc");
        if (bootargs2 != null) check(Arrays.equals(Arrays.copyOf(bootargs2, 131072),
                Files.readAllBytes(new File(legacy, "bootargs2-first-128k.bin").toPath())), "legacy_bootargs2");
    }

    private static void originalFiles(FakeTv tv, String profile, int slot, byte[] bootargs2) throws IOException {
        File folder = tv.folder();
        byte[] saved = Files.readAllBytes(new File(folder, "bootargs2.bin").toPath());
        if (bootargs2 != null) check(Arrays.equals(Arrays.copyOf(bootargs2, 131072), saved), "saved_bootargs2");
        check(Arrays.equals(new byte[64], Files.readAllBytes(new File(folder, "misc.bin").toPath())), "saved_misc");
        check(Arrays.equals(tv.spi, Files.readAllBytes(new File(folder, "spi-nor.bin").toPath())), "saved_spi");
        String record = new String(Files.readAllBytes(new File(folder, "stock-boot.txt").toPath()), FakeTv.ASCII);
        check(record.startsWith("ct1105-stock-boot 1\nprofile " + profile + "\nid " + FakeTv.id() + "\nslot " + slot + "\nmodel " + tv.model + "\n"), "saved_record");
        check(!record.toUpperCase().contains(FakeTv.MAC), "record_has_no_mac");
        check(new File(folder, "stock-boot.txt.part").exists() == false, "no_partial_file");
    }

    private static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); }
}
