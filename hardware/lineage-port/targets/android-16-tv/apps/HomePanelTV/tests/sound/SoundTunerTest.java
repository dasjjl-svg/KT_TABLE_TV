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
        AudioEffect.live.clear();
        worker = new Looper();
        tuner = new SoundTuner(storage, new Handler(worker), transport);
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

    public static void main(String[] args) {
        new SoundTunerTest().testKernelQbsEngine();
        new SoundTunerTest().firstBootWithoutEq();
        SoundTunerTest test = new SoundTunerTest();
        test.presetsFallback();
        test.unavailableEffects();
        test.recovery();
        System.out.println("SoundTuner passed: kernel QBS DSP, custom trims, presets, fallback, recovery");
    }
}
