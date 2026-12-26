package org.ct1105.remotekeys.tv;

import android.accessibilityservice.AccessibilityService;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.Point;
import android.graphics.Rect;
import android.graphics.RectF;
import android.os.Build;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;

/** A single, non-interactive focus outline. Called on the accessibility service's main thread. */
final class MusicFocusRing {
    private final AccessibilityService service;
    private WindowManager windows;
    private RingView ring;
    private WindowManager.LayoutParams layout;

    MusicFocusRing(AccessibilityService service) {
        this.service = service;
    }

    void show(Rect bounds) {
        if (bounds == null || bounds.isEmpty()) {
            hide();
            return;
        }
        try {
            if (windows == null) windows = service.getSystemService(WindowManager.class);
            Rect screen = screenBounds();
            Rect box = new Rect(bounds);
            if (!box.intersect(screen)) {
                hide();
                return;
            }

            // Node bounds already use screen pixels. Only the extra clearance is in dp.
            float density = service.getResources().getDisplayMetrics().density;
            int margin = Math.round(7f * density);
            box.inset(-margin, -margin);
            box.intersect(screen);
            box.offset(-screen.left, -screen.top);
            if (isShowing() && layout.x == box.left && layout.y == box.top
                    && layout.width == box.width() && layout.height == box.height()) return;

            if (ring == null) {
                ring = new RingView(service, density);
                layout = new WindowManager.LayoutParams(
                        WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                        WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                                | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                                | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                        PixelFormat.TRANSLUCENT);
                layout.gravity = Gravity.TOP | Gravity.LEFT;
                if (Build.VERSION.SDK_INT >= 30) {
                    layout.setFitInsetsTypes(0);
                    layout.layoutInDisplayCutoutMode =
                            WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
                }
            }
            layout.x = box.left;
            layout.y = box.top;
            layout.width = box.width();
            layout.height = box.height();
            if (ring.getParent() == null) windows.addView(ring, layout);
            else windows.updateViewLayout(ring, layout);
            ring.setVisibility(View.VISIBLE);
        } catch (RuntimeException unavailable) {
            // The service token or the display may disappear while switching apps.
            hide();
        }
    }

    @SuppressWarnings("deprecation")
    private Rect screenBounds() {
        if (Build.VERSION.SDK_INT >= 30) return windows.getCurrentWindowMetrics().getBounds();
        Point size = new Point();
        windows.getDefaultDisplay().getRealSize(size);
        return new Rect(0, 0, size.x, size.y);
    }

    void hide() {
        if (ring == null) return;
        try {
            ring.setVisibility(View.GONE);
            if (ring.getParent() != null) windows.removeViewImmediate(ring);
        } catch (RuntimeException unavailable) {
            // Retain any still-attached view for a retry instead of creating a second window.
            if (ring.getParent() != null) return;
        }
        ring = null;
        layout = null;
        windows = null;
    }

    boolean isShowing() {
        return ring != null && ring.getParent() != null && ring.getVisibility() == View.VISIBLE;
    }

    private static final class RingView extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF rect = new RectF();
        private final float density;

        RingView(AccessibilityService service, float density) {
            super(service);
            this.density = density;
            setFocusable(false);
            setClickable(false);
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        }

        @Override protected void onDraw(Canvas canvas) {
            float half = Math.min(getWidth(), getHeight()) / 2f;
            float radius = Math.min(11f * density, half);
            float edge = Math.min(2f * density, half * 0.4f);
            float highlight = Math.min(3f * density, half * 0.6f);
            rect.set(0f, 0f, getWidth(), getHeight());
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(0x1FFFFFFF);
            canvas.drawRoundRect(rect, radius, radius, paint);

            // Both strokes stay inside the window, even at the edges of the screen.
            paint.setStyle(Paint.Style.STROKE);
            paint.setColor(0xE6000000);
            paint.setStrokeWidth(edge);
            rect.inset(edge / 2f, edge / 2f);
            radius -= edge / 2f;
            canvas.drawRoundRect(rect, radius, radius, paint);
            float inset = (edge + highlight) / 2f;
            rect.inset(inset, inset);
            radius -= inset;
            paint.setColor(0xFFFFFFFF);
            paint.setStrokeWidth(highlight);
            canvas.drawRoundRect(rect, radius, radius, paint);
        }
    }
}
