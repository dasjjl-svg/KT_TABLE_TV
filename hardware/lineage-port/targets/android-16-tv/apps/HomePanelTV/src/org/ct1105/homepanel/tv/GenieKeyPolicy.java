package org.ct1105.homepanel.tv;

import android.view.KeyEvent;

/** Android routes several different physical buttons through the global MACRO_4 key. */
public final class GenieKeyPolicy {
    private GenieKeyPolicy() {}

    public enum Target { CLOCK, ANDROID_SETTINGS, VOICE }

    public static Target target(int scan) {
        if (scan == 116 || scan == 142) return Target.CLOCK;
        if (scan == 102) return Target.VOICE; // Physical Genie button on the KT IR remote.
        return Target.ANDROID_SETTINGS;
    }

    public static boolean isShortcutPress(KeyEvent event) {
        return event != null && isShortcutEvent(event.getKeyCode(), event.getAction(),
                event.getRepeatCount(), event.isCanceled());
    }

    public static boolean isShortcutEvent(int code, int action, int repeats, boolean canceled) {
        return code == KeyEvent.KEYCODE_MACRO_4
                && HomeRemotePolicy.firstPress(action, repeats, canceled);
    }
}
