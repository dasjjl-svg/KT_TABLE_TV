package org.ct1105.homepanel.tv;

import android.view.KeyEvent;

/** Local fallback for KT infrared shortcuts when the global key filter is unavailable. */
public enum HomeRemotePolicy {
    NONE, HOME, ANDROID_SETTINGS;

    public static HomeRemotePolicy shortcut(String device, int code, int scan) {
        if (!"hix5hd2-ir".equals(device)) return NONE;
        if (code == KeyEvent.KEYCODE_MENU && scan == 139) return HOME;
        if (code == KeyEvent.KEYCODE_PROG_GREEN && scan == 399) return ANDROID_SETTINGS;
        return NONE;
    }

    public static boolean firstPress(int action, int repeats, boolean canceled) {
        return action == KeyEvent.ACTION_DOWN && repeats == 0 && !canceled;
    }
}
