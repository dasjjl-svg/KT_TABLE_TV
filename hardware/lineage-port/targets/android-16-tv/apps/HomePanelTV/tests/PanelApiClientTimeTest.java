package org.ct1105.homepanel.tv;

import java.util.Locale;
import java.util.TimeZone;

public final class PanelApiClientTimeTest {
    private PanelApiClientTimeTest() {}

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
        } finally {
            TimeZone.setDefault(originalZone);
            Locale.setDefault(originalLocale);
        }
    }
}
