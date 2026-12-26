package org.ct1105.homepanel.tv;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.Collections;
import java.util.Date;
import java.util.GregorianCalendar;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.GZIPInputStream;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Lightweight native HTTP client for the Genie Home Panel backend:
 *   - Supports CT1105 authenticated device-network panel (:4181 /api/device/session + /api/state)
 *   - Supports unauthenticated local dashboard (:4173 /api/dashboard)
 *   - Zero Chromium WebView overhead on the main launcher screen (< 1 MiB heap, < 0.1% CPU)
 */
public final class PanelApiClient {
    public static final String PROVISIONED_CONFIG_PATH = "/data/local/tmp/ct1105_panel_config.json";

    public static final class Config {
        public final String origin;
        public final String deviceToken;

        public Config(String origin, String deviceToken) {
            this.origin = origin;
            this.deviceToken = deviceToken == null ? "" : deviceToken.trim();
        }

        static boolean sameConnection(Config first, Config second) {
            return first == second || (first != null && second != null
                    && java.util.Objects.equals(first.origin, second.origin)
                    && first.deviceToken.equals(second.deviceToken));
        }
    }

    public static final class RoomSnapshot {
        public final String name;
        public final Double temperature;
        public final Double humidity;
        public final Integer co2;
        public final Integer pm10;
        public final Integer pm25;
        public final String dustConcern;

        RoomSnapshot(String name, Double temperature, Double humidity, Integer co2,
                     Integer pm10, Integer pm25, String dustConcern) {
            this.name = name;
            this.temperature = temperature;
            this.humidity = humidity;
            this.co2 = co2;
            this.pm10 = pm10;
            this.pm25 = pm25;
            this.dustConcern = dustConcern;
        }
    }

    public static final class SceneItem {
        public final String entityId;
        public final String name;
        public final String room;
        public final boolean available;

        SceneItem(String entityId, String name, String room, boolean available) {
            this.entityId = entityId;
            this.name = name;
            this.room = room;
            this.available = available;
        }
    }

    /** Read-only particle concentrations in µg/m³. Zero is a valid sensor value. */
    static final class LivingAir {
        static final LivingAir EMPTY = new LivingAir(null, null, null, false);
        final Integer pm25, pm10, pm1;
        final boolean running;

        private LivingAir(Integer pm25, Integer pm10, Integer pm1, boolean running) {
            this.pm25 = pm25 != null && pm25 >= 0 ? pm25 : null;
            this.pm10 = pm10 != null && pm10 >= 0 ? pm10 : null;
            this.pm1 = pm1 != null && pm1 >= 0 ? pm1 : null;
            this.running = running;
        }

        static LivingAir fromPurifier(String room, boolean available, String status, String state,
                                      Integer pm25, Integer pm10, Integer pm1) {
            if (!"거실".equals(room) || !available || !"loaded".equals(status)
                    || !("on".equals(state) || "off".equals(state))) return EMPTY;
            // The sensor can keep reporting while the fan is switched off.
            return new LivingAir(pm25, pm10, pm1, "on".equals(state));
        }
    }

    static LivingAir livingAir(PanelSnapshot snapshot) {
        return snapshot == null ? LivingAir.EMPTY : snapshot.air;
    }

    private static LivingAir livingAir(boolean connected, String error, RoomSnapshot living, LivingAir purifier) {
        if (!connected || (error != null && !error.isEmpty())) return LivingAir.EMPTY;
        // Rooms duplicate the appliance readings. Never fill a gap from a different source.
        if (purifier != null) return purifier;
        if (living == null || !"거실".equals(living.name)) return LivingAir.EMPTY;
        return new LivingAir(living.pm25, living.pm10, null, false);
    }

    public static final class WasherSnapshot {
        // Match the progressing states and timestamp contract in panel/server/washer.mjs.
        private static final Pattern END_TIME = Pattern.compile(
                "[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
                + "(?:[.][0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})");
        public final long remainingEndMs;

        WasherSnapshot(boolean available, String state, String remainingEndAt) {
            remainingEndMs = available && progressing(state) ? endMillis(remainingEndAt) : 0L;
        }

        private static boolean progressing(String state) {
            return "running".equals(state) || "rinsing".equals(state) || "spinning".equals(state)
                    || "drying".equals(state) || "cool_down".equals(state) || "detecting".equals(state)
                    || "steam_softening".equals(state) || "refreshing".equals(state);
        }

        private static long endMillis(String timestamp) {
            if (timestamp == null || !END_TIME.matcher(timestamp).matches()) return 0L;
            try {
                return Math.max(0L, parseInstantMillis(timestamp));
            } catch (IllegalArgumentException ignored) {
                return 0L;
            }
        }
    }

    public static final class FanSnapshot {
        public final String entityId;
        public final String name;
        public final String room;
        public final String state;
        public final boolean available;
        public final boolean controllable;
        public final Integer percentage;
        public final Boolean oscillating;
        public final boolean supportsOscillate;
        public final String presetMode;
        public final List<String> presetModes;
        public final String swingEntityId;
        public final String swingAngle;
        public final List<String> swingOptions;

        FanSnapshot(String entityId, String name, String room, String state,
                    boolean available, boolean controllable, Integer percentage,
                    Boolean oscillating, boolean supportsOscillate, String presetMode,
                    List<String> presetModes, String swingEntityId, String swingAngle,
                    List<String> swingOptions) {
            this.entityId = entityId;
            this.name = name;
            this.room = room;
            this.state = state;
            this.available = available;
            this.controllable = controllable;
            this.percentage = percentage;
            this.oscillating = oscillating;
            this.supportsOscillate = supportsOscillate;
            this.presetMode = presetMode;
            this.presetModes = presetModes;
            this.swingEntityId = swingEntityId;
            this.swingAngle = swingAngle;
            this.swingOptions = swingOptions;
        }
    }

    public static final class PanelSnapshot {
        public final boolean connected;
        public final String origin;
        public final String updatedAtKst;
        public final String csrfToken;
        public final String errorMessage;
        public final RoomSnapshot livingRoom;
        public final RoomSnapshot bedroom;
        public final String weatherLocation;
        public final Double weatherTempC;
        public final String weatherCondition;
        public final String weatherConditionCode;
        private final LivingAir air;
        public final WasherSnapshot washer;
        public final FanSnapshot fan;
        public final List<SceneItem> scenes;
        public final boolean hasLivingAcScenes;
        public final boolean hasBedroomAcScenes;
        /** SHA-256 (hex) of rendered UI fields (excluding updatedAt and unused JSON sections). */
        public final String uiDigest;

        PanelSnapshot(boolean connected, String origin, String updatedAtKst, String csrfToken,
                      String errorMessage, RoomSnapshot livingRoom, RoomSnapshot bedroom,
                      String weatherLocation, Double weatherTempC, String weatherCondition,
                      String weatherConditionCode,
                      LivingAir purifier, WasherSnapshot washer, FanSnapshot fan,
                      List<SceneItem> scenes, boolean hasLivingAcScenes, boolean hasBedroomAcScenes,
                      String uiDigest) {
            this.connected = connected;
            this.origin = origin;
            this.updatedAtKst = updatedAtKst;
            this.csrfToken = csrfToken;
            this.errorMessage = errorMessage;
            this.livingRoom = livingRoom;
            this.bedroom = bedroom;
            this.weatherLocation = weatherLocation;
            this.weatherTempC = weatherTempC;
            this.weatherCondition = weatherCondition;
            this.weatherConditionCode = weatherConditionCode;
            this.air = livingAir(connected, errorMessage, livingRoom, purifier);
            this.washer = washer;
            this.fan = fan;
            this.scenes = scenes == null ? Collections.emptyList() : scenes;
            this.hasLivingAcScenes = hasLivingAcScenes;
            this.hasBedroomAcScenes = hasBedroomAcScenes;
            this.uiDigest = uiDigest;
        }

        public String findAirconTempScene(boolean bedroom, int degree) {
            String roomKo = bedroom ? "안방" : "거실";
            String roomSlug = bedroom ? "anbang" : "geosil";
            String degStr = String.valueOf(degree);
            for (SceneItem s : scenes) {
                if (!s.available) continue;
                String idLow = s.entityId.toLowerCase(Locale.ROOT);
                String nameCompact = s.name == null ? "" : s.name.replaceAll("\\s+", "");
                boolean matchRoom = idLow.contains(roomSlug) || nameCompact.contains(roomKo) || roomKo.equals(s.room);
                boolean matchDeg = idLow.contains("_" + degStr + "do") || idLow.endsWith("_" + degStr)
                        || nameCompact.contains(degStr + "도") || nameCompact.contains(degStr + "°");
                if (matchRoom && matchDeg) {
                    return s.entityId;
                }
            }
            return null;
        }

        public String findFanOscillateScene(boolean turnOn) {
            String fallbackToggle = null;
            for (SceneItem s : scenes) {
                if (!s.available) continue;
                String idLow = s.entityId.toLowerCase(Locale.ROOT);
                String nameCompact = s.name == null ? "" : s.name.replaceAll("\\s+", "");
                if (!idLow.contains("seonpunggi") && !nameCompact.contains("선풍기")) continue;
                if (!idLow.contains("hoejeon") && !idLow.contains("swing") && !idLow.contains("oscillat")
                        && !nameCompact.contains("회전")) continue;
                boolean isOff = idLow.contains("ggeugi") || idLow.contains("off") || nameCompact.contains("끄기") || nameCompact.contains("정지");
                boolean isOn = idLow.contains("kyeogi") || idLow.contains("on") || nameCompact.contains("켜기");
                if (turnOn && isOn) return s.entityId;
                if (!turnOn && isOff) return s.entityId;
                if (!isOn && !isOff) fallbackToggle = s.entityId;
            }
            return fallbackToggle;
        }
    }

    private static final long PROVISIONED_CACHE_TTL_NS = 60_000_000_000L;
    private static final Object PROVISIONED_LOCK = new Object();
    private static Config cachedProvisionedConfig;
    private static boolean provisionedConfigLoaded;
    private static long provisionedCheckedAtNs;
    private static long provisionedLastModified = -1L;

    private volatile String cachedOrigin;
    private volatile String cachedCookiePair;
    private volatile String cachedCsrf;
    private volatile String cachedEtag;
    private volatile String cachedSnapshotPath;
    private volatile PanelSnapshot cachedSnapshot;

    public static void invalidateProvisionedConfigCache() {
        synchronized (PROVISIONED_LOCK) {
            provisionedConfigLoaded = false;
            cachedProvisionedConfig = null;
            provisionedLastModified = -1L;
        }
    }

    public static Config loadProvisionedConfig() {
        synchronized (PROVISIONED_LOCK) {
            long nowNs = System.nanoTime();
            if (provisionedConfigLoaded && (nowNs - provisionedCheckedAtNs) >= 0L
                    && (nowNs - provisionedCheckedAtNs) < PROVISIONED_CACHE_TTL_NS) {
                return cachedProvisionedConfig;
            }
            File f = new File(PROVISIONED_CONFIG_PATH);
            long lm = f.lastModified();
            if (provisionedConfigLoaded && lm == provisionedLastModified) {
                provisionedCheckedAtNs = nowNs;
                return cachedProvisionedConfig;
            }
            Config parsed = null;
            if (lm > 0L && f.isFile() && f.canRead()) {
                long len = f.length();
                if (len > 0L && len <= 8192L) {
                    try (FileInputStream in = new FileInputStream(f)) {
                        byte[] buf = readLimited(in, 8192);
                        JSONObject obj = new JSONObject(new String(buf, StandardCharsets.UTF_8));
                        String rawOrigin = PanelUrlPolicy.normalize(obj.optString("origin", ""));
                        if (rawOrigin != null) {
                            String baseOrigin = stripTrailingSlash(rawOrigin);
                            String token = obj.optString("deviceToken", obj.optString("token", "")).trim();
                            parsed = new Config(baseOrigin, token);
                        }
                    } catch (Exception ignored) {
                    }
                }
            }
            cachedProvisionedConfig = parsed;
            provisionedLastModified = lm;
            provisionedCheckedAtNs = nowNs;
            provisionedConfigLoaded = true;
            return parsed;
        }
    }

    public static String stripTrailingSlash(String url) {
        if (url == null) return null;
        try {
            URI u = new URI(url);
            int port = u.getPort();
            return u.getScheme() + "://" + u.getHost() + (port > 0 ? (":" + port) : "");
        } catch (Exception e) {
            return url.endsWith("/") ? url.substring(0, url.length() - 1) : url;
        }
    }

    public synchronized void clearSession() {
        cachedOrigin = null;
        cachedCookiePair = null;
        cachedCsrf = null;
        cachedEtag = null;
        cachedSnapshotPath = null;
        cachedSnapshot = null;
    }

    void seedSnapshotCacheForTest(PanelSnapshot snapshot, String steadyPath, String etag) {
        cachedSnapshot = snapshot;
        cachedSnapshotPath = steadyPath;
        cachedEtag = etag;
    }

    String cachedEtagForTest() {
        return cachedEtag;
    }

    private synchronized void authenticateDeviceSession(Config cfg) throws Exception {
        String base = stripTrailingSlash(cfg.origin);
        HttpURLConnection conn = (HttpURLConnection) new URL(base + "/api/device/session")
                .openConnection(Proxy.NO_PROXY);
        boolean completed = false;
        try {
            conn.setConnectTimeout(4500);
            conn.setReadTimeout(4500);
            conn.setInstanceFollowRedirects(false);
            conn.setRequestMethod("POST");
            conn.setRequestProperty("Authorization", "Bearer " + cfg.deviceToken);
            conn.setRequestProperty("Origin", base);
            conn.setRequestProperty("Content-Type", "application/json");
            conn.setRequestProperty("Accept", "application/json");
            conn.setRequestProperty("Accept-Encoding", "gzip");
            conn.setDoOutput(true);
            byte[] emptyJson = new byte[]{'{', '}'};
            conn.setFixedLengthStreamingMode(emptyJson.length);
            try (OutputStream out = conn.getOutputStream()) {
                out.write(emptyJson);
            }
            int code = conn.getResponseCode();
            if (code != HttpURLConnection.HTTP_OK) {
                throw new IllegalStateException("세션 인증 응답 코드: " + code);
            }
            byte[] body = decodeResponseBytes(conn.getInputStream(), conn.getContentEncoding(), 4096);
            JSONObject okObj = new JSONObject(new String(body, StandardCharsets.UTF_8));
            if (!okObj.optBoolean("ok", false)) {
                throw new IllegalStateException("세션 인증 실패");
            }
            String pair = null;
            for (Map.Entry<String, List<String>> h : conn.getHeaderFields().entrySet()) {
                if (h.getKey() == null || !"set-cookie".equalsIgnoreCase(h.getKey())) continue;
                for (String v : h.getValue()) {
                    if (v == null || v.indexOf('\r') >= 0 || v.indexOf('\n') >= 0) continue;
                    String first = v.split(";")[0].trim();
                    if (first.matches("genie_legacy=[0-9a-f]{64}")) {
                        pair = first;
                        break;
                    }
                }
            }
            if (pair == null) throw new IllegalStateException("세션 쿠키 누락");
            cachedOrigin = base;
            cachedCookiePair = pair;
            cachedEtag = null;
            completed = true;
        } finally {
            if (completed) drainQuietly(conn);
            else conn.disconnect();
        }
    }

    public PanelSnapshot fetchSnapshot(Config cfg) {
        return fetchSnapshot(cfg, false);
    }

    static String buildSnapshotApiPath(boolean useDeviceAuth, boolean fresh) {
        String basePath = useDeviceAuth ? "/api/state" : "/api/dashboard";
        return basePath + (fresh ? "?compact=1&fresh=1" : "?compact=1");
    }

    static boolean shouldRetryGetAuth(int httpCode, boolean useDeviceAuth, int attempt) {
        return (httpCode == 401 || httpCode == 403) && useDeviceAuth && attempt == 0;
    }

    static boolean shouldRetryPostAuthOrCsrf(int httpCode, int attempt) {
        return (httpCode == 401 || httpCode == 403) && attempt == 0;
    }

    public PanelSnapshot fetchSnapshot(Config cfg, boolean fresh) {
        if (cfg == null || cfg.origin == null) {
            return new PanelSnapshot(false, null, null, null, "패널 주소 미설정",
                    null, null, null, null, null, null, null, null, null, null, false, false, null);
        }
        String base = stripTrailingSlash(cfg.origin);
        boolean useDeviceAuth = !cfg.deviceToken.isEmpty();
        try {
            if (useDeviceAuth && (!base.equals(cachedOrigin) || cachedCookiePair == null)) {
                authenticateDeviceSession(cfg);
            }
            return fetchSnapshotWithRetry(cfg, base, useDeviceAuth, fresh);
        } catch (Exception err) {
            return new PanelSnapshot(false, base, null, null,
                    err.getMessage() == null ? "연결 확인 필요" : err.getMessage(),
                    null, null, null, null, null, null, null, null, null, null, false, false, null);
        }
    }

    private PanelSnapshot fetchSnapshotWithRetry(Config cfg, String base, boolean useDeviceAuth, boolean fresh)
            throws Exception {
        String apiPath = buildSnapshotApiPath(useDeviceAuth, fresh);
        String steadyPath = buildSnapshotApiPath(useDeviceAuth, false);
        for (int attempt = 0; attempt < 2; attempt++) {
            HttpURLConnection conn = (HttpURLConnection) new URL(base + apiPath)
                    .openConnection(Proxy.NO_PROXY);
            boolean completed = false;
            try {
                conn.setConnectTimeout(4500);
                conn.setReadTimeout(6000);
                conn.setInstanceFollowRedirects(false);
                conn.setRequestMethod("GET");
                conn.setRequestProperty("Accept", "application/json");
                conn.setRequestProperty("Accept-Encoding", "gzip");
                if (useDeviceAuth && cachedCookiePair != null) {
                    conn.setRequestProperty("Cookie", cachedCookiePair);
                }
                PanelSnapshot prevSnap = cachedSnapshot;
                String prevEtag = cachedEtag;
                if (!fresh && prevEtag != null && !prevEtag.isEmpty()
                        && prevSnap != null && base.equals(prevSnap.origin)
                        && steadyPath.equals(cachedSnapshotPath)) {
                    conn.setRequestProperty("If-None-Match", prevEtag);
                }
                int code = conn.getResponseCode();
                if (shouldRetryGetAuth(code, useDeviceAuth, attempt)) {
                    completed = true;
                    authenticateDeviceSession(cfg);
                    continue;
                }
                if (!fresh && code == HttpURLConnection.HTTP_NOT_MODIFIED && prevSnap != null) {
                    String etag = conn.getHeaderField("ETag");
                    if (etag != null && !etag.trim().isEmpty()) {
                        cachedEtag = etag.trim();
                    }
                    completed = true;
                    return prevSnap;
                }
                if (code != HttpURLConnection.HTTP_OK) {
                    throw new IllegalStateException("HTTP " + code);
                }
                byte[] body = decodeResponseBytes(conn.getInputStream(), conn.getContentEncoding(), 262144);
                JSONObject json = new JSONObject(new String(body, StandardCharsets.UTF_8));
                PanelSnapshot parsed = parseSnapshot(base, json);
                String etag = conn.getHeaderField("ETag");
                cachedSnapshot = parsed;
                cachedSnapshotPath = steadyPath;
                cachedEtag = (etag != null && !etag.trim().isEmpty()) ? etag.trim() : null;
                completed = true;
                return parsed;
            } finally {
                if (completed) drainQuietly(conn);
                else conn.disconnect();
            }
        }
        throw new IllegalStateException("인증 만료");
    }

    public static final class ActionResult {
        public final boolean ok;
        public final String message;

        public ActionResult(boolean ok, String message) {
            this.ok = ok;
            this.message = message;
        }
    }

    public String postAction(Config cfg, String apiPath, JSONObject payload) {
        return postActionResult(cfg, apiPath, payload).message;
    }

    public ActionResult postActionResult(Config cfg, String apiPath, JSONObject payload) {
        if (cfg == null || cfg.origin == null) {
            return new ActionResult(false, "패널 주소가 설정되지 않았어요.");
        }
        String base = stripTrailingSlash(cfg.origin);
        boolean useDeviceAuth = !cfg.deviceToken.isEmpty();
        try {
            if (useDeviceAuth && (!base.equals(cachedOrigin) || cachedCookiePair == null)) {
                authenticateDeviceSession(cfg);
            }
            if (cachedCsrf == null || cachedCsrf.isEmpty()) {
                fetchSnapshot(cfg);
            }
            byte[] bodyBytes = payload.toString().getBytes(StandardCharsets.UTF_8);
            for (int attempt = 0; attempt < 2; attempt++) {
                HttpURLConnection conn = (HttpURLConnection) new URL(base + apiPath)
                        .openConnection(Proxy.NO_PROXY);
                boolean completed = false;
                try {
                    conn.setConnectTimeout(5000);
                    conn.setReadTimeout(20000);
                    conn.setInstanceFollowRedirects(false);
                    conn.setRequestMethod("POST");
                    conn.setRequestProperty("Origin", base);
                    conn.setRequestProperty("Content-Type", "application/json");
                    conn.setRequestProperty("Accept", "application/json");
                    conn.setRequestProperty("Accept-Encoding", "gzip");
                    if (useDeviceAuth && cachedCookiePair != null) {
                        conn.setRequestProperty("Cookie", cachedCookiePair);
                    }
                    if (cachedCsrf != null && !cachedCsrf.isEmpty()) {
                        conn.setRequestProperty("X-CSRF-Token", cachedCsrf);
                    }
                    conn.setDoOutput(true);
                    conn.setFixedLengthStreamingMode(bodyBytes.length);
                    try (OutputStream out = conn.getOutputStream()) {
                        out.write(bodyBytes);
                    }
                    int code = conn.getResponseCode();
                    // 401/403 occurs strictly before upstream actuation; refresh session & X-CSRF-Token once.
                    if (shouldRetryPostAuthOrCsrf(code, attempt)) {
                        completed = true;
                        if (useDeviceAuth) {
                            authenticateDeviceSession(cfg);
                        }
                        cachedCsrf = null;
                        cachedEtag = null;
                        fetchSnapshot(cfg, false);
                        continue;
                    }
                    InputStream stream = (code >= 200 && code < 400) ? conn.getInputStream() : conn.getErrorStream();
                    String respStr = stream == null
                            ? "{}"
                            : new String(decodeResponseBytes(stream, conn.getContentEncoding(), 16384),
                                    StandardCharsets.UTF_8);
                    JSONObject resp = new JSONObject(respStr);
                    completed = true;
                    if (code >= 200 && code < 300 && resp.optBoolean("ok", true)) {
                        cachedEtag = null;
                        String msg = resp.optString("message", "").trim();
                        return new ActionResult(true, msg.isEmpty() ? "실행 요청을 보냈어요." : msg);
                    }
                    String err = resp.optString("error", "").trim();
                    return new ActionResult(false,
                            err.isEmpty() ? ("요청을 처리하지 못했어요 (HTTP " + code + ")") : err);
                } finally {
                    if (completed) drainQuietly(conn);
                    else conn.disconnect();
                }
            }
            return new ActionResult(false, "세션 인증을 갱신하지 못했어요.");
        } catch (Exception e) {
            return new ActionResult(false, "명령 전송 실패 · 홈패널 연결을 확인해 주세요.");
        }
    }

    PanelSnapshot parseSnapshot(String base, JSONObject d) {
        boolean connected = d.optBoolean("connected", false) && "live".equals(d.optString("mode", ""));
        String csrf = d.optString("csrfToken", "");
        if (!csrf.isEmpty()) cachedCsrf = csrf;

        String updatedKst = formatKstTime(d.optString("updatedAt", ""));
        String err = d.isNull("error") ? null : d.optString("error", null);

        RoomSnapshot living = null;
        RoomSnapshot bedroom = null;
        JSONArray rooms = d.optJSONArray("rooms");
        if (rooms != null) {
            for (int i = 0; i < rooms.length(); i++) {
                JSONObject r = rooms.optJSONObject(i);
                if (r == null) continue;
                String name = r.optString("name", "");
                Double temp = optDoubleObj(r, "temperature");
                Double hum = optDoubleObj(r, "humidity");
                Integer co2 = optIntObj(r, "co2");
                Integer pm10 = particleReading(r.optDouble("pm10", Double.NaN));
                Integer pm25 = particleReading(r.optDouble("pm25", Double.NaN));
                String concern = r.isNull("pm25Concern")
                        ? (r.isNull("pm10Concern") ? null : r.optString("pm10Concern", null))
                        : r.optString("pm25Concern", null);
                RoomSnapshot snap = new RoomSnapshot(name, temp, hum, co2, pm10, pm25, concern);
                if ("거실".equals(name)) living = snap;
                else if ("안방".equals(name)) bedroom = snap;
            }
        }

        String wLoc = null;
        Double wTemp = null;
        String wCond = null;
        String wCode = null;
        JSONObject w = d.optJSONObject("weather");
        boolean reachable = !d.has("serverReachable") || Boolean.TRUE.equals(d.opt("serverReachable"));
        if (connected && reachable && (err == null || err.isEmpty())
                && w != null && w.optBoolean("available", false)) {
            wLoc = w.isNull("name") ? "" : w.optString("name", "");
            wCode = firstNonEmpty(w.optString("conditionCode", ""), w.optString("code", ""), w.optString("state", ""));
            wCond = compactWeatherCondition(w.isNull("condition") ? "" : w.optString("condition", ""), wCode);
            Double rawWTemp = optDoubleObj(w, "temperatureC");
            wTemp = rawWTemp != null ? normalizeZero(rawWTemp) : null;
        }

        // /api/dashboard can still carry cached device data when HA is unreachable.
        LivingAir purifier = reachable ? parsePurifier(d) : LivingAir.EMPTY;
        WasherSnapshot washer = connected && reachable && (err == null || err.isEmpty())
                ? parseWasher(d) : null;
        FanSnapshot fan = parseFan(d);

        List<SceneItem> sceneList = new ArrayList<>();
        boolean livingScenes = false;
        boolean bedroomScenes = false;
        JSONArray scenes = d.optJSONArray("scenes");
        if (scenes != null) {
            for (int i = 0; i < scenes.length(); i++) {
                JSONObject s = scenes.optJSONObject(i);
                if (s == null) continue;
                String id = s.optString("entityId", "");
                boolean avail = s.optBoolean("available", false);
                sceneList.add(new SceneItem(id, s.optString("name", ""), s.optString("room", ""), avail));
                if (avail) {
                    if (id.contains("geosil_eeokeon")) livingScenes = true;
                    if (id.contains("anbang_eeokeon")) bedroomScenes = true;
                }
            }
        }

        String uiDigest = semanticUiDigest(connected, base, err,
                living, bedroom, wLoc, wTemp, wCond, wCode,
                purifier, washer, fan, sceneList);
        return new PanelSnapshot(connected, base, updatedKst, csrf, err,
                living, bedroom, wLoc, wTemp, wCond, wCode,
                purifier, washer, fan, sceneList, livingScenes, bedroomScenes, uiDigest);
    }

    static Integer particleReading(double value) {
        return isFinite(value) && value >= 0 && value <= Integer.MAX_VALUE ? (int) Math.round(value) : null;
    }

    private static LivingAir parsePurifier(JSONObject dashboard) {
        // Authenticated /api/state uses airPurifiers, /api/dashboard uses devices.
        JSONArray items = dashboard.optJSONArray("airPurifiers");
        boolean devices = items == null || items.length() == 0;
        if (devices) items = dashboard.optJSONArray("devices");
        if (items == null) return null;
        boolean found = false;
        for (int i = 0; i < items.length(); i++) {
            JSONObject p = items.optJSONObject(i);
            if (p == null || (devices && !"air_purifier".equals(p.optString("kind")))) continue;
            found = true;
            if (!"거실".equals(p.optString("room"))) continue;
            // The backend has already ordered the sources by availability and priority.
            return LivingAir.fromPurifier(p.optString("room"), Boolean.TRUE.equals(p.opt("available")),
                    p.optString("integrationStatus", "loaded"), p.optString("state"),
                    particleReading(p.optDouble("pm25", Double.NaN)),
                    particleReading(p.optDouble("pm10", Double.NaN)),
                    particleReading(p.optDouble("pm1", Double.NaN)));
        }
        return found ? LivingAir.EMPTY : null;
    }

    private static WasherSnapshot parseWasher(JSONObject d) {
        JSONArray arr = d.optJSONArray("washers");
        JSONObject w = (arr != null && arr.length() > 0) ? arr.optJSONObject(0) : null;
        if (w == null) {
            JSONArray devs = d.optJSONArray("devices");
            if (devs != null) {
                for (int i = 0; i < devs.length(); i++) {
                    JSONObject cand = devs.optJSONObject(i);
                    if (cand != null && "washer".equals(cand.optString("kind", ""))) {
                        w = cand;
                        break;
                    }
                }
            }
        }
        if (w == null) return null;
        return new WasherSnapshot(Boolean.TRUE.equals(w.opt("available")),
                w.optString("state", ""), w.optString("remainingEndAt", null));
    }

    private static FanSnapshot parseFan(JSONObject d) {
        JSONArray arr = d.optJSONArray("fans");
        JSONObject f = (arr != null && arr.length() > 0) ? arr.optJSONObject(0) : null;
        if (f == null) {
            JSONArray devs = d.optJSONArray("devices");
            if (devs != null) {
                for (int i = 0; i < devs.length(); i++) {
                    JSONObject cand = devs.optJSONObject(i);
                    if (cand != null && "fan".equals(cand.optString("kind", ""))) {
                        f = cand;
                        break;
                    }
                }
            }
        }
        if (f == null) return null;
        List<String> modes = new ArrayList<>();
        JSONArray pmArr = f.optJSONArray("presetModes");
        if (pmArr != null) {
            for (int i = 0; i < pmArr.length(); i++) {
                String m = pmArr.optString(i, "");
                if (!m.isEmpty()) modes.add(m);
            }
        }
        List<String> swingOpts = new ArrayList<>();
        JSONArray swArr = f.optJSONArray("swingOptions");
        if (swArr != null) {
            for (int i = 0; i < swArr.length(); i++) {
                String o = swArr.optString(i, "");
                if (!o.isEmpty()) swingOpts.add(o);
            }
        }
        Boolean osc = f.isNull("oscillating") || !f.has("oscillating") ? null : f.optBoolean("oscillating");
        return new FanSnapshot(
                f.optString("entityId", "fan.seonpunggi"),
                f.optString("name", "선풍기"),
                f.optString("room", ""),
                f.optString("state", "unavailable"),
                f.optBoolean("available", false),
                f.optBoolean("controllable", false),
                optIntObj(f, "percentage"),
                osc,
                f.optBoolean("supportsOscillate", false),
                f.isNull("presetMode") ? null : f.optString("presetMode", null),
                modes,
                f.isNull("swingEntityId") ? null : f.optString("swingEntityId", null),
                f.isNull("swingAngle") ? null : f.optString("swingAngle", null),
                swingOpts);
    }

    /** Recompute from the absolute deadline even if the panel's response is unchanged. */
    public static String washerTimeLeft(WasherSnapshot w, long nowMs) {
        if (w == null || nowMs < 0 || w.remainingEndMs <= nowMs) return null;
        long minutes = (w.remainingEndMs - nowMs - 1) / 60_000L + 1;
        if (minutes < 60) return minutes + "분";
        return minutes / 60 + "시간" + (minutes % 60 == 0 ? "" : " " + minutes % 60 + "분");
    }

    public static String dustConcernKorean(String concern) {
        if (concern == null) return "";
        switch (concern) {
            case "good": return "좋음";
            case "moderate": return "보통";
            case "slightly_unhealthy":
            case "unhealthy": return "나쁨";
            case "very_unhealthy":
            case "hazardous": return "매우 나쁨";
            default: return "";
        }
    }

    public static double normalizeZero(double value) {
        return Math.abs(value) < 0.05 ? 0.0 : value;
    }

    private static String firstNonEmpty(String a, String b, String c) {
        if (a != null && !a.trim().isEmpty()) return a.trim();
        if (b != null && !b.trim().isEmpty()) return b.trim();
        if (c != null && !c.trim().isEmpty()) return c.trim();
        return "";
    }

    public static String compactWeatherCondition(String cond) {
        return compactWeatherCondition(cond, null);
    }

    public static String compactWeatherCondition(String cond, String code) {
        String c = cond == null ? "" : cond.trim();
        String compact = c.replaceAll("\\s+", "");
        String cd = code == null ? "" : code.trim().toLowerCase(Locale.ROOT);

        if ("맑은밤".equals(compact) || "맑음(밤)".equals(compact)
                || "clear-night".equals(cd) || "clear_night".equals(cd)) {
            return "맑은 밤";
        }
        if ("맑음".equals(compact) || "쾌청".equals(compact)
                || "sunny".equals(cd) || "clear".equals(cd)) {
            return "맑음";
        }
        if ("구름조금".equals(compact) || "대체로맑음".equals(compact)
                || ("partlycloudy".equals(cd) && !"구름많음".equals(compact))
                || "partly-cloudy".equals(cd)) {
            return "구름 조금";
        }
        if ("구름많음".equals(compact)) {
            return "구름 많음";
        }
        if ("흐림".equals(compact) || "대체로흐림".equals(compact)
                || "cloudy".equals(cd) || "overcast".equals(cd)) {
            return "흐림";
        }
        if ("비또는눈".equals(compact) || "눈또는비".equals(compact)
                || "진눈깨비".equals(compact) || "눈·비".equals(compact) || "비·눈".equals(compact)
                || "비/눈".equals(compact) || "눈/비".equals(compact)
                || "snowy-rainy".equals(cd) || "sleet".equals(cd)) {
            return "눈·비";
        }
        if ("천둥번개".equals(compact) || "천둥·번개".equals(compact)
                || "뇌우".equals(compact) || "번개".equals(compact) || "낙뢰".equals(compact)
                || "lightning".equals(cd) || "lightning-rainy".equals(cd) || "thunderstorm".equals(cd)) {
            return "천둥·번개";
        }
        if ("강한비".equals(compact) || "폭우".equals(compact) || "호우".equals(compact)
                || "pouring".equals(cd)) {
            return "강한 비";
        }
        if ("소나기".equals(compact) || "showers".equals(cd)) {
            return "소나기";
        }
        if ("비".equals(compact) || "약한비".equals(compact) || "이슬비".equals(compact) || "가랑비".equals(compact)
                || "rainy".equals(cd) || "rain".equals(cd) || "drizzle".equals(cd)) {
            return "비";
        }
        if ("눈".equals(compact) || "강한눈".equals(compact) || "폭설".equals(compact) || "약한눈".equals(compact)
                || "snowy".equals(cd) || "snow".equals(cd)) {
            return "눈";
        }
        if ("안개".equals(compact) || "박무".equals(compact) || "연무".equals(compact)
                || "fog".equals(cd) || "mist".equals(cd) || "haze".equals(cd)) {
            return "안개";
        }
        if ("강풍".equals(compact) || "바람".equals(compact) || "흐리고바람".equals(compact)
                || "windy".equals(cd) || "windy-variant".equals(cd)) {
            return "강풍";
        }
        if ("우박".equals(compact) || "hail".equals(cd)) {
            return "우박";
        }
        if ("특이기상".equals(compact) || "exceptional".equals(cd)) {
            return "특이 기상";
        }
        return c.replaceAll("\\s+", " ");
    }

    private static Double optDoubleObj(JSONObject o, String key) {
        if (o == null || o.isNull(key) || !o.has(key)) return null;
        double v = o.optDouble(key, Double.NaN);
        return isFinite(v) ? v : null;
    }

    private static Integer optIntObj(JSONObject o, String key) {
        if (o == null || o.isNull(key) || !o.has(key)) return null;
        double v = o.optDouble(key, Double.NaN);
        return isFinite(v) ? (int) Math.round(v) : null;
    }

    static boolean isFinite(double value) {
        return !Double.isNaN(value) && !Double.isInfinite(value);
    }

    private static final TimeZone UTC = TimeZone.getTimeZone("UTC");
    private static final TimeZone SEOUL = TimeZone.getTimeZone("Asia/Seoul");
    private static final Pattern TIMESTAMP = Pattern.compile(
            "([0-9]{4}|[+][0-9]{5,9}|-[0-9]{4,9})-([0-9]{2})-([0-9]{2})[Tt]"
            + "([0-9]{2}):([0-9]{2}):([0-9]{2})(?:[.]([0-9]{0,9}))?"
            + "(?:[Zz]|([+-])([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?)");

    static long parseInstantMillis(String iso) {
        Matcher fields = TIMESTAMP.matcher(iso);
        if (!fields.matches()) throw new IllegalArgumentException("Invalid timestamp");
        int year = Integer.parseInt(fields.group(1));
        if (year == 0 && iso.charAt(0) == '-') throw new IllegalArgumentException("Invalid year");
        int hour = Integer.parseInt(fields.group(4));
        int minute = Integer.parseInt(fields.group(5));
        int second = Integer.parseInt(fields.group(6));
        String fraction = fields.group(7);
        int millis = fraction == null ? 0 : Integer.parseInt((fraction + "000").substring(0, 3));
        boolean nextDay = hour == 24 && minute == 0 && second == 0
                && (fraction == null || fraction.matches("0*"));
        // ISO_INSTANT accepts end-of-day midnight and represents a leap second as 23:59:59.
        if (hour == 23 && minute == 59 && second == 60) second = 59;
        GregorianCalendar calendar = new GregorianCalendar(UTC, Locale.US);
        calendar.setGregorianChange(new Date(Long.MIN_VALUE));
        calendar.setLenient(false);
        calendar.clear();
        calendar.set(Calendar.ERA, year > 0 ? GregorianCalendar.AD : GregorianCalendar.BC);
        calendar.set(year > 0 ? year : 1 - year, Integer.parseInt(fields.group(2)) - 1,
                Integer.parseInt(fields.group(3)), nextDay ? 0 : hour, minute, second);
        calendar.set(Calendar.MILLISECOND, millis);
        long epochMillis = calendar.getTimeInMillis();
        if (nextDay) epochMillis += 86_400_000L;
        if (fields.group(8) == null) return epochMillis;

        int offsetHours = Integer.parseInt(fields.group(9));
        int offsetMinutes = Integer.parseInt(fields.group(10));
        int offsetSeconds = fields.group(11) == null ? 0 : Integer.parseInt(fields.group(11));
        int offset = (offsetHours * 60 + offsetMinutes) * 60 + offsetSeconds;
        if (offsetMinutes > 59 || offsetSeconds > 59 || offset > 18 * 3600) {
            throw new IllegalArgumentException("Invalid UTC offset");
        }
        return epochMillis + ("-".equals(fields.group(8)) ? offset : -offset) * 1000L;
    }

    static String formatKstTime(String iso) {
        return formatKst(iso, false);
    }

    static String formatKstHour(String iso) {
        return formatKst(iso, true);
    }

    private static String formatKst(String iso, boolean hourOnly) {
        if (iso != null && !iso.isEmpty()) {
            try {
                Calendar local = Calendar.getInstance(SEOUL, Locale.US);
                local.setTimeInMillis(parseInstantMillis(iso));
                int hour = local.get(Calendar.HOUR_OF_DAY);
                return hourOnly ? String.format(Locale.US, "%02d시", hour)
                        : String.format(Locale.US, "%02d:%02d", hour, local.get(Calendar.MINUTE));
            } catch (IllegalArgumentException ignored) {
                // Incomplete or invalid backend timestamps leave the label empty.
            }
        }
        return hourOnly ? "" : null;
    }

    private static void appendTemp1f(StringBuilder sb, Double val) {
        if (val == null) sb.append('-');
        else sb.append(String.format(Locale.US, "%.1f", normalizeZero(val)));
    }

    private static void appendRoundPct(StringBuilder sb, Double val) {
        if (val == null) sb.append('-');
        else sb.append(Math.round(val));
    }

    private static void appendStr(StringBuilder sb, Object val) {
        if (val != null) sb.append(val);
    }

    /**
     * Hashes ONLY the rendered UI fields (excluding {@code updatedAt}, {@code csrfToken}, and unused JSON sections)
     * so steady-state polls reliably coalesce and reach 30s adaptive backoff without redundant view rebinds.
     */
    static String semanticUiDigest(boolean connected, String origin, String errorMessage,
                                   RoomSnapshot living, RoomSnapshot bedroom,
                                   String weatherLocation, Double weatherTempC,
                                   String weatherCondition, String weatherConditionCode,
                                   LivingAir purifier, WasherSnapshot washer,
                                   FanSnapshot fan, List<SceneItem> scenes) {
        StringBuilder sb = new StringBuilder(512);
        sb.append(connected ? '1' : '0').append('\u001f');
        appendStr(sb, origin);
        sb.append('\u001f');
        if (!connected) appendStr(sb, errorMessage);

        sb.append('\u001e');
        if (living != null) {
            appendTemp1f(sb, living.temperature); sb.append('\u001f');
            appendRoundPct(sb, living.humidity);
        }

        sb.append('\u001e');
        if (bedroom != null) {
            appendTemp1f(sb, bedroom.temperature); sb.append('\u001f');
            appendRoundPct(sb, bedroom.humidity); sb.append('\u001f');
            appendStr(sb, bedroom.co2);
        }

        sb.append('\u001e');
        appendStr(sb, weatherLocation); sb.append('\u001f');
        appendTemp1f(sb, weatherTempC); sb.append('\u001f');
        appendStr(sb, weatherCondition); sb.append('\u001f');
        appendStr(sb, weatherConditionCode);
        sb.append('\u001e');
        LivingAir air = livingAir(connected, errorMessage, living, purifier);
        sb.append(air.running ? '1' : '0').append('\u001f');
        appendStr(sb, air.pm25); sb.append('\u001f');
        appendStr(sb, air.pm10); sb.append('\u001f');
        appendStr(sb, air.pm1);

        sb.append('\u001e');
        sb.append(washer == null ? 0L : washer.remainingEndMs);

        sb.append('\u001e');
        if (fan != null) {
            appendStr(sb, fan.entityId); sb.append('\u001f');
            sb.append(fan.available ? '1' : '0').append('\u001f');
            appendStr(sb, fan.state); sb.append('\u001f');
            appendStr(sb, fan.percentage); sb.append('\u001f');
            appendStr(sb, fan.oscillating); sb.append('\u001f');
            sb.append(fan.supportsOscillate ? '1' : '0').append('\u001f');
            appendStr(sb, fan.swingEntityId); sb.append('\u001f');
            appendStr(sb, fan.swingAngle); sb.append('\u001f');
            appendStr(sb, fan.swingOptions);
        }

        sb.append('\u001e');
        if (scenes != null) {
            for (int i = 0; i < scenes.size(); i++) {
                SceneItem s = scenes.get(i);
                sb.append('\u001f');
                appendStr(sb, s.entityId); sb.append('|');
                appendStr(sb, s.name); sb.append('|');
                appendStr(sb, s.room); sb.append('|');
                sb.append(s.available ? '1' : '0');
            }
        }

        return sha256Hex(sb.toString().getBytes(StandardCharsets.UTF_8));
    }

    static String sha256Hex(byte[] bytes) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(bytes);
            StringBuilder hex = new StringBuilder(hash.length * 2);
            for (byte b : hash) {
                hex.append(Character.forDigit((b >> 4) & 0xF, 16)).append(Character.forDigit(b & 0xF, 16));
            }
            return hex.toString();
        } catch (NoSuchAlgorithmException unavailable) {
            return null;
        }
    }

    static byte[] decodeResponseBytes(InputStream raw, String contentEncoding, int maxBytes) throws Exception {
        if (raw == null) return new byte[0];
        boolean isGzip = contentEncoding != null && "gzip".equalsIgnoreCase(contentEncoding.trim());
        try (InputStream in = isGzip ? new GZIPInputStream(raw) : raw) {
            return readLimited(in, maxBytes);
        }
    }

    private static void drainQuietly(HttpURLConnection conn) {
        if (conn == null) return;
        try {
            int code = conn.getResponseCode();
            InputStream s = (code >= 200 && code < 400) ? conn.getInputStream() : conn.getErrorStream();
            if (s != null) {
                try (InputStream in = s) {
                    byte[] buf = new byte[1024];
                    int total = 0;
                    int n;
                    while (total < 16384 && (n = in.read(buf)) != -1) {
                        total += n;
                    }
                }
            }
        } catch (Exception ignored) {
        }
    }

    private static byte[] readLimited(InputStream in, int maxBytes) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        while ((n = in.read(buf)) != -1) {
            if (out.size() + n > maxBytes) throw new IllegalStateException("응답 크기 초과");
            out.write(buf, 0, n);
        }
        return out.toByteArray();
    }
}
