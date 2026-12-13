package org.ct1105.homepanel.tv;

/**
 * Pure Java startup volume memory policy for CT1105-SB.
 * Ensures previous non-zero volume is remembered across power cycles and startup never begins at 0.
 */
public final class VolumePolicy {
    public static final int DEFAULT_PERCENT = 60;

    private VolumePolicy() {}

    public static int defaultVolumeForMax(int maxVolume) {
        if (maxVolume <= 0) return 0;
        int computed = Math.round(maxVolume * (DEFAULT_PERCENT / 100.0f));
        return Math.max(1, Math.min(maxVolume, computed));
    }

    /**
     * Resolves the target STREAM_MUSIC volume on startup:
     * - Restores savedVolume when savedVolume > 0 (clamped to 1..maxVolume)
     * - Falls back to 60% of maxVolume (never 0) when savedVolume <= 0
     */
    public static int resolveSpeakerStartupVolume(int systemSpeaker, int saved, int max) {
        return resolveStartupVolume(systemSpeaker > 0 ? systemSpeaker : saved, max);
    }

    public static int resolveStartupVolume(int savedVolume, int maxVolume) {
        if (maxVolume <= 0) return 0;
        if (savedVolume > 0) {
            return Math.max(1, Math.min(maxVolume, savedVolume));
        }
        return defaultVolumeForMax(maxVolume);
    }

    /**
     * Only positive unmuted stream volumes overwrite the remembered startup volume,
     * so muting or dropping to 0 before power-off never causes the next boot to start at 0.
     */
    public static boolean shouldPersistVolume(int newVolume, boolean muted) {
        return !muted && newVolume > 0;
    }

    public static int parseSavedVolume(String raw) {
        if (raw == null) return -1;
        String trimmed = raw.trim();
        if (trimmed.isEmpty()) return -1;
        try {
            int val = Integer.parseInt(trimmed);
            return val > 0 ? val : -1;
        } catch (NumberFormatException ignored) {
            return -1;
        }
    }
}
