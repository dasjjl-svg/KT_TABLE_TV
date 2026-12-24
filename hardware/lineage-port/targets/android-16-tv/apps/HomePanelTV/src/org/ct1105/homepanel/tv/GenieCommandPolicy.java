package org.ct1105.homepanel.tv;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure Java launcher ordering, "지니야" wake-word (including Korean phonetic homophones
 * "진이야"/"진희야"), media app, App Drawer, and Home Assistant smart-home command policy.
 * Kept free of Android framework imports so host/CI unit tests compile and verify it directly.
 */
public final class GenieCommandPolicy {
    public static final String WAKE_WORD = "지니야";

    /** Gentle night-clock window brightness in 대기 화면 (maps to RTD2313E minimum awake PWM >= 34). */
    public static final float IDLE_SCREEN_BRIGHTNESS = 0.04f;

    /** Exact top-right compact header icon order (앱서랍 & 음성인식 removed; 설정 flush right). */
    public static final String[] HEADER_LABELS = {
        "대기 화면", "홈설정", "설정"
    };

    /** Media tile catalog (main screen displays MEDIA_TILES = {0, 2, 6, 7, 4, 5}: 유튜브, 라프텔, 치지직, SOOP, 유튜브 뮤직, 인터넷). */
    public static final String[] TILE_LABELS = {
        "유튜브", "넷플릭스", "라프텔", "쿠팡플레이", "유튜브 뮤직", "인터넷", "치지직", "SOOP"
    };

    public static final int COUPANG_TILE = 3;
    public static final String COUPANG_PACKAGE = "com.coupang.mobile.play";
    public static final String COUPANG_PLAY_STORE_URL =
            "https://play.google.com/store/apps/details?id=" + COUPANG_PACKAGE;

    public enum CoupangRoute {
        WEBSITE("공식 웹사이트"), PLAY_STORE("Google Play에서 보기"), MOBILE("모바일 앱");

        public final String label;

        CoupangRoute(String label) { this.label = label; }
    }

    public static CoupangRoute[] coupangFallbackRoutes(boolean hasMobileLauncher) {
        if (hasMobileLauncher) {
            return new CoupangRoute[]{CoupangRoute.WEBSITE, CoupangRoute.PLAY_STORE, CoupangRoute.MOBILE};
        }
        return new CoupangRoute[]{CoupangRoute.WEBSITE, CoupangRoute.PLAY_STORE};
    }

    public static final String[][] TILE_PACKAGES = {
        {"org.smarttube.stable", "com.teamsmart.videomanager.tv", "com.google.android.youtube.tv", "com.google.android.youtube"},
        {"com.netflix.ninja", "com.netflix.mediaclient"},
        {"net.laftel.tvapp.gts", "laftel.net.laftel"},
        {COUPANG_PACKAGE},
        {"com.metrolist.music", "me.knighthat.kreate", "com.google.android.youtube.tvmusic", "com.google.android.apps.youtube.music"},
        {"org.ct1105.homebrowser.tv"},
        {"com.navercorp.game.android.community"},
        {"kr.co.afreecatv.atv", "kr.co.nowcom.mobile.afreeca"}
    };

    private static final String[] HEAVY_MEDIA_PACKAGES = {
        "org.smarttube.stable",
        "com.teamsmart.videomanager.tv",
        "com.google.android.youtube.tv",
        "com.google.android.youtube",
        "net.laftel.tvapp.gts",
        "laftel.net.laftel",
        "com.navercorp.game.android.community",
        "kr.co.afreecatv.atv",
        "kr.co.nowcom.mobile.afreeca",
        "com.metrolist.music",
        "me.knighthat.kreate",
        "com.google.android.youtube.tvmusic",
        "com.google.android.apps.youtube.music",
        "org.ct1105.homebrowser.tv"
    };

    private static final String[] HOME_RESUME_VIDEO_PACKAGES = {
        "org.smarttube.stable",
        "com.teamsmart.videomanager.tv",
        "com.google.android.youtube.tv",
        "com.google.android.youtube",
        "net.laftel.tvapp.gts",
        "laftel.net.laftel",
        "com.navercorp.game.android.community",
        "kr.co.afreecatv.atv",
        "kr.co.nowcom.mobile.afreeca",
        "org.ct1105.homebrowser.tv"
    };

    /**
     * When returning to the Home launcher from a heavy video/WebView app (such as Laftel or SmartTube),
     * reclaim its cached renderer/WebView sandbox processes while keeping background music apps alive.
     */
    public static List<String> homeResumeEvictPackages() {
        List<String> evict = new ArrayList<>(HOME_RESUME_VIDEO_PACKAGES.length);
        Collections.addAll(evict, HOME_RESUME_VIDEO_PACKAGES);
        return Collections.unmodifiableList(evict);
    }

    /**
     * When launching one heavy media/WebView app on the 1.9 GB RAM panel, evict the other
     * backgrounded media/WebView apps so 300-500 MB of cached player/sandbox RAM is reclaimed first.
     * Non-media launches (such as Android Settings) return an empty list so background music continues.
     */
    public static List<String> backgroundMediaPackagesToEvict(String targetPackage) {
        if (targetPackage == null || targetPackage.isEmpty()) {
            return Collections.emptyList();
        }
        boolean isHeavyMediaTarget = false;
        for (String pkg : HEAVY_MEDIA_PACKAGES) {
            if (pkg.equals(targetPackage)) {
                isHeavyMediaTarget = true;
                break;
            }
        }
        if (!isHeavyMediaTarget) {
            return Collections.emptyList();
        }
        List<String> evict = new ArrayList<>(HEAVY_MEDIA_PACKAGES.length - 1);
        for (String pkg : HEAVY_MEDIA_PACKAGES) {
            if (!pkg.equals(targetPackage)) {
                evict.add(pkg);
            }
        }
        return evict;
    }

    public static final String[] TILE_FALLBACK_URLS = {
        "https://www.youtube.com/",
        "https://www.netflix.com/kr/",
        "https://laftel.net/",
        "https://www.coupangplay.com/",
        "https://music.youtube.com/",
        "https://www.google.com/",
        "https://chzzk.naver.com/",
        "https://www.sooplive.co.kr/"
    };

    public static final boolean[] TILE_DESKTOP_MODE = {
        false, true, true, true, true, false, true, true
    };

    public static final boolean[] TILE_IMMERSIVE_WEB = {
        false, true, true, true, true, false, true, true
    };

    public static final int[] TILE_ACCENT_COLORS = {
        0xFFFF0033, // YouTube
        0xFFE50914, // Netflix
        0xFF816BFF, // Laftel
        0xFF00A8E8, // Coupang Play
        0xFFFF4E45, // YouTube Music
        0xFF34D399, // Internet
        0xFF00FFA3, // CHZZK
        0xFF00D2FF  // SOOP
    };

    private static final Pattern TEMP_PATTERN = Pattern.compile("(1[6-9]|2[0-9]|30)\\s*(?:도|°)");

    public enum ActionType {
        IGNORED,
        WAKE_ONLY,
        LAUNCH_TILE,
        OPEN_APP_DRAWER,
        SHOW_IDLE,
        OPEN_HOME_SETTINGS,
        CHECK_STATUS,
        OPEN_ANDROID_SETTINGS,
        RETURN_HOME_PANEL,
        REFRESH_PANEL,
        RUN_SCENE,
        SET_AIRCON_TEMP,
        CONTROL_PURIFIER,
        CONTROL_FAN,
        RUN_ROUTINE,
        WEB_SEARCH
    }

    public static final class ParsedCommand {
        public final ActionType type;
        public final boolean wakeWordMatched;
        public final int tileIndex;
        public final String argument;

        public ParsedCommand(ActionType type, boolean wakeWordMatched, int tileIndex, String argument) {
            this.type = type;
            this.wakeWordMatched = wakeWordMatched;
            this.tileIndex = tileIndex;
            this.argument = argument;
        }
    }

    private static final String[] WAKE_PREFIXES = {
        "기가지니야", "기가 지니야", "기가지니", "기가 지니",
        "헤이지니", "헤이 지니", "지니야", "지니 야", "지니아",
        "진이야", "진이 야", "진이아", "진희야", "진희 야", "지내야", "친이야", "지니요",
        "hey genie", "genie"
    };

    private static final String[] ACTION_SUFFIXES = {
        "실행해 줘", "실행해줘", "실행해", "틀어 줘", "틀어줘", "틀어",
        "열어 줘", "열어줘", "열어", "켜 줘", "켜줘", "켜",
        "보여 줘", "보여줘", "가 줘", "가줘", "해 줘", "해줘", "실행"
    };

    private GenieCommandPolicy() {}

    public static ParsedCommand parse(String rawTranscript, boolean requireWakeWord) {
        if (rawTranscript == null) {
            return new ParsedCommand(ActionType.IGNORED, false, -1, "");
        }
        String cleaned = rawTranscript.trim()
                .replaceAll("^[\\s,.:;!?~\"'·]+", "")
                .replaceAll("[\\s,.:;!?~\"'·]+$", "")
                .trim();
        if (cleaned.isEmpty()) {
            return new ParsedCommand(ActionType.IGNORED, false, -1, "");
        }

        boolean wakeMatched = false;
        String lower = cleaned.toLowerCase(Locale.ROOT);
        String body = cleaned;
        for (String wake : WAKE_PREFIXES) {
            if (lower.startsWith(wake)) {
                wakeMatched = true;
                body = cleaned.substring(wake.length())
                        .replaceAll("^[\\s,.:;!?~\"'·]+", "")
                        .replaceAll("[\\s,.:;!?~\"'·]+$", "")
                        .trim();
                break;
            }
        }

        if (requireWakeWord && !wakeMatched) {
            return new ParsedCommand(ActionType.IGNORED, false, -1, "");
        }
        if (body.isEmpty() || body.equals("네") || body.equals("응") || body.equals("어")) {
            return new ParsedCommand(
                    wakeMatched ? ActionType.WAKE_ONLY : ActionType.IGNORED,
                    wakeMatched, -1, "");
        }

        String rawCompact = body.toLowerCase(Locale.ROOT).replaceAll("\\s+", "");
        boolean wantsOff = rawCompact.contains("꺼줘") || rawCompact.contains("꺼져") || rawCompact.endsWith("꺼")
                || rawCompact.contains("끄기") || rawCompact.contains("꺼주") || rawCompact.contains("종료")
                || rawCompact.contains("멈춰");

        // 0. Smart Home scenes, aircon temp, air purifier, fan, and routines
        if (rawCompact.contains("에어컨") || rawCompact.contains("냉방")) {
            boolean bedroom = rawCompact.contains("안방") || rawCompact.contains("침실");
            Matcher m = TEMP_PATTERN.matcher(rawCompact);
            if (m.find() && !wantsOff) {
                String deg = m.group(1);
                return new ParsedCommand(ActionType.SET_AIRCON_TEMP, wakeMatched, -1,
                        (bedroom ? "anbang:" : "geosil:") + deg);
            }
            if (bedroom) {
                return new ParsedCommand(ActionType.RUN_SCENE, wakeMatched, -1,
                        wantsOff ? "scene.anbang_eeokeon_ggeugi" : "scene.anbang_eeokeon_kyeogi");
            }
            return new ParsedCommand(ActionType.RUN_SCENE, wakeMatched, -1,
                    wantsOff ? "scene.geosil_eeokeon_ggeugi" : "scene.geosil_eeokeon_kyeogi");
        }
        if (rawCompact.contains("공기청정기") || rawCompact.contains("청정기")) {
            if (rawCompact.contains("강풍") || rawCompact.contains("세게")) {
                return new ParsedCommand(ActionType.CONTROL_PURIFIER, wakeMatched, -1, "preset:high");
            }
            if (rawCompact.contains("중풍")) {
                return new ParsedCommand(ActionType.CONTROL_PURIFIER, wakeMatched, -1, "preset:medium");
            }
            if (rawCompact.contains("약풍") || rawCompact.contains("약하게")) {
                return new ParsedCommand(ActionType.CONTROL_PURIFIER, wakeMatched, -1, "preset:low");
            }
            if (rawCompact.contains("조용") || rawCompact.contains("정음")) {
                return new ParsedCommand(ActionType.CONTROL_PURIFIER, wakeMatched, -1, "preset:quiet");
            }
            if (rawCompact.contains("자동")) {
                return new ParsedCommand(ActionType.CONTROL_PURIFIER, wakeMatched, -1, "preset:auto");
            }
            return new ParsedCommand(ActionType.CONTROL_PURIFIER, wakeMatched, -1,
                    wantsOff ? "turn_off" : "turn_on");
        }
        if (rawCompact.contains("선풍기")) {
            if (rawCompact.contains("회전")) {
                return new ParsedCommand(ActionType.CONTROL_FAN, wakeMatched, -1, "oscillate");
            }
            if (rawCompact.contains("강풍") || rawCompact.contains("세게") || rawCompact.contains("4단")) {
                return new ParsedCommand(ActionType.CONTROL_FAN, wakeMatched, -1, "speed:100");
            }
            if (rawCompact.contains("3단")) {
                return new ParsedCommand(ActionType.CONTROL_FAN, wakeMatched, -1, "speed:75");
            }
            if (rawCompact.contains("중풍") || rawCompact.contains("2단")) {
                return new ParsedCommand(ActionType.CONTROL_FAN, wakeMatched, -1, "speed:50");
            }
            if (rawCompact.contains("약풍") || rawCompact.contains("약하게") || rawCompact.contains("1단") || rawCompact.contains("미풍")) {
                return new ParsedCommand(ActionType.CONTROL_FAN, wakeMatched, -1, "speed:25");
            }
            return new ParsedCommand(ActionType.CONTROL_FAN, wakeMatched, -1,
                    wantsOff ? "turn_off" : "turn_on");
        }
        if (rawCompact.contains("외출모드") || rawCompact.equals("외출")) {
            return new ParsedCommand(ActionType.RUN_ROUTINE, wakeMatched, -1, "away");
        }
        if (rawCompact.contains("취침모드") || rawCompact.equals("취침") || rawCompact.contains("잘자")) {
            return new ParsedCommand(ActionType.RUN_ROUTINE, wakeMatched, -1, "sleep");
        }

        String core = stripActionSuffix(body);
        String compact = core.toLowerCase(Locale.ROOT).replaceAll("\\s+", "");

        // 1. Check YouTube Music BEFORE YouTube so "유튜브 뮤직" never matches plain "유튜브"
        if (compact.contains("유튜브뮤직") || compact.contains("유투브뮤직")
                || compact.contains("youtubemusic") || compact.equals("음악") || compact.equals("뮤직")) {
            return new ParsedCommand(ActionType.LAUNCH_TILE, wakeMatched, 4, TILE_LABELS[4]);
        }
        if (compact.contains("유튜브") || compact.contains("유투브") || compact.contains("youtube")) {
            return new ParsedCommand(ActionType.LAUNCH_TILE, wakeMatched, 0, TILE_LABELS[0]);
        }
        if (compact.contains("넷플릭스") || compact.contains("넷플") || compact.contains("netflix")) {
            return new ParsedCommand(ActionType.LAUNCH_TILE, wakeMatched, 1, TILE_LABELS[1]);
        }
        if (compact.contains("라프텔") || compact.contains("라프틀") || compact.contains("laftel")) {
            return new ParsedCommand(ActionType.LAUNCH_TILE, wakeMatched, 2, TILE_LABELS[2]);
        }
        if (compact.contains("쿠팡플레이") || compact.contains("쿠팡") || compact.contains("coupang")) {
            return new ParsedCommand(ActionType.LAUNCH_TILE, wakeMatched, 3, TILE_LABELS[3]);
        }
        if (compact.contains("치지직") || compact.contains("치치직") || compact.contains("chzzk")) {
            return new ParsedCommand(ActionType.LAUNCH_TILE, wakeMatched, 6, TILE_LABELS[6]);
        }
        if (compact.equals("숲") || compact.contains("숲티비") || compact.contains("soop")
                || compact.contains("아프리카티비") || compact.contains("아프리카tv") || compact.equals("아프리카")) {
            return new ParsedCommand(ActionType.LAUNCH_TILE, wakeMatched, 7, TILE_LABELS[7]);
        }
        if (compact.equals("인터넷") || compact.equals("웹브라우저") || compact.equals("브라우저")
                || compact.equals("구글") || compact.equals("google") || compact.equals("browser")) {
            return new ParsedCommand(ActionType.LAUNCH_TILE, wakeMatched, 5, TILE_LABELS[5]);
        }

        // 2. Header & Home Panel controls
        if (compact.contains("앱서랍") || compact.contains("앱목록") || compact.contains("설치된앱")
                || compact.equals("전체앱") || compact.equals("앱스")) {
            return new ParsedCommand(ActionType.OPEN_APP_DRAWER, wakeMatched, -1, "");
        }
        if (compact.contains("대기화면") || compact.equals("대기") || compact.contains("절전")
                || compact.contains("화면꺼") || compact.contains("시계화면")) {
            return new ParsedCommand(ActionType.SHOW_IDLE, wakeMatched, -1, "");
        }
        if (compact.contains("연결상태") || compact.contains("상태확인")) {
            return new ParsedCommand(ActionType.CHECK_STATUS, wakeMatched, -1, "");
        }
        if (compact.contains("홈설정") || compact.contains("패널주소") || compact.contains("주소설정")) {
            return new ParsedCommand(ActionType.OPEN_HOME_SETTINGS, wakeMatched, -1, "");
        }
        if (compact.contains("새로고침") || compact.equals("리로드")) {
            return new ParsedCommand(ActionType.REFRESH_PANEL, wakeMatched, -1, "");
        }
        if (compact.contains("안드로이드설정") || compact.contains("시스템설정")
                || compact.equals("설정") || compact.equals("settings")) {
            return new ParsedCommand(ActionType.OPEN_ANDROID_SETTINGS, wakeMatched, -1, "");
        }
        if (compact.contains("홈패널") || compact.contains("홈으로") || compact.contains("홈화면")
                || compact.equals("홈") || compact.equals("복귀")) {
            return new ParsedCommand(ActionType.RETURN_HOME_PANEL, wakeMatched, -1, "");
        }

        // 3. General web search query in HomeBrowserTV
        String query = cleanSearchQuery(body);
        if (query.isEmpty()) {
            return new ParsedCommand(ActionType.IGNORED, wakeMatched, -1, "");
        }
        return new ParsedCommand(ActionType.WEB_SEARCH, wakeMatched, -1, query);
    }

    /** Base and maximum cadence for HomePanel HTTP status polling on the 1.9 GB TV panel. */
    public static final long PANEL_POLL_BASE_MS = 15000L;
    public static final long PANEL_POLL_STEADY_MS = 30000L;
    public static final long PANEL_POLL_MAX_MS = 60000L;

    /**
     * Adaptive panel HTTP poll interval:
     * - When no panel URL is configured, wait 60s without waking the network stack.
     * - When unreachable ({@code consecutiveFailures > 0}), back off 15s -> 30s -> 60s.
     * - When connected and a live clock countdown (e.g. washer remaining time) is active, keep 15s.
     * - When connected and 4+ consecutive polls returned identical snapshots, relax to 30s.
     */
    public static long panelPollDelayMs(
            boolean configured, int consecutiveFailures, int unchangedPolls, boolean hasLiveCountdown) {
        if (!configured) {
            return PANEL_POLL_MAX_MS;
        }
        if (consecutiveFailures > 0) {
            int shift = Math.min(consecutiveFailures, 2);
            return Math.min(PANEL_POLL_MAX_MS, PANEL_POLL_BASE_MS << shift);
        }
        if (!hasLiveCountdown && unchangedPolls >= 4) {
            return PANEL_POLL_STEADY_MS;
        }
        return PANEL_POLL_BASE_MS;
    }

    /** Slowest pace of the "지니야" standby retry while the recognizer stays unusable. */
    public static final long WAKE_RETRY_MAX_MS = 15000L;

    /**
     * Delay before the next "지니야" standby start. {@code startsSinceReady} counts recognizer starts since the
     * last onReadyForSpeech: 0 means the last session was listening, so the caller's usual {@code baseDelayMs}
     * applies. Otherwise standby cannot run yet (user still locked right after boot, voice service, microphone
     * grant or default recognizer not there yet) and the retries back off 1s, 2s, 4s, 8s, then one every 15s,
     * never faster than {@code baseDelayMs}: standby arms by itself once it becomes possible, without spinning.
     */
    public static long wakeRetryDelayMs(long baseDelayMs, int startsSinceReady) {
        if (startsSinceReady <= 0) return baseDelayMs;
        long backoff = startsSinceReady > 4 ? WAKE_RETRY_MAX_MS : 1000L << (startsSinceReady - 1);
        return Math.max(baseDelayMs, backoff);
    }

    /** Maps 10%..100% display brightness linearly across hardware PWM 26..255. */
    public static int brightnessPercentToPwm(int percent) {
        int clamped = Math.max(10, Math.min(100, percent));
        return Math.round(26f + ((clamped - 10) * (255f - 26f)) / 90f);
    }

    /** Snaps hardware PWM 0..255 to the nearest 10% step in 10%..100%. */
    public static int brightnessPwmToPercent(int pwm) {
        int clamped = Math.max(26, Math.min(255, pwm));
        int step = Math.round(((clamped - 26f) / (255f - 26f)) * 9f);
        return 10 + Math.max(0, Math.min(9, step)) * 10;
    }

    private static final int[] IDLE_SHIFT_X_DP = {-24, -16, -8, 0, 8, 16, 24, 16, 8, 0, -8, -16};
    private static final int[] IDLE_SHIFT_Y_DP = {-16, -10, -3, 3, 10, 16, 10, 3, -3, -10};

    /** Deterministic 60-minute pixel-shift offset [dxDp, dyDp] within ±24dp horizontal, ±16dp vertical. */
    public static int[] idlePixelShiftDp(long epochMinute) {
        int mx = (int) (((epochMinute % IDLE_SHIFT_X_DP.length) + IDLE_SHIFT_X_DP.length) % IDLE_SHIFT_X_DP.length);
        int my = (int) (((epochMinute % IDLE_SHIFT_Y_DP.length) + IDLE_SHIFT_Y_DP.length) % IDLE_SHIFT_Y_DP.length);
        return new int[]{IDLE_SHIFT_X_DP[mx], IDLE_SHIFT_Y_DP[my]};
    }

    private static String stripActionSuffix(String text) {
        String result = text.trim();
        for (String suffix : ACTION_SUFFIXES) {
            if (result.length() > suffix.length() && result.endsWith(suffix)) {
                result = result.substring(0, result.length() - suffix.length()).trim();
                if (result.endsWith("을") || result.endsWith("를") || result.endsWith("으로") || result.endsWith("로")) {
                    result = result.replaceAll("(으로|로|을|를)$", "").trim();
                }
                break;
            }
        }
        return result;
    }

    private static String cleanSearchQuery(String text) {
        String q = text.trim();
        for (String s : new String[]{"검색해 줘", "검색해줘", "검색해", "찾아 줘", "찾아줘", "알려 줘", "알려줘", "검색"}) {
            if (q.length() > s.length() && q.endsWith(s)) {
                q = q.substring(0, q.length() - s.length()).trim();
                break;
            }
        }
        return q;
    }
}
