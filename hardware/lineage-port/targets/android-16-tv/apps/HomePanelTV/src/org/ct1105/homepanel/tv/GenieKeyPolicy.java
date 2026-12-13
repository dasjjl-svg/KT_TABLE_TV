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
}
