package org.ct1105.remotekeys.tv;

/** KT IR Linux scan codes survive even on older builds where both X and Back are BACK. */
final class RemotePolicy {
    static final int EXIT = 174;
    // Observed on the physical remote. The kernel names do not match its legends.
    static final int TV_SCREEN = 139;  // KEY_MENU
    static final int SETTINGS = 399;   // KEY_GREEN, three horizontal bars
    static final int PREVIOUS = 398;   // KEY_RED
    static final int NEXT = 401;       // KEY_BLUE
    static final int EXIT_WINDOW_MS = 2000;
    private String armedPackage;
    private int armedTask;
    private long armedTime;

    static boolean isShortcut(int scan) {
        return scan == EXIT || scan == TV_SCREEN || scan == SETTINGS || isTrackKey(scan);
    }

    static boolean isTrackKey(int scan) {
        return scan == PREVIOUS || scan == NEXT;
    }

    static boolean isMusicApp(String pkg) {
        return "com.metrolist.music.ct1105".equals(pkg) || "com.metrolist.music".equals(pkg)
                || "me.knighthat.kreate".equals(pkg)
                || "com.google.android.apps.youtube.music".equals(pkg)
                || "com.google.android.youtube.tvmusic".equals(pkg);
    }

    static boolean handles(String device, int scan) {
        return "hix5hd2-ir".equals(device) && isShortcut(scan);
    }

    // Only a regular foreground app task, on the local display, owned by
    // the specific app launched from the panel. Never target Home, PiP or split screen.
    static boolean canFit(String owner, String base, String top, int display, int type, int mode) {
        return owner != null && owner.equals(base) && owner.equals(top)
                && display == 0 && type == 1 && (mode == 1 || mode == 5);
    }

    void cancel() {
        armedPackage = null;
    }

    // Call only on the first non-cancelled key-down of a press.
    boolean confirm(String pkg, int taskId, long now) {
        long elapsed = now - armedTime;
        if (pkg != null && pkg.equals(armedPackage) && taskId == armedTask
                && elapsed > 0 && elapsed <= EXIT_WINDOW_MS) {
            cancel();
            return true;
        }
        armedPackage = pkg;
        armedTask = taskId;
        armedTime = now;
        return false;
    }
}
