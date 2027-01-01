package org.ct1105.homepanel.tv;

import android.content.Context;
import android.media.audiofx.AudioEffect;
import android.media.audiofx.BassBoost;
import android.media.audiofx.Equalizer;
import android.media.audiofx.LoudnessEnhancer;
import android.os.Handler;
import android.os.Looper;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.function.Consumer;
import org.ct1105.homepanel.tv.SoundTuner.Mode;
import org.ct1105.homepanel.tv.SoundTuner.Result;

public final class SoundTunerTest {
    private static final class MockQbsKernel implements QbsClient.Transport {
        boolean online = true;
        int attempts;
        int rejectStatus = 0;
        int mode = Mode.QBS_TV.code;
        int bass = 0;
        int treble = 0;
        int vocal = 0;
        int drc = 50;
        int vol = 100;
        int flags = QbsClient.DEFAULT_FLAGS;

        @Override
        public QbsClient.State send(char cmd, int value) throws IOException {
            attempts++;
            if (!online) throw new IOException("ct1105_qbsd offline");
            if (rejectStatus != 0) {
                return new QbsClient.State(rejectStatus, mode, bass, treble, vocal,
                        drc, vol, flags, QbsClient.STOCK_VERSION);
            }
            if (cmd == 'A') {
                int m = value & 0xf;
                int b = ((value >> 4) & 0x1f) + QbsClient.TRIM_MIN;
                int t = ((value >> 9) & 0x1f) + QbsClient.TRIM_MIN;
                int v = ((value >> 14) & 0x1f) + QbsClient.TRIM_MIN;
                int d = (value >> 19) & 0x7f;
                int f = (value >> 26) & 0x7;
                Mode target = Mode.fromCode(m);
                mode = m;
                if (target != Mode.CUSTOM) {
                    bass = target.presetBassX2;
                    treble = target.presetTrebleX2;
                    vocal = target.presetVocalX2;
                    drc = target.presetDrc;
                } else {
                    bass = b;
                    treble = t;
                    vocal = v;
                    drc = d;
                }
                flags = f;
                if (target == Mode.QBS_TV || target == Mode.QBS_MUSIC) {
                    flags |= QbsClient.FLAG_SUB_HPF;
                }
            } else if (cmd != '?') {
                throw new IOException("unexpected cmd " + cmd);
            }
            int outFlags = flags | (mode != Mode.FLAT.code ? QbsClient.FLAG_DSP_ACTIVE : 0);
            return new QbsClient.State(0, mode, bass, treble, vocal, drc, vol,
                    outFlags, QbsClient.STOCK_VERSION);
        }
    }

    private final Context storage = new Context();
    private Looper worker;
    private SoundTuner tuner;

    private void restart(QbsClient.Transport transport) {
        restart(transport, () -> null);
    }

    private void restart(QbsClient.Transport transport, SoundTuner.StatusReader reader) {
        AudioEffect.live.clear();
        worker = new Looper();
        tuner = new SoundTuner(storage, new Handler(worker), transport, reader);
        tuner.restore();
        drain();
    }

    private void restart() {
        restart(QbsClient.LOCAL_SOCKET);
    }

    private void drain() {
        worker.drain();
        Looper.getMainLooper().drain();
    }

    private Result call(Consumer<Consumer<Result>> op) {
        List<Result> replies = new ArrayList<>();
        op.accept(result -> {
            assert Looper.myLooper() == Looper.getMainLooper() : "callback off UI thread";
            replies.add(result);
        });
        drain();
        assert replies.size() == 1 : replies.size();
        return replies.get(0);
    }

    private Result check(Mode request, Mode expected, boolean warning) {
        Result result = call(cb -> {
            if (request == null) tuner.current(cb);
            else tuner.select(request, cb);
        });
        assert result.mode == expected : request + " returned " + result.mode;
        assert (result.warning != null) == warning : request + " warning " + result.warning;
        if (expected == Mode.FLAT || result.qbsKernelActive) {
            assert AudioEffect.live.isEmpty() : AudioEffect.live;
        }
        return result;
    }

    private static <T extends AudioEffect> T effect(Class<T> type) {
        T found = null;
        for (AudioEffect effect : AudioEffect.live) {
            if (!type.isInstance(effect)) continue;
            assert found == null : "leaked " + type;
            assert effect.getEnabled() : "disabled " + type;
            found = type.cast(effect);
        }
        return found;
    }

    private static void curve(int... expected) {
        Equalizer eq = effect(Equalizer.class);
        assert eq != null && eq.levels.length == expected.length;
        for (int i = 0; i < expected.length; i++) {
            assert eq.levels[i] == expected[i] : Arrays.toString(eq.levels);
        }
    }

    private void checkQbsFallbackDefault() {
        curve(340, -120, 160, 260, 220);
        assert effect(BassBoost.class).strength == 260;
        assert effect(LoudnessEnhancer.class).gain == 240;
        Result r = check(null, Mode.QBS_TV, false);
        assert !r.qbsKernelActive;
    }

    private void testKernelQbsEngine() {
        MockQbsKernel kernel = new MockQbsKernel();
        // Legacy "HARMAN" preference seamlessly upgrades to authentic QBS_TV
        storage.getSharedPreferences("sound_tuner", Context.MODE_PRIVATE).edit()
                .putString("sound_preset", "HARMAN").apply();
        restart(kernel);
        Result r = check(null, Mode.QBS_TV, false);
        assert r.qbsKernelActive && r.drcStrength == 50 && r.invertRight;
        assert AudioEffect.live.isEmpty();

        // Stock GenieMusic mode (-16 dB DRC = 75%)
        r = check(Mode.QBS_MUSIC, Mode.QBS_MUSIC, false);
        assert r.qbsKernelActive && r.drcStrength == 75 && kernel.mode == Mode.QBS_MUSIC.code;

        // Extended Clear Voice preset
        r = check(Mode.VOICE, Mode.VOICE, false);
        assert r.bassDbX2 == -4 && r.trebleDbX2 == 3 && r.vocalDbX2 == 7 && r.drcStrength == 55;

        // Custom user tuning (Bass +4.0 dB, Treble -1.5 dB, Vocal +2.5 dB, DRC 65%)
        r = call(cb -> tuner.adjustCustom(8, -3, 5, 65, cb));
        assert r.mode == Mode.CUSTOM && r.qbsKernelActive && r.warning == null;
        assert r.bassDbX2 == 8 && r.trebleDbX2 == -3 && r.vocalDbX2 == 5 && r.drcStrength == 65;

        // Toggle Right-channel polarity invert off and verify persistence across restart
        r = call(cb -> tuner.setInvertRight(false, cb));
        assert !r.invertRight && (kernel.flags & QbsClient.FLAG_INVERT_R) == 0;

        restart(kernel);
        r = check(null, Mode.CUSTOM, false);
        assert r.qbsKernelActive && r.bassDbX2 == 8 && r.trebleDbX2 == -3
                && r.vocalDbX2 == 5 && r.drcStrength == 65 && !r.invertRight;

        // Delayed direct-boot helper startup upgrades from software EQ fallback to kernel QBS
        kernel.online = false;
        restart(kernel);
        assert !AudioEffect.live.isEmpty(); // Using fallback EQ initially
        kernel.online = true;
        worker.runDelayed();
        drain();
        assert AudioEffect.live.isEmpty(); // Released software EQ once kernel QBS connected!
        r = check(null, Mode.CUSTOM, false);
        assert r.qbsKernelActive && r.bassDbX2 == 8;

        // Kernel rejection preserves previous working mode
        kernel.rejectStatus = -22;
        r = call(cb -> tuner.select(Mode.NIGHT, cb));
        assert r.mode == Mode.CUSTOM && r.warning != null;
        kernel.rejectStatus = 0;

        // Reset restores canonical QBS_TV + invertRight=true
        r = call(cb -> tuner.resetDefaults(cb));
        assert r.mode == Mode.QBS_TV && r.bassDbX2 == 0 && r.trebleDbX2 == 0
                && r.vocalDbX2 == 0 && r.drcStrength == 50 && r.invertRight;
    }

    private void lateHelper() {
        MockQbsKernel kernel = new MockQbsKernel();
        kernel.online = false;
        storage.getSharedPreferences("sound_tuner", Context.MODE_PRIVATE).edit()
                .putString("sound_preset", "QBS_MUSIC").apply();
        restart(kernel);
        Equalizer fallback = effect(Equalizer.class);
        assert fallback != null;
        for (int i = 0; i < 4; i++) {
            worker.runDelayed();
            assert effect(Equalizer.class) == fallback : "retry restarted the working EQ";
        }
        assert kernel.attempts == 5 : "retry stopped before service startup";
        kernel.online = true;
        worker.runDelayed();
        assert kernel.mode == Mode.QBS_MUSIC.code && kernel.drc == 75;
        assert AudioEffect.live.isEmpty() : "software effects stacked with QBS";
        worker.runDelayed();
        assert kernel.attempts == 6 : "extra retry after success";
    }

    private void changesWhileWaiting() {
        MockQbsKernel kernel = new MockQbsKernel();
        kernel.online = false;
        restart(kernel);
        call(cb -> tuner.adjustCustom(3, 0, 1, 45, cb));
        worker.runDelayed();
        call(cb -> tuner.adjustCustom(-8, 7, -1, 88, cb));
        call(cb -> tuner.setInvertRight(false, cb));
        kernel.online = true;
        worker.runDelayed();
        assert kernel.mode == Mode.CUSTOM.code;
        assert kernel.bass == -8 && kernel.treble == 7 && kernel.vocal == -1;
        assert kernel.drc == 88 && kernel.flags == QbsClient.FLAG_SUB_HPF;
        assert AudioEffect.live.isEmpty();

        kernel.online = false;
        restart(kernel);
        check(Mode.FLAT, Mode.FLAT, false);
        kernel.online = true;
        worker.runDelayed();
        assert kernel.mode == Mode.FLAT.code : "old custom settings revived";
        assert AudioEffect.live.isEmpty();
    }

    private void boundedRestoreAndFocusRecovery() {
        MockQbsKernel kernel = new MockQbsKernel();
        kernel.online = false;
        storage.getSharedPreferences("sound_tuner", Context.MODE_PRIVATE).edit()
                .putString("sound_preset", "VOICE").apply();
        restart(kernel);
        tuner.restore();
        drain();
        Equalizer fallback = effect(Equalizer.class);
        assert fallback != null;
        for (int i = 0; i < 25; i++) worker.runDelayed();
        assert kernel.attempts == 13 : "duplicate restore chain or unbounded polling";
        assert effect(Equalizer.class) == fallback;
        kernel.online = true;
        tuner.restoreIfDisconnected();
        tuner.restoreIfDisconnected();
        drain();
        assert kernel.attempts == 14 && kernel.mode == Mode.VOICE.code;
        assert AudioEffect.live.isEmpty();
    }

    private void firstBootWithoutEq() {
        AudioEffect.unavailable = Equalizer.class;
        restart();
        check(null, Mode.FLAT, false);
        assert AudioEffect.live.isEmpty();
        AudioEffect.unavailable = null;
        worker.runDelayed();
        check(null, Mode.FLAT, false);
    }

    private void presetsFallback() {
        restart();
        check(null, Mode.FLAT, false);
        check(Mode.QBS_TV, Mode.QBS_TV, false);
        restart();
        checkQbsFallbackDefault();
        check(Mode.VOICE, Mode.VOICE, false);
        restart();
        check(null, Mode.VOICE, false);
        curve(-120, -250, 350, 420, 120);
        assert effect(BassBoost.class) == null;
        assert effect(LoudnessEnhancer.class).gain == 350;
        check(Mode.BASS, Mode.BASS, false);
        curve(520, 150, 0, 220, 300);
        assert effect(BassBoost.class).strength == 520;
        assert effect(LoudnessEnhancer.class).gain == 280;

        // Custom tuning also works on software EQ fallback
        Result custom = call(cb -> tuner.adjustCustom(4, 2, 0, 60, cb));
        assert custom.mode == Mode.CUSTOM && !custom.qbsKernelActive && custom.warning == null;
        curve(540, -20, 160, 310, 320);

        check(Mode.FLAT, Mode.FLAT, false);
        restart();
        assert AudioEffect.live.isEmpty() : "explicit flat mode lost on restart";
        check(null, Mode.FLAT, false);
    }

    private void unavailableEffects() {
        AudioEffect.unavailable = BassBoost.class;
        check(Mode.BASS, Mode.BASS, true);
        curve(520, 150, 0, 220, 300);
        assert effect(BassBoost.class) == null;
        assert effect(LoudnessEnhancer.class).gain == 280;
        AudioEffect.unavailable = null;
        AudioEffect.rejectEnable = LoudnessEnhancer.class;
        check(Mode.QBS_TV, Mode.QBS_TV, true);
        assert effect(BassBoost.class).strength == 260;
        assert effect(LoudnessEnhancer.class) == null;

        AudioEffect.rejectEnable = Equalizer.class;
        check(Mode.VOICE, Mode.QBS_TV, true);
        curve(340, -120, 160, 260, 220);
        restart();
        check(null, Mode.QBS_TV, false);
        check(Mode.FLAT, Mode.FLAT, false);
        AudioEffect.unavailable = Equalizer.class;
        check(Mode.BASS, Mode.FLAT, true);
        AudioEffect.unavailable = null;
        restart();
        check(null, Mode.FLAT, false);
        AudioEffect.ignoreEnable = Equalizer.class;
        check(Mode.QBS_TV, Mode.FLAT, true);
        AudioEffect.ignoreEnable = null;
        Equalizer.bands = 3;
        check(Mode.VOICE, Mode.FLAT, true);
        Equalizer.bands = 5;
        Equalizer.limit = 200;
        check(Mode.VOICE, Mode.VOICE, false);
        curve(-120, -200, 200, 200, 120);
        Equalizer.limit = 1500;
    }

    private void recovery() {
        check(Mode.BASS, Mode.BASS, false);
        Equalizer stale = effect(Equalizer.class);
        stale.control = false;
        check(null, Mode.BASS, false);
        assert !AudioEffect.live.contains(stale);
        curve(520, 150, 0, 220, 300);

        AudioEffect.unavailable = Equalizer.class;
        restart();
        assert AudioEffect.live.isEmpty();
        AudioEffect.unavailable = null;
        worker.runDelayed();
        curve(520, 150, 0, 220, 300);

        AudioEffect.unavailable = Equalizer.class;
        restart();
        check(Mode.FLAT, Mode.FLAT, false);
        AudioEffect.unavailable = null;
        worker.runDelayed();
        assert AudioEffect.live.isEmpty();
        storage.getSharedPreferences("sound_tuner", Context.MODE_PRIVATE).edit()
                .putString("sound_preset", "unknown").apply();
        restart();
        check(null, Mode.FLAT, false);
    }

    private static final String PREINIT = "mode=6 (Custom) bass_db_x2=-8 treble_db_x2=7 "
            + "vocal_db_x2=-1 drc=88 vol=100 flags=0x10004 version=0x19100101";

    private static void guarded(Result status) {
        assert status.mode == Mode.CUSTOM && status.qbsKernelActive;
        assert status.bassDbX2 == -8 && status.trebleDbX2 == 7 && status.vocalDbX2 == -1;
        assert status.drcStrength == 88 && !status.invertRight && status.warning != null;
        assert AudioEffect.live.isEmpty() : "Android effects stacked with preinit DSP";
    }

    private void preinitializedDsp() {
        MockQbsKernel kernel = new MockQbsKernel();
        kernel.online = false;
        android.content.SharedPreferences prefs =
                storage.getSharedPreferences("sound_tuner", Context.MODE_PRIVATE);
        prefs.edit().putString("sound_preset", "VOICE").putBoolean("qbs_invert_r", true)
             .putInt("qbs_bass_x2", 2).apply();
        int[] reads = {0};
        android.os.SystemClock.reads = 0;
        restart(kernel, () -> {
            assert Looper.myLooper() == worker;
            reads[0]++;
            return PREINIT;
        });
        guarded(tuner.previewSnapshot());
        assert reads[0] == 1;
        guarded(check(null, Mode.CUSTOM, true));
        guarded(check(Mode.FLAT, Mode.CUSTOM, true));
        guarded(check(Mode.NIGHT, Mode.CUSTOM, true));
        guarded(call(cb -> tuner.adjustCustom(10, -8, 7, 23, cb)));
        guarded(call(cb -> tuner.setInvertRight(true, cb)));
        guarded(call(cb -> tuner.resetDefaults(cb)));
        assert android.os.SystemClock.reads == 1 : "duplicate READ_ONLY log";
        assert kernel.attempts == 7 && reads[0] == 7 : "spurious rollback or status read";
        assert "VOICE".equals(prefs.getString("sound_preset", null));
        assert prefs.getBoolean("qbs_invert_r", false) && prefs.getInt("qbs_bass_x2", 0) == 2;
        assert prefs.getInt("qbs_drc", -1) == -1;
        worker.runDelayed();
        guarded(tuner.previewSnapshot());
        kernel.online = true;
        worker.runDelayed();
        worker.runDelayed();
        assert kernel.attempts == 9 && reads[0] == 8;
        assert kernel.mode == Mode.VOICE.code;
        assert check(null, Mode.VOICE, false).qbsKernelActive;
        assert check(Mode.NIGHT, Mode.NIGHT, false).qbsKernelActive;
        assert reads[0] == 8 && "NIGHT".equals(prefs.getString("sound_preset", null));
        kernel.online = false;
        guarded(check(null, Mode.CUSTOM, true)); // '?' failed, then 'A' failed
        assert reads[0] == 9 && android.os.SystemClock.reads == 4;
        kernel.online = true;
        tuner.restoreIfDisconnected();
        drain();
        assert kernel.mode == Mode.NIGHT.code && tuner.previewSnapshot().warning == null;
        assert reads[0] == 9;
    }

    private void detectDspAfterFallback() {
        MockQbsKernel kernel = new MockQbsKernel();
        kernel.online = false;
        storage.getSharedPreferences("sound_tuner", Context.MODE_PRIVATE)
                .edit().putString("sound_preset", "BASS").apply();
        String[] line = {null};
        for (int event = 0; event < 4; event++) {
            line[0] = null;
            restart(kernel, () -> line[0]);
            assert AudioEffect.live.size() == 3;
            line[0] = PREINIT.replace("0x10004", "0x30004");
            if (event == 0) worker.runDelayed();
            if (event == 1) tuner.restoreIfDisconnected();
            if (event == 2) guarded(check(null, Mode.CUSTOM, true));
            if (event == 3) guarded(check(Mode.FLAT, Mode.CUSTOM, true));
            drain();
            guarded(tuner.previewSnapshot());
            line[0] = null;
            assert !check(null, Mode.BASS, false).qbsKernelActive;
            assert AudioEffect.live.size() == 3;
        }
        restart((cmd, arg) -> null, () -> PREINIT);
        guarded(tuner.previewSnapshot());
        guarded(check(null, Mode.CUSTOM, true));
    }

    private void inaccessibleOrInactiveDsp() {
        MockQbsKernel kernel = new MockQbsKernel();
        kernel.online = false;
        storage.getSharedPreferences("sound_tuner", Context.MODE_PRIVATE)
                .edit().putString("sound_preset", "BASS").apply();
        for (SoundTuner.StatusReader reader : new SoundTuner.StatusReader[] {
                () -> { throw new SecurityException("uid denied"); },
                () -> { throw new IOException("EACCES"); },
                () -> null, () -> "", () -> "flags=0x10004",
                () -> PREINIT.replace("mode=6", "mode=0"),
                () -> PREINIT.replace("mode=6", "mode=7"),
                () -> PREINIT.replace("0x10004", "0x20004"),
                () -> PREINIT.replace("0x10004", "0x4"),
                () -> PREINIT.replace("0x19100101", "0x0"),
                () -> PREINIT.replace("-8", "-13"),
                () -> PREINIT.replace("88", "101"),
                () -> PREINIT.replace("vol=100", "vol=101"),
                () -> PREINIT.replace("88", "99999999999")
        }) {
            restart(kernel, reader);
            Equalizer eq = effect(Equalizer.class);
            assert eq != null;
            worker.runDelayed();
            assert !check(null, Mode.BASS, false).qbsKernelActive;
            assert effect(Equalizer.class) == eq;
            assert !check(Mode.FLAT, Mode.FLAT, false).qbsKernelActive;
            assert !check(Mode.BASS, Mode.BASS, false).qbsKernelActive;
        }
    }

    public static void main(String[] args) {
        assert Mode.QBS_TV.label.equals("표준");
        assert Mode.QBS_MUSIC.label.equals("음악");
        assert Mode.VOICE.label.equals("보컬 강화");
        assert Mode.BASS.label.equals("저음 강화");
        assert Mode.NIGHT.label.equals("야간 모드");
        assert Mode.CUSTOM.label.equals("사용자 조절");
        new SoundTunerTest().preinitializedDsp();
        new SoundTunerTest().detectDspAfterFallback();
        new SoundTunerTest().inaccessibleOrInactiveDsp();
        System.out.println("Startup guard passed: DSP snapshot, no stacked FX or unapplied saves,"
                + " retry, focus, late DSP, rejected/missing sysfs, legacy fallback");
        new SoundTunerTest().testKernelQbsEngine();
        new SoundTunerTest().lateHelper();
        new SoundTunerTest().changesWhileWaiting();
        new SoundTunerTest().boundedRestoreAndFocusRecovery();
        new SoundTunerTest().firstBootWithoutEq();
        SoundTunerTest test = new SoundTunerTest();
        test.presetsFallback();
        test.unavailableEffects();
        test.recovery();
        System.out.println("SoundTuner passed: kernel QBS DSP, custom trims, presets, fallback, recovery");
    }
}
