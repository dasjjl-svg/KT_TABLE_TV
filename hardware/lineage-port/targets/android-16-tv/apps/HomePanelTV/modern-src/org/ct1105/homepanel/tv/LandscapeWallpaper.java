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
import java.util.Random;

/** A static 16:9 landscape, drawn at the resolution of the preview, LCD or HDMI screen. */
final class LandscapeWallpaper extends Drawable {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.DITHER_FLAG);
    private final Path[] hills = new Path[4];
    private final int[] colors;
    private final Shader sky, glow;
    private final Shader shade = new LinearGradient(180, 0, 750, 0,
            0xdb050810, 0x00050810, Shader.TileMode.CLAMP);
    private final Path stars = new Path();
    private final boolean night;
    private final float x, y;

    LandscapeWallpaper(HomeWallpaper.Style style) {
        night = style == HomeWallpaper.Style.NIGHT;
        boolean forest = style == HomeWallpaper.Style.FOREST;
        x = night ? 785 : 670;
        y = night ? 174 : 263;
        // Sky, horizon, light and four layers of increasingly dark ridges.
        colors = forest
                ? new int[]{0xff061e29, 0xff52cdb1, 0xffe5fcbc, 0xff409082, 0xff19605e, 0xff0a3d43, 0xff06222b}
                : night
                ? new int[]{0xff050d26, 0xff725faf, 0xffe2ebff, 0xff56487d, 0xff383463, 0xff1e2046, 0xff0b1028}
                : new int[]{0xff211431, 0xfff17763, 0xffffe6a6, 0xffb55060, 0xff773651, 0xff40223f, 0xff1d1229};
        sky = new LinearGradient(0, 0, 0, 346, colors[0], colors[1], Shader.TileMode.CLAMP);
        glow = new RadialGradient(x, y, night ? 117 : 245,
                colors[2] & 0x99ffffff, colors[2] & 0x00ffffff, Shader.TileMode.CLAMP);
        Random random = new Random(173);
        if (night) {
            for (int i = 0; i < 160; ++i) {
                stars.addCircle(random.nextFloat() * 960, random.nextFloat() * 295,
                        .3f + random.nextFloat() * .85f, Path.Direction.CW);
            }
        }
        for (int layer = 0; layer < hills.length; ++layer) {
            Path hill = hills[layer] = new Path();
            hill.moveTo(0, 540);
            for (int i = 0; i <= 960; i += 3) {
                float ridge = (float) (305 + layer * 54 + 31 * Math.sin(i / 95.0 + layer * 2.6)
                        + 12 * Math.sin(i / 36.0 + layer) - Math.abs(i - 645) * .125);
                hill.lineTo(i, ridge - random.nextFloat() * (forest ? 5 : 1.8f));
                if (forest && layer > 0 && random.nextFloat() < .36f) {
                    float height = layer * (3 + random.nextFloat() * 11);
                    hill.lineTo(i + 3, ridge - height);
                    hill.lineTo(i + 6, ridge);
                }
            }
            hill.lineTo(960, 540);
            hill.close();
        }
    }

    @Override public void draw(Canvas canvas) {
        Rect area = getBounds();
        int save = canvas.save();
        canvas.translate(area.left, area.top);
        canvas.scale(area.width() / 960f, area.height() / 540f);
        paint.setShader(sky);
        canvas.drawRect(0, 0, 960, 540, paint);
        paint.setShader(glow);
        canvas.drawRect(0, 0, 960, 540, paint);
        paint.setShader(null);
        paint.setColor(colors[2]);
        if (night) canvas.drawPath(stars, paint);
        canvas.drawCircle(x, y, night ? 25 : 48, paint);
        for (int i = 0; i < hills.length; ++i) {
            paint.setColor(colors[3 + i]);
            canvas.drawPath(hills[i], paint);
        }
        paint.setShader(shade);
        canvas.drawRect(0, 0, 960, 540, paint);
        canvas.restoreToCount(save);
    }

    @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); invalidateSelf(); }
    @Override public void setColorFilter(ColorFilter filter) { paint.setColorFilter(filter); invalidateSelf(); }
    @Override public int getOpacity() { return PixelFormat.OPAQUE; }
}
