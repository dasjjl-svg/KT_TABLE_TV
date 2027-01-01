package org.ct1105.remotekeys.tv;

/** Screen-space navigation. No labels, text, artwork or app objects are retained. */
final class MobileNavigationPolicy {
    static final String NETFLIX = "com.netflix.mediaclient";
    static final String COUPANG = "com.coupang.mobile.play";

    static boolean supported(CharSequence pkg) {
        return pkg != null && (NETFLIX.contentEquals(pkg) || COUPANG.contentEquals(pkg));
    }

    static final int LEFT = 1, RIGHT = 2, UP = 3, DOWN = 4;
    static final int HOLD_MS = 580;
    static final int REPEAT_MS = 115;

    static boolean accepts(String task, String root, boolean unlocked, boolean ime, boolean menu) {
        return supported(task) && task.equals(root) && unlocked && !ime && !menu;
    }

    static boolean horizontal(int direction) { return direction == LEFT || direction == RIGHT; }
    static int sign(int direction) { return direction == LEFT || direction == UP ? -1 : 1; }

    static int clamp(int coordinate, int start, int end) {
        return Math.max(start, Math.min(end - 1, coordinate));
    }

    // Prefer overlapping rows/columns. Left/right must not jump to an unrelated carousel.
    // Distances are in pixels relative to the actual window, including in freeform mode.
    static long score(int dir, int l, int t, int r, int b, int nl, int nt, int nr, int nb) {
        boolean x = horizontal(dir);
        int start = x ? l : t, end = x ? r : b;
        int nextStart = x ? nl : nt, nextEnd = x ? nr : nb;
        int cross = x ? t : l, crossEnd = x ? b : r;
        int other = x ? nt : nl, otherEnd = x ? nb : nr;
        int ahead = sign(dir) * (nextStart + nextEnd - start - end);
        if (ahead <= 0) return Long.MAX_VALUE;
        int gap = Math.max(nextStart - end, start - nextEnd);
        int sideGap = Math.max(other - crossEnd, cross - otherEnd);
        if (x && sideGap >= 0) return Long.MAX_VALUE;
        // Ignore the containing card when travelling between its nested controls.
        if (gap < 0 && -gap * 2 > Math.min(end - start, nextEnd - nextStart)) {
            return Long.MAX_VALUE;
        }
        long side = Math.abs((long) other + otherEnd - cross - crossEnd);
        long distance = 2L * Math.max(0, gap) + ahead / 4;
        return distance * distance + side * side / 3 + 8L * Math.max(0, sideGap) * Math.max(0, sideGap);
    }

    static boolean correctBounds(int mode, int width, int height, int screenW, int screenH) {
        if (screenW <= screenH || screenH <= 0 || width <= 0 || height <= 0) return false;
        return mode == 1 || (mode == 5 && height >= width);
    }

    private MobileNavigationPolicy() {}
}
