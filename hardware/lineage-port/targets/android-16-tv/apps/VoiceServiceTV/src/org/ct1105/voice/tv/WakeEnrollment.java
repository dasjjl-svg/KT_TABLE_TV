package org.ct1105.voice.tv;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.SystemClock;
import java.io.IOException;
import java.util.Arrays;
import java.util.Base64;

/** Synchronized microphone-thread handoff. A dialog may collect three patterns without triggering AI. */
final class WakeEnrollment {
    private static final String KEY = "pattern_v1";
    static final String READY = "한 번씩 ‘지니야’라고 말한 후 잠시 기다리세요.";
    private final SharedPreferences prefs;
    private final byte[][] samples = new byte[3][];
    private int count;
    private long next, expires;
    private boolean enrolling, reset = true;
    private String message;
    private int level;

    WakeEnrollment(Context context) {
        prefs = context.getSharedPreferences("genie_activation",Context.MODE_PRIVATE);
    }
    static boolean saved(Context c) {
        return c.getSharedPreferences("genie_activation",Context.MODE_PRIVATE).contains(KEY);
    }
    synchronized void forget() {
        cancel();
        prefs.edit().remove(KEY).apply();
        message = "저장한 발음 정보를 지웠습니다.";
    }
    synchronized void begin() {
        cancel();
        enrolling = true;
        message = READY;
        next = SystemClock.elapsedRealtime()+650;
        expires = next+45000;
    }
    synchronized String feedback() { return message; }
    synchronized int strength() { return level; }
    synchronized boolean collecting() { return enrolling; }
    synchronized void cancel() {
        reset = true;
        enrolling = false;
        for (byte[] sample : samples) if (sample != null) Arrays.fill(sample,(byte)0);
        Arrays.fill(samples,null);
        count = level = 0;
    }
    private void load(GenieTemplate matcher) {
        matcher.reset();
        try {
            String data = prefs.getString(KEY,"");
            matcher.setOwner(data.isEmpty() ? null : Base64.getDecoder().decode(data));
        } catch (IllegalArgumentException | IOException e) {
            prefs.edit().remove(KEY).apply();
            try { matcher.setOwner(null); } catch (IOException ignored) {}
        }
        reset = false;
    }
    synchronized boolean observe(GenieTemplate matcher, byte[] frame, double rms, double floor) {
        if (reset) load(matcher);
        if (!enrolling) return matcher.feed(frame);
        long now=SystemClock.elapsedRealtime();
        level = (int)Math.min(100,Math.max(level*.88, Math.max(0, rms-Math.max(10,floor))*20/(floor+10)));
        if (now >= expires) {
            message = "시간이 지났습니다. 기존 설정을 유지합니다. 본체의 마이크 상태를 확인하세요.";
            cancel();
        } else if (now >= next) {
            matcher.feed(frame);
            byte[] sample = matcher.sample();
            if (sample == null) return false;
            samples[count++] = sample;
            matcher.reset();
            next = now+600;
            if (count<3) {
                message = count+" / 3    다시 ‘지니야’라고 말해 주세요.";
            } else {
                try {
                    byte[] encoded=matcher.enroll(samples);
                    prefs.edit().putString(KEY, Base64.getEncoder().encodeToString(encoded)).apply();
                    message = "3 / 3    등록했습니다. 창을 닫고 ‘지니야’라고 불러 보세요.";
                } catch (IOException badPattern) {
                    message = "세 번의 발음이 충분히 비슷하지 않습니다. 기존 설정을 유지합니다.";
                }
                cancel();
            }
        }
        return false;
    }
}
