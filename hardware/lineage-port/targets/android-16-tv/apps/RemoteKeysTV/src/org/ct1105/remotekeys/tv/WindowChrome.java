package org.ct1105.remotekeys.tv;

import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.view.WindowManager.LayoutParams;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayList;

/** Three narrow windows leave the player surface and its input focus alone. */
final class WindowChrome {
    private static final int BACKGROUND = 0xff090b10;
    private final RemoteKeysService service;
    private final WindowManager windows;
    private final ArrayList<View> attached = new ArrayList<>(3);
    private final Runnable expand, close;
    private View expandButton, closeButton, lowerCorners;
    private final CornerPolicy cornersPolicy = new CornerPolicy();

    WindowChrome(RemoteKeysService service, Runnable expand, Runnable close) {
        this.service = service;
        windows = service.getSystemService(WindowManager.class);
        this.expand = expand;
        this.close = close;
    }

    private int dp(int value) {
        return Math.round(value * service.getResources().getDisplayMetrics().density);
    }

    void show(Rect appBounds, int headerTop, String title, Drawable icon) {
        hide();
        if (appBounds == null || appBounds.isEmpty() || headerTop < 0 || TextUtils.isEmpty(title)
                || !windows.getMaximumWindowMetrics().getBounds().contains(appBounds)) return;
        int height = Math.min(dp(28), appBounds.top - headerTop);
        int radius = dp(18);
        if (height < dp(18) || appBounds.width() < dp(120) || appBounds.height() < 2 * radius) return;

        LinearLayout bar = new LinearLayout(service);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setBackgroundColor(BACKGROUND);
        if (icon != null) {
            ImageView logo = new ImageView(service);
            logo.setImageDrawable(icon);
            bar.addView(logo, dp(18), dp(18));
        }
        TextView label = new TextView(service);
        label.setSingleLine();
        label.setEllipsize(TextUtils.TruncateAt.END);
        label.setTextColor(0xfff6f8ff);
        label.setTypeface(Typeface.DEFAULT_BOLD);
        label.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 14);
        label.setPadding(icon == null ? 0 : dp(6), 0, dp(8), 0);
        label.setText(title);
        bar.addView(label, new LinearLayout.LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f));
        expandButton = button(false, expand);
        closeButton = button(true, close);
        bar.addView(expandButton, dp(30), height);
        bar.addView(closeButton, dp(30), height);
        // Accessibility windows sit above the input method. Keep the header attached
        // as an insets observer even while the lower mask is invisible, so closing
        // the keyboard restores the corners without a task switch.
        lowerCorners = corners(true);
        View current = lowerCorners;
        updateLowerCorners();
        bar.setOnApplyWindowInsetsListener((v, insets) -> {
            if (current == lowerCorners) {
                cornersPolicy.insets(insets.isVisible(WindowInsets.Type.ime()));
                updateLowerCorners();
            }
            return insets;
        });
        try {
            add(bar, appBounds, appBounds.top - height, height, true);
            add(corners(false), appBounds, appBounds.top, radius, false);
            add(lowerCorners, appBounds, appBounds.bottom - radius, radius, false);
        } catch (RuntimeException failure) {
            hide();
            throw failure;
        }
    }

    private void add(View view, Rect bounds, int y, int height, boolean interactive) {
        LayoutParams params = new LayoutParams(bounds.width(), height, LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                LayoutParams.FLAG_NOT_FOCUSABLE | LayoutParams.FLAG_LAYOUT_IN_SCREEN
                        | (interactive ? 0 : LayoutParams.FLAG_NOT_TOUCHABLE), PixelFormat.TRANSLUCENT);
        params.setFitInsetsTypes(0);
        params.gravity = Gravity.TOP | Gravity.LEFT;
        params.x = bounds.left;
        params.y = y;
        params.setTitle(interactive ? "RemoteKeysWindowBar" : "RemoteKeysWindowCorners");
        windows.addView(view, params);
        attached.add(view);
    }

    private View corners(boolean bottom) {
        return new View(service) {
            private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
            private final Path mask = new Path();

            @Override protected void onSizeChanged(int w, int h, int oldW, int oldH) {
                paint.setColor(BACKGROUND);
                mask.reset();
                mask.moveTo(0, 0);
                mask.lineTo(0, h);
                mask.arcTo(0, 0, 2 * h, 2 * h, 180, 90, false);
                mask.close();
            }

            @Override protected void onDraw(Canvas canvas) {
                if (bottom) canvas.scale(1, -1, 0, getHeight() / 2f);
                canvas.drawPath(mask, paint);
                canvas.scale(-1, 1, getWidth() / 2f, 0);
                canvas.drawPath(mask, paint);
            }
        };
    }

    private View button(boolean close, Runnable action) {
        View button = new View(service) {
            private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

            @Override protected void onDraw(Canvas canvas) {
                boolean active = isSelected() || isPressed() || isHovered();
                float r = getHeight() * 0.42f, a = r * 0.45f;
                canvas.translate(getWidth() / 2f, getHeight() / 2f);
                paint.setColor(active ? 0xfff6f8ff : 0xff2d323e);
                canvas.drawCircle(0, 0, r, paint);
                paint.setColor(active ? 0xff102444 : 0xfff6f8ff);
                paint.setStrokeCap(Paint.Cap.ROUND);
                paint.setStrokeWidth(r * 0.14f);
                if (close) {
                    canvas.drawLine(-a, -a, a, a, paint);
                    canvas.drawLine(-a, a, a, -a, paint);
                } else {
                    for (int i = 0; i < 4; i++) {
                        canvas.drawLine(-a, -a, -a, -a * 0.4f, paint);
                        canvas.drawLine(-a, -a, -a * 0.4f, -a, paint);
                        canvas.rotate(90);
                    }
                }
            }
        };
        button.setContentDescription(close ? "닫기" : "전체 화면으로 확대");
        button.setOnClickListener(v -> action.run());
        return button;
    }

    void select(int which) {
        selectButton(expandButton, which == 0);
        selectButton(closeButton, which == 1);
    }

    private void selectButton(View button, boolean active) {
        if (button == null || button.isSelected() == active) return;
        button.setSelected(active);
        float scale = active ? 1.1f : 1f;
        button.animate().scaleX(scale).scaleY(scale).setDuration(125).start();
    }

    void keyboardVisible(boolean visible) {
        cornersPolicy.keyboard(visible);
        updateLowerCorners();
    }

    private void updateLowerCorners() {
        if (lowerCorners != null) {
            lowerCorners.setVisibility(cornersPolicy.showLower() ? View.VISIBLE : View.INVISIBLE);
        }
    }

    void hide() {
        lowerCorners = null;
        cornersPolicy.detach();
        for (View view : attached) {
            try {
                windows.removeViewImmediate(view);
            } catch (IllegalArgumentException alreadyDetached) {
                // Unbinding can remove the accessibility windows first.
            }
        }
        attached.clear();
        expandButton = closeButton = null;
    }
}
