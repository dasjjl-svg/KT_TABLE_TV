package org.ct1105.homepanel.tv;

import android.content.Context;
import android.media.audiofx.AudioEffect;
import android.media.audiofx.BassBoost;
import android.media.audiofx.Equalizer;
import android.media.audiofx.LoudnessEnhancer;
import android.os.Handler;
import android.os.Looper;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.function.Consumer;
import org.ct1105.homepanel.tv.SoundTuner.Mode;
import org.ct1105.homepanel.tv.SoundTuner.Result;

public final class SoundTunerTest {
    private final Context storage = new Context();
    private Looper worker;
    private SoundTuner tuner;

    private void restart() {
        // Process loss drops native effect handles but keeps the persisted preference.
        AudioEffect.live.clear();
        worker = new Looper();
        tuner = new SoundTuner(storage, new Handler(worker));
        tuner.restore();
        drain();
    }

    private void drain() {
        worker.drain();
        Looper.getMainLooper().drain();
    }

    private void check(Mode request, Mode expected, boolean warning) {
        List<Result> replies = new ArrayList<>();
        Consumer<Result> receive = result -> {
            assert Looper.myLooper() == Looper.getMainLooper() : "callback off UI thread";
            replies.add(result);
        };
        if (request == null) tuner.current(receive);
        else tuner.select(request, receive);
        drain();
        assert replies.size() == 1 : replies.size();
        Result result = replies.get(0);
        assert result.mode == expected : request + " returned " + result.mode;
        assert (result.warning != null) == warning : request + " warning " + result.warning;
        if (expected == Mode.FLAT) assert AudioEffect.live.isEmpty() : AudioEffect.live;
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

    private void checkHarman() {
        // Verify startup already applied the effects before current() can repair them.
        curve(340, -120, 160, 260, 220);
        assert effect(BassBoost.class).strength == 260;
        assert effect(LoudnessEnhancer.class).gain == 240;
        check(null, Mode.HARMAN, false);
    }

    private void firstBootWithoutEq() {
        AudioEffect.unavailable = Equalizer.class;
        restart();
        check(null, Mode.FLAT, true);
        AudioEffect.unavailable = null;
        worker.runDelayed();
        checkHarman();
    }

    private void presets() {
        restart();
        checkHarman();
        check(Mode.HARMAN, Mode.HARMAN, false);
        restart();
        checkHarman();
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
        check(Mode.HARMAN, Mode.HARMAN, true);
        assert effect(BassBoost.class).strength == 260;
        assert effect(LoudnessEnhancer.class) == null;

        // A failed change restores the last working preset and doesn't save the rejected one.
        AudioEffect.rejectEnable = Equalizer.class;
        check(Mode.VOICE, Mode.HARMAN, true);
        curve(340, -120, 160, 260, 220);
        restart();
        check(null, Mode.HARMAN, false);
        check(Mode.FLAT, Mode.FLAT, false);
        AudioEffect.unavailable = Equalizer.class;
        check(Mode.BASS, Mode.FLAT, true);
        AudioEffect.unavailable = null;
        restart();
        check(null, Mode.FLAT, false);
        AudioEffect.ignoreEnable = Equalizer.class;
        check(Mode.HARMAN, Mode.FLAT, true);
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

        // A late retry must not undo an explicit selection of the untreated output.
        AudioEffect.unavailable = Equalizer.class;
        restart();
        check(Mode.FLAT, Mode.FLAT, false);
        AudioEffect.unavailable = null;
        worker.runDelayed();
        assert AudioEffect.live.isEmpty();
        storage.getSharedPreferences("sound_tuner", Context.MODE_PRIVATE).edit()
                .putString("sound_preset", "unknown").apply();
        restart();
        checkHarman();
    }

    public static void main(String[] args) {
        new SoundTunerTest().firstBootWithoutEq();
        SoundTunerTest test = new SoundTunerTest();
        test.presets();
        test.unavailableEffects();
        test.recovery();
        System.out.println("SoundTuner passed: presets, persistence, release, fallback, recovery");
    }
}
