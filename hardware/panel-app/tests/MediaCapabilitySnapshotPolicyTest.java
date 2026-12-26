package net.quber.afactorymode;

import java.util.HashSet;

public final class MediaCapabilitySnapshotPolicyTest {
    private static int count;
    private static void check(boolean value) { count++; if (!value) throw new AssertionError("check " + count); }
    public static void main(String[] args) {
        HashSet<String> names = new HashSet<String>();
        for (String name : MediaCapabilitySnapshotPolicy.PACKAGES) {
            check(MediaCapabilitySnapshotPolicy.packageName(name)); check(names.add(name));
        }
        check(names.size() == 14 && names.size() <= MediaCapabilitySnapshotPolicy.MAX_PACKAGES);
        check(names.contains("laftel.net.laftel") && names.contains("net.laftel.tvapp.gts"));
        check(names.contains("com.google.android.apps.youtube.music") && names.contains("com.google.android.youtube.tvmusic"));
        check(names.contains("com.netflix.bolt") && names.contains("com.netflix.dial"));
        for (String name : new String[]{null, "", "com.netflix", "com.netflix.ninja.evil", "net.laftel.global", "net.laftel.laftel", "com.coupang.mobile.play.tv", "com.android.settings", "com.netflix.ninja\n", "secret"})
            check(!MediaCapabilitySnapshotPolicy.packageName(name));
        check(MediaCapabilitySnapshotPolicy.version("39 (eng.giga-arm)").equals("39 (eng.giga-arm)"));
        check(MediaCapabilitySnapshotPolicy.version("5.1.1-eng.20200828.125606").equals("5.1.1-eng.20200828.125606"));
        check(MediaCapabilitySnapshotPolicy.version("11.07.08").equals("11.07.08"));
        for (String value : new String[]{null, "", "x\nsecret", "token=abc", "x\u0000y", "버전", new String(new char[97]).replace('\0', 'x')})
            check(MediaCapabilitySnapshotPolicy.version(value).equals(""));
        check(MediaCapabilitySnapshotPolicy.version(new String(new char[96]).replace('\0', 'x')).length() == 96);
        for (String mime : MediaCapabilitySnapshotPolicy.MIMES) check(MediaCapabilitySnapshotPolicy.mime(mime));
        for (String mime : new String[]{null, "", "audio/mp3", "video/avc;private=1", "video/AVC", "video/avc\n"}) check(!MediaCapabilitySnapshotPolicy.mime(mime));
        check("OMX.hisi.video.decoder.avc".matches(MediaCapabilitySnapshotPolicy.CODEC));
        check("OMX.google.aac.decoder".matches(MediaCapabilitySnapshotPolicy.CODEC));
        check(!"OMX.codec\nprivate".matches(MediaCapabilitySnapshotPolicy.CODEC));
        check("CT1105_SB".matches(MediaCapabilitySnapshotPolicy.MODEL));
        check("armeabi-v7a".matches(MediaCapabilitySnapshotPolicy.ABI));
        check(!"serial=PRIVATE".matches(MediaCapabilitySnapshotPolicy.MODEL));
        check(!"armeabi v7a".matches(MediaCapabilitySnapshotPolicy.ABI));
        check(MediaCapabilitySnapshotPolicy.integer(Integer.valueOf(0), 0, Integer.MAX_VALUE));
        check(MediaCapabilitySnapshotPolicy.integer(Long.valueOf(Integer.MAX_VALUE), 0, Integer.MAX_VALUE));
        for (Object value : new Object[]{Boolean.TRUE, Boolean.FALSE, "1", Double.valueOf(1), Float.valueOf(1), Long.valueOf(2147483648L), Integer.valueOf(-1), null})
            check(!MediaCapabilitySnapshotPolicy.integer(value, 0, Integer.MAX_VALUE));
        check(!MediaCapabilitySnapshotPolicy.expired(999, 1000));
        check(MediaCapabilitySnapshotPolicy.expired(1000, 1000));
        check(MediaCapabilitySnapshotPolicy.expired(1001, 1000));
        check(MediaCapabilitySnapshotPolicy.MAXIMUM_MS == 30000 && MediaCapabilitySnapshotPolicy.MAX_BYTES == 16384);
        for (String level : new String[]{"L1", "L2", "L3"}) check(MediaCapabilitySnapshotPolicy.normalWidevine("ok", "yes", level));
        check(MediaCapabilitySnapshotPolicy.normalWidevine("ok", "no", "not_supported"));
        check(MediaCapabilitySnapshotPolicy.normalWidevine("unobserved", "unknown", "unobserved"));
        check(MediaCapabilitySnapshotPolicy.normalWidevine("error", "yes", "unknown"));
        check(MediaCapabilitySnapshotPolicy.normalWidevine("error", "unknown", "unknown"));
        for (String[] row : new String[][]{{"ok", "unknown", "unknown"}, {"ok", "yes", "unknown"}, {"ok", "no", "L1"}, {"error", "yes", "L1"}, {"error", "no", "unknown"}, {"unobserved", "yes", "unobserved"}, {"other", "yes", "L1"}})
            check(!MediaCapabilitySnapshotPolicy.normalWidevine(row[0], row[1], row[2]));
        check(MediaCapabilitySnapshotPolicy.normalPlayready("ok", "yes"));
        check(MediaCapabilitySnapshotPolicy.normalPlayready("ok", "no"));
        check(MediaCapabilitySnapshotPolicy.normalPlayready("error", "unknown"));
        check(MediaCapabilitySnapshotPolicy.normalPlayready("unobserved", "unknown"));
        check(!MediaCapabilitySnapshotPolicy.normalPlayready("ok", "unknown"));
        check(!MediaCapabilitySnapshotPolicy.normalPlayready("error", "yes"));
        check(!MediaCapabilitySnapshotPolicy.normalPlayready("unobserved", "no"));
        check(MediaCapabilitySnapshotPolicy.complete("ok", "ok", "ok", "ok", "ok"));
        for (int index = 0; index < 5; index++) {
            String[] states = {"ok", "ok", "ok", "ok", "ok"}; states[index] = "error";
            check(!MediaCapabilitySnapshotPolicy.complete(states[0], states[1], states[2], states[3], states[4]));
        }
        check(!MediaCapabilitySnapshotPolicy.complete("ok", "ok", "limit", "ok", "ok"));
        System.out.println("MediaCapabilitySnapshotPolicyTest: " + count + " checks passed");
    }
}
