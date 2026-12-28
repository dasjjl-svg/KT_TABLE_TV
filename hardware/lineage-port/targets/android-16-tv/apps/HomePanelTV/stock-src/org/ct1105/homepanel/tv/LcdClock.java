package org.ct1105.homepanel.tv;

/** The original firmware manages the scaler independently. */
final class LcdClock {
    private final StandbyClockView view;
    LcdClock(StandbyClockView view) { this.view = view; }
    void setVisible(boolean show) { view.showFallback(show); }
}
