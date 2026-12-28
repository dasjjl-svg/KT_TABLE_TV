package org.ct1105.homepanel.tv;

import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.Shader;
import android.graphics.drawable.Drawable;

/** A shared, density-independent settings badge for the app list and pinned shortcuts. */
final class SettingsIcon extends Drawable {
    private final int size;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path plate = new Path();
    private final Shader finish = new LinearGradient(26, 0, 38, 64,
            0xffa3b1c5, 0xff566580, Shader.TileMode.CLAMP);
    private final Shader inset = new LinearGradient(32, 24, 32, 40,
            0xff495a73, 0xff8391a7, Shader.TileMode.CLAMP);
    private int alpha = 255;

    SettingsIcon(int size) {
        this.size = size;
        plate.moveTo(32, 0);
        plate.cubicTo(57, 0, 64, 7, 64, 32);
        plate.cubicTo(64, 57, 57, 64, 32, 64);
        plate.cubicTo(7, 64, 0, 57, 0, 32);
        plate.cubicTo(0, 7, 7, 0, 32, 0);
        plate.close();
    }

    private void gear(Canvas c, float y, int color) {
        paint.setColor(color);
        paint.setAlpha(alpha);
        c.save();
        c.translate(32, y);
        for (int i = 0; i < 4; i++) {
            c.drawRoundRect(-4.6f, -22.5f, 4.6f, 22.5f, 2.4f, 2.4f, paint);
            c.rotate(45);
        }
        c.drawCircle(0, 0, 17.2f, paint);
        c.restore();
    }

    @Override public void draw(Canvas c) {
        Rect b = getBounds();
        c.save();
        c.translate(b.left, b.top);
        c.scale(b.width() / 64f, b.height() / 64f);
        paint.setAlpha(alpha);
        paint.setShader(finish);
        c.drawPath(plate, paint);
        paint.setShader(null);
        gear(c, 33.5f, 0xff53627b);
        gear(c, 32, 0xffffffff);
        paint.setShader(inset);
        c.drawCircle(32, 32, 8.1f, paint);
        c.restore();
    }

    @Override public int getIntrinsicWidth() { return size; }
    @Override public int getIntrinsicHeight() { return size; }
    @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
    @Override public void setAlpha(int alpha) { this.alpha = alpha; invalidateSelf(); }
    @Override public void setColorFilter(ColorFilter filter) { paint.setColorFilter(filter); invalidateSelf(); }
}
