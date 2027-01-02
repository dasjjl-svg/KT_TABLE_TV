package net.quber.afactorymode;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

/** The tables and which profile a TV gets. */
public final class BoardProfilesTest {
    public static void main(String[] args) throws Exception {
        builds();
        known();
        matrix();
        slots();
        System.out.println("BoardProfilesTest ok");
    }

    private static void builds() {
        HiSysManagerBuilds.Build[] all = {HiSysManagerBuilds.SB, HiSysManagerBuilds.CT1105_20200914, HiSysManagerBuilds.BW_1_0_2160};
        int[] numbers = {42, 42, 38};
        Set<String> hashes = new HashSet<String>();
        for (int i = 0; i < all.length; i++) {
            check(HiSysManagerBuilds.find(all[i].bytes, all[i].sha256) == all[i], "find");
            check(all[i].setProperty == numbers[i], "transaction " + all[i].name);
            check(all[i].sha256.matches("[0-9a-f]{64}") && hashes.add(all[i].sha256), "hash_form");
            check(HiSysManagerBuilds.find(all[i].bytes + 1, all[i].sha256) == null, "size_ignored");
        }
        // 38 on an SB would change the MAC address: the size of one build with the hash of another is unknown.
        check(HiSysManagerBuilds.find(HiSysManagerBuilds.SB.bytes, HiSysManagerBuilds.BW_1_0_2160.sha256) == null, "mixed");
        check(HiSysManagerBuilds.find(HiSysManagerBuilds.SB.bytes, FakeTv.sha(new byte[0])) == null, "unknown");
        check(HiSysManagerBuilds.find(HiSysManagerBuilds.SB.bytes, null) == null, "null_hash");
        HiSysManagerBuilds.UnknownBuild unknown = new HiSysManagerBuilds.UnknownBuild(5, "abc");
        check("service_build_unknown".equals(unknown.getMessage()), "unknown_reason");
        check("service_library_bytes=5\nservice_library_sha256=abc\n".equals(unknown.measured), "unknown_measured");
    }

    private static void known() {
        BoardProfiles.Profile sb = BoardProfiles.KNOWN.sb, bw = BoardProfiles.KNOWN.bw;
        check("sb".equals(sb.id) && !sb.bw() && sb.slot == 0 && sb.fastbootBytes == 300032, "sb");
        check("bw".equals(bw.id) && bw.bw() && bw.slot == 2 && bw.fastbootBytes == 299520, "bw");
        Set<String> hashes = new HashSet<String>();
        for (String hash : new String[]{sb.fastbootSha256, bw.fastbootSha256, bw.bootargs1Sha256, bw.stockEnvSha256,
                bw.signatureBlockSha256, bw.usbFirstEnvSha256, bw.bl31Sha256}) {
            check(hash.matches("[0-9a-f]{64}") && hashes.add(hash), "profile_hash");
        }
    }

    private static void matrix() throws Exception {
        for (boolean bw : new boolean[]{false, true}) {
            FakeTv tv = new FakeTv(bw);
            try {
                byte[] other = tv.spi.clone();
                other[1000] ^= 1;
                for (HiSysManagerBuilds.Build build : new HiSysManagerBuilds.Build[]{HiSysManagerBuilds.SB,
                        HiSysManagerBuilds.CT1105_20200914, HiSysManagerBuilds.BW_1_0_2160, null}) {
                    String library = build == null ? FakeTv.sha(new byte[1]) : build.sha256;
                    // A known bootloader decides, whatever the library is.
                    BoardProfiles.Decision decision = tv.profiles.decide(tv.spi, library);
                    check(decision.profile == (bw ? tv.profiles.bw : tv.profiles.sb) && decision.bootloaderReviewed, "known_bootloader");
                    // An unknown one needs exactly the SB library.
                    if (build == HiSysManagerBuilds.SB) {
                        decision = tv.profiles.decide(other, library);
                        check(decision.profile == tv.profiles.sb && !decision.bootloaderReviewed, "sb_library");
                    } else {
                        try { tv.profiles.decide(other, library); throw new AssertionError("unknown_accepted"); }
                        catch (IllegalArgumentException expected) { check("bootloader_unreviewed".equals(expected.getMessage()), "reason"); }
                    }
                }
                // Only the bootloader counts; the rest of the flash differs between TVs.
                byte[] rest = tv.spi.clone();
                rest[tv.bw ? 299520 : 300032] ^= 1;
                check(tv.profiles.decide(rest, "").bootloaderReviewed, "rest_ignored");
                check(BoardProfiles.describeFastboot(tv.spi).matches("fastboot_bytes=[0-9]+\nfastboot_sha256=[0-9a-f]{64}\n"), "describe");
                check(BoardProfiles.describeFastboot(new byte[4194304]).startsWith("fastboot_bytes=1048576\n"), "describe_blank");
            } finally { tv.delete(); }
        }
    }

    private static void slots() {
        check(UsbInstallArmPolicy.bootSlot("a=b bootid=2 quiet\n") == 2 && UsbInstallArmPolicy.bootSlot("bootid=1") == 1
                && UsbInstallArmPolicy.bootSlot("bootid=2 x bootid=2") == 2, "slot");
        for (String line : new String[]{null, "", "quiet", "bootid=", "bootid=3", "bootid=22", "bootid=1 bootid=2",
                "xbootid=2", "bootid=2 bootid=0"}) {
            try { UsbInstallArmPolicy.bootSlot(line); }
            catch (IllegalArgumentException expected) { check("boot_slot_unknown".equals(expected.getMessage()), "slot_reason"); continue; }
            throw new AssertionError("slot accepted: " + line);
        }
        byte[] head = new byte[UsbInstallArmPolicy.MISC_HEAD_BYTES];
        check(!UsbInstallArmPolicy.commandPending(head), "misc_empty");
        check(UsbInstallArmPolicy.commandPending(Arrays.copyOf(UsbInstallArmPolicy.bootControlBlock(), head.length)), "misc_ours");
        head[head.length - 1] = 1;
        try { UsbInstallArmPolicy.commandPending(head); throw new AssertionError("misc_accepted"); }
        catch (IllegalArgumentException expected) { check("misc_in_use".equals(expected.getMessage()), "misc_reason"); }
        long[][] layout = {{0, 2048}, {4096, 4096}, {122880, 81920}, {944128, 81920}, {2910208, 81920}};
        String[] names = {"bootargs1", "deviceinfo", "fastplay", "trustedcore", "kernel"};
        for (int i = 0; i < names.length; i++) {
            check(UsbInstallArmPolicy.startSector(names[i]) == layout[i][0], names[i]);
            UsbInstallArmPolicy.requireGeometry(names[i], layout[i][0], layout[i][1]);
            try { UsbInstallArmPolicy.requireGeometry(names[i], layout[i][0], layout[i][1] + 1); throw new AssertionError("geometry"); }
            catch (IllegalArgumentException expected) { check((names[i] + "_layout_unexpected").equals(expected.getMessage()), "geometry_reason"); }
        }
    }

    private static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); }
}
