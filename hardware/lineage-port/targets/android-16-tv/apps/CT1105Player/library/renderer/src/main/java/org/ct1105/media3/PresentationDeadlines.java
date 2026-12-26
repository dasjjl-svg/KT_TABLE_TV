package org.ct1105.media3;

/** One playback-thread instance per codec. Presentation times use the monotonic clock. */
final class PresentationDeadlines {
    private final long padNs;
    private long lastPtsUs = Long.MIN_VALUE;
    private long lastReleaseNs;

    PresentationDeadlines(int padMs) {
        padNs = padMs * 1_000_000L;
    }

    long at(long ptsUs, long releaseNs) {
        if (padNs == 0) return releaseNs;
        long targetNs = releaseNs + padNs;
        if (lastPtsUs != Long.MIN_VALUE) {
            long deltaUs = ptsUs - lastPtsUs;
            long gapNs = targetNs - lastReleaseNs;
            // Preserve distinct 60/59.94 fps source pictures on the CT1105 display clock.
            if (deltaUs >= 16_600 && deltaUs <= 16_750
                    && gapNs < 16_000_000L && gapNs > -40_000_000L) {
                targetNs = lastReleaseNs + 16_683_333L;
            }
        }
        lastPtsUs = ptsUs;
        lastReleaseNs = targetNs;
        return targetNs;
    }

    void reset() {
        lastPtsUs = Long.MIN_VALUE;
        lastReleaseNs = 0;
    }
}
