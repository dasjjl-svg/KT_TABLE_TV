package org.ct1105.homepanel.tv;

import org.ct1105.homepanel.tv.PanelApiClient.LivingAir;
import org.ct1105.homepanel.tv.PanelApiClient.WasherSnapshot;

import java.io.BufferedReader;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;
import java.util.concurrent.atomic.AtomicReference;
import java.util.zip.GZIPOutputStream;

public final class PanelApiClientTimeTest {
    private PanelApiClientTimeTest() {}

    private static PanelApiClient.PanelSnapshot sampleAir(boolean live, String error, LivingAir purifier) {
        PanelApiClient.RoomSnapshot room = new PanelApiClient.RoomSnapshot(
                "거실", null, null, null, 38, 15, null);
        String digest = PanelApiClient.semanticUiDigest(live, null, error, room, null, null,
                null, null, null, purifier, null, null, null);
        return new PanelApiClient.PanelSnapshot(live, null, null, null, error, room, null,
                null, null, null, null, purifier, null, null, null, false, false, digest);
    }

    private static void checkEmpty(LivingAir air) {
        check(!air.running && air.pm25 == null && air.pm10 == null && air.pm1 == null,
                "Missing or stale air must clear every reading and the running marker");
    }

    private static void verifyLivingAir() {
        LivingAir on = LivingAir.fromPurifier("거실", true, "loaded", "on", 12, 35, 0);
        PanelApiClient.PanelSnapshot live = sampleAir(true, null, on);
        LivingAir air = PanelApiClient.livingAir(live);
        check(air.running && air.pm25 == 12 && air.pm10 == 35 && air.pm1 == 0,
                "Use live appliance readings, including true zero");
        LivingAir off = LivingAir.fromPurifier("거실", true, "loaded", "off", 0, null, 2);
        air = PanelApiClient.livingAir(sampleAir(true, null, off));
        check(!air.running && air.pm25 == 0 && air.pm10 == null && air.pm1 == 2,
                "Off can have readings, but never fill a missing sensor from room data");
        air = PanelApiClient.livingAir(sampleAir(true, null, null));
        check(!air.running && air.pm25 == 15 && air.pm10 == 38 && air.pm1 == null,
                "Older room-only payloads have no power status");
        air = LivingAir.fromPurifier("거실", true, "loaded", "on", null, -1, null);
        check(air.running && air.pm25 == null && air.pm10 == null && air.pm1 == null,
                "Power is independent of missing or invalid sensor data");
        checkEmpty(PanelApiClient.livingAir(null));
        checkEmpty(PanelApiClient.livingAir(sampleAir(true, null, LivingAir.EMPTY)));
        checkEmpty(PanelApiClient.livingAir(sampleAir(false, null, on)));
        checkEmpty(PanelApiClient.livingAir(sampleAir(true, "HA disconnected", on)));
        checkEmpty(PanelApiClient.livingAir(sampleAir(true, "HA disconnected", null)));
        for (LivingAir invalid : new LivingAir[] {
                LivingAir.fromPurifier("안방", true, "loaded", "on", 1, 2, 3),
                LivingAir.fromPurifier("", true, "loaded", "on", 1, 2, 3),
                LivingAir.fromPurifier("거실", false, "loaded", "on", 1, 2, 3),
                LivingAir.fromPurifier("거실", true, "setup_error", "on", 1, 2, 3),
                LivingAir.fromPurifier("거실", true, "loaded", "unknown", 1, 2, 3)}) {
            checkEmpty(PanelApiClient.livingAir(sampleAir(true, null, invalid)));
        }
        for (double invalid : new double[]{-0.1, Double.NaN, Double.POSITIVE_INFINITY, 1e13}) {
            check(PanelApiClient.particleReading(invalid) == null, "Invalid PM must not become zero");
        }
        check(PanelApiClient.particleReading(0) == 0 && PanelApiClient.particleReading(4.6) == 5,
                "Particle concentrations round to whole units");
        for (LivingAir changed : new LivingAir[] {
                LivingAir.fromPurifier("거실", true, "loaded", "on", 13, 35, 0),
                LivingAir.fromPurifier("거실", true, "loaded", "on", 12, 36, 0),
                LivingAir.fromPurifier("거실", true, "loaded", "on", 12, 35, null),
                LivingAir.fromPurifier("거실", true, "loaded", "off", 12, 35, 0)}) {
            check(!live.uiDigest.equals(sampleAir(true, null, changed).uiDigest),
                    "Every visible change must update the air display");
        }
        check(!live.uiDigest.equals(sampleAir(true, "offline", on).uiDigest),
                "Cached data returned with a server error must clear the air display");
    }

    private static String washerDigest(WasherSnapshot washer) {
        return PanelApiClient.semanticUiDigest(true, null, null, null, null, null,
                null, null, null, null, washer, null, null);
    }

    private static void verifyWasher() {
        String deadline = "2026-12-28T00:23:00+09:00";
        long now = PanelApiClient.parseInstantMillis("2026-12-27T14:00:00Z");
        long end = now + 83 * 60_000L;
        for (String state : new String[]{"running", "rinsing", "spinning", "drying", "cool_down",
                "steam_softening", "refreshing", "detecting"}) {
            WasherSnapshot active = new WasherSnapshot(true, state, deadline);
            check(active.remainingEndMs == end && "1시간 23분".equals(PanelApiClient.washerTimeLeft(active, now)),
                    "Expected active cycle across Seoul midnight for " + state);
        }
        WasherSnapshot w = new WasherSnapshot(true, "running", deadline);
        check("1시간".equals(PanelApiClient.washerTimeLeft(w, end - 60 * 60_000L)), "Whole hour");
        check("47분".equals(PanelApiClient.washerTimeLeft(w, end - 46 * 60_000L - 1)), "Round up");
        check("1분".equals(PanelApiClient.washerTimeLeft(w, end - 1)), "Positive final fraction");
        check(PanelApiClient.washerTimeLeft(w, end) == null
                && PanelApiClient.washerTimeLeft(w, end + 1) == null, "Hide expired, unchanged timer");
        check(PanelApiClient.washerTimeLeft(null, now) == null
                && PanelApiClient.washerTimeLeft(new WasherSnapshot(false, "running", deadline), now) == null,
                "Missing or unavailable washer");
        for (String state : new String[]{null, "", "unknown", "idle", "power_off", "power_on", "sleep",
                "initial", "initializing", "standby", "pause", "paused", "reserved", "rinse_hold",
                "end", "complete", "done", "running_end", "error", "unavailable"}) {
            WasherSnapshot stopped = new WasherSnapshot(true, state, deadline);
            check(PanelApiClient.washerTimeLeft(stopped, now) == null && stopped.remainingEndMs == 0,
                    "Ignore leftover deadline in " + state);
        }
        for (String invalid : new String[]{null, "", "47", "2026-12-28T00:23:00", "2027-02-29T00:00:00Z",
                "2026-12-28T24:00:00Z", "2026-12-28T23:59:60Z", "2026-12-28T00:00:00+19:00"}) {
            check(new WasherSnapshot(true, "running", invalid).remainingEndMs == 0,
                    "Ignore invalid deadline " + invalid);
        }
        check(!washerDigest(w).equals(washerDigest(new WasherSnapshot(true, "paused", deadline)))
                && !washerDigest(w).equals(washerDigest(new WasherSnapshot(true, "running", "2026-12-27T15:24:00Z"))),
                "Stop or deadline change must refresh washer display");
    }

    private static void check(boolean cond, String msg) {
        if (!cond) throw new AssertionError(msg);
    }

    private static void epoch(String timestamp, long expected) {
        long actual = PanelApiClient.parseInstantMillis(timestamp);
        if (actual != expected) throw new AssertionError(timestamp + ": " + actual + " != " + expected);
    }

    private static byte[] gzip(String utf8) throws Exception {
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        try (GZIPOutputStream gz = new GZIPOutputStream(baos)) {
            gz.write(utf8.getBytes(StandardCharsets.UTF_8));
        }
        return baos.toByteArray();
    }

    private static String computeSampleDigest(double livingTemp, double livingHum, int bedCo2,
                                              String weatherCond, String purifierState, int fanPct,
                                              boolean sceneAvail) {
        PanelApiClient.RoomSnapshot living = new PanelApiClient.RoomSnapshot(
                "거실", livingTemp, livingHum, null, 16, 8, "good");
        PanelApiClient.RoomSnapshot bedroom = new PanelApiClient.RoomSnapshot(
                "안방", 22.0, 48.0, bedCo2, null, null, null);
        LivingAir purifier = LivingAir.fromPurifier("거실", true, "loaded", purifierState, 7, 14, null);
        WasherSnapshot washer = new WasherSnapshot(true, "power_off", null);
        PanelApiClient.FanSnapshot fan = new PanelApiClient.FanSnapshot(
                "fan.seonpunggi", "선풍기", "거실", "off", true, true,
                fanPct, Boolean.FALSE, true, null, Collections.emptyList(), null, null, Collections.emptyList());
        List<PanelApiClient.SceneItem> scenes = Collections.singletonList(
                new PanelApiClient.SceneItem("scene.geosil_eeokeon_24do", "거실 에어컨 24도", "거실", sceneAvail));
        return PanelApiClient.semanticUiDigest(
                true, "http://192.168.1.2:4181", null,
                living, bedroom, "서울", 14.3, weatherCond, "sunny",
                purifier, washer, fan, scenes);
    }

    private static void verifySemanticDigestAndGzip() throws Exception {
        verifyLivingAir();
        verifyWasher();
        // Sub-0.1°C temperature noise (23.41 vs 23.44 -> 23.4°C) and sub-1% humidity noise (45.1 vs 45.4 -> 45%)
        // plus excluded fields (updatedAt, csrfToken, unused sections) must yield identical semanticUiDigest.
        String d1 = computeSampleDigest(23.41, 45.1, 620, "맑음", "on", 25, true);
        String d2 = computeSampleDigest(23.44, 45.4, 620, "맑음", "on", 25, true);
        check(d1 != null && d1.length() == 64, "semanticUiDigest must produce 64-char SHA-256 hex");
        check(d1.equals(d2), "semanticUiDigest must stay stable when rendered UI strings do not change");

        // Any visible UI field change must alter semanticUiDigest
        check(!d1.equals(computeSampleDigest(24.1, 45.1, 620, "맑음", "on", 25, true)),
                "Living temp change must alter semanticUiDigest");
        check(!d1.equals(computeSampleDigest(23.41, 47.0, 620, "맑음", "on", 25, true)),
                "Living humidity change must alter semanticUiDigest");
        check(!d1.equals(computeSampleDigest(23.41, 45.1, 1050, "맑음", "on", 25, true)),
                "Bedroom CO2 change must alter semanticUiDigest");
        check(!d1.equals(computeSampleDigest(23.41, 45.1, 620, "비", "on", 25, true)),
                "Weather condition change must alter semanticUiDigest");
        check(!d1.equals(computeSampleDigest(23.41, 45.1, 620, "맑음", "off", 25, true)),
                "Purifier power change must alter semanticUiDigest");
        check(!d1.equals(computeSampleDigest(23.41, 45.1, 620, "맑음", "on", 75, true)),
                "Fan percentage change must alter semanticUiDigest");
        check(!d1.equals(computeSampleDigest(23.41, 45.1, 620, "맑음", "on", 25, false)),
                "Scene availability change must alter semanticUiDigest");

        // Gzip & plain decode helpers
        String payload = "{\"ok\":true,\"hello\":\"한글\"}";
        byte[] gz = gzip(payload);
        String decodedGz = new String(
                PanelApiClient.decodeResponseBytes(new ByteArrayInputStream(gz), "gzip", 4096),
                StandardCharsets.UTF_8);
        check(payload.equals(decodedGz), "Gzip response must decompress accurately");
        String decodedUpperGz = new String(
                PanelApiClient.decodeResponseBytes(new ByteArrayInputStream(gz), " GZIP ", 4096),
                StandardCharsets.UTF_8);
        check(payload.equals(decodedUpperGz), "Case-insensitive gzip Content-Encoding must decompress");
        String decodedPlain = new String(
                PanelApiClient.decodeResponseBytes(
                        new ByteArrayInputStream(payload.getBytes(StandardCharsets.UTF_8)), null, 4096),
                StandardCharsets.UTF_8);
        check(payload.equals(decodedPlain), "Plain response must decode without GZIPInputStream");

        boolean rejectedOversized = false;
        try {
            PanelApiClient.decodeResponseBytes(new ByteArrayInputStream(gz), "gzip", 8);
        } catch (IllegalStateException expected) {
            rejectedOversized = true;
        }
        check(rejectedOversized, "Oversized decompressed gzip stream must be rejected");
    }

    private static Map<String, String> readHttpRequest(BufferedReader reader) throws Exception {
        Map<String, String> headers = new HashMap<>();
        String requestLine = reader.readLine();
        if (requestLine == null) return null;
        headers.put(":request", requestLine);
        String line;
        int contentLen = 0;
        while ((line = reader.readLine()) != null && !line.isEmpty()) {
            int colon = line.indexOf(':');
            if (colon > 0) {
                String k = line.substring(0, colon).trim().toLowerCase(Locale.ROOT);
                String v = line.substring(colon + 1).trim();
                headers.put(k, v);
                if ("content-length".equals(k)) contentLen = Integer.parseInt(v);
            }
        }
        char[] body = new char[contentLen];
        int off = 0;
        while (off < contentLen) {
            int n = reader.read(body, off, contentLen - off);
            if (n < 0) break;
            off += n;
        }
        return headers;
    }

    private static void verifyHttp304EtagKeepAliveAndGzipHeader() throws Exception {
        final AtomicReference<Throwable> serverErr = new AtomicReference<>();
        try (ServerSocket server = new ServerSocket(0, 4, InetAddress.getByName("127.0.0.1"))) {
            server.setSoTimeout(5000);
            String origin = "http://127.0.0.1:" + server.getLocalPort();
            PanelApiClient client = new PanelApiClient();
            PanelApiClient.PanelSnapshot seeded = new PanelApiClient.PanelSnapshot(
                    true, origin, "17:00", "csrf-1", null,
                    new PanelApiClient.RoomSnapshot("거실", 23.5, 45.0, null, 15, 7, "good"),
                    null, "서울", 14.0, "맑음", "sunny",
                    null, null, null, Collections.emptyList(), false, false, "digest-v1");
            client.seedSnapshotCacheForTest(seeded, "/api/dashboard?compact=1", "\"etag-v1\"");

            Thread worker = new Thread(() -> {
                try {
                    // Single accept() verifies Keep-Alive socket reuse across consecutive 304 + fresh polls!
                    try (Socket sock = server.accept()) {
                        sock.setSoTimeout(4000);
                        BufferedReader in = new BufferedReader(
                                new InputStreamReader(sock.getInputStream(), StandardCharsets.US_ASCII));
                        OutputStream out = sock.getOutputStream();

                        // Request 0: !fresh poll -> sends Accept-Encoding: gzip & If-None-Match: "etag-v1"
                        Map<String, String> req0 = readHttpRequest(in);
                        check(req0 != null, "Expected first HTTP GET");
                        String ae0 = req0.get("accept-encoding");
                        check(ae0 != null && ae0.toLowerCase(Locale.ROOT).contains("gzip"),
                                "GET must send Accept-Encoding: gzip");
                        check("\"etag-v1\"".equals(req0.get("if-none-match")),
                                "First !fresh GET must send If-None-Match: \"etag-v1\"");
                        out.write(("HTTP/1.1 304 Not Modified\r\n"
                                + "ETag: \"etag-v2\"\r\n"
                                + "Content-Length: 0\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                        out.flush();

                        // Request 1: second !fresh poll on SAME Keep-Alive socket -> updated ETag "etag-v2"
                        Map<String, String> req1 = readHttpRequest(in);
                        check(req1 != null, "Expected second HTTP GET on reused Keep-Alive socket");
                        check("\"etag-v2\"".equals(req1.get("if-none-match")),
                                "Second !fresh GET must send updated If-None-Match: \"etag-v2\"");
                        out.write(("HTTP/1.1 304 Not Modified\r\n"
                                + "Content-Length: 0\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                        out.flush();

                        // Request 2: fresh=true poll -> must NOT send If-None-Match
                        Map<String, String> req2 = readHttpRequest(in);
                        check(req2 != null, "Expected fresh HTTP GET on reused Keep-Alive socket");
                        check(req2.get(":request").startsWith("GET /api/dashboard?compact=1&fresh=1 "),
                                "Fresh poll must request ?compact=1&fresh=1");
                        check(!req2.containsKey("if-none-match"),
                                "fresh=true poll must omit If-None-Match");
                        out.write(("HTTP/1.1 503 Service Unavailable\r\n"
                                + "Connection: close\r\n"
                                + "Content-Length: 0\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                        out.flush();
                    }
                } catch (Throwable t) {
                    serverErr.set(t);
                }
            });
            worker.setDaemon(true);
            worker.start();

            PanelApiClient.Config cfg = new PanelApiClient.Config(origin, "");
            PanelApiClient.PanelSnapshot s1 = client.fetchSnapshot(cfg, false);
            check(s1 == seeded, "HTTP 304 must return exact cachedSnapshot with zero allocations or JSON parses");
            check("\"etag-v2\"".equals(client.cachedEtagForTest()), "304 ETag header update must be stored");

            PanelApiClient.PanelSnapshot s2 = client.fetchSnapshot(cfg, false);
            check(s2 == seeded, "Second HTTP 304 over Keep-Alive socket must return cachedSnapshot");

            PanelApiClient.PanelSnapshot s3 = client.fetchSnapshot(cfg, true);
            check(!s3.connected, "HTTP 503 on fresh poll must return disconnected snapshot");

            client.clearSession();
            check(client.cachedEtagForTest() == null, "clearSession must invalidate cachedEtag");

            worker.join(3000);
            if (serverErr.get() != null) {
                throw new AssertionError("HTTP 304/ETag/Keep-Alive check failed", serverErr.get());
            }
        }
    }

    public static void run() {
        PanelApiClient.Config original = new PanelApiClient.Config("https://test.example", "one");
        check(PanelApiClient.Config.sameConnection(null, null), "No panel before or after Settings");
        check(!PanelApiClient.Config.sameConnection(null, original)
                && !PanelApiClient.Config.sameConnection(original, null), "Adding or removing a panel resets home");
        check(PanelApiClient.Config.sameConnection(original, new PanelApiClient.Config("https://test.example", "one")),
                "Unchanged Settings should preserve the current session");
        check(!PanelApiClient.Config.sameConnection(original, new PanelApiClient.Config("https://test.example", "two"))
                && !PanelApiClient.Config.sameConnection(original, new PanelApiClient.Config("https://new.example", "one")),
                "Changing address or token in Settings must invalidate the old panel session");
        TimeZone originalZone = TimeZone.getDefault();
        Locale originalLocale = Locale.getDefault();
        try {
            TimeZone.setDefault(TimeZone.getTimeZone("America/Los_Angeles"));
            Locale.setDefault(Locale.JAPAN);
            epoch("1970-01-01T00:00:00Z", 0L);
            epoch("1970-01-01t00:00:00.1z", 100L);
            epoch("1970-01-01T09:00:00.012345678+09:00", 12L);
            epoch("1969-12-31T23:59:59.999999999Z", -1L);
            epoch("1969-12-31T24:00:00.000Z", 0L);
            epoch("1970-01-01T00:30:15+00:30:15", 0L);
            epoch("2016-12-31T23:59:60Z", 1483228799000L);
            epoch("2024-02-29T18:30:00-05:30", 1709251200000L);
            String nextDay = "2024-02-29T15:04:05.123Z";
            if (!"00:04".equals(PanelApiClient.formatKstTime(nextDay))
                    || !"00시".equals(PanelApiClient.formatKstHour(nextDay))) {
                throw new AssertionError("Expected Seoul midnight regardless of host zone and locale");
            }
            for (String invalid : new String[]{null, "", "x", "2023-02-29T12:00:00Z",
                    "2024-01-01T25:00:00Z", "2024-01-01T24:00:00.001Z", "2024-01-01T00:00:00",
                    "2024-01-01T00:00:00+01", "2024-01-01T00:00:00+18:01", "2024-01-01T00:00:00-00:60", "2024-01-01T00:00:00Zx"}) {
                if (PanelApiClient.formatKstTime(invalid) != null || !"".equals(PanelApiClient.formatKstHour(invalid))) {
                    throw new AssertionError("Expected an empty timestamp label for " + invalid);
                }
            }
            if (!PanelApiClient.isFinite(-3.5) || !PanelApiClient.isFinite(0.0)
                    || PanelApiClient.isFinite(Double.NaN) || PanelApiClient.isFinite(Double.POSITIVE_INFINITY)
                    || PanelApiClient.isFinite(Double.NEGATIVE_INFINITY)) {
                throw new AssertionError("Unexpected non-finite measurement handling");
            }

            // Sub-zero & -0.0 normalization, concise Korean weather condition labels
            check("0.0°C".equals(String.format(Locale.US, "%.1f°C", PanelApiClient.normalizeZero(-0.02))),
                    "-0.02 must normalize to 0.0°C without minus sign");
            check("0.0°C".equals(String.format(Locale.US, "%.1f°C", PanelApiClient.normalizeZero(-0.0))),
                    "-0.0 must normalize to 0.0°C");
            check("-15.8°C".equals(String.format(Locale.US, "%.1f°C", PanelApiClient.normalizeZero(-15.8))),
                    "-15.8 must stay -15.8°C");
            check("-20.0°C".equals(String.format(Locale.US, "%.1f°C", PanelApiClient.normalizeZero(-20.0))),
                    "-20.0 must stay -20.0°C");

            String[][] weatherCases = {
                {"맑음", "sunny", "맑음"},
                {"맑은밤", "", "맑은 밤"},
                {"맑은 밤", "clear-night", "맑은 밤"},
                {"", "clear-night", "맑은 밤"},
                {"구름조금", "", "구름 조금"},
                {"구름 조금", "partlycloudy", "구름 조금"},
                {"구름많음", "", "구름 많음"},
                {"흐림", "cloudy", "흐림"},
                {"비", "rainy", "비"},
                {"강한 비", "pouring", "강한 비"},
                {"소나기", "", "소나기"},
                {"눈", "snowy", "눈"},
                {"비 또는 눈", "snowy-rainy", "눈·비"},
                {"진눈깨비", "", "눈·비"},
                {"뇌우", "lightning-rainy", "천둥·번개"},
                {"천둥·번개", "lightning", "천둥·번개"},
                {"안개", "fog", "안개"},
                {"흐리고 바람", "windy-variant", "강풍"},
                {"바람", "windy", "강풍"}
            };
            for (String[] wc : weatherCases) {
                String actual = PanelApiClient.compactWeatherCondition(wc[0], wc[1]);
                check(wc[2].equals(actual), "Weather condition mismatch for (" + wc[0] + ", " + wc[1] + "): " + actual);
                check(actual.length() <= 6, "Expected concise weather description: " + actual);
            }

            // Query parameter & HTTP 401/403 retry policy checks
            check("/api/state?compact=1".equals(PanelApiClient.buildSnapshotApiPath(true, false)),
                    "Device-auth regular poll must use /api/state?compact=1");
            check("/api/state?compact=1&fresh=1".equals(PanelApiClient.buildSnapshotApiPath(true, true)),
                    "Device-auth fresh poll must use /api/state?compact=1&fresh=1");
            check("/api/dashboard?compact=1".equals(PanelApiClient.buildSnapshotApiPath(false, false)),
                    "Dashboard regular poll must use /api/dashboard?compact=1");
            check("/api/dashboard?compact=1&fresh=1".equals(PanelApiClient.buildSnapshotApiPath(false, true)),
                    "Dashboard fresh poll must use /api/dashboard?compact=1&fresh=1");

            check(PanelApiClient.shouldRetryGetAuth(401, true, 0), "GET 401 attempt 0 must retry");
            check(PanelApiClient.shouldRetryGetAuth(403, true, 0), "GET 403 attempt 0 must retry");
            check(!PanelApiClient.shouldRetryGetAuth(401, true, 1), "GET 401 attempt 1 must stop");
            check(!PanelApiClient.shouldRetryGetAuth(401, false, 0), "Unauthenticated GET must not device-auth");

            check(PanelApiClient.shouldRetryPostAuthOrCsrf(401, 0), "POST 401 attempt 0 must refresh session/CSRF");
            check(PanelApiClient.shouldRetryPostAuthOrCsrf(403, 0), "POST 403 attempt 0 must refresh session/CSRF");
            check(!PanelApiClient.shouldRetryPostAuthOrCsrf(403, 1), "POST 403 attempt 1 must not loop");
            check(!PanelApiClient.shouldRetryPostAuthOrCsrf(500, 0), "POST 500 must not re-auth");

            try {
                verifySemanticDigestAndGzip();
                verifyHttp304EtagKeepAliveAndGzipHeader();
            } catch (AssertionError ae) {
                throw ae;
            } catch (Exception ex) {
                throw new AssertionError("Protocol/digest test error", ex);
            }
        } finally {
            TimeZone.setDefault(originalZone);
            Locale.setDefault(originalLocale);
        }
    }
}
