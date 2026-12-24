package org.ct1105.homepanel.tv;

import android.view.KeyEvent;

/** Accepts just the first awake down event of each physical Genie press. */
public final class GenieKeyPolicy {
    private GenieKeyPolicy() {}

    public static boolean isVoicePress(int code, int action, int repeats, boolean canceled,
            boolean beganFromNonInteractive) {
        return code == KeyEvent.KEYCODE_MACRO_4 && action == KeyEvent.ACTION_DOWN
                && repeats == 0 && !canceled && !beganFromNonInteractive;
    }

    /**
     * Accepts a physical G / 홈 / 지니 / 음성 GLOBAL_BUTTON broadcast on initial ACTION_DOWN
     * (or when EXTRA_KEY_EVENT is absent), ignoring key-up, repeats, and canceled events.
     */
    public static boolean isGlobalHomePress(KeyEvent event) {
        if (event == null) return true;
        return isGlobalHomeKeyEvent(
                event.getKeyCode(), event.getAction(), event.getRepeatCount(), event.isCanceled());
    }

    public static boolean isGlobalHomeKeyEvent(int code, int action, int repeats, boolean canceled) {
        return code == KeyEvent.KEYCODE_MACRO_4
                && action == KeyEvent.ACTION_DOWN
                && repeats == 0
                && !canceled;
    }
}
