package net.quber.afactorymode;

import java.nio.charset.Charset;

final class MediaCapabilitySnapshotPolicy {
    static final Charset UTF8 = Charset.forName("UTF-8");
    static final int MAX_BYTES = 16384, MAX_PACKAGES = 16, MAX_CODECS = 32;
    static final long MAXIMUM_MS = 30000L;
    static final String[] PACKAGES = {
        "com.netflix.bolt", "com.netflix.dial", "com.netflix.mediaclient", "com.netflix.ninja",
        "laftel.net.laftel", "net.laftel.tvapp.gts", "com.coupang.mobile.play",
        "com.google.android.youtube", "com.google.android.youtube.tv",
        "com.google.android.apps.youtube.music", "com.google.android.youtube.tvmusic",
        "com.android.browser", "com.android.webview", "com.google.android.webview"
    };
    static final String[] MIMES = {
        "video/avc", "video/x-vnd.on2.vp9", "video/hevc", "audio/mp4a-latm", "audio/opus"
    };
    static final String VERSION = "[A-Za-z0-9][A-Za-z0-9._+() /-]{0,95}";
    static final String RELEASE = "[A-Za-z0-9][A-Za-z0-9._-]{0,31}";
    static final String MODEL = "[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}";
    static final String ABI = "[A-Za-z0-9][A-Za-z0-9._-]{0,31}";
    static final String CODEC = "[A-Za-z0-9][A-Za-z0-9._-]{0,95}";
    private MediaCapabilitySnapshotPolicy() { }

    static boolean member(String value, String[] choices) {
        for (String choice : choices) if (choice.equals(value)) return true;
        return false;
    }
    static boolean packageName(String value) { return member(value, PACKAGES); }
    static boolean mime(String value) { return member(value, MIMES); }
    static String version(String value) { return value != null && value.matches(VERSION) ? value : ""; }
    static boolean integer(Object value, int minimum, int maximum) {
        if (!(value instanceof Integer) && !(value instanceof Long)) return false;
        long number = ((Number)value).longValue(); return number >= minimum && number <= maximum;
    }
    static boolean expired(long now, long deadline) { return now >= deadline; }
    static boolean normalWidevine(String state, String supported, String level) {
        if ("unobserved".equals(state)) return "unknown".equals(supported) && "unobserved".equals(level);
        if ("error".equals(state)) return supported.matches("unknown|yes") && "unknown".equals(level);
        return "ok".equals(state) && (("no".equals(supported) && "not_supported".equals(level))
                || ("yes".equals(supported) && level.matches("L1|L2|L3")));
    }
    static boolean normalPlayready(String state, String supported) {
        return "ok".equals(state) ? supported.matches("yes|no")
                : state.matches("unobserved|error") && "unknown".equals(supported);
    }
    static boolean complete(String environment, String packages, String codecs, String widevine, String playready) {
        return "ok".equals(environment) && "ok".equals(packages) && "ok".equals(codecs)
                && "ok".equals(widevine) && "ok".equals(playready);
    }
}
