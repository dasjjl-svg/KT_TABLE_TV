package org.ct1105.homepanel.tv;

import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.RadialGradient;
import android.graphics.Rect;
import android.graphics.Shader;
import android.graphics.drawable.Drawable;

/** The same static background tracks the LCD and HDMI aspect ratios without a bitmap cache. */
final class PanelBackdrop extends Drawable {
    private static final Shader.TileMode CLAMP = Shader.TileMode.CLAMP;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.DITHER_FLAG);
    private final Path horizon = new Path(), fold = new Path(), near = new Path();
    private final Shader glow = new RadialGradient(742, 402, 565,
            new int[]{0xFF303C86, 0xFF14204C, 0xFF080D21, 0xFF030409},
            new float[]{0, .46f, .78f, 1}, CLAMP);
    private final Shader blue = new LinearGradient(400, 245, 539, 553,
            new int[]{0xFF76D5FF, 0xFF388BFF, 0xFF334AE8, 0xFF231C78, 0xFF0D0F30},
            new float[]{0, .23f, .44f, .69f, 1}, CLAMP);
    private final Shader violet = new LinearGradient(670, 556, 943, 287,
            new int[]{0xFF131236, 0xFF3D2FA8, 0xFF9171F9, 0xFFBBB5FF},
            new float[]{0, .46f, .83f, 1}, CLAMP);
    private final Shader front = new RadialGradient(811, 763, 379,
            new int[]{0xFF04061B, 0xFF0E1749, 0xFF233B9F, 0xFF4F97FF, 0xFF9AE3FF},
            new float[]{0, .6f, .83f, .965f, 1}, CLAMP);
    private final Shader shade;
    private final boolean drawer;

    PanelBackdrop(boolean drawer) {
        this.drawer = drawer;
        // Keep the upper band and the room controls quiet, including under long labels.
        shade = new LinearGradient(170, 0, 720, 0, 0xFF05060D, 0x0005060D, CLAMP);
        horizon.moveTo(0, 430);
        horizon.cubicTo(273, 585, 450, 347, 609, 281);
        horizon.cubicTo(762, 217, 856, 275, 960, 137);
        horizon.lineTo(960, 540);
        horizon.lineTo(0, 540);
        horizon.close();
        fold.moveTo(370, 540);
        fold.cubicTo(580, 450, 712, 498, 792, 344);
        fold.cubicTo(850, 233, 860, 211, 960, 182);
        fold.lineTo(960, 540);
        fold.close();
        near.moveTo(445, 540);
        near.cubicTo(640, 474, 703, 340, 861, 394);
        near.cubicTo(903, 408, 937, 441, 960, 479);
        near.lineTo(960, 540);
        near.close();
    }

    @Override public void draw(Canvas c) {
        Rect area = getBounds();
        int saved = c.save();
        c.translate(area.left, area.top);
        c.scale(area.width() / 960f, area.height() / 540f);
        paint.setShader(glow);
        c.drawRect(0, 0, 960, 540, paint);
        paint.setShader(blue);
        c.drawPath(horizon, paint);
        paint.setShader(violet);
        c.drawPath(fold, paint);
        paint.setShader(front);
        c.drawPath(near, paint);
        paint.setShader(shade);
        c.drawRect(0, 0, 960, 540, paint);
        if (drawer) c.drawColor(0xB9000000);
        c.restoreToCount(saved);
    }

    @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); invalidateSelf(); }
    @Override public void setColorFilter(ColorFilter filter) { paint.setColorFilter(filter); invalidateSelf(); }
    @Override public int getOpacity() { return PixelFormat.OPAQUE; }
}
