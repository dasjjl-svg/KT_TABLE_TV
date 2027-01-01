package org.ct1105.homepanel.tv;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import org.ct1105.homepanel.tv.PqTuner.EyeCare;
import org.ct1105.homepanel.tv.PqTuner.Preset;
import org.ct1105.homepanel.tv.PqTuner.Result;

public final class PqTunerTest {
    public static void main(String[] args) {
        assert Preset.STANDARD.label.equals("표준");
        assert Preset.CLEAR.label.equals("또렷한 화면");
        assert Preset.CINEMA.label.equals("부드러운 화면");
        Context storage = new Context();
        Looper worker = new Looper();
        final boolean[] online = {false};
        final int[] hw = {0, 0};

        PqClient.Transport mock = (cmd, val) -> {
            if (!online[0]) throw new IOException("daemon starting");
            if (cmd == 'B') {
                hw[0] = val & 0xff;
                hw[1] = (val >> 8) & 0xff;
            } else if (cmd == 'P') {
                if (val == 99) return new PqClient.State(-22, hw[0], hw[1], 50, 50, 50, 50, 0, 0);
                hw[0] = val;
            } else if (cmd == 'E') {
                hw[1] = val;
            }
            return new PqClient.State(0, hw[0], hw[1], 50, 50, 50, 50, hw[0] == 1 ? 50 : 0, 6);
        };

        /* 1. Direct-boot multi-step retry when ct1105_pqd comes up ~17s later (after 5 retries) */
        PqTuner tuner = new PqTuner(storage, new Handler(worker), mock);
        tuner.restore();
        worker.drain();
        Looper.getMainLooper().drain();

        List<Result> out = new ArrayList<>();
        tuner.current(out::add);
        worker.drain();
        Looper.getMainLooper().drain();
        assert out.size() == 1 && !out.get(0).connected && out.get(0).warning != null;
        assert out.get(0).preset == Preset.STANDARD && out.get(0).eyeCare == EyeCare.OFF;

        for (int i = 0; i < 4; i++) {
            worker.runDelayed();
            assert hw[0] == 0 && hw[1] == 0;
        }
        online[0] = true;
        worker.runDelayed();
        worker.drain();
        Looper.getMainLooper().drain();
        assert hw[0] == Preset.CLEAR.code && hw[1] == EyeCare.OFF.code;

        /* 2. Select preset & Eye-Care independently and verify persistence across process restart */
        out.clear();
        tuner.selectPreset(Preset.VIVID, out::add);
        worker.drain();
        Looper.getMainLooper().drain();
        assert out.get(0).preset == Preset.VIVID && out.get(0).warning == null;

        out.clear();
        tuner.selectEyeCare(EyeCare.STOCK, out::add);
        worker.drain();
        Looper.getMainLooper().drain();
        assert out.get(0).preset == Preset.VIVID && out.get(0).eyeCare == EyeCare.STOCK;
        assert out.get(0).warning == null;

        hw[0] = 0;
        hw[1] = 0;
        Looper worker2 = new Looper();
        PqTuner restarted = new PqTuner(storage, new Handler(worker2), mock);
        restarted.restore();
        worker2.drain();
        Looper.getMainLooper().drain();
        assert hw[0] == Preset.VIVID.code && hw[1] == EyeCare.STOCK.code;
    }
}
