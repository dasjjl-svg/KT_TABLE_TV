package org.ct1105.homepanel.tv;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import java.io.IOException;
import java.util.function.Consumer;

/** HomePanelApp owns persisted HiPQ Picture Mode & Eye-Care state across reboots. */
final class PqTuner {
    private static final String TAG = "PqTuner";
    private static final String PREFS = "pq_tuner";
    private static final String KEY_PRESET = "picture_preset";
    private static final String KEY_EYECARE = "eye_care";
    static final Preset DEFAULT_PRESET = Preset.CLEAR;
    static final EyeCare DEFAULT_EYECARE = EyeCare.OFF;
    // voice_boot.sh starts ct1105_pqd ~15-20s after HomePanelApp.onCreate() on cold boot.
    private static final long[] RESTORE_RETRY_DELAYS_MS = {
        2000L, 3000L, 3000L, 4000L, 4000L, 4000L, 5000L, 5000L, 10000L, 15000L, 15000L
    };

    enum Preset {
        STANDARD(0, "표준 (원본)"),
        CLEAR(1, "또렷한 화면 (HiPQ)"),
        VIVID(2, "선명한 화면"),
        CINEMA(3, "영화 · 부드럽게");

        final int code;
        final String label;

        Preset(int code, String label) {
            this.code = code;
            this.label = label;
        }

        static Preset fromCode(int code) {
            for (Preset p : values()) {
                if (p.code == code) return p;
            }
            return STANDARD;
        }
    }

    enum EyeCare {
        OFF(0, "꺼짐"),
        SOFT(1, "약하게"),
        STOCK(2, "순정 시력 보호"),
        NIGHT(3, "강하게 · 야간 독서");

        final int code;
        final String label;

        EyeCare(int code, String label) {
            this.code = code;
            this.label = label;
        }

        static EyeCare fromCode(int code) {
            for (EyeCare e : values()) {
                if (e.code == code) return e;
            }
            return OFF;
        }
    }

    static final class Result {
        final Preset preset;
        final EyeCare eyeCare;
        final boolean connected;
        final String warning;

        Result(Preset preset, EyeCare eyeCare, boolean connected, String warning) {
            this.preset = preset;
            this.eyeCare = eyeCare;
            this.connected = connected;
            this.warning = warning;
        }
    }

    private final Context storage;
    private final Handler worker;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private volatile PqClient.Transport transport;
    private volatile Result active = new Result(Preset.STANDARD, EyeCare.OFF, false, null);

    PqTuner(Context storage, Handler worker) {
        this(storage, worker, PqClient.LOCAL_SOCKET);
    }

    PqTuner(Context storage, Handler worker, PqClient.Transport transport) {
        this.storage = storage;
        this.worker = worker;
        this.transport = transport;
    }

    void setTransportForTest(PqClient.Transport custom) {
        this.transport = custom == null ? PqClient.LOCAL_SOCKET : custom;
    }

    private SharedPreferences preferences() {
        return storage.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    Preset savedPreset() {
        try {
            return Preset.valueOf(preferences().getString(KEY_PRESET, DEFAULT_PRESET.name()));
        } catch (IllegalArgumentException | ClassCastException invalid) {
            return DEFAULT_PRESET;
        }
    }

    EyeCare savedEyeCare() {
        try {
            return EyeCare.valueOf(preferences().getString(KEY_EYECARE, DEFAULT_EYECARE.name()));
        } catch (IllegalArgumentException | ClassCastException invalid) {
            return DEFAULT_EYECARE;
        }
    }

    void restore() {
        worker.post(() -> {
            Preset preset = savedPreset();
            EyeCare eyeCare = savedEyeCare();
            if (!applyCombined(preset, eyeCare, true)) {
                scheduleRestoreRetry(preset, eyeCare, 0);
            }
        });
    }

    void restoreIfDisconnected() {
        worker.post(() -> {
            if (!active.connected) {
                applyCombined(savedPreset(), savedEyeCare(), true);
            }
        });
    }

    private void scheduleRestoreRetry(Preset preset, EyeCare eyeCare, int attempt) {
        if (attempt >= RESTORE_RETRY_DELAYS_MS.length) {
            return;
        }
        worker.postDelayed(() -> {
            if (active.connected || savedPreset() != preset || savedEyeCare() != eyeCare) {
                return;
            }
            boolean hasMore = attempt + 1 < RESTORE_RETRY_DELAYS_MS.length;
            if (!applyCombined(preset, eyeCare, hasMore) && hasMore) {
                scheduleRestoreRetry(preset, eyeCare, attempt + 1);
            }
        }, RESTORE_RETRY_DELAYS_MS[attempt]);
    }

    // The preview can run on a Binder thread. Never trigger an engine restore on focus.
    Result previewSnapshot() { return active; }

    void current(Consumer<Result> callback) {
        worker.post(() -> {
            Preset wantPreset = savedPreset();
            EyeCare wantEye = savedEyeCare();
            if (!active.connected) {
                applyCombined(wantPreset, wantEye, false);
            } else {
                queryHardware();
            }
            deliver(callback, active);
        });
    }

    void selectPreset(Preset preset, Consumer<Result> callback) {
        worker.post(() -> {
            if (sendCommand('P', preset.code, "화질 모드를 변경하지 못해 이전 설정을 유지합니다.")) {
                preferences().edit().putString(KEY_PRESET, preset.name()).apply();
            }
            deliver(callback, active);
        });
    }

    void selectEyeCare(EyeCare eyeCare, Consumer<Result> callback) {
        worker.post(() -> {
            if (sendCommand('E', eyeCare.code, "시력 보호를 변경하지 못해 이전 설정을 유지합니다.")) {
                preferences().edit().putString(KEY_EYECARE, eyeCare.name()).apply();
            }
            deliver(callback, active);
        });
    }

    private void deliver(Consumer<Result> callback, Result result) {
        if (callback != null) {
            ui.post(() -> callback.accept(result));
        }
    }

    private boolean applyCombined(Preset preset, EyeCare eyeCare, boolean quietUnavailable) {
        int packed = (preset.code & 0xff) | ((eyeCare.code & 0xff) << 8);
        return sendCommand('B', packed, "화질 엔진에 연결할 수 없어 원본 화면으로 표시합니다.", quietUnavailable);
    }

    private boolean queryHardware() {
        return sendCommand('?', 0, "화질 엔진에 연결할 수 없어 원본 화면으로 표시합니다.", false);
    }

    private boolean sendCommand(char cmd, int arg, String errorNotice) {
        return sendCommand(cmd, arg, errorNotice, false);
    }

    private boolean sendCommand(char cmd, int arg, String errorNotice, boolean quietUnavailable) {
        try {
            PqClient.State state = transport.send(cmd, arg);
            if (state == null) {
                throw new IOException("Null PQ state");
            }
            Preset hwPreset = Preset.fromCode(state.preset);
            EyeCare hwEye = EyeCare.fromCode(state.eyecare);
            if (state.status != 0) {
                Log.w(TAG, "PQ command " + cmd + " returned " + state.status);
                active = new Result(hwPreset, hwEye, true, errorNotice);
                return false;
            }
            active = new Result(hwPreset, hwEye, true, null);
            Log.i(TAG, "HiPQ active: preset=" + hwPreset + " eyeCare=" + hwEye
                    + " sharp=" + state.sharpness + " flags=0x" + Integer.toHexString(state.flags));
            return true;
        } catch (IOException | RuntimeException unavailable) {
            if (!quietUnavailable) {
                Log.w(TAG, "HiPQ helper unavailable", unavailable);
            }
            if (active.connected) {
                active = new Result(active.preset, active.eyeCare, false, errorNotice);
            } else {
                active = new Result(Preset.STANDARD, EyeCare.OFF, false,
                        "화질 엔진에 연결할 수 없어 원본 화면으로 표시합니다.");
            }
            return false;
        }
    }
}
