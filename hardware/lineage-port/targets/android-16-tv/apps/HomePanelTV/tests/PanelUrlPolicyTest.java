import java.util.Arrays;
import org.ct1105.homepanel.tv.GenieKeyPolicy;
import android.view.KeyEvent;
import org.ct1105.homepanel.tv.GenieCommandPolicy;
import org.ct1105.homepanel.tv.GenieCommandPolicy.ActionType;
import org.ct1105.homepanel.tv.GenieCommandPolicy.CoupangRoute;
import org.ct1105.homepanel.tv.GenieCommandPolicy.ParsedCommand;
import org.ct1105.homepanel.tv.PanelUrlPolicy;

public class PanelUrlPolicyTest {
    private static int checks;

    private static void check(boolean condition, String message) {
        checks++;
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) {
        org.ct1105.homepanel.tv.PanelApiClientTimeTest.run();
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

        // Verify exact header icon & media tile ordering (App Drawer removed; CHZZK & SOOP added)
        check(Arrays.equals(
                new String[]{"대기 화면", "홈설정", "설정"},
                GenieCommandPolicy.HEADER_LABELS), "Header icon order mismatch");
        check(Arrays.equals(
                new String[]{"유튜브", "넷플릭스", "라프텔", "쿠팡플레이", "유튜브 뮤직", "인터넷", "치지직", "SOOP"},
                GenieCommandPolicy.TILE_LABELS), "Media tile order mismatch");
        check(GenieCommandPolicy.TILE_DESKTOP_MODE[4] && !GenieCommandPolicy.TILE_DESKTOP_MODE[0],
                "YouTube Music desktop mode flag mismatch");

        // Verify "지니야" wake-word & command routing
        ParsedCommand wakeOnly = GenieCommandPolicy.parse("지니야!", true);
        check(wakeOnly.type == ActionType.WAKE_ONLY && wakeOnly.wakeWordMatched, "Wake-only failed");

        ParsedCommand ignoredAmbient = GenieCommandPolicy.parse("유튜브 틀어줘", true);
        check(ignoredAmbient.type == ActionType.IGNORED, "Ambient speech without wake word must be ignored in standby");

        ParsedCommand yt = GenieCommandPolicy.parse("지니야 유튜브 틀어줘", true);
        check(yt.type == ActionType.LAUNCH_TILE && yt.tileIndex == 0, "Wake + YouTube failed");

        ParsedCommand ytm = GenieCommandPolicy.parse("지니야, 유튜브 뮤직 틀어 줘!", true);
        check(ytm.type == ActionType.LAUNCH_TILE && ytm.tileIndex == 4, "Wake + YouTube Music must route to index 4");

        ParsedCommand nf = GenieCommandPolicy.parse("지니야 넷플릭스 켜줘", true);
        check(nf.type == ActionType.LAUNCH_TILE && nf.tileIndex == 1, "Wake + Netflix failed");

        ParsedCommand lf = GenieCommandPolicy.parse("지니야 라프텔 열어줘", true);
        check(lf.type == ActionType.LAUNCH_TILE && lf.tileIndex == 2, "Wake + Laftel failed");

        ParsedCommand cp = GenieCommandPolicy.parse("지니야 쿠팡플레이 실행해줘", true);
        check(cp.type == ActionType.LAUNCH_TILE && cp.tileIndex == 3, "Wake + Coupang Play failed");

        ParsedCommand web = GenieCommandPolicy.parse("지니야 인터넷 열어", true);
        check(web.type == ActionType.LAUNCH_TILE && web.tileIndex == 5, "Wake + Internet failed");

        ParsedCommand chzzk = GenieCommandPolicy.parse("지니야 치지직 틀어줘", true);
        check(chzzk.type == ActionType.LAUNCH_TILE && chzzk.tileIndex == 6, "Wake + CHZZK failed");

        ParsedCommand soop = GenieCommandPolicy.parse("지니야 SOOP 틀어줘", true);
        check(soop.type == ActionType.LAUNCH_TILE && soop.tileIndex == 7 && "SOOP".equals(soop.argument),
                "Wake + SOOP failed");

        ParsedCommand soopKo = GenieCommandPolicy.parse("지니야 숲 열어줘", true);
        check(soopKo.type == ActionType.LAUNCH_TILE && soopKo.tileIndex == 7, "Wake + 숲 alias failed");

        ParsedCommand afreeca = GenieCommandPolicy.parse("지니야 아프리카티비 틀어줘", true);
        check(afreeca.type == ActionType.LAUNCH_TILE && afreeca.tileIndex == 7, "Wake + AfreecaTV alias failed");

        ParsedCommand appDrawer = GenieCommandPolicy.parse("지니야 앱서랍 열어줘", true);
        check(appDrawer.type == ActionType.OPEN_APP_DRAWER, "Wake + App drawer failed");

        ParsedCommand idle = GenieCommandPolicy.parse("지니야 대기 화면", true);
        check(idle.type == ActionType.SHOW_IDLE, "Wake + Idle failed");

        ParsedCommand homeCfg = GenieCommandPolicy.parse("지니야 홈설정 열어줘", true);
        check(homeCfg.type == ActionType.OPEN_HOME_SETTINGS, "Wake + Home settings failed");

        ParsedCommand status = GenieCommandPolicy.parse("지니야 연결 상태 확인", true);
        check(status.type == ActionType.CHECK_STATUS, "Wake + Status check failed");

        ParsedCommand sysCfg = GenieCommandPolicy.parse("지니야 설정 열어줘", true);
        check(sysCfg.type == ActionType.OPEN_ANDROID_SETTINGS, "Wake + Android settings failed");

        ParsedCommand retHome = GenieCommandPolicy.parse("지니야 홈패널로 복귀", true);
        check(retHome.type == ActionType.RETURN_HOME_PANEL, "Wake + Return home failed");

        ParsedCommand search = GenieCommandPolicy.parse("지니야 오늘 서울 날씨 검색해줘", true);
        check(search.type == ActionType.WEB_SEARCH && "오늘 서울 날씨".equals(search.argument),
                "Wake + Web search query failed: " + search.argument);

        ParsedCommand manualDirect = GenieCommandPolicy.parse("넷플릭스", false);
        check(manualDirect.type == ActionType.LAUNCH_TILE && manualDirect.tileIndex == 1,
                "Manual mic button without wake prefix failed");

        // Phonetic homophone wake words ("진이야", "진희야") & Smart Home voice commands
        ParsedCommand homophoneYt = GenieCommandPolicy.parse("진이야 유튜브 틀어줘", true);
        check(homophoneYt.type == ActionType.LAUNCH_TILE && homophoneYt.tileIndex == 0,
                "Homophone wake word 진이야 failed");

        ParsedCommand acOn = GenieCommandPolicy.parse("지니야 거실 에어컨 켜줘", true);
        check(acOn.type == ActionType.RUN_SCENE && "scene.geosil_eeokeon_kyeogi".equals(acOn.argument),
                "Living AC on voice command failed");

        ParsedCommand acTemp = GenieCommandPolicy.parse("지니야 거실 에어컨 24도로 맞춰줘", true);
        check(acTemp.type == ActionType.SET_AIRCON_TEMP && "geosil:24".equals(acTemp.argument),
                "Living AC temp voice command failed: " + acTemp.argument);

        ParsedCommand bedAcOff = GenieCommandPolicy.parse("지니야 안방 에어컨 꺼줘", true);
        check(bedAcOff.type == ActionType.RUN_SCENE && "scene.anbang_eeokeon_ggeugi".equals(bedAcOff.argument),
                "Bedroom AC off voice command failed");

        ParsedCommand purifierOff = GenieCommandPolicy.parse("지니야 공기청정기 꺼줘", true);
        check(purifierOff.type == ActionType.CONTROL_PURIFIER && "turn_off".equals(purifierOff.argument),
                "Air purifier off voice command failed");

        ParsedCommand awayMode = GenieCommandPolicy.parse("지니야 외출 모드 실행해줘", true);
        check(awayMode.type == ActionType.RUN_ROUTINE && "away".equals(awayMode.argument),
                "Away routine voice command failed");

        ParsedCommand fanOn = GenieCommandPolicy.parse("지니야 선풍기 켜줘", true);
        check(fanOn.type == ActionType.CONTROL_FAN && "turn_on".equals(fanOn.argument),
                "Fan on voice command failed");

        ParsedCommand fanOsc = GenieCommandPolicy.parse("지니야 선풍기 회전 켜줘", true);
        check(fanOsc.type == ActionType.CONTROL_FAN && "oscillate".equals(fanOsc.argument),
                "Fan oscillate voice command failed");

        ParsedCommand fanOff = GenieCommandPolicy.parse("선풍기 꺼줘", false);
        check(fanOff.type == ActionType.CONTROL_FAN && "turn_off".equals(fanOff.argument),
                "Fan off voice command failed");

        // Startup volume memory & non-zero floor checks
        check("net.laftel.tvapp.gts".equals(GenieCommandPolicy.TILE_PACKAGES[2][0]),
                "Laftel Android TV package must be first priority");
        check("org.smarttube.stable".equals(GenieCommandPolicy.TILE_PACKAGES[0][0]),
                "YouTube must prefer SmartTube Android TV app");
        check("com.metrolist.music".equals(GenieCommandPolicy.TILE_PACKAGES[4][0]),
                "YouTube Music must prefer Metrolist app");
        check("org.ct1105.homebrowser.tv".equals(GenieCommandPolicy.TILE_PACKAGES[5][0]),
                "Internet tile must launch HomeBrowserTV app directly");
        check("com.navercorp.game.android.community".equals(GenieCommandPolicy.TILE_PACKAGES[6][0]),
                "CHZZK tile must launch official CHZZK Android TV package");
        check("kr.co.afreecatv.atv".equals(GenieCommandPolicy.TILE_PACKAGES[7][0]),
                "SOOP tile must prefer official SOOP Android TV package");
        check(Arrays.equals(new String[]{"com.coupang.mobile.play"}, GenieCommandPolicy.TILE_PACKAGES[3]),
                "Coupang must use the official app before the web fallback");
        check(Arrays.equals(new CoupangRoute[]{CoupangRoute.WEBSITE, CoupangRoute.PLAY_STORE},
                GenieCommandPolicy.coupangFallbackRoutes(false)), "Missing or untrusted app must offer official site and Play");
        check(Arrays.equals(new CoupangRoute[]{CoupangRoute.WEBSITE, CoupangRoute.PLAY_STORE, CoupangRoute.MOBILE},
                GenieCommandPolicy.coupangFallbackRoutes(true)), "Mobile-only install must retain the official TV store route");
        check("https://play.google.com/store/apps/details?id=com.coupang.mobile.play".equals(
                GenieCommandPolicy.COUPANG_PLAY_STORE_URL), "Play handoff must identify the publisher's package");
        check(GenieCommandPolicy.TILE_IMMERSIVE_WEB[3] && GenieCommandPolicy.TILE_DESKTOP_MODE[3],
                "Coupang Play web fallback must use desktop + immersive mode");
        check(org.ct1105.homepanel.tv.VolumePolicy.resolveSpeakerStartupVolume(13, 15, 25) == 13,
                "Use the last speaker level when the launcher missed a change");
        check(org.ct1105.homepanel.tv.VolumePolicy.resolveSpeakerStartupVolume(0, 11, 25) == 11,
                "Restore the remembered level after starting muted");
        check(org.ct1105.homepanel.tv.VolumePolicy.resolveSpeakerStartupVolume(-1, -1, 25) > 0,
                "Start above zero on a fresh install");
        check(org.ct1105.homepanel.tv.VolumePolicy.resolveStartupVolume(-1, 25) == 15,
                "Fresh boot volume should default to 15/25 (60%)");
        check(org.ct1105.homepanel.tv.VolumePolicy.resolveStartupVolume(0, 25) == 15,
                "Zero saved volume must never start at 0");
        check(org.ct1105.homepanel.tv.VolumePolicy.resolveStartupVolume(18, 25) == 18,
                "Saved non-zero volume 18 must be restored");
        check(org.ct1105.homepanel.tv.VolumePolicy.resolveStartupVolume(3, 25) == 3,
                "Saved low non-zero volume 3 must be restored");
        check(org.ct1105.homepanel.tv.VolumePolicy.resolveStartupVolume(99, 25) == 25,
                "Saved volume exceeding max must clamp to max");
        check(!org.ct1105.homepanel.tv.VolumePolicy.shouldPersistVolume(0, false),
                "Volume 0 must not overwrite remembered non-zero volume");
        check(!org.ct1105.homepanel.tv.VolumePolicy.shouldPersistVolume(14, true),
                "Muted state must not overwrite remembered non-zero volume");
        check(org.ct1105.homepanel.tv.VolumePolicy.shouldPersistVolume(14, false),
                "Unmuted positive volume must persist");

        int genie = KeyEvent.KEYCODE_MACRO_4;
        check(!GenieKeyPolicy.isVoicePress(genie, KeyEvent.ACTION_DOWN, 0, false, true), "Wake G is silent");
        check(!GenieKeyPolicy.isVoicePress(genie, KeyEvent.ACTION_UP, 0, false, true), "Wake release is silent");
        check(GenieKeyPolicy.isVoicePress(genie, KeyEvent.ACTION_DOWN, 0, false, false), "Immediate next G starts voice");
        check(GenieKeyPolicy.isVoicePress(genie, KeyEvent.ACTION_DOWN, 0, false, false), "Two awake presses remain independent");
        check(!GenieKeyPolicy.isVoicePress(genie, KeyEvent.ACTION_UP, 0, false, false), "Release cannot launch twice");
        check(!GenieKeyPolicy.isVoicePress(genie, KeyEvent.ACTION_DOWN, 1, false, false), "Held G is silent");
        check(!GenieKeyPolicy.isVoicePress(genie, KeyEvent.ACTION_DOWN, 0, true, false), "Canceled G is silent");
        check(!GenieKeyPolicy.isVoicePress(KeyEvent.KEYCODE_F12, KeyEvent.ACTION_DOWN, 0, false, false), "Ordinary F12 stays independent");

        // "지니야" standby retry pacing: HOME resumes before user 0 is unlocked and before a late voice service
        check(GenieCommandPolicy.wakeRetryDelayMs(600L, 0) == 600L && GenieCommandPolicy.wakeRetryDelayMs(8000L, 0) == 8000L,
                "A session that was listening keeps its usual re-arm delay");
        long[] wakeBackoff = {1000L, 2000L, 4000L, 8000L, 15000L, 15000L};
        for (int failed = 1; failed <= wakeBackoff.length; failed++) {
            check(GenieCommandPolicy.wakeRetryDelayMs(0L, failed) == wakeBackoff[failed - 1],
                    "Unexpected standby retry delay after " + failed + " failed starts");
        }
        check(GenieCommandPolicy.wakeRetryDelayMs(600L, 1) == 1000L && GenieCommandPolicy.wakeRetryDelayMs(600L, 9) == 15000L,
                "A recognizer that never got ready must not be retried at the 600ms listening pace");
        check(GenieCommandPolicy.wakeRetryDelayMs(8000L, 1) == 8000L && GenieCommandPolicy.wakeRetryDelayMs(8000L, 9) == 15000L,
                "Microphone errors keep at least their 8s delay");
        check(GenieCommandPolicy.wakeRetryDelayMs(0L, Integer.MAX_VALUE) == GenieCommandPolicy.WAKE_RETRY_MAX_MS,
                "Standby retry never gives up and never slows below one look per 15s");
        for (long usableAtMs : new long[]{0L, 2000L, 6000L, 20000L, 47000L, 600000L}) {
            long now = 450L; // first look after onResume
            int failed = 0;
            int looksInFirstMinute = 1;
            boolean spins = false;
            while (now < usableAtMs) {
                long delay = GenieCommandPolicy.wakeRetryDelayMs(0L, ++failed);
                spins |= delay < 1000L;
                now += delay;
                if (now <= 60000L) looksInFirstMinute++;
            }
            check(!spins && looksInFirstMinute <= 8, "Standby retry must not spin while the recognizer is unusable");
            check(now - usableAtMs <= GenieCommandPolicy.WAKE_RETRY_MAX_MS,
                    "Standby must arm within 15s of the recognizer becoming usable at " + usableAtMs + "ms");
        }
        // Background heavy media eviction policy for 1.9 GB RAM protection
        java.util.List<String> evictForLaftel = GenieCommandPolicy.backgroundMediaPackagesToEvict("net.laftel.tvapp.gts");
        check(!evictForLaftel.contains("net.laftel.tvapp.gts"), "Target Laftel package must never evict itself");
        check(evictForLaftel.contains("org.smarttube.stable")
                && evictForLaftel.contains("com.metrolist.music")
                && evictForLaftel.contains("org.ct1105.homebrowser.tv"),
                "Launching Laftel must evict competing background video/music/browser apps");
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
                "Washer live countdown must keep 15s cadence even on unchanged bodyDigest");
        check(GenieCommandPolicy.IDLE_SCREEN_BRIGHTNESS > 0.0f && GenieCommandPolicy.IDLE_SCREEN_BRIGHTNESS <= 0.15f,
                "Idle clock brightness must dim panel without turning display off");

        // GenieKeyPolicy GLOBAL_BUTTON Home recovery checks
        check(GenieKeyPolicy.isGlobalHomePress(null), "Absent KEY_EVENT extra must trigger Home recovery");
        check(GenieKeyPolicy.isGlobalHomeKeyEvent(genie, KeyEvent.ACTION_DOWN, 0, false),
                "Initial KEYCODE_MACRO_4 ACTION_DOWN must trigger Home recovery");
        check(!GenieKeyPolicy.isGlobalHomeKeyEvent(genie, KeyEvent.ACTION_UP, 0, false),
                "KEYCODE_MACRO_4 ACTION_UP must not double-trigger Home recovery");
        check(!GenieKeyPolicy.isGlobalHomeKeyEvent(genie, KeyEvent.ACTION_DOWN, 1, false),
                "Held KEYCODE_MACRO_4 repeat must not spam Home recovery");
        check(!GenieKeyPolicy.isGlobalHomeKeyEvent(genie, KeyEvent.ACTION_DOWN, 0, true),
                "Canceled KEYCODE_MACRO_4 must not trigger Home recovery");
        check(!GenieKeyPolicy.isGlobalHomeKeyEvent(KeyEvent.KEYCODE_VOLUME_UP, KeyEvent.ACTION_DOWN, 0, false),
                "Unrelated keyCode must not trigger Home recovery");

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

        System.out.println(checks + " HomePanelTV URL, Genie voice, & VolumePolicy cases passed");
    }
}
