package org.ct1105.remotekeys.tv;

/** The keyboard can outlive a specific 16:9 window's header and its inset listener. */
final class CornerPolicy {
    private boolean keyboard, inset, hasInsets;

    void keyboard(boolean visible) { keyboard = visible; }

    void insets(boolean visible) {
        hasInsets = true;
        inset = visible;
    }

    void detach() {
        hasInsets = false;
        inset = false;
    }

    boolean showLower() { return hasInsets && !keyboard && !inset; }
}
