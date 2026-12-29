package org.ct1105.remotekeys.tv;

import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.view.WindowManager.LayoutParams;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Only the header has a window. The video surface and all four corners stay unobstructed. */
final class WindowChrome {
    private final RemoteKeysService service;
    private final WindowManager windows;
    private View header;
    private final Runnable expand, close;
    private View expandButton, closeButton;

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
        if (height < dp(18) || appBounds.width() < dp(120) || appBounds.height() < dp(36)) return;

        LinearLayout bar = new LinearLayout(service);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setBackgroundColor(Color.TRANSPARENT);
        if (icon != null) {
            ImageView logo = new ImageView(service);
            logo.setImageDrawable(icon);
            bar.addView(logo, dp(18), dp(18));
        }
        TextView label = new TextView(service);
        label.setSingleLine();
        label.setEllipsize(TextUtils.TruncateAt.END);
        label.setTextColor(0xfff6f8ff);
        label.setShadowLayer(dp(2), 0, dp(1), 0xcd000000);
        label.setTypeface(Typeface.DEFAULT_BOLD);
        label.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 14);
        label.setPadding(icon == null ? 0 : dp(6), 0, dp(8), 0);
        label.setText(title);
        bar.addView(label, new LinearLayout.LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f));
        expandButton = button(false, expand);
        closeButton = button(true, close);
        bar.addView(expandButton, dp(30), height);
        bar.addView(closeButton, dp(30), height);
        LayoutParams params = new LayoutParams(appBounds.width(), height,
                LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                LayoutParams.FLAG_NOT_FOCUSABLE | LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT);
        params.setFitInsetsTypes(0);
        params.gravity = Gravity.TOP | Gravity.LEFT;
        params.x = appBounds.left;
        params.y = appBounds.top - height;
        params.setTitle("RemoteKeysWindowBar");
        try {
            windows.addView(bar, params);
            header = bar;
        } catch (RuntimeException failure) {
            hide();
            throw failure;
        }
    }

    private View button(boolean close, Runnable action) {
        View button = new View(service) {
            private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

            @Override protected void onDraw(Canvas canvas) {
                boolean active = isSelected() || isPressed() || isHovered();
                float r = getHeight() * 0.42f, a = r * 0.45f;
                canvas.translate(getWidth() / 2f, getHeight() / 2f);
                if (active) {
                    paint.setColor(0xfff6f8ff);
                    canvas.drawCircle(0, 0, r, paint);
                } else {
                    paint.setShadowLayer(dp(2), 0, dp(1), 0xcd000000);
                }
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
                paint.clearShadowLayer();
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

    void hide() {
        if (header != null) {
            try {
                windows.removeViewImmediate(header);
            } catch (IllegalArgumentException alreadyDetached) {
                // Unbinding can remove the accessibility window first.
            }
            header = null;
        }
        expandButton = closeButton = null;
    }
}
