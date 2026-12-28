package android.media.audiofx;

import android.os.Looper;
import java.util.ArrayList;
import java.util.List;

public class AudioEffect {
    public static final int SUCCESS = 0;
    public static final List<AudioEffect> live = new ArrayList<>();
    public static Class<?> unavailable, rejectEnable, ignoreEnable;
    private boolean enabled;
    public boolean control = true;

    AudioEffect(int session) {
        assert session == 0 : "expected the output mix";
        assert Looper.myLooper() != Looper.getMainLooper() : "effects created on UI thread";
        if (getClass() == unavailable) throw new UnsupportedOperationException();
        live.add(this);
    }

    public boolean hasControl() { return control && live.contains(this); }
    public boolean getEnabled() { return enabled; }

    public int setEnabled(boolean enable) {
        assert hasControl();
        if (enable && getClass() == rejectEnable) {
            rejectEnable = null;
            return -1;
        }
        enabled = enable && getClass() != ignoreEnable;
        return SUCCESS;
    }

    public void release() {
        assert !control || !enabled : "effect still enabled";
        assert live.remove(this) : "duplicate release";
    }
}
