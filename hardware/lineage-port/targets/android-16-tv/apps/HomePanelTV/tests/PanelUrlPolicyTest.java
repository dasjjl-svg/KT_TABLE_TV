import android.view.KeyEvent;
import java.util.Arrays;
import org.ct1105.homepanel.tv.GenieCommandPolicy;
import org.ct1105.homepanel.tv.GenieCommandPolicy.HeaderConnection;
import org.ct1105.homepanel.tv.GenieKeyPolicy;
import org.ct1105.homepanel.tv.HomeRemotePolicy;
import org.ct1105.homepanel.tv.PanelUrlPolicy;
import org.ct1105.homepanel.tv.VolumePolicy;

public class PanelUrlPolicyTest {
    private static int checks;

    private static void check(boolean condition, String message) {
        checks++;
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) {
        org.ct1105.homepanel.tv.PanelApiClientTimeTest.run();
        org.ct1105.homepanel.tv.UsbPlaylistTest.run();
        org.ct1105.homepanel.tv.QuickSlotsTest.run();
        String[] allowed = {"https://example.com/panel", "http://192.168.1.2:4173/", "http://10.1.2.3/", "http://172.16.1.1/"};
        String[] denied = {"http://example.com/", "http://172.32.1.1/", "http://127.0.0.1/", "http://192.168.1.256/",
            "http://192.168.001.1/", "http://192.168.1.1.evil.com/", "javascript:alert(1)", "file:///etc/passwd",
            "https://user:password@example.com/", "https://example.com:99999/", "https://example.com:0/", "", null};
        for (String value : allowed) check(PanelUrlPolicy.normalize(value) != null, "Allowed address rejected: " + value);
        for (String value : denied) check(PanelUrlPolicy.normalize(value) == null, "Unsafe address accepted: " + value);

        // User input normalization & optional token validation
        check("http://192.168.1.2:4181".equals(PanelUrlPolicy.normalizeUserInput("192.168.1.2:4181")),
                "Bare private IPv4:port must normalize to http://");
        check("https://panel.example.com".equals(PanelUrlPolicy.normalizeUserInput("panel.example.com")),
                "Bare domain must normalize to https://");
        check(PanelUrlPolicy.normalizeUserInput("javascript:alert(1)") == null,
                "javascript: scheme must be rejected in normalizeUserInput");
        check(PanelUrlPolicy.normalizeUserInput("http://example.com") == null,
                "Cleartext public HTTP must be rejected in normalizeUserInput");
        check(PanelUrlPolicy.normalizeUserInput("https://" + new String(new char[300]).replace('\0', 'a') + ".com") == null,
                "Oversized input must be rejected in normalizeUserInput");
        check(PanelUrlPolicy.isValidOptionalDeviceToken(null), "Null token allowed");
        check(PanelUrlPolicy.isValidOptionalDeviceToken("   "), "Blank token allowed");
        check(PanelUrlPolicy.isValidOptionalDeviceToken("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"),
                "64-char hex token allowed");
        check(!PanelUrlPolicy.isValidOptionalDeviceToken("too-short"), "Short token rejected");
        check(!PanelUrlPolicy.isValidOptionalDeviceToken("has space inside 0123456789abcdef"), "Whitespace token rejected");
        check(!PanelUrlPolicy.isValidOptionalDeviceToken(new String(new char[257]).replace('\0', 'a')),
                "Oversized 257-char token rejected");

        check("설정".equals(GenieCommandPolicy.SETTINGS_LABEL), "Gear must have a spoken name");
        check(Arrays.equals(
                new String[]{"유튜브", "라프텔", "치지직", "SOOP", "유튜브 뮤직", "인터넷", "넷플릭스"},
                GenieCommandPolicy.TILE_LABELS), "Media tile order mismatch");
        check(GenieCommandPolicy.TILE_DESKTOP_MODE[4] && !GenieCommandPolicy.TILE_DESKTOP_MODE[0],
                "YouTube Music desktop mode flag mismatch");
        check(GenieCommandPolicy.TILE_IMMERSIVE_WEB[1] && !GenieCommandPolicy.TILE_IMMERSIVE_WEB[5],
                "Immersive web fallback flag mismatch");

        int[] catalog = GenieCommandPolicy.androidTvTileOrder(false);
        check(Arrays.equals(catalog, new int[]{0, 1, 2, 3, 4, 5}),
                "Default numeric shortcuts must follow the six visible tiles");
        int[] installed = GenieCommandPolicy.androidTvTileOrder(true);
        check(Arrays.equals(installed, new int[]{0, 1, 6, 2, 3, 4, 5}),
                "Insert Netflix between Laftel and CHZZK when the mobile app can launch");
        check(Arrays.equals(new String[]{"com.netflix.mediaclient"}, GenieCommandPolicy.TILE_PACKAGES[6])
                && GenieCommandPolicy.TILE_FALLBACK_URLS[6] == null, "Never route Netflix to a TV or web client");
        check(Arrays.equals(installed, GenieCommandPolicy.restoreTileOrder(installed, "0,1,2,3,4,5")),
                "Upgrade the unmodified six-tile order");
        check(Arrays.equals(new int[]{4, 0, 2, 5, 1, 6, 3},
                GenieCommandPolicy.restoreTileOrder(installed, "4,0,2,5,1,3")),
                "Preserve a custom six-tile layout");
        check(Arrays.equals(new int[]{4, 6, 0, 2, 5, 1, 3},
                GenieCommandPolicy.restoreTileOrder(installed, "4,6,0,2,5,1,3")),
                "Keep a moved Netflix tile in the saved position");
        check(GenieCommandPolicy.TILE_LABELS.length == installed.length
                && GenieCommandPolicy.TILE_PACKAGES.length == installed.length
                && GenieCommandPolicy.TILE_FALLBACK_URLS.length == installed.length
                && GenieCommandPolicy.TILE_DESKTOP_MODE.length == installed.length
                && GenieCommandPolicy.TILE_IMMERSIVE_WEB.length == installed.length,
                "All media tile fields must be indexed by the same stable IDs");
        check(Arrays.equals(catalog, GenieCommandPolicy.restoreTileOrder(catalog, "0,1,6,2,3,4,5")),
                "Hide ID 6 when the mobile app cannot launch");
        for (String prior : new String[]{"6,4,0,2,5,1,3", "4,0,6,2,5,1,3", "4,0,2,5,1,3,6",
                "6,4,0,2,5,6,1,3,6", "4,0,2,5,1,3"}) {
            int[] migrated = GenieCommandPolicy.restoreTileOrder(catalog, prior);
            check("4,0,2,5,1,3".equals(GenieCommandPolicy.saveTileOrder(migrated)),
                    "Keep every other shortcut in its saved order when migrating " + prior);
        }
        int[] order = GenieCommandPolicy.restoreTileOrder(catalog, null);
        check(order != catalog && Arrays.equals(order, catalog), "Default order must be an editable copy");
        check(GenieCommandPolicy.moveTile(order, 0, 4)
                && Arrays.equals(order, new int[]{1, 2, 3, 4, 0, 5}), "Move right without swapping");
        check(GenieCommandPolicy.moveTile(order, 5, 0)
                && Arrays.equals(order, new int[]{5, 1, 2, 3, 4, 0}), "Move left across the whole row");
        for (int[] move : new int[][]{{0, 0}, {-1, 0}, {0, -1}, {6, 1}, {1, 6}}) {
            check(!GenieCommandPolicy.moveTile(order, move[0], move[1]), "Reject invalid or unchanged move");
        }
        String saved = GenieCommandPolicy.saveTileOrder(order);
        check("5,1,2,3,4,0".equals(saved), "Rejected moves leave stable tile IDs unchanged");
        check(Arrays.equals(order, GenieCommandPolicy.restoreTileOrder(catalog, saved)), "Restore edited order");
        check(Arrays.equals(new int[]{4, 0, 1, 2, 3, 5}, GenieCommandPolicy.restoreTileOrder(
                catalog, "bad, 4,4,,6,99,-1,0,9999999999999")), "Skip damaged entries and append new tiles");
        check(Arrays.equals(new int[]{1, 4, 0}, GenieCommandPolicy.restoreTileOrder(
                new int[]{0, 1, 4}, saved)), "Stock catalog must retain only supported tiles");
        check(Arrays.equals(catalog, GenieCommandPolicy.restoreTileOrder(catalog, "")), "Empty preference");
        check("".equals(GenieCommandPolicy.saveTileOrder(new int[0])), "Empty catalog");

        check(Arrays.equals(new int[]{472, 262, 1880, 1054},
                GenieCommandPolicy.fitAppWindow(472, 262, 1880, 1054)),
                "The TV picture must fill the space between the title bar and the bedroom card baseline");
        check(Arrays.equals(new int[]{661, 288, 1877, 972},
                GenieCommandPolicy.fitAppWindow(659, 206, 1880, 1054)),
                "Right panel must center a width-limited 1216x684 window");
        check(Arrays.equals(new int[]{117, 45, 933, 504},
                GenieCommandPolicy.fitAppWindow(73, 44, 978, 506)),
                "Height-limited window must leave odd extra pixels on right and bottom");
        check(Arrays.equals(new int[]{4, 7, 20, 16}, GenieCommandPolicy.fitAppWindow(4, 7, 20, 16)),
                "Smallest exact 16:9 fit must preserve all edges");
        check(Arrays.equals(new int[]{-9, 0, 7, 9},
                GenieCommandPolicy.fitAppWindow(Integer.MIN_VALUE, 0, Integer.MAX_VALUE, 9)),
                "Subtracting window edges must not overflow");
        for (int[] r : new int[][]{{0, 0, 15, 90}, {0, 0, 160, 8}, {5, 5, 5, 50},
                {5, 5, 50, 5}, {50, 5, 5, 50}, {5, 50, 50, 5}}) {
            check(GenieCommandPolicy.fitAppWindow(r[0], r[1], r[2], r[3]) == null,
                    "Reject undersized, empty or inverted bounds " + Arrays.toString(r));
        }

        // Media package priority checks
        check("org.smarttube.stable".equals(GenieCommandPolicy.TILE_PACKAGES[0][0]),
                "YouTube must prefer SmartTube Android TV app");
        check("net.laftel.tvapp.gts".equals(GenieCommandPolicy.TILE_PACKAGES[1][0]),
                "Laftel Android TV package must be first priority");
        check("com.navercorp.game.android.community".equals(GenieCommandPolicy.TILE_PACKAGES[2][0]),
                "CHZZK tile must launch official CHZZK Android TV package");
        check("kr.co.afreecatv.atv".equals(GenieCommandPolicy.TILE_PACKAGES[3][0]),
                "SOOP tile must prefer official SOOP Android TV package");
        String tvMetrolist = "com.metrolist.music.ct1105";
        String originalMetrolist = "com.metrolist.music";
        check(tvMetrolist.equals(GenieCommandPolicy.TILE_PACKAGES[4][0])
                && originalMetrolist.equals(GenieCommandPolicy.TILE_PACKAGES[4][1]),
                "YouTube Music must try TV Metrolist first and fall back to the original app");
        check("org.ct1105.homebrowser.tv".equals(GenieCommandPolicy.TILE_PACKAGES[5][0]),
                "Internet tile must launch HomeBrowserTV app directly");

        // Startup volume memory & non-zero floor checks
        check(VolumePolicy.resolveSpeakerStartupVolume(13, 15, 25) == 13,
                "Use the last speaker level when the launcher missed a change");
        check(VolumePolicy.resolveSpeakerStartupVolume(0, 11, 25) == 11,
                "Restore the remembered level after starting muted");
        check(VolumePolicy.resolveSpeakerStartupVolume(-1, -1, 25) > 0,
                "Start above zero on a fresh install");
        check(VolumePolicy.resolveStartupVolume(-1, 25) == 15,
                "Fresh boot volume should default to 15/25 (60%)");
        check(VolumePolicy.resolveStartupVolume(0, 25) == 15,
                "Zero saved volume must never start at 0");
        check(VolumePolicy.resolveStartupVolume(18, 25) == 18,
                "Saved non-zero volume 18 must be restored");
        check(VolumePolicy.resolveStartupVolume(3, 25) == 3,
                "Saved low non-zero volume 3 must be restored");
        check(VolumePolicy.resolveStartupVolume(99, 25) == 25,
                "Saved volume exceeding max must clamp to max");
        check(!VolumePolicy.shouldPersistVolume(0, false),
                "Volume 0 must not overwrite remembered non-zero volume");
        check(!VolumePolicy.shouldPersistVolume(14, true),
                "Muted state must not overwrite remembered non-zero volume");
        check(VolumePolicy.shouldPersistVolume(14, false),
                "Unmuted positive volume must persist");

        // Background heavy media eviction policy for 1.9 GB RAM protection
        java.util.List<String> evictForLaftel = GenieCommandPolicy.backgroundMediaPackagesToEvict("net.laftel.tvapp.gts");
        check(!evictForLaftel.contains("net.laftel.tvapp.gts"), "Target Laftel package must never evict itself");
        check(evictForLaftel.contains("org.smarttube.stable")
                && !evictForLaftel.contains("com.metrolist.music")
                && evictForLaftel.contains("org.ct1105.homebrowser.tv"),
                "Launching Laftel must preserve the background music queue");
        java.util.List<String> evictForYt = GenieCommandPolicy.backgroundMediaPackagesToEvict("org.smarttube.stable");
        check(!evictForYt.contains("org.smarttube.stable") && evictForYt.contains("net.laftel.tvapp.gts"),
                "Launching SmartTube must evict background Laftel without evicting itself");
        check(GenieCommandPolicy.backgroundMediaPackagesToEvict("com.android.tv.settings").isEmpty(),
                "Non-media launches such as Android Settings must not evict background music");
        check(GenieCommandPolicy.backgroundMediaPackagesToEvict(null).isEmpty(),
                "Null target package must return an empty eviction list");
        java.util.List<String> homeResumeEvict = GenieCommandPolicy.homeResumeEvictPackages();
        check(homeResumeEvict.contains("net.laftel.tvapp.gts")
                && homeResumeEvict.contains("org.smarttube.stable")
                && homeResumeEvict.contains("com.navercorp.game.android.community")
                && homeResumeEvict.contains("kr.co.afreecatv.atv")
                && homeResumeEvict.contains("org.ct1105.homebrowser.tv"),
                "Returning to Home must evict background video/WebView apps");
        check(!homeResumeEvict.contains("com.metrolist.music")
                && !homeResumeEvict.contains("me.knighthat.kreate"),
                "Returning to Home must preserve background music playback");

        for (String pkg : GenieCommandPolicy.TILE_PACKAGES[4]) {
            check(GenieCommandPolicy.isMusicPackage(pkg) && !homeResumeEvict.contains(pkg)
                    && !evictForLaftel.contains(pkg), "Protect music during home/app changes");
            check(GenieCommandPolicy.scoreMediaSessionCandidate(pkg, 2, "track") > 0,
                    "Paused music queue must remain accessible without auto-playing");
        }
        check(!GenieCommandPolicy.backgroundMediaPackagesToEvict(tvMetrolist).contains(originalMetrolist)
                && !GenieCommandPolicy.backgroundMediaPackagesToEvict(originalMetrolist).contains(tvMetrolist),
                "Switching between Metrolist builds must preserve both queues");

        // Adaptive panel HTTP polling backoff checks
        check(GenieCommandPolicy.panelPollDelayMs(false, 0, 0, false) == 60000L,
                "Unconfigured panel must poll only every 60s");
        check(GenieCommandPolicy.panelPollDelayMs(true, 0, 0, false) == 15000L,
                "Active connected panel must poll at 15s");
        check(GenieCommandPolicy.panelPollDelayMs(true, 1, 0, false) == 30000L,
                "First poll failure must back off to 30s");
        check(GenieCommandPolicy.panelPollDelayMs(true, 2, 0, false) == 60000L
                && GenieCommandPolicy.panelPollDelayMs(true, 9, 0, false) == 60000L,
                "Repeated poll failures must cap backoff at 60s");
        check(GenieCommandPolicy.panelPollDelayMs(true, 0, 3, false) == 15000L,
                "Under 4 unchanged snapshots must keep 15s cadence");
        check(GenieCommandPolicy.panelPollDelayMs(true, 0, 4, false) == 30000L,
                "4+ unchanged snapshots without live countdown must relax to 30s");
        check(GenieCommandPolicy.panelPollDelayMs(true, 0, 10, true) == 15000L,
                "Washer live countdown must keep 15s cadence even on unchanged uiDigest");
        check(GenieCommandPolicy.IDLE_SCREEN_BRIGHTNESS > 0.0f && GenieCommandPolicy.IDLE_SCREEN_BRIGHTNESS <= 0.15f,
                "Idle clock brightness must dim panel without turning display off");

        check(GenieKeyPolicy.target(102) == GenieKeyPolicy.Target.VOICE,
                "The Genie button must open voice recognition");
        int voiceStarts = 0;
        for (int[] e : new int[][] {
                {102, KeyEvent.ACTION_DOWN, 0, 0}, {102, KeyEvent.ACTION_DOWN, 1, 0},
                {102, KeyEvent.ACTION_DOWN, 2, 0}, {102, KeyEvent.ACTION_UP, 0, 0},
                {102, KeyEvent.ACTION_DOWN, 0, 1}, {582, KeyEvent.ACTION_DOWN, 0, 0},
                {428, KeyEvent.ACTION_DOWN, 0, 0}}) {
            if (GenieKeyPolicy.isShortcutEvent(KeyEvent.KEYCODE_MACRO_4, e[1], e[2], e[3] != 0)
                    && GenieKeyPolicy.target(e[0]) == GenieKeyPolicy.Target.VOICE) voiceStarts++;
        }
        check(voiceStarts == 1, "Only the first uncanceled DOWN of scan 102 may start voice");
        for (int scan : new int[] {116, 142}) {
            check(GenieKeyPolicy.target(scan) == GenieKeyPolicy.Target.CLOCK,
                    "KT power must reach the standby clock: " + scan);
        }
        for (int scan : new int[] {582, 428, 0}) {
            check(GenieKeyPolicy.target(scan) == GenieKeyPolicy.Target.ANDROID_SETTINGS,
                    "Preserve Android Settings for scan " + scan);
        }
        String ir = "hix5hd2-ir";
        int menu = KeyEvent.KEYCODE_MENU;
        int green = KeyEvent.KEYCODE_PROG_GREEN;
        check(HomeRemotePolicy.shortcut(ir, menu, 139) == HomeRemotePolicy.HOME, "TV screen returns home");
        check(HomeRemotePolicy.shortcut(ir, green, 399) == HomeRemotePolicy.ANDROID_SETTINGS,
                "Three lines open Android Settings");
        for (String other : new String[] {null, "USB keyboard", "Bluetooth remote"}) {
            check(HomeRemotePolicy.shortcut(other, menu, 139) == HomeRemotePolicy.NONE, "Preserve keyboard MENU");
            check(HomeRemotePolicy.shortcut(other, green, 399) == HomeRemotePolicy.NONE, "Preserve other green keys");
        }
        check(HomeRemotePolicy.shortcut(ir, menu, 399) == HomeRemotePolicy.NONE, "Reject wrong menu scan");
        check(HomeRemotePolicy.shortcut(ir, green, 139) == HomeRemotePolicy.NONE, "Reject wrong green scan");
        check(HomeRemotePolicy.shortcut(ir, KeyEvent.KEYCODE_BACK, 174) == HomeRemotePolicy.NONE,
                "Leave X to the global key filter");

        int genie = KeyEvent.KEYCODE_MACRO_4;
        check(!GenieKeyPolicy.isShortcutPress(null), "Ignore missing global key");
        check(GenieKeyPolicy.isShortcutEvent(genie, KeyEvent.ACTION_DOWN, 0, false),
                "Initial KEYCODE_MACRO_4 ACTION_DOWN must trigger a shortcut");
        check(!GenieKeyPolicy.isShortcutEvent(genie, KeyEvent.ACTION_UP, 0, false),
                "KEYCODE_MACRO_4 ACTION_UP must not double-trigger a shortcut");
        check(!GenieKeyPolicy.isShortcutEvent(genie, KeyEvent.ACTION_DOWN, 1, false),
                "Held KEYCODE_MACRO_4 repeat must not repeat a shortcut");
        check(!GenieKeyPolicy.isShortcutEvent(genie, KeyEvent.ACTION_DOWN, 0, true),
                "Canceled KEYCODE_MACRO_4 must not trigger a shortcut");
        check(!GenieKeyPolicy.isShortcutEvent(KeyEvent.KEYCODE_VOLUME_UP, KeyEvent.ACTION_DOWN, 0, false),
                "Unrelated keyCode must not trigger a shortcut");

        // Brightness 10%..100% <-> PWM 26..255 mapping checks
        check(GenieCommandPolicy.brightnessPercentToPwm(10) == 26, "10% brightness must map to PWM 26");
        check(GenieCommandPolicy.brightnessPercentToPwm(100) == 255, "100% brightness must map to PWM 255");
        for (int pct = 10; pct <= 100; pct += 10) {
            int pwm = GenieCommandPolicy.brightnessPercentToPwm(pct);
            check(pwm >= 26 && pwm <= 255, "PWM out of 26..255 range: " + pwm);
            check(GenieCommandPolicy.brightnessPwmToPercent(pwm) == pct,
                    "Brightness round-trip mismatch at " + pct + "% (pwm=" + pwm + ")");
        }

        // Idle clock IPS pixel-shift bounds (±24dp horizontal, ±16dp vertical, shifting every minute)
        boolean sawMinX = false, sawMaxX = false, sawMinY = false, sawMaxY = false;
        int[] prevShift = GenieCommandPolicy.idlePixelShiftDp(0L);
        for (long m = 1; m <= 60; m++) {
            int[] curShift = GenieCommandPolicy.idlePixelShiftDp(m);
            check(curShift[0] >= -24 && curShift[0] <= 24, "Idle X shift out of ±24dp: " + curShift[0]);
            check(curShift[1] >= -16 && curShift[1] <= 16, "Idle Y shift out of ±16dp: " + curShift[1]);
            check(curShift[0] != prevShift[0] || curShift[1] != prevShift[1],
                    "Idle clock must shift position every minute");
            if (curShift[0] == -24) sawMinX = true;
            if (curShift[0] == 24) sawMaxX = true;
            if (curShift[1] == -16) sawMinY = true;
            if (curShift[1] == 16) sawMaxY = true;
            prevShift = curShift;
        }
        check(sawMinX && sawMaxX && sawMinY && sawMaxY, "Idle pixel shift must span full ±24dp × ±16dp envelope");

        check(GenieCommandPolicy.headerConnection(false, null) == HeaderConnection.UNCONFIGURED,
                "Missing panel configuration must have its own setup prompt");
        check(GenieCommandPolicy.headerConnection(true, null) == HeaderConnection.CONNECTING,
                "Waiting for the first response must not show an HA failure");
        HeaderConnection failed = GenieCommandPolicy.headerConnection(true, false);
        check(failed == HeaderConnection.FAILED && failed.compactMusic && failed.label.contains("HA 연동 실패"),
                "HA disconnect must reserve room for the failure badge and minimize music");
        HeaderConnection online = GenieCommandPolicy.headerConnection(true, true);
        check(online == HeaderConnection.ONLINE && !online.compactMusic && online.label.isEmpty(),
                "Live HA restores the full music slot even if a device integration fails");
        check("♪".equals(GenieCommandPolicy.playbackSymbol(true)), "Playing track status");
        check("Ⅱ".equals(GenieCommandPolicy.playbackSymbol(false)), "Paused track status");
        String longTitle = "달빛 아래 긴 노래 제목 (Acoustic Live Version, Remastered 2026) 🎵";
        check((longTitle + " · 가수").equals(GenieCommandPolicy.formatNowPlayingLabel(longTitle, "가수")),
                "Pass the entire title and artist through for the marquee");

        // Now-Playing metadata normalization, formatting & event-driven session priority checks
        check("밤양갱 · 비비".equals(GenieCommandPolicy.formatNowPlayingLabel("  밤양갱 \n ", " 비비\t")),
                "Title + artist must collapse whitespace and join with middot separator");
        check("Supernova".equals(GenieCommandPolicy.formatNowPlayingLabel("Supernova", null)),
                "Missing artist must format as title alone");
        check("Supernova".equals(GenieCommandPolicy.formatNowPlayingLabel("Supernova", "   ")),
                "Blank artist must format as title alone");
        check("IU".equals(GenieCommandPolicy.formatNowPlayingLabel("IU", "iu")),
                "Identical title and artist (case-insensitive) must not duplicate");
        check("".equals(GenieCommandPolicy.formatNowPlayingLabel(null, "비비")),
                "Null title must yield empty label so pill hides");
        check("".equals(GenieCommandPolicy.formatNowPlayingLabel("  \n\t ", "비비")),
                "Whitespace-only title must yield empty label so pill hides");

        check(GenieCommandPolicy.isMediaActivelyPlayingState(GenieCommandPolicy.PLAYBACK_STATE_PLAYING)
                && GenieCommandPolicy.isMediaActivelyPlayingState(GenieCommandPolicy.PLAYBACK_STATE_BUFFERING)
                && GenieCommandPolicy.isMediaActivelyPlayingState(GenieCommandPolicy.PLAYBACK_STATE_SKIPPING_TO_NEXT),
                "Playing, buffering, and skipping states must count as active playback");
        check(!GenieCommandPolicy.isMediaActivelyPlayingState(GenieCommandPolicy.PLAYBACK_STATE_PAUSED)
                && !GenieCommandPolicy.isMediaActivelyPlayingState(GenieCommandPolicy.PLAYBACK_STATE_STOPPED)
                && !GenieCommandPolicy.isMediaActivelyPlayingState(GenieCommandPolicy.PLAYBACK_STATE_NONE)
                && !GenieCommandPolicy.isMediaActivelyPlayingState(GenieCommandPolicy.PLAYBACK_STATE_ERROR),
                "Paused, stopped, none, and error states must not count as active playback");

        check(!GenieCommandPolicy.isMusicPackage("org.ct1105.homepanel.tv")
                && GenieCommandPolicy.scoreMediaSessionCandidate("org.ct1105.homepanel.tv", 2, "USB") > 0
                && GenieCommandPolicy.scoreMediaSessionCandidate("org.ct1105.homepanel.tv", 1, "USB") < 0,
                "The paused USB queue is resumable, but Home is never a launch target");
        int metrolistPlaying = GenieCommandPolicy.scoreMediaSessionCandidate(
                "com.metrolist.music", GenieCommandPolicy.PLAYBACK_STATE_PLAYING, "밤양갱 · 비비");
        int otherPlaying = GenieCommandPolicy.scoreMediaSessionCandidate(
                "org.smarttube.stable", GenieCommandPolicy.PLAYBACK_STATE_PLAYING, "Live Stream");
        int metrolistBuffering = GenieCommandPolicy.scoreMediaSessionCandidate(
                "com.metrolist.music", GenieCommandPolicy.PLAYBACK_STATE_BUFFERING, "밤양갱 · 비비");
        int metrolistPaused = GenieCommandPolicy.scoreMediaSessionCandidate(
                "com.metrolist.music", GenieCommandPolicy.PLAYBACK_STATE_PAUSED, "밤양갱 · 비비");
        check(metrolistPlaying > otherPlaying && metrolistBuffering > otherPlaying,
                "Playing/buffering Metrolist must take priority over other active sessions");
        check(metrolistPlaying > metrolistBuffering,
                "A playing track must beat another buffering music session regardless of list order");
        for (int state : new int[]{GenieCommandPolicy.PLAYBACK_STATE_PLAYING,
                GenieCommandPolicy.PLAYBACK_STATE_BUFFERING, GenieCommandPolicy.PLAYBACK_STATE_SKIPPING_TO_NEXT,
                GenieCommandPolicy.PLAYBACK_STATE_PAUSED}) {
            check(GenieCommandPolicy.scoreMediaSessionCandidate(tvMetrolist, state, "track")
                    > GenieCommandPolicy.scoreMediaSessionCandidate(originalMetrolist, state, "track"),
                    "Prefer the TV Metrolist controller when playback states match");
        }
        check(metrolistPlaying > GenieCommandPolicy.scoreMediaSessionCandidate(
                tvMetrolist, GenieCommandPolicy.PLAYBACK_STATE_BUFFERING, "track")
                && metrolistPlaying > GenieCommandPolicy.scoreMediaSessionCandidate(
                tvMetrolist, GenieCommandPolicy.PLAYBACK_STATE_PAUSED, "track"),
                "Keep controls on the playing original app while the TV build is inactive or buffering");
        check(GenieCommandPolicy.scoreMediaSessionCandidate(
                tvMetrolist, GenieCommandPolicy.PLAYBACK_STATE_STOPPED, "track") < 0,
                "A stopped TV session must not intercept media controls");
        for (String pkg : GenieCommandPolicy.TILE_PACKAGES[4]) {
            check(GenieCommandPolicy.scoreMediaSessionCandidate(
                    pkg, GenieCommandPolicy.PLAYBACK_STATE_PLAYING, longTitle) > otherPlaying,
                    "Every YouTube Music client must outrank active video");
        }
        check(otherPlaying > metrolistPaused,
                "Actively playing session must outrank paused Metrolist");
        check(metrolistPaused > 0,
                "Paused Metrolist with track metadata must remain visible for quick resume");
        check(GenieCommandPolicy.scoreMediaSessionCandidate(
                "org.smarttube.stable", GenieCommandPolicy.PLAYBACK_STATE_PAUSED, "Video") < 0,
                "Paused non-Metrolist video sessions must hide from Now-Playing pill");
        check(GenieCommandPolicy.scoreMediaSessionCandidate(
                "com.metrolist.music", GenieCommandPolicy.PLAYBACK_STATE_STOPPED, "밤양갱 · 비비") < 0,
                "Stopped Metrolist session must hide Now-Playing pill");
        check(GenieCommandPolicy.scoreMediaSessionCandidate(
                "com.metrolist.music", GenieCommandPolicy.PLAYBACK_STATE_ERROR, "밤양갱 · 비비") < 0,
                "Error Metrolist session must hide Now-Playing pill");
        check(GenieCommandPolicy.scoreMediaSessionCandidate(
                "com.metrolist.music", GenieCommandPolicy.PLAYBACK_STATE_PLAYING, "") < 0,
                "Empty track title must always hide Now-Playing pill");

        System.out.println(checks + " HomePanelTV URL, protocol, & VolumePolicy cases passed");
    }
}
