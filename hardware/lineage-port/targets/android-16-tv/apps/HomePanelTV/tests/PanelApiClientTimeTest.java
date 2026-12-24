package org.ct1105.homepanel.tv;

import java.util.Locale;
import java.util.TimeZone;

public final class PanelApiClientTimeTest {
    private PanelApiClientTimeTest() {}

    private static void check(boolean cond, String msg) {
        if (!cond) throw new AssertionError(msg);
    }

    private static void epoch(String timestamp, long expected) {
        long actual = PanelApiClient.parseInstantMillis(timestamp);
        if (actual != expected) throw new AssertionError(timestamp + ": " + actual + " != " + expected);
    }

    public static void run() {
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

            // Sub-zero & -0.0 normalization, concise Korean weather condition labels, and preset modes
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
                check(actual.length() <= 6, "Forecast label must fit 2-row cell without ellipsis: " + actual);
            }

            check("스마트".equals(PanelApiClient.presetModeKorean("smart")), "smart preset mode");
            check("터보".equals(PanelApiClient.presetModeKorean("turbo")), "turbo preset mode");
            check("강풍".equals(PanelApiClient.presetModeKorean("max")), "max preset mode");
            check("일반".equals(PanelApiClient.presetModeKorean("normal")), "normal preset mode");
            check("유아풍".equals(PanelApiClient.presetModeKorean("baby")), "baby preset mode");
            check("취침".equals(PanelApiClient.presetModeKorean("sleep")), "sleep preset mode");
            check("자동".equals(PanelApiClient.presetModeKorean("auto")), "auto preset mode");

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

            PanelApiClient client = new PanelApiClient();
            client.clearSession();
            check(client.ensureWebViewSetCookie(null) == null, "Null config must return null Set-Cookie");
            check(client.ensureWebViewSetCookie(new PanelApiClient.Config("http://192.168.35.83:4181", "")) == null,
                    "Empty deviceToken must return null Set-Cookie");
        } finally {
            TimeZone.setDefault(originalZone);
            Locale.setDefault(originalLocale);
        }
    }
}
