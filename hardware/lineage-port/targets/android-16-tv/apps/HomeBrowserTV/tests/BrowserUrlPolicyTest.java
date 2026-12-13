import org.ct1105.homebrowser.tv.BrowserUrlPolicy;

public final class BrowserUrlPolicyTest {
    private static int checks;
    private static void equal(String expected, String actual) {
        checks++;
        if (expected == null ? actual != null : !expected.equals(actual)) {
            throw new AssertionError("Expected " + expected + ", got " + actual);
        }
    }
    public static void main(String[] args) {
        equal("https://example.com", BrowserUrlPolicy.input(" example.com "));
        equal("https://example.com:8443/path?q=1#part", BrowserUrlPolicy.input("example.com:8443/path?q=1#part"));
        equal("https://example.com/path", BrowserUrlPolicy.input("//example.com/path"));
        equal("http://example.com", BrowserUrlPolicy.input("http://example.com"));
        equal("https://example.com", BrowserUrlPolicy.navigation("HTTPS://EXAMPLE.COM"));
        equal("https://[2001:db8::1]:8443/", BrowserUrlPolicy.input("[2001:db8::1]:8443/"));
        equal("https://xn--bcher-kva.example/", BrowserUrlPolicy.input("https://bücher.example/"));
        equal("https://example.com/%ED%95%9C%EA%B8%80", BrowserUrlPolicy.input("https://example.com/한글"));
        equal("https://www.google.com/search?q=hello+world", BrowserUrlPolicy.input("hello world"));
        equal("https://www.google.com/search?q=%ED%95%9C%EA%B8%80", BrowserUrlPolicy.input("한글"));
        for (String blocked : new String[]{"javascript:alert(1)", "file:///etc/passwd", "content://provider/file",
                "intent://example.com/#Intent;end", "data:text/html,hello", "blob:https://example.com/id",
                "tel:123", "javascript:123", "content:123", "file:123/path.example",
                "https://user:password@example.com/", "https://example.com@evil.example/",
                "https://example.com:0/", "https://example.com:65536/", "https://example.com:/",
                "https://example.com\\@evil.example/", "https://exa\nmple.com", "https://example.com\u0000/",
                "https://%65xample.com/", "https:///example.com", "https://", "http:example.com"}) {
            equal(null, BrowserUrlPolicy.navigation(blocked));
            equal(null, BrowserUrlPolicy.input(blocked));
        }
        equal(null, BrowserUrlPolicy.navigation("example.com"));
        equal(null, BrowserUrlPolicy.input(null));
        equal(null, BrowserUrlPolicy.input("  "));
        equal(null, BrowserUrlPolicy.input(new String(new char[4097]).replace('\0', 'a')));
        if (!BrowserUrlPolicy.isHttpsOrigin("https://music.youtube.com/")) {
            throw new AssertionError("Expected HTTPS origin allowed");
        }
        checks++;
        if (BrowserUrlPolicy.isHttpsOrigin("http://music.youtube.com/")
                || BrowserUrlPolicy.isHttpsOrigin("javascript:alert(1)")
                || BrowserUrlPolicy.isHttpsOrigin(null)) {
            throw new AssertionError("Expected non-HTTPS origin rejected");
        }
        checks++;
        String[] granted = BrowserUrlPolicy.filterWebPermissions(
                "https://www.netflix.com",
                new String[]{"android.webkit.resource.VIDEO_CAPTURE", BrowserUrlPolicy.PROTECTED_MEDIA_ID_RESOURCE});
        if (granted.length != 1 || !BrowserUrlPolicy.PROTECTED_MEDIA_ID_RESOURCE.equals(granted[0])) {
            throw new AssertionError("Expected only PROTECTED_MEDIA_ID granted on HTTPS");
        }
        checks++;
        if (BrowserUrlPolicy.filterWebPermissions(
                "http://www.netflix.com",
                new String[]{BrowserUrlPolicy.PROTECTED_MEDIA_ID_RESOURCE}).length != 0) {
            throw new AssertionError("Expected PROTECTED_MEDIA_ID denied on HTTP");
        }
        checks++;
        if (BrowserUrlPolicy.filterWebPermissions(
                "https://example.com",
                new String[]{"android.webkit.resource.AUDIO_CAPTURE", "android.webkit.resource.VIDEO_CAPTURE"}).length != 0) {
            throw new AssertionError("Expected audio/video capture denied");
        }
        checks++;
        String[] videoLinks = {"https://youtu.be/abcdefghijk?t=10", "https://m.youtube.com/watch?t=1&v=abcdefghijk",
                "https://www.youtube.com/shorts/abcdefghijk", "https://youtube.com/playlist?list=PL_test"};
        for (String link : videoLinks) {
            if (!BrowserUrlPolicy.isYouTubeVideoLink(link)) throw new AssertionError(link);
            checks++;
        }
        String[] webLinks = {"https://youtube.com/", "http://youtu.be/abcdefghijk", "https://youtube.com.evil.test/watch?v=abcdefghijk",
                "https://www.youtube.com:8443/watch?v=abcdefghijk", "https://youtube.com/watch?v=short",
                "https://youtu.be@evil.test/abcdefghijk", "https://www.youtube.com/redirect?q=elsewhere",
                "https://music.youtube.com/watch?v=abcdefghijk"};
        for (String link : webLinks) {
            if (BrowserUrlPolicy.isYouTubeVideoLink(link)) throw new AssertionError(link);
            checks++;
        }

        // OTT Web Player remote key policy checks
        if (BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_MEDIA_PLAY_PAUSE, 0, false, false, true)
                != BrowserUrlPolicy.OttMediaAction.TOGGLE_PLAY_PAUSE) {
            throw new AssertionError("Hardware Play/Pause must work even when input focused");
        }
        checks++;
        if (BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_MEDIA_FAST_FORWARD, 0, false, false, false)
                != BrowserUrlPolicy.OttMediaAction.SEEK_FORWARD_10
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_MEDIA_FAST_FORWARD, 4, false, false, false)
                != BrowserUrlPolicy.OttMediaAction.SEEK_FORWARD_30) {
            throw new AssertionError("Fast-forward must escalate from 10s to 30s on hold");
        }
        checks++;
        if (BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_4, 0, true, false, true)
                != BrowserUrlPolicy.OttMediaAction.NONE
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_8, 0, true, false, true)
                != BrowserUrlPolicy.OttMediaAction.NONE) {
            throw new AssertionError("Digit shortcuts must yield when editable input is focused");
        }
        checks++;
        if (BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_4, 0, true, false, false)
                != BrowserUrlPolicy.OttMediaAction.SEEK_BACK_10
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_5, 0, true, false, false)
                != BrowserUrlPolicy.OttMediaAction.TOGGLE_FULLSCREEN
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_6, 0, true, false, false)
                != BrowserUrlPolicy.OttMediaAction.SEEK_FORWARD_10
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_7, 0, true, false, false)
                != BrowserUrlPolicy.OttMediaAction.TOGGLE_CAPTIONS
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_8, 0, true, false, false)
                != BrowserUrlPolicy.OttMediaAction.SKIP_INTRO_OR_NEXT
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_PROG_YELLOW, 0, true, false, false)
                != BrowserUrlPolicy.OttMediaAction.SKIP_INTRO_OR_NEXT
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_9, 0, true, false, false)
                != BrowserUrlPolicy.OttMediaAction.SHOW_SHORTCUT_GUIDE) {
            throw new AssertionError("Immersive OTT number/yellow shortcuts mismatch");
        }
        checks++;
        if (BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_DPAD_LEFT, 0, false, true, false)
                != BrowserUrlPolicy.OttMediaAction.SEEK_BACK_10
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_DPAD_RIGHT, 3, false, true, false)
                != BrowserUrlPolicy.OttMediaAction.SEEK_FORWARD_30
                || BrowserUrlPolicy.resolveOttMediaAction(BrowserUrlPolicy.KEY_DPAD_CENTER, 0, false, true, false)
                != BrowserUrlPolicy.OttMediaAction.TOGGLE_PLAY_PAUSE) {
            throw new AssertionError("Fullscreen HTML5 video D-pad transport mismatch");
        }
        checks++;

        System.out.println("Browser URL policy: " + checks + " checks passed");
    }
}
