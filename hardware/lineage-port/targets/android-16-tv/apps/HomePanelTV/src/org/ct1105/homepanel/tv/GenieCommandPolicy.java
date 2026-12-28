package org.ct1105.homepanel.tv;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;

/**
 * Pure Java launcher tile catalog, adaptive HTTP poll cadence, brightness curve, and IPS pixel-shift policy.
 * Kept free of Android framework imports so host/CI unit tests compile and verify it directly.
 */
public final class GenieCommandPolicy {
    /** Gentle night-clock window brightness in 대기 화면 (maps to RTD2313E minimum awake PWM >= 34). */
    public static final float IDLE_SCREEN_BRIGHTNESS = 0.04f;

    /** Spoken accessibility label. The home header displays only the gear. */
    public static final String SETTINGS_LABEL = "설정";

    /** Keep the stable shortcut_order IDs, including the former Netflix tile's position. */
    public static final int NETFLIX = 6;
    public static final String NETFLIX_PACKAGE = "com.netflix.mediaclient";
    public static final String[] TILE_LABELS = {
        "유튜브", "라프텔", "치지직", "SOOP", "유튜브 뮤직", "인터넷", "넷플릭스"
    };

    /** Default display positions are independent of the stable IDs stored in preferences. */
    public static int[] androidTvTileOrder(boolean mobileNetflix) {
        return mobileNetflix ? new int[]{0, 1, NETFLIX, 2, 3, 4, 5} : new int[]{0, 1, 2, 3, 4, 5};
    }

    public static final String METROLIST_PACKAGE = "com.metrolist.music.ct1105";

    public static final String[][] TILE_PACKAGES = {
        {"org.smarttube.stable", "com.teamsmart.videomanager.tv", "com.google.android.youtube.tv", "com.google.android.youtube"},
        {"net.laftel.tvapp.gts", "laftel.net.laftel"},
        {"com.navercorp.game.android.community"},
        {"kr.co.afreecatv.atv", "kr.co.nowcom.mobile.afreeca"},
        {METROLIST_PACKAGE, "com.metrolist.music", "me.knighthat.kreate",
                "com.google.android.youtube.tvmusic", "com.google.android.apps.youtube.music"},
        {"org.ct1105.homebrowser.tv"},
        {NETFLIX_PACKAGE}
    };

    public static boolean isMusicPackage(String packageName) {
        for (String music : TILE_PACKAGES[4]) {
            if (music.equals(packageName)) return true;
        }
        return false;
    }

    // Keep the music service and its queue alive. A competing video player
    // temporarily taking audio focus is handled by Android and the player.
    public static List<String> homeResumeEvictPackages() {
        List<String> result = new ArrayList<>();
        for (String[] tile : TILE_PACKAGES) {
            for (String pkg : tile) {
                if (!isMusicPackage(pkg)) result.add(pkg);
            }
        }
        return Collections.unmodifiableList(result);
    }

    public static List<String> backgroundMediaPackagesToEvict(String targetPackage) {
        List<String> result = new ArrayList<>(homeResumeEvictPackages());
        if (!result.remove(targetPackage) && !isMusicPackage(targetPackage)) {
            return Collections.emptyList();
        }
        return result;
    }

    public static final String[] TILE_FALLBACK_URLS = {
        "https://www.youtube.com/",
        "https://laftel.net/",
        "https://chzzk.naver.com/",
        "https://www.sooplive.co.kr/",
        "https://music.youtube.com/",
        "https://www.google.com/",
        null  // Native mobile app only. Do not open a different client on launch failure.
    };

    public static final boolean[] TILE_DESKTOP_MODE = {
        false, true, true, true, true, false, false
    };

    public static final boolean[] TILE_IMMERSIVE_WEB = {
        false, true, true, true, true, false, false
    };

    /** Base and maximum cadence for HomePanel HTTP status polling on the 1.9 GB TV panel. */
    public static final long PANEL_POLL_BASE_MS = 15000L;
    public static final long PANEL_POLL_STEADY_MS = 30000L;
    public static final long PANEL_POLL_MAX_MS = 60000L;

    private GenieCommandPolicy() {}

    /** Drop retired and duplicate IDs, keeping the relative order of all available shortcuts. */
    public static int[] restoreTileOrder(int[] available, String saved) {
        LinkedHashSet<Integer> remaining = new LinkedHashSet<>();
        for (int id : available) remaining.add(id);
        int[] order = new int[remaining.size()];
        int next = 0;
        if (saved != null && !saved.isEmpty()) {
            for (String value : saved.split(",")) {
                try {
                    int id = Integer.parseInt(value.trim());
                    if (remaining.remove(id)) order[next++] = id;
                } catch (NumberFormatException ignored) {
                    // A damaged entry shouldn't reset the user's other choices.
                }
            }
        }
        for (int id : remaining) {
            order[next++] = id;
            // An existing six-tile layout has no Netflix position. Insert after
            // Laftel without reordering any of the user's other shortcuts.
            if (id == NETFLIX) {
                for (int i = 0; i < next - 1; i++) {
                    if (order[i] == 1) {
                        moveTile(order, next - 1, i + 1);
                        break;
                    }
                }
            }
        }
        return order;
    }

    public static String saveTileOrder(int[] order) {
        StringBuilder saved = new StringBuilder();
        for (int id : order) {
            if (saved.length() > 0) saved.append(',');
            saved.append(id);
        }
        return saved.toString();
    }

    /** Insert a tile at a new position, preserving the relative order of the others. */
    public static boolean moveTile(int[] order, int from, int to) {
        if (from == to || from < 0 || to < 0 || from >= order.length || to >= order.length) return false;
        int tile = order[from];
        if (from < to) System.arraycopy(order, from + 1, order, from, to - from);
        else System.arraycopy(order, to, order, to + 1, from - to);
        order[to] = tile;
        return true;
    }

    /** Largest centered 16:9 bounds. An odd spare pixel goes to the right or bottom. */
    public static int[] fitAppWindow(int left, int top, int right, int bottom) {
        long width = (long) right - left;
        long height = (long) bottom - top;
        long scale = Math.min(width / 16, height / 9);
        if (scale <= 0) return null;
        long x = left + (width - 16 * scale) / 2;
        long y = top + (height - 9 * scale) / 2;
        return new int[]{(int) x, (int) y, (int) (x + 16 * scale), (int) (y + 9 * scale)};
    }

    /**
     * Adaptive panel HTTP poll interval:
     * - When no panel URL is configured, wait 60s without waking the network stack.
     * - When unreachable ({@code consecutiveFailures > 0}), back off 15s -> 30s -> 60s.
     * - When connected and a live clock countdown (e.g. washer remaining time) is active, keep 15s.
     * - When connected and 4+ consecutive polls returned identical UI snapshots, relax to 30s.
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

    public enum HeaderConnection {
        ONLINE("", false),
        CONNECTING("● 홈패널 연결 중…", false),
        UNCONFIGURED("● 패널 미설정 · 설정 → 홈설정", true),
        FAILED("● HA 연동 실패 · 설정 → 홈설정", true);

        public final String label;
        public final boolean compactMusic;

        HeaderConnection(String label, boolean compactMusic) {
            this.label = label;
            this.compactMusic = compactMusic;
        }
    }

    // Null means no response yet. A failed individual integration can still have a live HA snapshot.
    public static HeaderConnection headerConnection(boolean configured, Boolean connected) {
        if (!configured) return HeaderConnection.UNCONFIGURED;
        if (connected == null) return HeaderConnection.CONNECTING;
        return connected ? HeaderConnection.ONLINE : HeaderConnection.FAILED;
    }

    public static String playbackSymbol(boolean playing) {
        return playing ? "♪" : "Ⅱ";
    }

    /** Mirrors android.media.session.PlaybackState integer constants without Android SDK dependency. */
    public static final int PLAYBACK_STATE_NONE = 0;
    public static final int PLAYBACK_STATE_STOPPED = 1;
    public static final int PLAYBACK_STATE_PAUSED = 2;
    public static final int PLAYBACK_STATE_PLAYING = 3;
    public static final int PLAYBACK_STATE_FAST_FORWARDING = 4;
    public static final int PLAYBACK_STATE_REWINDING = 5;
    public static final int PLAYBACK_STATE_BUFFERING = 6;
    public static final int PLAYBACK_STATE_ERROR = 7;
    public static final int PLAYBACK_STATE_CONNECTING = 8;
    public static final int PLAYBACK_STATE_SKIPPING_TO_PREVIOUS = 9;
    public static final int PLAYBACK_STATE_SKIPPING_TO_NEXT = 10;
    public static final int PLAYBACK_STATE_SKIPPING_TO_QUEUE_ITEM = 11;

    /** Normalizes single-line media metadata by trimming and collapsing control/whitespace runs. */
    public static String cleanMediaText(String value) {
        if (value == null || value.isEmpty()) {
            return "";
        }
        StringBuilder sb = new StringBuilder(value.length());
        boolean prevSpace = true;
        for (int i = 0; i < value.length(); i++) {
            char ch = value.charAt(i);
            if (Character.isWhitespace(ch) || ch < 0x20) {
                if (!prevSpace) {
                    sb.append(' ');
                    prevSpace = true;
                }
            } else {
                sb.append(ch);
                prevSpace = false;
            }
        }
        int len = sb.length();
        if (len > 0 && sb.charAt(len - 1) == ' ') {
            sb.setLength(len - 1);
        }
        return sb.toString();
    }

    /**
     * Formats Now-Playing track metadata as {@code "제목 · 아티스트"} when both exist and differ,
     * {@code "제목"} when artist is absent or identical to title, or {@code ""} when title is blank.
     */
    public static String formatNowPlayingLabel(String title, String artist) {
        String cleanTitle = cleanMediaText(title);
        if (cleanTitle.isEmpty()) {
            return "";
        }
        String cleanArtist = cleanMediaText(artist);
        if (cleanArtist.isEmpty() || cleanArtist.equalsIgnoreCase(cleanTitle)) {
            return cleanTitle;
        }
        return cleanTitle + " · " + cleanArtist;
    }

    /** True when the session is actively playing, buffering, or transitioning tracks. */
    public static boolean isMediaActivelyPlayingState(int playbackState) {
        return playbackState == PLAYBACK_STATE_PLAYING
                || playbackState == PLAYBACK_STATE_BUFFERING
                || playbackState == PLAYBACK_STATE_FAST_FORWARDING
                || playbackState == PLAYBACK_STATE_REWINDING
                || playbackState == PLAYBACK_STATE_CONNECTING
                || playbackState == PLAYBACK_STATE_SKIPPING_TO_PREVIOUS
                || playbackState == PLAYBACK_STATE_SKIPPING_TO_NEXT
                || playbackState == PLAYBACK_STATE_SKIPPING_TO_QUEUE_ITEM;
    }

    /**
     * Scores an active MediaController candidate for the Home header Now-Playing pill, or returns
     * {@code -1} when the session should not be displayed:
     * 1. Playing/buffering sessions win (prioritizing music apps).
     * 2. Active track-transition states follow (prioritizing music apps).
     * 3. Music apps in {@code STATE_PAUSED} with non-empty title metadata stays
     *    visible in paused style so the user can see and resume background music.
     * 4. Empty title or {@code STATE_NONE}/{@code STATE_STOPPED}/{@code STATE_ERROR} (or paused
     *    non-music sessions) return {@code -1} so the pill hides cleanly.
     */
    public static int scoreMediaSessionCandidate(String packageName, int playbackState, String formattedLabel) {
        if (formattedLabel == null || formattedLabel.isEmpty()) {
            return -1;
        }
        // The USB session belongs to Home. It must never become a launchable Music tile.
        boolean music = isMusicPackage(packageName) || "org.ct1105.homepanel.tv".equals(packageName);
        // Prefer the TV build on ties without displacing an already playing track.
        int preference = METROLIST_PACKAGE.equals(packageName) ? 1 : 0;
        if (playbackState == PLAYBACK_STATE_PLAYING) {
            return music ? 45 + preference : 30;
        }
        if (playbackState == PLAYBACK_STATE_BUFFERING) {
            return music ? 40 + preference : 30;
        }
        if (isMediaActivelyPlayingState(playbackState)) {
            return music ? 35 + preference : 25;
        }
        if (playbackState == PLAYBACK_STATE_PAUSED && music) {
            return 10 + preference;
        }
        return -1;
    }
}
