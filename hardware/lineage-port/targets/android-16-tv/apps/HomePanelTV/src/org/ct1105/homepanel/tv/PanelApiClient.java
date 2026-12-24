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

    public static final class ForecastHour {
        public final String hourLabel;
        public final Integer tempRounded;
        public final String condition;
        public final String conditionCode;

        ForecastHour(String hourLabel, Integer tempRounded, String condition, String conditionCode) {
            this.hourLabel = hourLabel;
            this.tempRounded = tempRounded;
            this.condition = condition;
            this.conditionCode = conditionCode;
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

    public static final class PurifierSnapshot {
        public final String entityId;
        public final String name;
        public final String room;
        public final String state;
        public final boolean available;
        public final boolean controllable;
        public final String presetMode;
        public final List<String> presetModes;
        public final Integer pm25;
        public final Integer pm10;
        public final String dustConcern;

        PurifierSnapshot(String entityId, String name, String room, String state,
                         boolean available, boolean controllable, String presetMode,
                         List<String> presetModes, Integer pm25, Integer pm10, String dustConcern) {
            this.entityId = entityId;
            this.name = name;
            this.room = room;
            this.state = state;
            this.available = available;
            this.controllable = controllable;
            this.presetMode = presetMode;
            this.presetModes = presetModes;
            this.pm25 = pm25;
            this.pm10 = pm10;
            this.dustConcern = dustConcern;
        }
    }

    public static final class WasherSnapshot {
        public final String name;
        public final String room;
        public final boolean available;
        public final String state;
        public final String statusLabel;
        public final String remainingEndAt;
        public final Integer totalMinutes;
        public final String completionAt;
        public final String lastNotificationLabel;
        public final String lastNotificationKst;

        WasherSnapshot(String name, String room, boolean available, String state,
                       String statusLabel, String remainingEndAt, Integer totalMinutes,
                       String completionAt, String lastNotificationLabel, String lastNotificationKst) {
            this.name = name;
            this.room = room;
            this.available = available;
            this.state = state;
            this.statusLabel = statusLabel;
            this.remainingEndAt = remainingEndAt;
            this.totalMinutes = totalMinutes;
            this.completionAt = completionAt;
            this.lastNotificationLabel = lastNotificationLabel;
            this.lastNotificationKst = lastNotificationKst;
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
        public final List<ForecastHour> forecastHours;
        public final PurifierSnapshot purifier;
        public final WasherSnapshot washer;
        public final FanSnapshot fan;
        public final List<SceneItem> scenes;
        public final boolean hasLivingAcScenes;
        public final boolean hasBedroomAcScenes;
        /** SHA-256 (hex) of the raw response body this snapshot was parsed from; null without a body. */
        public final String bodyDigest;

        PanelSnapshot(boolean connected, String origin, String updatedAtKst, String csrfToken,
                      String errorMessage, RoomSnapshot livingRoom, RoomSnapshot bedroom,
                      String weatherLocation, Double weatherTempC, String weatherCondition,
                      String weatherConditionCode, List<ForecastHour> forecastHours,
                      PurifierSnapshot purifier, WasherSnapshot washer, FanSnapshot fan,
                      List<SceneItem> scenes, boolean hasLivingAcScenes, boolean hasBedroomAcScenes,
                      String bodyDigest) {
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
            this.forecastHours = forecastHours == null ? Collections.emptyList() : forecastHours;
            this.purifier = purifier;
            this.washer = washer;
            this.fan = fan;
            this.scenes = scenes == null ? Collections.emptyList() : scenes;
            this.hasLivingAcScenes = hasLivingAcScenes;
            this.hasBedroomAcScenes = hasBedroomAcScenes;
            this.bodyDigest = bodyDigest;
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

    private volatile String cachedOrigin;
    private volatile String cachedCookiePair;
    private volatile String cachedFullSetCookie;
    private volatile String cachedCsrf;

    public static Config loadProvisionedConfig() {
        File f = new File(PROVISIONED_CONFIG_PATH);
        if (!f.isFile() || !f.canRead() || f.length() <= 0 || f.length() > 8192) return null;
        try (FileInputStream in = new FileInputStream(f)) {
            byte[] buf = readLimited(in, 8192);
            JSONObject obj = new JSONObject(new String(buf, StandardCharsets.UTF_8));
            String rawOrigin = PanelUrlPolicy.normalize(obj.optString("origin", ""));
            if (rawOrigin == null) return null;
            String baseOrigin = stripTrailingSlash(rawOrigin);
            String token = obj.optString("deviceToken", obj.optString("token", "")).trim();
            return new Config(baseOrigin, token);
        } catch (Exception ignored) {
            return null;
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
        cachedFullSetCookie = null;
        cachedCsrf = null;
    }

    public synchronized String ensureWebViewSetCookie(Config cfg) {
        if (cfg == null || cfg.origin == null || cfg.deviceToken.isEmpty()) return null;
        String base = stripTrailingSlash(cfg.origin);
        try {
            authenticateDeviceSession(cfg);
            return cachedFullSetCookie;
        } catch (Exception ignored) {
            if (base != null && base.equals(cachedOrigin) && cachedFullSetCookie != null) {
                return cachedFullSetCookie;
            }
            return null;
        }
    }

    private synchronized void authenticateDeviceSession(Config cfg) throws Exception {
        String base = stripTrailingSlash(cfg.origin);
        HttpURLConnection conn = (HttpURLConnection) new URL(base + "/api/device/session")
                .openConnection(Proxy.NO_PROXY);
        try {
            conn.setConnectTimeout(4500);
            conn.setReadTimeout(4500);
            conn.setInstanceFollowRedirects(false);
            conn.setRequestMethod("POST");
            conn.setRequestProperty("Authorization", "Bearer " + cfg.deviceToken);
            conn.setRequestProperty("Origin", base);
            conn.setRequestProperty("Content-Type", "application/json");
            conn.setRequestProperty("Accept", "application/json");
            conn.setDoOutput(true);
            byte[] emptyJson = new byte[]{'{', '}'};
            conn.setFixedLengthStreamingMode(emptyJson.length);
            try (OutputStream out = conn.getOutputStream()) {
                out.write(emptyJson);
            }
            if (conn.getResponseCode() != 200) {
                throw new IllegalStateException("세션 인증 응답 코드: " + conn.getResponseCode());
            }
            byte[] body = readLimited(conn.getInputStream(), 4096);
            JSONObject okObj = new JSONObject(new String(body, StandardCharsets.UTF_8));
            if (!okObj.optBoolean("ok", false)) {
                throw new IllegalStateException("세션 인증 실패");
            }
            String pair = null;
            String fullCookie = null;
            for (Map.Entry<String, List<String>> h : conn.getHeaderFields().entrySet()) {
                if (h.getKey() == null || !"set-cookie".equalsIgnoreCase(h.getKey())) continue;
                for (String v : h.getValue()) {
                    if (v == null || v.indexOf('\r') >= 0 || v.indexOf('\n') >= 0) continue;
                    String first = v.split(";")[0].trim();
                    if (first.matches("genie_legacy=[0-9a-f]{64}")) {
                        pair = first;
                        fullCookie = first + "; Path=/; HttpOnly; SameSite=Strict; Max-Age=86400";
                        break;
                    }
                }
            }
            if (pair == null) throw new IllegalStateException("세션 쿠키 누락");
            cachedOrigin = base;
            cachedCookiePair = pair;
            cachedFullSetCookie = fullCookie;
        } finally {
            conn.disconnect();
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
                    null, null, null, null, null, null, null, null, null, null, null, false, false, null);
        }
        String base = stripTrailingSlash(cfg.origin);
        boolean useDeviceAuth = !cfg.deviceToken.isEmpty();
        try {
            if (useDeviceAuth && (!base.equals(cachedOrigin) || cachedCookiePair == null)) {
                authenticateDeviceSession(cfg);
            }
            String apiPath = buildSnapshotApiPath(useDeviceAuth, fresh);
            byte[] body = getBodyWithRetry(cfg, base, apiPath, useDeviceAuth);
            JSONObject json = new JSONObject(new String(body, StandardCharsets.UTF_8));
            return parseSnapshot(base, json, bodyDigest(body));
        } catch (Exception err) {
            return new PanelSnapshot(false, base, null, null,
                    err.getMessage() == null ? "연결 확인 필요" : err.getMessage(),
                    null, null, null, null, null, null, null, null, null, null, null, false, false, null);
        }
    }

    private byte[] getBodyWithRetry(Config cfg, String base, String apiPath, boolean useDeviceAuth) throws Exception {
        for (int attempt = 0; attempt < 2; attempt++) {
            HttpURLConnection conn = (HttpURLConnection) new URL(base + apiPath)
                    .openConnection(Proxy.NO_PROXY);
            try {
                conn.setConnectTimeout(4500);
                conn.setReadTimeout(6000);
                conn.setInstanceFollowRedirects(false);
                conn.setRequestMethod("GET");
                conn.setRequestProperty("Accept", "application/json");
                if (useDeviceAuth && cachedCookiePair != null) {
                    conn.setRequestProperty("Cookie", cachedCookiePair);
                }
                int code = conn.getResponseCode();
                if (shouldRetryGetAuth(code, useDeviceAuth, attempt)) {
                    authenticateDeviceSession(cfg);
                    continue;
                }
                if (code != 200) {
                    throw new IllegalStateException("HTTP " + code);
                }
                return readLimited(conn.getInputStream(), 262144);
            } finally {
                conn.disconnect();
            }
        }
        throw new IllegalStateException("인증 만료");
    }

    public static final class ActionResult {
        public final boolean ok;
        public final boolean standby;
        public final String message;

        public ActionResult(boolean ok, boolean standby, String message) {
            this.ok = ok;
            this.standby = standby;
            this.message = message;
        }
    }

    public String postAction(Config cfg, String apiPath, JSONObject payload) {
        return postActionResult(cfg, apiPath, payload).message;
    }

    public ActionResult postActionResult(Config cfg, String apiPath, JSONObject payload) {
        if (cfg == null || cfg.origin == null) {
            return new ActionResult(false, false, "패널 주소가 설정되지 않았어요.");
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
                try {
                    conn.setConnectTimeout(5000);
                    conn.setReadTimeout(20000);
                    conn.setInstanceFollowRedirects(false);
                    conn.setRequestMethod("POST");
                    conn.setRequestProperty("Origin", base);
                    conn.setRequestProperty("Content-Type", "application/json");
                    conn.setRequestProperty("Accept", "application/json");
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
                        if (useDeviceAuth) {
                            authenticateDeviceSession(cfg);
                        }
                        cachedCsrf = null;
                        fetchSnapshot(cfg, false);
                        continue;
                    }
                    InputStream stream = (code >= 200 && code < 400) ? conn.getInputStream() : conn.getErrorStream();
                    String respStr = stream == null ? "{}" : new String(readLimited(stream, 16384), StandardCharsets.UTF_8);
                    JSONObject resp = new JSONObject(respStr);
                    if (code >= 200 && code < 300 && resp.optBoolean("ok", true)) {
                        String msg = resp.optString("message", "").trim();
                        boolean standby = resp.optBoolean("standby", false);
                        return new ActionResult(true, standby, msg.isEmpty() ? "실행 요청을 보냈어요." : msg);
                    }
                    String err = resp.optString("error", "").trim();
                    return new ActionResult(false, false,
                            err.isEmpty() ? ("요청을 처리하지 못했어요 (HTTP " + code + ")") : err);
                } finally {
                    conn.disconnect();
                }
            }
            return new ActionResult(false, false, "세션 인증을 갱신하지 못했어요.");
        } catch (Exception e) {
            return new ActionResult(false, false, "명령 전송 실패 · 홈패널 연결을 확인해 주세요.");
        }
    }

    private PanelSnapshot parseSnapshot(String base, JSONObject d, String bodyDigest) {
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
                Integer pm10 = optIntObj(r, "pm10");
                Integer pm25 = optIntObj(r, "pm25");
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
        if (w != null && w.optBoolean("available", false)) {
            wLoc = w.optString("name", "서울");
            wCode = firstNonEmpty(w.optString("conditionCode", ""), w.optString("code", ""), w.optString("state", ""));
            wCond = compactWeatherCondition(w.optString("condition", ""), wCode);
            Double rawWTemp = optDoubleObj(w, "temperatureC");
            wTemp = rawWTemp != null ? normalizeZero(rawWTemp) : null;
        }

        List<ForecastHour> hours = new ArrayList<>();
        JSONObject fc = d.optJSONObject("forecast");
        if (fc != null && fc.optBoolean("available", false)) {
            JSONArray items = fc.optJSONArray("items");
            if (items != null) {
                for (int i = 0; i < items.length() && hours.size() < 6; i++) {
                    JSONObject it = items.optJSONObject(i);
                    if (it == null) continue;
                    String hh = formatKstHour(it.optString("time", ""));
                    Double tc = optDoubleObj(it, "temperatureC");
                    Integer tr = tc != null ? (int) Math.round(normalizeZero(tc)) : null;
                    String code = firstNonEmpty(it.optString("conditionCode", ""), it.optString("code", ""), it.optString("state", ""));
                    String cond = compactWeatherCondition(it.optString("condition", ""), code);
                    hours.add(new ForecastHour(hh, tr, cond, code));
                }
            }
        }

        PurifierSnapshot purifier = parsePurifier(d);
        WasherSnapshot washer = parseWasher(d);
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

        return new PanelSnapshot(connected, base, updatedKst, csrf, err,
                living, bedroom, wLoc, wTemp, wCond, wCode, hours,
                purifier, washer, fan, sceneList, livingScenes, bedroomScenes, bodyDigest);
    }

    private static PurifierSnapshot parsePurifier(JSONObject d) {
        JSONArray arr = d.optJSONArray("airPurifiers");
        JSONObject p = (arr != null && arr.length() > 0) ? arr.optJSONObject(0) : null;
        if (p == null) {
            JSONArray devs = d.optJSONArray("devices");
            if (devs != null) {
                for (int i = 0; i < devs.length(); i++) {
                    JSONObject cand = devs.optJSONObject(i);
                    if (cand != null && "air_purifier".equals(cand.optString("kind", ""))) {
                        p = cand;
                        break;
                    }
                }
            }
        }
        if (p == null) return null;
        List<String> modes = new ArrayList<>();
        JSONArray pmArr = p.optJSONArray("presetModes");
        if (pmArr != null) {
            for (int i = 0; i < pmArr.length(); i++) {
                String m = pmArr.optString(i, "");
                if (!m.isEmpty()) modes.add(m);
            }
        }
        String concern = p.isNull("pm25Concern")
                ? (p.isNull("pm10Concern") ? null : p.optString("pm10Concern", null))
                : p.optString("pm25Concern", null);
        return new PurifierSnapshot(
                p.optString("entityId", ""),
                p.optString("name", "공기청정기"),
                p.optString("room", "거실"),
                p.optString("state", "unavailable"),
                p.optBoolean("available", false),
                p.optBoolean("controllable", false),
                p.isNull("presetMode") ? null : p.optString("presetMode", null),
                modes,
                optIntObj(p, "pm25"),
                optIntObj(p, "pm10"),
                concern);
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
        JSONObject lastNotif = w.optJSONObject("lastNotification");
        String notifLabel = lastNotif != null ? lastNotif.optString("label", "") : null;
        String notifKst = lastNotif != null ? formatKstTime(lastNotif.optString("at", "")) : null;
        return new WasherSnapshot(
                w.optString("name", "세탁기"),
                w.optString("room", "주방"),
                w.optBoolean("available", false),
                w.optString("state", ""),
                w.optString("statusLabel", "전원 꺼짐"),
                w.isNull("remainingEndAt") ? null : w.optString("remainingEndAt", null),
                optIntObj(w, "totalMinutes"),
                w.isNull("completionAt") ? null : w.optString("completionAt", null),
                notifLabel,
                notifKst);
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

    public static String formatWasherPowerLine(WasherSnapshot w) {
        if (w == null || !w.available) return "연결 확인 필요";
        if ("power_off".equals(w.state)) return "전원 꺼짐  ·  대기";
        return "전원 켜짐  ·  " + w.statusLabel;
    }

    public static String formatWasherRemainingLine(WasherSnapshot w) {
        if (w == null || !w.available) return "상태 정보 수신 대기";
        if (w.remainingEndAt != null && !w.remainingEndAt.isEmpty()) {
            try {
                long endMs = parseInstantMillis(w.remainingEndAt);
                long diffMin = Math.max(0L, (endMs - System.currentTimeMillis() + 59_999L) / 60_000L);
                String remStr = diffMin >= 60
                        ? ((diffMin / 60) + "시간 " + (diffMin % 60) + "분")
                        : (diffMin + "분");
                String totalPart = w.totalMinutes != null ? ("  (총 " + w.totalMinutes + "분)") : "";
                return "남은 시간: " + remStr + totalPart;
            } catch (Exception ignored) {
            }
        }
        if ("power_off".equals(w.state)) {
            if (w.lastNotificationKst != null && !w.lastNotificationKst.isEmpty()) {
                return "남은 시간: 없음  ·  최근 완료 " + w.lastNotificationKst;
            }
            return "남은 시간: 없음 (전원 꺼짐)";
        }
        if (w.totalMinutes != null && w.totalMinutes > 0) {
            return "예상 시간: 총 " + w.totalMinutes + "분";
        }
        return "남은 시간: --:--  ·  " + w.statusLabel;
    }

    public static String fanSpeedLevelLabel(Integer pct) {
        if (pct == null || pct <= 0) return "약풍";
        if (pct <= 28) return "1단 (" + pct + "%)";
        if (pct <= 55) return "2단 (" + pct + "%)";
        if (pct <= 82) return "3단 (" + pct + "%)";
        return "4단 (" + pct + "%)";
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

    public static String presetModeKorean(String mode) {
        if (mode == null) return "";
        String key = mode.trim().toLowerCase(Locale.ROOT);
        switch (key) {
            case "auto": return "자동";
            case "quiet":
            case "sleep": return "취침";
            case "low": return "약풍";
            case "medium": return "중풍";
            case "high":
            case "max": return "강풍";
            case "windfree": return "무풍";
            case "smart": return "스마트";
            case "turbo": return "터보";
            case "normal": return "일반";
            case "baby": return "유아풍";
            default: return mode;
        }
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

    /** Lets the launcher skip redrawing when a poll returns exactly the same body as the one on screen. */
    static String bodyDigest(byte[] body) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(body);
            StringBuilder hex = new StringBuilder(hash.length * 2);
            for (byte b : hash) {
                hex.append(Character.forDigit((b >> 4) & 0xF, 16)).append(Character.forDigit(b & 0xF, 16));
            }
            return hex.toString();
        } catch (NoSuchAlgorithmException unavailable) {
            // No digest means no skipping: every poll is applied as before.
            return null;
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
