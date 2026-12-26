package org.ct1105.remotekeys.tv;

import android.animation.ValueAnimator;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Rect;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.media.AudioManager;
import android.os.Handler;
import android.util.Log;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.view.WindowManager.LayoutParams;
import android.view.animation.DecelerateInterpolator;

/** Remote-only volume feedback. Do not change global volume policy or claim other input devices. */
final class VolumeHud {
    private final RemoteKeysService service;
    private final Handler main;
    private final AudioManager audio;
    private final WindowManager windows;
    private final Runnable dismiss = this::hide;
    private Meter meter;
    private long muteDown = -1;

    VolumeHud(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
        audio = service.getSystemService(AudioManager.class);
        windows = service.getSystemService(WindowManager.class);
    }

    boolean key(KeyEvent event) {
        int key = event.getKeyCode();
        if (key != KeyEvent.KEYCODE_VOLUME_UP && key != KeyEvent.KEYCODE_VOLUME_DOWN
                && key != KeyEvent.KEYCODE_VOLUME_MUTE) return false;
        InputDevice device = event.getDevice();
        if (device == null || !"hix5hd2-ir".equals(device.getName()) || audio == null) return false;
        if (event.getAction() != KeyEvent.ACTION_DOWN || event.isCanceled()) {
            if (key == KeyEvent.KEYCODE_VOLUME_MUTE) muteDown = -1;
            return true;
        }
        boolean mute = key == KeyEvent.KEYCODE_VOLUME_MUTE;
        if (mute && (event.getRepeatCount() != 0 || muteDown == event.getDownTime())) return true;
        try {
            if (audio.isVolumeFixed() || audio.getMode() != AudioManager.MODE_NORMAL) return false;
            int direction = mute ? AudioManager.ADJUST_TOGGLE_MUTE
                    : key == KeyEvent.KEYCODE_VOLUME_UP ? AudioManager.ADJUST_RAISE : AudioManager.ADJUST_LOWER;
            audio.adjustStreamVolume(AudioManager.STREAM_MUSIC, direction, 0);
            if (mute) muteDown = event.getDownTime();
        } catch (RuntimeException unavailable) {
            return false;
        }
        try {
            if (!service.refreshQuickVolume()) show();
        } catch (RuntimeException unavailable) {
            // The volume already changed. Never let a failed decoration apply it twice.
            hide();
            Log.w("RemoteKeysTV", "Volume feedback unavailable", unavailable);
        }
        return true;
    }

    private int dp(int n) { return Math.round(n * service.getResources().getDisplayMetrics().density); }

    private void show() {
        int stream = AudioManager.STREAM_MUSIC;
        int level = audio.getStreamVolume(stream);
        int max = Math.max(1, audio.getStreamMaxVolume(stream));
        boolean silent = audio.isStreamMute(stream) || level == 0;
        boolean first = meter == null;
        if (first) {
            LayoutParams lp = new LayoutParams(dp(54), dp(236), LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                    LayoutParams.FLAG_NOT_FOCUSABLE | LayoutParams.FLAG_NOT_TOUCHABLE, PixelFormat.TRANSLUCENT);
            Rect area = service.panelArea();
            lp.flags |= LayoutParams.FLAG_LAYOUT_IN_SCREEN;
            lp.setFitInsetsTypes(0);
            lp.gravity = Gravity.TOP | Gravity.LEFT;
            lp.x = area.right - lp.width - dp(14);
            lp.y = area.centerY() - lp.height / 2;
            lp.windowAnimations = 0;
            lp.setTitle("RemoteKeysVolume");
            Meter view = new Meter();
            windows.addView(view, lp);
            meter = view;
            view.setTranslationX(dp(26));
            view.animate().translationX(0).setDuration(155).setInterpolator(new DecelerateInterpolator()).start();
        }
        meter.bind(level, max, silent, first);
        main.removeCallbacks(dismiss);
        main.postDelayed(dismiss, 1850);
    }

    void hide() {
        main.removeCallbacks(dismiss);
        if (meter == null) return;
        meter.animate().cancel();
        meter.slide.cancel();
        try { windows.removeViewImmediate(meter); } catch (IllegalArgumentException detached) {}
        meter = null;
    }

    private final class Meter extends View {
        private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path speaker = new Path();
        private final ValueAnimator slide = new ValueAnimator();
        private String label;
        private float fill;
        private boolean silent;

        Meter() {
            super(service);
            speaker.moveTo(16, 204); speaker.lineTo(21, 204); speaker.lineTo(27, 199);
            speaker.lineTo(27, 219); speaker.lineTo(21, 214); speaker.lineTo(16, 214); speaker.close();
            ink.setStrokeCap(Paint.Cap.ROUND);
            ink.setStrokeJoin(Paint.Join.ROUND);
            ink.setTextAlign(Paint.Align.CENTER);
            ink.setTypeface(Typeface.DEFAULT_BOLD);
            ink.setTextSize(17f);
            slide.setDuration(95);
            slide.addUpdateListener(a -> { fill = (float) a.getAnimatedValue(); invalidate(); });
        }

        void bind(int level, int max, boolean muted, boolean first) {
            silent = muted;
            label = Integer.toString(muted ? 0 : level);
            setContentDescription(muted ? "음소거" : "미디어 음량 " + level + " / " + max);
            float target = muted ? 0 : level / (float) max;
            slide.cancel();
            if (first) fill = target;
            else {
                slide.setFloatValues(fill, target);
                slide.start();
            }
            invalidate();
        }

        @Override protected void onDraw(Canvas c) {
            c.save();
            c.scale(getWidth() / 54f, getHeight() / 236f);
            ink.setStyle(Paint.Style.FILL);
            ink.setColor(0xFF1C202A);
            c.drawRoundRect(0, 0, 54, 236, 27, 27, ink);
            ink.setStyle(Paint.Style.STROKE);
            ink.setStrokeWidth(1);
            ink.setColor(0xFF343B48);
            c.drawRoundRect(.5f, .5f, 53.5f, 235.5f, 27, 27, ink);
            ink.setStyle(Paint.Style.FILL);
            ink.setColor(0xFFF6F8FF);
            c.drawText(label, 27, 32, ink);
            ink.setColor(0xFF343A47);
            c.drawRoundRect(13, 45, 41, 188, 14, 14, ink);
            if (fill > 0) {
                ink.setColor(0xFF9BC2FF);
                c.drawRoundRect(13, 188 - Math.max(5, 143 * fill), 41, 188, 14, 14, ink);
            }
            ink.setColor(silent ? 0xFFFFA59C : 0xFFF4F7FF);
            c.drawPath(speaker, ink);
            ink.setStrokeWidth(2);
            ink.setStyle(Paint.Style.STROKE);
            if (silent) {
                c.drawLine(32, 206, 38, 212, ink);
                c.drawLine(32, 212, 38, 206, ink);
            } else {
                c.drawArc(24, 203, 33, 215, -56, 112, false, ink);
                c.drawArc(20, 199, 38, 219, -52, 104, false, ink);
            }
            c.restore();
        }
    }
}
