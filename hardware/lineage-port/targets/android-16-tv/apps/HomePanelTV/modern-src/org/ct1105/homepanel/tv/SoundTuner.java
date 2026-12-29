package org.ct1105.homepanel.tv;

import android.content.Context;
import android.content.SharedPreferences;
import android.media.audiofx.AudioEffect;
import android.media.audiofx.BassBoost;
import android.media.audiofx.Equalizer;
import android.media.audiofx.LoudnessEnhancer;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import java.io.BufferedReader;
import java.io.FileReader;
import java.io.IOException;
import java.util.Arrays;
import java.util.function.Consumer;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * HomePanelApp owns the CT1105-SB QBS Multiband Audio DSP state across reboots.
 * Primary backend: root ct1105_qbsd -> /dev/ct1105-qbs (exact KT stock Q5.27 QBS engine).
 * Fallback backend: Android global output mix 5-band Equalizer + BassBoost + LoudnessEnhancer
 * when running on an older kernel without /dev/ct1105-qbs.
 */
final class SoundTuner {
    private static final String TAG = "SoundTuner";
    private static final String PREFS = "sound_tuner";
    private static final String KEY_MODE = "sound_preset";
    private static final String KEY_BASS = "qbs_bass_x2";
    private static final String KEY_TREBLE = "qbs_treble_x2";
    private static final String KEY_VOCAL = "qbs_vocal_x2";
    private static final String KEY_DRC = "qbs_drc";
    private static final String KEY_INVERT_R = "qbs_invert_r";
    static final Mode DEFAULT_MODE = Mode.FLAT;
    private static final int MIX = 0;
    // The QBS and HiPQ helpers start together, often 15–20 s after the launcher.
    // Stop polling after 70 s so older kernels can stay on the software effects.
    private static final long[] RESTORE_RETRY_DELAYS_MS = {
        2000L, 3000L, 3000L, 4000L, 4000L, 4000L, 5000L, 5000L, 10000L, 15000L, 15000L
    };

    // Fallback curves in mB for CT1105 LVM bands: 60, 230, 910, 3600, 14000 Hz.
    enum Mode {
        FLAT(0, "원음", 0, 0, 0, 50, 0, 0),
        QBS_TV(1, "순정 QBS · 표준", 0, 0, 0, 50, 260, 240, 340, -120, 160, 260, 220),
        QBS_MUSIC(2, "순정 QBS · 지니뮤직", 0, 0, 0, 75, 320, 300, 380, -100, 140, 280, 260),
        VOICE(3, "또렷한 음성 · 보컬", -4, 3, 7, 55, 0, 350, -120, -250, 350, 420, 120),
        BASS(4, "풍부한 저음 · 음악", 6, 2, 0, 55, 520, 280, 520, 150, 0, 220, 300),
        NIGHT(5, "야간 볼륨 평준화", -6, 0, 4, 85, 0, 420, -240, -180, 260, 300, 100),
        CUSTOM(6, "사용자 조절 (QBS 튜닝)", 0, 0, 0, 50, 260, 240, 340, -120, 160, 260, 220);

        final int code;
        final String label;
        final int presetBassX2;
        final int presetTrebleX2;
        final int presetVocalX2;
        final int presetDrc;
        final short fallbackBass;
        final int fallbackGain;
        private final int[] fallbackBands;

        Mode(int code, String label, int presetBassX2, int presetTrebleX2,
             int presetVocalX2, int presetDrc,
             int fallbackBass, int fallbackGain, int... fallbackBands) {
            this.code = code;
            this.label = label;
            this.presetBassX2 = presetBassX2;
            this.presetTrebleX2 = presetTrebleX2;
            this.presetVocalX2 = presetVocalX2;
            this.presetDrc = presetDrc;
            this.fallbackBass = (short) fallbackBass;
            this.fallbackGain = fallbackGain;
            this.fallbackBands = fallbackBands;
        }

        static Mode fromCode(int code) {
            for (Mode m : values()) {
                if (m.code == code) return m;
            }
            return QBS_TV;
        }

        static Mode parseSaved(String raw) {
            if (raw == null) return DEFAULT_MODE;
            if ("HARMAN".equals(raw)) return QBS_TV;
            try {
                return Mode.valueOf(raw);
            } catch (IllegalArgumentException invalid) {
                return DEFAULT_MODE;
            }
        }
    }

    static final class Config {
        final Mode mode;
        final int bassDbX2;
        final int trebleDbX2;
        final int vocalDbX2;
        final int drcStrength;
        final boolean invertRight;

        Config(Mode mode, int bassDbX2, int trebleDbX2, int vocalDbX2,
               int drcStrength, boolean invertRight) {
            this.mode = mode == null ? DEFAULT_MODE : mode;
            this.bassDbX2 = clamp(bassDbX2, QbsClient.TRIM_MIN, QbsClient.TRIM_MAX);
            this.trebleDbX2 = clamp(trebleDbX2, QbsClient.TRIM_MIN, QbsClient.TRIM_MAX);
            this.vocalDbX2 = clamp(vocalDbX2, QbsClient.TRIM_MIN, QbsClient.TRIM_MAX);
            this.drcStrength = clamp(drcStrength, 0, QbsClient.DRC_MAX);
            this.invertRight = invertRight;
        }

        Config withPreset(Mode next) {
            if (next == Mode.CUSTOM) {
                return new Config(Mode.CUSTOM, bassDbX2, trebleDbX2, vocalDbX2, drcStrength, invertRight);
            }
            return new Config(next, next.presetBassX2, next.presetTrebleX2,
                    next.presetVocalX2, next.presetDrc, invertRight);
        }
    }

    static final class Result {
        final Mode mode;
        final int bassDbX2;
        final int trebleDbX2;
        final int vocalDbX2;
        final int drcStrength;
        final boolean invertRight;
        final boolean qbsKernelActive;
        final String warning;

        Result(Mode mode, int bassDbX2, int trebleDbX2, int vocalDbX2,
               int drcStrength, boolean invertRight, boolean qbsKernelActive, String warning) {
            this.mode = mode;
            this.bassDbX2 = bassDbX2;
            this.trebleDbX2 = trebleDbX2;
            this.vocalDbX2 = vocalDbX2;
            this.drcStrength = drcStrength;
            this.invertRight = invertRight;
            this.qbsKernelActive = qbsKernelActive;
            this.warning = warning;
        }

        Config toConfig() {
            return new Config(mode, bassDbX2, trebleDbX2, vocalDbX2, drcStrength, invertRight);
        }
    }

    interface StatusReader {
        String read() throws IOException;
    }

    private static String readKernelStatus() throws IOException {
        try (BufferedReader in = new BufferedReader(
                new FileReader("/sys/bus/platform/devices/snd_ct1105_aiao/qbs"))) {
            return in.readLine();
        }
    }

    // ct1105_aiao qbs_show. TX2_RUNNING is independent of DSP_ACTIVE.
    private static final Pattern DRIVER_STATUS = Pattern.compile(
            "mode=([0-9]+) \\([^)]+\\) bass_db_x2=(-?[0-9]+) treble_db_x2=(-?[0-9]+)"
          + " vocal_db_x2=(-?[0-9]+) drc=([0-9]+) vol=([0-9]+)"
          + " flags=0x([0-9a-fA-F]+) version=0x([0-9a-fA-F]+)");

    private final Context storage;
    private final StatusReader status;
    // Worker only. A pre-initialized DSP can be active before qbsd accepts writes.
    private boolean kernelReadOnly;
    private final Handler worker;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private volatile QbsClient.Transport transport;
    private Equalizer eq;
    private BassBoost bass;
    private LoudnessEnhancer loud;
    private int restoreGeneration;
    private volatile Result active = new Result(Mode.FLAT, 0, 0, 0, 50, true, false, null);

    SoundTuner(Context storage, Handler worker) {
        this(storage, worker, QbsClient.LOCAL_SOCKET);
    }

    SoundTuner(Context storage, Handler worker, QbsClient.Transport transport) {
        this(storage, worker, transport, SoundTuner::readKernelStatus);
    }

    SoundTuner(Context storage, Handler worker, QbsClient.Transport transport, StatusReader status) {
        this.storage = storage;
        this.status = status;
        this.worker = worker;
        this.transport = transport == null ? QbsClient.LOCAL_SOCKET : transport;
    }

    void setTransportForTest(QbsClient.Transport custom) {
        this.transport = custom == null ? QbsClient.LOCAL_SOCKET : custom;
    }

    private static int clamp(int v, int lo, int hi) {
        return Math.max(lo, Math.min(hi, v));
    }

    private SharedPreferences preferences() {
        return storage.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    private Config loadSavedConfig() {
        SharedPreferences p = preferences();
        Mode mode;
        try {
            mode = Mode.parseSaved(p.getString(KEY_MODE, DEFAULT_MODE.name()));
        } catch (ClassCastException invalid) {
            mode = DEFAULT_MODE;
        }
        boolean invR = true;
        try {
            invR = p.getBoolean(KEY_INVERT_R, true);
        } catch (ClassCastException ignored) {}
        if (mode != Mode.CUSTOM) {
            return new Config(mode, mode.presetBassX2, mode.presetTrebleX2,
                    mode.presetVocalX2, mode.presetDrc, invR);
        }
        int b = 0, t = 0, v = 0, d = 50;
        try {
            b = p.getInt(KEY_BASS, 0);
            t = p.getInt(KEY_TREBLE, 0);
            v = p.getInt(KEY_VOCAL, 0);
            d = p.getInt(KEY_DRC, 50);
        } catch (ClassCastException ignored) {}
        return new Config(Mode.CUSTOM, b, t, v, d, invR);
    }

    private void saveConfig(Config cfg) {
        SharedPreferences.Editor ed = preferences().edit()
                .putString(KEY_MODE, cfg.mode.name())
                .putBoolean(KEY_INVERT_R, cfg.invertRight);
        if (cfg.mode == Mode.CUSTOM) {
            ed.putInt(KEY_BASS, cfg.bassDbX2)
              .putInt(KEY_TREBLE, cfg.trebleDbX2)
              .putInt(KEY_VOCAL, cfg.vocalDbX2)
              .putInt(KEY_DRC, cfg.drcStrength);
        }
        ed.apply();
    }

    private boolean helperConnected() {
        return active.qbsKernelActive && !kernelReadOnly;
    }

    void restore() {
        worker.post(() -> {
            int generation = ++restoreGeneration;
            activate(loadSavedConfig());
            if (!helperConnected()) scheduleRestoreRetry(generation, 0);
        });
    }

    private void scheduleRestoreRetry(int generation, int attempt) {
        if (attempt >= RESTORE_RETRY_DELAYS_MS.length) return;
        worker.postDelayed(() -> {
            if (generation != restoreGeneration || helperConnected()) return;
            // Changes made on the fallback backend, including custom trims and
            // polarity, must supersede the values read when boot began.
            recover(loadSavedConfig());
            if (!helperConnected()) scheduleRestoreRetry(generation, attempt + 1);
        }, RESTORE_RETRY_DELAYS_MS[attempt]);
    }

    void restoreIfDisconnected() {
        worker.post(() -> {
            if (!helperConnected()) tryActivateKernel(loadSavedConfig());
        });
    }

    // The preview can run on a Binder thread. Never trigger an engine restore on focus.
    Result previewSnapshot() { return active; }

    void current(Consumer<Result> callback) {
        worker.post(() -> {
            Config cfg = loadSavedConfig();
            if (helperConnected()) {
                if (!refreshKernel()) activate(cfg);
            } else {
                recover(cfg);
            }
            deliver(callback, active);
        });
    }

    private void recover(Config cfg) {
        if (tryActivateKernel(cfg) == KernelOutcome.UNAVAILABLE
                && (kernelReadOnly || (cfg.mode != Mode.FLAT && !enabled(eq)))) {
            activateFallback(cfg);
        }
    }

    void select(Mode mode, Consumer<Result> callback) {
        worker.post(() -> {
            Config base = active.mode == Mode.CUSTOM ? active.toConfig() : loadSavedConfig();
            applyChange(base.withPreset(mode), callback);
        });
    }

    void adjustCustom(int bassDbX2, int trebleDbX2, int vocalDbX2,
                      int drcStrength, Consumer<Result> callback) {
        worker.post(() -> {
            Config currentCfg = active.toConfig();
            Config next = new Config(Mode.CUSTOM, bassDbX2, trebleDbX2,
                    vocalDbX2, drcStrength, currentCfg.invertRight);
            applyChange(next, callback);
        });
    }

    void setInvertRight(boolean invertRight, Consumer<Result> callback) {
        worker.post(() -> {
            Config cur = active.toConfig();
            Config next = new Config(cur.mode, cur.bassDbX2, cur.trebleDbX2,
                    cur.vocalDbX2, cur.drcStrength, invertRight);
            applyChange(next, callback);
        });
    }

    void resetDefaults(Consumer<Result> callback) {
        worker.post(() -> {
            Config def = new Config(Mode.QBS_TV, 0, 0, 0, 50, true);
            applyChange(def, callback);
        });
    }

    private void applyChange(Config requested, Consumer<Result> callback) {
        Config previous = active.toConfig();
        boolean hadActive = active.qbsKernelActive || previous.mode != Mode.FLAT;
        if (activate(requested)) {
            saveConfig(active.toConfig());
            deliver(callback, active);
        } else {
            Result failure = active;
            if (hadActive && !kernelReadOnly && (!previous.mode.equals(requested.mode) || active.qbsKernelActive)
                    && activate(previous)) {
                failure = new Result(active.mode, active.bassDbX2, active.trebleDbX2,
                        active.vocalDbX2, active.drcStrength, active.invertRight,
                        active.qbsKernelActive, "변경하지 못해 이전 모드를 유지합니다.");
                active = failure;
            }
            deliver(callback, kernelReadOnly ? active : failure);
        }
    }

    private void deliver(Consumer<Result> callback, Result result) {
        if (callback != null) {
            ui.post(() -> callback.accept(result));
        }
    }

    private enum KernelOutcome {
        APPLIED,
        REJECTED,
        READ_ONLY,
        UNAVAILABLE
    }

    private boolean refreshKernel() {
        try {
            QbsClient.State st = transport.send('?', 0);
            if (st == null || st.status != 0) return false;
            clear();
            kernelReadOnly = false;
            active = stateToResult(st, null);
            return true;
        } catch (IOException | RuntimeException disconnected) {
            return false;
        }
    }

    private KernelOutcome tryActivateKernel(Config cfg) {
        int flags = QbsClient.FLAG_SUB_HPF | (cfg.invertRight ? QbsClient.FLAG_INVERT_R : 0);
        int packed = QbsClient.packAtomic(cfg.mode.code, cfg.bassDbX2, cfg.trebleDbX2,
                cfg.vocalDbX2, cfg.drcStrength, flags);
        try {
            QbsClient.State st = transport.send('A', packed);
            if (st == null) return helperUnavailable();
            kernelReadOnly = false;
            if (st.status != 0) {
                if ((st.flags & QbsClient.FLAG_DSP_ACTIVE) != 0) clear();
                Log.w(TAG, "QBS helper rejected command: status=" + st.status);
                active = stateToResult(st, "QBS 설정을 적용하지 못했습니다.");
                return KernelOutcome.REJECTED;
            }
            // Release Android AudioFlinger effects so clean PCM reaches the kernel QBS DSP.
            clear();
            active = stateToResult(st, null);
            Log.i(TAG, "Kernel QBS active: mode=" + active.mode
                    + " bass=" + (active.bassDbX2 * 0.5f) + "dB"
                    + " treble=" + (active.trebleDbX2 * 0.5f) + "dB"
                    + " vocal=" + (active.vocalDbX2 * 0.5f) + "dB"
                    + " drc=" + active.drcStrength + "%"
                    + " invR=" + active.invertRight
                    + " elapsedMs=" + SystemClock.elapsedRealtime());
            return KernelOutcome.APPLIED;
        } catch (IOException | RuntimeException unavailable) {
            return helperUnavailable();
        }
    }

    // Only consult the driver after a failed helper request, on the same worker.
    // A read-only snapshot is never an acknowledgement of a requested change.
    private KernelOutcome helperUnavailable() {
        QbsClient.State st;
        try {
            String line = status.read();
            if (line == null) return KernelOutcome.UNAVAILABLE;
            Matcher m = DRIVER_STATUS.matcher(line);
            if (!m.matches()) return KernelOutcome.UNAVAILABLE;
            st = new QbsClient.State(0, Integer.parseInt(m.group(1)),
                    Integer.parseInt(m.group(2)), Integer.parseInt(m.group(3)),
                    Integer.parseInt(m.group(4)), Integer.parseInt(m.group(5)),
                    Integer.parseInt(m.group(6)), Integer.parseInt(m.group(7), 16),
                    Integer.parseInt(m.group(8), 16));
        } catch (IOException | SecurityException | NumberFormatException unavailable) {
            return KernelOutcome.UNAVAILABLE;
        }
        if (st.version != QbsClient.STOCK_VERSION
                || (st.flags & QbsClient.FLAG_DSP_ACTIVE) == 0
                || st.mode <= Mode.FLAT.code || st.mode > Mode.CUSTOM.code
                || st.bassDbX2 < QbsClient.TRIM_MIN || st.bassDbX2 > QbsClient.TRIM_MAX
                || st.trebleDbX2 < QbsClient.TRIM_MIN || st.trebleDbX2 > QbsClient.TRIM_MAX
                || st.vocalDbX2 < QbsClient.TRIM_MIN || st.vocalDbX2 > QbsClient.TRIM_MAX
                || st.drcStrength > QbsClient.DRC_MAX || st.qbsVolume > QbsClient.VOL_MAX) {
            return KernelOutcome.UNAVAILABLE;
        }
        clear();
        active = stateToResult(st, "QBS 서비스에 연결하는 중입니다. 현재 설정을 유지합니다.");
        if (!kernelReadOnly) {
            Log.i(TAG, "Kernel QBS READ_ONLY: mode=" + active.mode
                    + " elapsedMs=" + SystemClock.elapsedRealtime());
        }
        kernelReadOnly = true;
        return KernelOutcome.READ_ONLY;
    }

    private static Result stateToResult(QbsClient.State st, String warning) {
        Mode hwMode = Mode.fromCode(st.mode);
        boolean invR = (st.flags & QbsClient.FLAG_INVERT_R) != 0;
        return new Result(hwMode, st.bassDbX2, st.trebleDbX2, st.vocalDbX2,
                st.drcStrength, invR, true, warning);
    }

    private boolean activate(Config cfg) {
        KernelOutcome k = tryActivateKernel(cfg);
        if (k == KernelOutcome.APPLIED) return true;
        if (k != KernelOutcome.UNAVAILABLE) return false;
        return activateFallback(cfg);
    }

    private static int[] buildFallbackBands(Config cfg) {
        if (cfg.mode != Mode.CUSTOM) {
            return cfg.mode.fallbackBands;
        }
        int[] base = Mode.QBS_TV.fallbackBands;
        return new int[] {
            base[0] + cfg.bassDbX2 * 50,
            base[1] + cfg.bassDbX2 * 25,
            base[2] + cfg.vocalDbX2 * 25,
            base[3] + cfg.vocalDbX2 * 40 + cfg.trebleDbX2 * 25,
            base[4] + cfg.trebleDbX2 * 50
        };
    }

    private static short buildFallbackBass(Config cfg) {
        if (cfg.mode != Mode.CUSTOM) return cfg.mode.fallbackBass;
        return (short) clamp(260 + cfg.bassDbX2 * 25, 0, 1000);
    }

    private static int buildFallbackGain(Config cfg) {
        if (cfg.mode != Mode.CUSTOM) return cfg.mode.fallbackGain;
        return clamp(cfg.drcStrength * 5, 0, 600);
    }

    private boolean activateFallback(Config cfg) {
        kernelReadOnly = false;
        clear();
        if (cfg.mode == Mode.FLAT) {
            active = new Result(Mode.FLAT, 0, 0, 0, 50, cfg.invertRight, false, null);
            Log.i(TAG, "FLAT: effects released");
            return true;
        }

        int[] targetBands = buildFallbackBands(cfg);
        short targetBass = buildFallbackBass(cfg);
        int targetGain = buildFallbackGain(cfg);

        try {
            eq = new Equalizer(0, MIX);
            if (!eq.hasControl() || eq.getNumberOfBands() != targetBands.length) {
                throw new IllegalStateException("Cannot control the five-band EQ");
            }
            short[] range = eq.getBandLevelRange();
            for (short i = 0; i < targetBands.length; i++) {
                int level = Math.max(range[0], Math.min(range[1], targetBands[i]));
                eq.setBandLevel(i, (short) level);
            }
            enable(eq);
            short[] levels = new short[targetBands.length];
            for (short i = 0; i < levels.length; i++) levels[i] = eq.getBandLevel(i);
            Log.i(TAG, cfg.mode + " fallback mix EQ (mB) " + Arrays.toString(levels));
        } catch (RuntimeException failure) {
            Log.w(TAG, "Mix EQ unavailable", failure);
            clear();
            active = new Result(Mode.FLAT, 0, 0, 0, 50, cfg.invertRight, false,
                    "이퀄라이저를 사용할 수 없어 원음으로 재생합니다.");
            return false;
        }

        if (targetBass > 0) {
            try {
                bass = new BassBoost(0, MIX);
                if (!bass.hasControl() || !bass.getStrengthSupported()) {
                    throw new IllegalStateException("Bass strength unavailable");
                }
                bass.setStrength(targetBass);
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
            loud.setTargetGain(targetGain);
            enable(loud);
        } catch (RuntimeException unavailable) {
            Log.w(TAG, "Loudness enhancer unavailable", unavailable);
            release(loud);
            loud = null;
        }
        boolean partial = (targetBass > 0 && bass == null) || loud == null;
        active = new Result(cfg.mode, cfg.bassDbX2, cfg.trebleDbX2, cfg.vocalDbX2,
                cfg.drcStrength, cfg.invertRight, false,
                partial ? "일부 효과를 지원하지 않아 가능한 효과만 적용했습니다." : null);
        Log.i(TAG, cfg.mode + ": fallback EQ on, bass=" + (bass != null) + ", loudness=" + (loud != null));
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
