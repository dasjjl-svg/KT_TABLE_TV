package org.ct1105.homepanel.tv;

import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.view.Gravity;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextClock;
import android.widget.TextView;

/** Shared by the remote's manual standby screen and Android's automatic screensaver. */
final class StandbyClockView extends FrameLayout {
    private LinearLayout box;
    private final String hint;
    private final LcdClock lcd;
    private final Runnable shift = this::shiftClock;

    StandbyClockView(Context context, String hint) {
        super(context);
        setBackgroundColor(Color.BLACK);
        this.hint = hint;
        lcd = new LcdClock(this);
    }

    // Do not even construct the two TextClocks while waiting for the scaler.
    void showFallback(boolean show) {
        if (show == (box != null)) return;
        if (!show) {
            removeCallbacks(shift);
            removeView(box);
            box = null;
            return;
        }
        Context context = getContext();
        box = new LinearLayout(context);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);

        TextClock clock = line("HH:mm", 78f, 0xFFE2E8F0);
        clock.setTypeface(Typeface.DEFAULT_BOLD);
        box.addView(clock);
        TextClock date = line("M월 d일 EEEE", 20f, 0xFF94A3B8);
        date.setPadding(0, dp(4), 0, dp(18));
        box.addView(date);

        TextView wakeHint = new TextView(context);
        wakeHint.setText(hint);
        wakeHint.setTextSize(13.5f);
        wakeHint.setTextColor(0xFF475569);
        wakeHint.setGravity(Gravity.CENTER);
        box.addView(wakeHint);
        addView(box, new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT, Gravity.CENTER));
        shiftClock();
    }

    private TextClock line(String format, float size, int color) {
        TextClock line = new TextClock(getContext());
        line.setFormat24Hour(format);
        line.setFormat12Hour(format);
        line.setTextSize(size);
        line.setTextColor(color);
        line.setGravity(Gravity.CENTER);
        line.setFocusable(false);
        return line;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void shiftClock() {
        long now = System.currentTimeMillis();
        int[] offset = GenieCommandPolicy.idlePixelShiftDp(now / 60000L);
        box.setTranslationX(dp(offset[0]));
        box.setTranslationY(dp(offset[1]));
        postDelayed(shift, 60000L - now % 60000L + 50L);
    }

    @Override protected void onWindowVisibilityChanged(int visibility) {
        super.onWindowVisibilityChanged(visibility);
        lcd.setVisible(visibility == VISIBLE && hasWindowFocus());
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        lcd.setVisible(focused && getWindowVisibility() == VISIBLE);
    }

    @Override protected void onDetachedFromWindow() {
        lcd.setVisible(false);
        removeCallbacks(shift);
        super.onDetachedFromWindow();
    }
}
