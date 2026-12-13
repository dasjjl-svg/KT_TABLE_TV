package org.ct1105.homebrowser.tv;

import java.net.IDN;
import java.net.URI;
import java.net.URLEncoder;
import java.util.Locale;

public final class BrowserUrlPolicy {
    public static final String PROTECTED_MEDIA_ID_RESOURCE = "android.webkit.resource.PROTECTED_MEDIA_ID";
    public static final String DESKTOP_USER_AGENT =
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";

    /* Android KeyEvent integer codes mirrored for pure-JVM unit testing */
    public static final int KEY_4 = 11;
    public static final int KEY_5 = 12;
    public static final int KEY_6 = 13;
    public static final int KEY_7 = 14;
    public static final int KEY_8 = 15;
    public static final int KEY_9 = 16;
    public static final int KEY_DPAD_LEFT = 21;
    public static final int KEY_DPAD_RIGHT = 22;
    public static final int KEY_DPAD_CENTER = 23;
    public static final int KEY_SPACE = 62;
    public static final int KEY_ENTER = 66;
    public static final int KEY_MEDIA_PLAY_PAUSE = 85;
    public static final int KEY_MEDIA_NEXT = 87;
    public static final int KEY_MEDIA_PREVIOUS = 88;
    public static final int KEY_MEDIA_REWIND = 89;
    public static final int KEY_MEDIA_FAST_FORWARD = 90;
    public static final int KEY_MEDIA_PLAY = 126;
    public static final int KEY_MEDIA_PAUSE = 127;
    public static final int KEY_NUMPAD_4 = 148;
    public static final int KEY_NUMPAD_5 = 149;
    public static final int KEY_NUMPAD_6 = 150;
    public static final int KEY_NUMPAD_7 = 151;
    public static final int KEY_NUMPAD_8 = 152;
    public static final int KEY_NUMPAD_9 = 153;
    public static final int KEY_NUMPAD_ENTER = 160;
    public static final int KEY_INFO = 165;
    public static final int KEY_CAPTIONS = 175;
    public static final int KEY_PROG_YELLOW = 185;
    public static final int KEY_MEDIA_SKIP_FORWARD = 272;
    public static final int KEY_MEDIA_SKIP_BACKWARD = 273;
    public static final int KEY_MEDIA_STEP_FORWARD = 274;
    public static final int KEY_MEDIA_STEP_BACKWARD = 275;

    public enum OttMediaAction {
        NONE,
        TOGGLE_PLAY_PAUSE,
        PLAY,
        PAUSE,
        SEEK_BACK_10,
        SEEK_BACK_30,
        SEEK_FORWARD_10,
        SEEK_FORWARD_30,
        TOGGLE_FULLSCREEN,
        SKIP_INTRO_OR_NEXT,
        TOGGLE_CAPTIONS,
        SHOW_SHORTCUT_GUIDE
    }

    public static OttMediaAction resolveOttMediaAction(
            int keyCode,
            int repeatCount,
            boolean immersiveMode,
            boolean fullscreenVideoActive,
            boolean editableInputFocused) {
        // 1. Dedicated hardware media keys always control playback
        if (keyCode == KEY_MEDIA_PLAY_PAUSE) {
            return repeatCount == 0 ? OttMediaAction.TOGGLE_PLAY_PAUSE : OttMediaAction.NONE;
        }
        if (keyCode == KEY_MEDIA_PLAY) {
            return repeatCount == 0 ? OttMediaAction.PLAY : OttMediaAction.NONE;
        }
        if (keyCode == KEY_MEDIA_PAUSE) {
            return repeatCount == 0 ? OttMediaAction.PAUSE : OttMediaAction.NONE;
        }
        if (keyCode == KEY_MEDIA_REWIND || keyCode == KEY_MEDIA_STEP_BACKWARD) {
            return repeatCount >= 3 ? OttMediaAction.SEEK_BACK_30 : OttMediaAction.SEEK_BACK_10;
        }
        if (keyCode == KEY_MEDIA_FAST_FORWARD || keyCode == KEY_MEDIA_STEP_FORWARD) {
            return repeatCount >= 3 ? OttMediaAction.SEEK_FORWARD_30 : OttMediaAction.SEEK_FORWARD_10;
        }
        if (keyCode == KEY_MEDIA_SKIP_BACKWARD || keyCode == KEY_MEDIA_PREVIOUS) {
            return OttMediaAction.SEEK_BACK_30;
        }
        if (keyCode == KEY_MEDIA_SKIP_FORWARD || keyCode == KEY_MEDIA_NEXT) {
            return repeatCount == 0 ? OttMediaAction.SKIP_INTRO_OR_NEXT : OttMediaAction.SEEK_FORWARD_30;
        }
        if (keyCode == KEY_CAPTIONS) {
            return repeatCount == 0 ? OttMediaAction.TOGGLE_CAPTIONS : OttMediaAction.NONE;
        }

        // 2. Never hijack typing keys while an <input>/<textarea>/contentEditable is focused
        if (editableInputFocused) {
            return OttMediaAction.NONE;
        }

        // 3. Inside HTML5 fullscreen video, D-pad Left/Right/OK control seek & play/pause directly
        if (fullscreenVideoActive) {
            if (keyCode == KEY_DPAD_LEFT) {
                return repeatCount >= 3 ? OttMediaAction.SEEK_BACK_30 : OttMediaAction.SEEK_BACK_10;
            }
            if (keyCode == KEY_DPAD_RIGHT) {
                return repeatCount >= 3 ? OttMediaAction.SEEK_FORWARD_30 : OttMediaAction.SEEK_FORWARD_10;
            }
            if (keyCode == KEY_DPAD_CENTER || keyCode == KEY_ENTER || keyCode == KEY_NUMPAD_ENTER) {
                return repeatCount == 0 ? OttMediaAction.TOGGLE_PLAY_PAUSE : OttMediaAction.NONE;
            }
        }

        // 4. OTT immersive mode (Coupang Play / Netflix) & fullscreen video remote shortcuts
        if (immersiveMode || fullscreenVideoActive) {
            if (keyCode == KEY_4 || keyCode == KEY_NUMPAD_4) {
                return repeatCount >= 3 ? OttMediaAction.SEEK_BACK_30 : OttMediaAction.SEEK_BACK_10;
            }
            if (keyCode == KEY_5 || keyCode == KEY_NUMPAD_5) {
                return repeatCount == 0 ? OttMediaAction.TOGGLE_FULLSCREEN : OttMediaAction.NONE;
            }
            if (keyCode == KEY_6 || keyCode == KEY_NUMPAD_6) {
                return repeatCount >= 3 ? OttMediaAction.SEEK_FORWARD_30 : OttMediaAction.SEEK_FORWARD_10;
            }
            if (keyCode == KEY_7 || keyCode == KEY_NUMPAD_7) {
                return repeatCount == 0 ? OttMediaAction.TOGGLE_CAPTIONS : OttMediaAction.NONE;
            }
            if (keyCode == KEY_8 || keyCode == KEY_NUMPAD_8 || keyCode == KEY_PROG_YELLOW) {
                return repeatCount == 0 ? OttMediaAction.SKIP_INTRO_OR_NEXT : OttMediaAction.NONE;
            }
            if (keyCode == KEY_9 || keyCode == KEY_NUMPAD_9 || keyCode == KEY_INFO) {
                return repeatCount == 0 ? OttMediaAction.SHOW_SHORTCUT_GUIDE : OttMediaAction.NONE;
            }
            if (keyCode == KEY_SPACE) {
                return repeatCount == 0 ? OttMediaAction.TOGGLE_PLAY_PAUSE : OttMediaAction.NONE;
            }
        }

        return OttMediaAction.NONE;
    }

    private BrowserUrlPolicy() {}

    public static boolean isHttpsOrigin(String value) {
        String normalized = navigation(value);
        return normalized != null && normalized.startsWith("https://");
    }

    public static String[] filterWebPermissions(String origin, String[] requested) {
        if (!isHttpsOrigin(origin) || requested == null) return new String[0];
        for (String item : requested) {
            if (PROTECTED_MEDIA_ID_RESOURCE.equals(item)) {
                return new String[]{PROTECTED_MEDIA_ID_RESOURCE};
            }
        }
        return new String[0];
    }

    private static boolean invalid(String value) {
        if (value == null || value.length() > 4096 || value.indexOf('\\') >= 0) return true;
        for (int i = 0; i < value.length(); i++) {
            if (Character.isISOControl(value.charAt(i))) return true;
        }
        return false;
    }

    public static String navigation(String value) {
        if (invalid(value)) return null;
        try {
            URI uri = new URI(value.trim());
            String scheme = uri.getScheme();
            if (scheme == null) return null;
            scheme = scheme.toLowerCase(Locale.ROOT);
            if (!scheme.equals("http") && !scheme.equals("https")) return null;
            String authority = uri.getRawAuthority();
            if (authority == null || authority.isEmpty() || authority.indexOf('@') >= 0
                    || authority.indexOf('%') >= 0 || uri.getRawUserInfo() != null) return null;
            String host;
            String port = "";
            if (authority.startsWith("[")) {
                int end = authority.indexOf(']');
                if (end < 0) return null;
                host = authority.substring(0, end + 1);
                port = authority.substring(end + 1);
            } else {
                int colon = authority.lastIndexOf(':');
                host = colon < 0 ? authority : authority.substring(0, colon);
                port = colon < 0 ? "" : authority.substring(colon);
                host = IDN.toASCII(host, IDN.USE_STD3_ASCII_RULES).toLowerCase(Locale.ROOT);
            }
            if (host.isEmpty()) return null;
            if (!port.isEmpty()) {
                if (!port.matches(":[0-9]{1,5}")) return null;
                int number = Integer.parseInt(port.substring(1));
                if (number < 1 || number > 65535) return null;
            }
            String result = scheme + "://" + host + port;
            if (uri.getRawPath() != null) result += uri.getRawPath();
            if (uri.getRawQuery() != null) result += "?" + uri.getRawQuery();
            if (uri.getRawFragment() != null) result += "#" + uri.getRawFragment();
            URI normalized = new URI(result);
            return normalized.getHost() == null ? null : normalized.toASCIIString();
        } catch (Exception ignored) {
            return null;
        }
    }

    public static boolean isYouTubeVideoLink(String value) {
        String url = navigation(value);
        if (url == null) return false;
        URI uri = URI.create(url);
        if (!"https".equals(uri.getScheme()) || (uri.getPort() >= 0 && uri.getPort() != 443)) return false;
        String host = uri.getHost();
        String path = uri.getRawPath();
        if ("youtu.be".equals(host)) return path.matches("/[A-Za-z0-9_-]{11}/?");
        if (!("youtube.com".equals(host) || "www.youtube.com".equals(host) || "m.youtube.com".equals(host))) {
            return false;
        }
        if (path.matches("/(?:shorts|live)/[A-Za-z0-9_-]{11}/?")) return true;
        String query = uri.getRawQuery();
        if (query == null) return false;
        for (String parameter : query.split("&")) {
            if ("/watch".equals(path) && parameter.matches("v=[A-Za-z0-9_-]{11}")) return true;
            if ("/playlist".equals(path) && parameter.matches("list=[A-Za-z0-9_-]+")) return true;
        }
        return false;
    }

    public static String input(String value) {
        if (invalid(value) || value.trim().isEmpty()) return null;
        String text = value.trim();
        if (text.startsWith("//")) return navigation("https:" + text);
        if (text.matches("(?i)^https?://.*")) return navigation(text);
        boolean hasSpace = text.matches("(?s).*\\s.*");
        boolean hostPort = text.matches("[^/?#\\s:]+:[0-9]{1,5}([/?#].*)?")
                && text.substring(0, text.indexOf(':')).indexOf('.') >= 0;
        if (!hasSpace && (hostPort || text.startsWith("["))) return navigation("https://" + text);
        if (text.matches("(?i)^[a-z][a-z0-9+.-]*:.*")) return null;
        if (!hasSpace && text.indexOf('.') >= 0) return navigation("https://" + text);
        try {
            return "https://www.google.com/search?q=" + URLEncoder.encode(text, "UTF-8");
        } catch (Exception ignored) {
            return null;
        }
    }
}
