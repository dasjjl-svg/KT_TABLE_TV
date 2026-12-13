package org.ct1105.homepanel.tv;

import java.net.URI;
import java.util.Locale;

public final class PanelUrlPolicy {
    private PanelUrlPolicy() {}

    public static String normalize(String value) {
        if (value == null || value.trim().isEmpty() || value.length() > 2048) return null;
        try {
            URI uri = new URI(value.trim());
            String scheme = uri.getScheme();
            String host = uri.getHost();
            if (scheme == null || host == null || uri.getRawUserInfo() != null) return null;
            scheme = scheme.toLowerCase(Locale.ROOT);
            if (!scheme.equals("https") && !scheme.equals("http")) return null;
            if (uri.getPort() < -1 || uri.getPort() == 0 || uri.getPort() > 65535) return null;
            if (scheme.equals("http") && !privateV4(host)) return null;
            return uri.toASCIIString();
        } catch (Exception ignored) {
            return null;
        }
    }

    /**
     * Normalizes interactive user input from the TV settings dialog:
     *   - Accepts explicit http:// (private IPv4) or https:// URLs via {@link #normalize(String)}.
     *   - Also accepts bare private IPv4[:port] (auto-prefixes http://) or bare domain[:port] (auto-prefixes https://).
     */
    public static String normalizeUserInput(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        if (trimmed.isEmpty() || trimmed.length() > 256) return null;
        for (int i = 0; i < trimmed.length(); i++) {
            char ch = trimmed.charAt(i);
            if (Character.isISOControl(ch) || Character.isWhitespace(ch)) return null;
        }
        if (trimmed.matches("(?i)^https?://.*")) {
            return normalize(trimmed);
        }
        if (trimmed.contains("://") || trimmed.startsWith("javascript:") || trimmed.startsWith("file:")
                || trimmed.startsWith("data:") || trimmed.startsWith("content:")) {
            return null;
        }
        int slash = trimmed.indexOf('/');
        String hostPort = slash < 0 ? trimmed : trimmed.substring(0, slash);
        int colon = hostPort.lastIndexOf(':');
        String candidateHost = colon > 0 ? hostPort.substring(0, colon) : hostPort;
        String prefix = privateV4(candidateHost) ? "http://" : "https://";
        return normalize(prefix + trimmed);
    }

    public static boolean isValidOptionalDeviceToken(String value) {
        if (value == null) return true;
        String trimmed = value.trim();
        if (trimmed.isEmpty()) return true;
        if (trimmed.length() < 16 || trimmed.length() > 256) return false;
        for (int i = 0; i < trimmed.length(); i++) {
            char ch = trimmed.charAt(i);
            boolean ok = (ch >= 'a' && ch <= 'z')
                    || (ch >= 'A' && ch <= 'Z')
                    || (ch >= '0' && ch <= '9')
                    || ch == '-' || ch == '_' || ch == '.' || ch == '~'
                    || ch == '+' || ch == '/' || ch == '=';
            if (!ok) return false;
        }
        return true;
    }

    private static boolean privateV4(String host) {
        String[] parts = host.split("\\.", -1);
        if (parts.length != 4) return false;
        int[] octets = new int[4];
        for (int i = 0; i < 4; i++) {
            if (!parts[i].matches("0|[1-9][0-9]{0,2}")) return false;
            octets[i] = Integer.parseInt(parts[i]);
            if (octets[i] > 255) return false;
        }
        return octets[0] == 10 || (octets[0] == 172 && octets[1] >= 16 && octets[1] <= 31)
                || (octets[0] == 192 && octets[1] == 168);
    }
}
