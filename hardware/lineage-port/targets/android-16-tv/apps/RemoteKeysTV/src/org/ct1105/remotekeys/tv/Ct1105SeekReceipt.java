package org.ct1105.remotekeys.tv;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/** Shared with the ROM's read-only MediaSession clock. All comparisons are on one seek. */
final class Ct1105SeekReceipt {
    static final long MAGIC = 0x4354313235534545L;
    static final int SIZE = 176;
    static final int START = 0x40000000;
    static final int MASK = START - 1;
    static final long EPOCH_US = 1000000000000L;
    final long id, issuedMs, goalMs, keyframeMs, audioMs, doneMs;
    final boolean paused;

    private Ct1105SeekReceipt(ByteBuffer b) {
        id = b.getLong(8);
        goalMs = b.getLong(24);
        issuedMs = b.getLong(32);
        paused = b.getLong(40) == 1;
        keyframeMs = (b.getLong(72) - EPOCH_US) / 1000;
        // Use the first successfully delivered audio sample, never the controller request.
        audioMs = (b.getLong(136) - EPOCH_US) / 1000;
        doneMs = Math.max(b.getLong(160), b.getLong(168));
    }

    static Ct1105SeekReceipt parse(byte[] bytes, long now) {
        if (bytes == null || bytes.length != SIZE) return null;
        ByteBuffer b = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN);
        long id = b.getLong(8), from = b.getLong(16), goal = b.getLong(24);
        long at = b.getLong(32), mode = b.getLong(40);
        int token = (int)id & MASK;
        if (b.getLong(0) != MAGIC || id <= 0 || token == 0 || from < 0 || from > 86400000L
                || goal <= 0 || goal > 86400000L || Math.abs(goal - from) != 10000
                || at <= 0 || at > now || now - at > 4000 || (mode != 0 && mode != 1)
                || b.getLong(48) != (MAGIC ^ id ^ from ^ goal ^ at ^ mode)
                || b.getInt(56) != (token | START)) return null;
        long target = EPOCH_US + goal * 1000;
        for (int i = 64; i <= 112; i += 48) {
            long done = b.getLong(i == 64 ? 160 : 168);
            long first = b.getLong(i + 8), last = b.getLong(i + 16);
            long out = b.getLong(i + 24);
            if (b.getInt(i) != 3 || b.getInt(i + 4) != token || done < at || done > now
                    || done - at > 3700 || first < EPOCH_US || first > target
                    || target - first > 12000000 || last < first || last > out
                    || out < target || b.getLong(i + 32) < 0) return null;
        }
        long video = b.getLong(88), audio = b.getLong(136), hz = b.getLong(152);
        if (Math.abs(b.getLong(72) - b.getLong(120)) > 350000
                || b.getLong(80) != video || video - target > 50000
                || hz < 8000 || hz > 96000 || audio - target > (999999 + hz) / hz) return null;
        return new Ct1105SeekReceipt(b);
    }

    boolean staleKeyframe(long appPosition) {
        return keyframeMs == appPosition && keyframeMs < audioMs;
    }
}
