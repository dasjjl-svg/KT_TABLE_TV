package org.ct1105.homepanel.tv;

import android.content.Context;
import android.content.SharedPreferences;
import android.media.audiofx.AudioEffect;
import android.media.audiofx.BassBoost;
import android.media.audiofx.Equalizer;
import android.media.audiofx.LoudnessEnhancer;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;

import java.util.Arrays;
import java.util.function.Consumer;

/** HomePanelApp owns the mix effects so closing Settings doesn't release them.
 *  All preferences and AudioEffect calls are serialized on the audio worker. */
final class SoundTuner {
    private static final String TAG = "SoundTuner";
    private static final String KEY = "sound_preset";
    private static final Mode DEFAULT_MODE = Mode.HARMAN;
    private static final int MIX = 0;

    // SoundTuner curves in mB for the CT1105 LVM bands: 60, 230, 910, 3600, 14000 Hz.
    // The speaker route is excluded by LVM's Virtualizer device check.
    enum Mode {
        FLAT("원음", 0, 0),
        HARMAN("하만카돈 밸런스", 260, 240, 340, -120, 160, 260, 220),
        VOICE("라디오 · 보컬 또렷하게", 0, 350, -120, -250, 350, 420, 120),
        BASS("풍부한 저음 · 음악", 520, 280, 520, 150, 0, 220, 300);

        final String label;
        final short bass;
        final int gain;
        private final int[] bands;

        Mode(String label, int bass, int gain, int... bands) {
            this.label = label;
            this.bass = (short) bass;
            this.gain = gain;
            this.bands = bands;
        }
    }

    static final class Result {
        final Mode mode;
        final String warning;

        Result(Mode mode, String warning) {
            this.mode = mode;
            this.warning = warning;
        }
    }

    private final Context storage;
    private final Handler worker;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private Equalizer eq;
    private BassBoost bass;
    private LoudnessEnhancer loud;
    private Result active = new Result(Mode.FLAT, null);

    SoundTuner(Context storage, Handler worker) {
        this.storage = storage;
        this.worker = worker;
    }

    private SharedPreferences preferences() {
        return storage.getSharedPreferences("sound_tuner", Context.MODE_PRIVATE);
    }

    private Mode saved() {
        try {
            return Mode.valueOf(preferences().getString(KEY, DEFAULT_MODE.name()));
        } catch (IllegalArgumentException | ClassCastException invalid) {
            return DEFAULT_MODE;
        }
    }

    void restore() {
        worker.post(() -> {
            Mode mode = saved();
            if (mode != Mode.FLAT && !activate(mode)) {
                // During direct boot the effects service may still be starting.
                worker.postDelayed(() -> {
                    if (active.mode == Mode.FLAT && saved() == mode) activate(mode);
                }, 5000);
            }
        });
    }

    void current(Consumer<Result> callback) {
        worker.post(() -> {
            // Recover stale handles if the audio server restarted.
            Mode mode = saved();
            if (mode != Mode.FLAT && !enabled(eq)) activate(mode);
            deliver(callback, active);
        });
    }

    void select(Mode mode, Consumer<Result> callback) {
        worker.post(() -> {
            Mode previous = active.mode;
            if (activate(mode)) {
                preferences().edit().putString(KEY, mode.name()).apply();
                deliver(callback, active);
            } else {
                Result failure = active;
                if (previous != Mode.FLAT && previous != mode && activate(previous)) {
                    failure = new Result(previous, "변경하지 못해 이전 모드를 유지합니다.");
                }
                deliver(callback, failure);
            }
        });
    }

    private void deliver(Consumer<Result> callback, Result result) {
        ui.post(() -> callback.accept(result));
    }

    private boolean activate(Mode mode) {
        clear();
        if (mode == Mode.FLAT) {
            active = new Result(mode, null);
            Log.i(TAG, "FLAT: effects released");
            return true;
        }

        try {
            eq = new Equalizer(0, MIX);
            if (!eq.hasControl() || eq.getNumberOfBands() != mode.bands.length) {
                throw new IllegalStateException("Cannot control the five-band EQ");
            }
            short[] range = eq.getBandLevelRange();
            for (short i = 0; i < mode.bands.length; i++) {
                int level = Math.max(range[0], Math.min(range[1], mode.bands[i]));
                eq.setBandLevel(i, (short) level);
            }
            enable(eq);
            // The native engine can round gains. Report its values, not just the request.
            short[] levels = new short[mode.bands.length];
            for (short i = 0; i < levels.length; i++) levels[i] = eq.getBandLevel(i);
            Log.i(TAG, mode + " mix EQ (mB) " + Arrays.toString(levels));
        } catch (RuntimeException failure) {
            Log.w(TAG, "Mix EQ unavailable", failure);
            clear();
            active = new Result(Mode.FLAT, "이퀄라이저를 사용할 수 없어 원음으로 재생합니다.");
            return false;
        }

        if (mode.bass > 0) {
            try {
                bass = new BassBoost(0, MIX);
                if (!bass.hasControl() || !bass.getStrengthSupported()) {
                    throw new IllegalStateException("Bass strength unavailable");
                }
                bass.setStrength(mode.bass);
                enable(bass);
            } catch (RuntimeException unavailable) {
                Log.w(TAG, "Bass boost unavailable", unavailable);
                release(bass);
                bass = null;
            }
        }
        try {
            loud = new LoudnessEnhancer(MIX);
            if (!loud.hasControl()) throw new IllegalStateException("Gain unavailable");
            loud.setTargetGain(mode.gain);
            enable(loud);
        } catch (RuntimeException unavailable) {
            Log.w(TAG, "Loudness enhancer unavailable", unavailable);
            release(loud);
            loud = null;
        }
        boolean partial = (mode.bass > 0 && bass == null) || loud == null;
        active = new Result(mode, partial ? "일부 효과를 지원하지 않아 가능한 효과만 적용했습니다." : null);
        Log.i(TAG, mode + ": EQ on, bass=" + (bass != null) + ", loudness=" + (loud != null));
        return true;
    }

    private static boolean enabled(AudioEffect effect) {
        try {
            return effect != null && effect.hasControl() && effect.getEnabled();
        } catch (RuntimeException disconnected) {
            return false;
        }
    }

    private static void enable(AudioEffect effect) {
        if (effect.setEnabled(true) != AudioEffect.SUCCESS || !enabled(effect)) {
            throw new IllegalStateException("Effect rejected");
        }
    }

    private static void release(AudioEffect effect) {
        if (effect == null) return;
        try {
            if (effect.hasControl()) effect.setEnabled(false);
        } catch (RuntimeException disconnected) {
            Log.w(TAG, "Effect already disconnected", disconnected);
        }
        try {
            effect.release();
        } catch (RuntimeException disconnected) {
            Log.w(TAG, "Effect release failed", disconnected);
        }
    }

    private void clear() {
        release(loud);
        release(bass);
        release(eq);
        loud = null;
        bass = null;
        eq = null;
    }
}
