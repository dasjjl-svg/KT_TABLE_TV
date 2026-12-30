package org.ct1105.voice.tv;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.view.View;
import android.view.animation.LinearInterpolator;

/** A small, non-focusable meter. Only real input samples change the wave height. */
final class VoiceOrb extends View {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RadialGradient glow = new RadialGradient(0, 0, 36,
            new int[]{0x9965baef, 0x665259ff, 0x005562fb},
            new float[]{0, .65f, 1}, Shader.TileMode.CLAMP);
    private final LinearGradient light = new LinearGradient(-18, -20, 16, 23,
            new int[]{0xff8af5ff, 0xff368aff, 0xff5949ef, 0xffde8dff}, null, Shader.TileMode.CLAMP);
    private final RadialGradient sphere = new RadialGradient(-8, -11, 36,
            new int[]{0xff39c9ff, 0xff2562ec, 0xff5436cb, 0xffc786ff},
            new float[]{0, .56f, .83f, 1}, Shader.TileMode.CLAMP);
    private final float[] samples = new float[5];
    private final ValueAnimator spin = ValueAnimator.ofFloat(0, 360);
    private boolean processing;
    private float angle;

    VoiceOrb(Context context) {
        super(context);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        paint.setStrokeCap(Paint.Cap.ROUND);
        spin.setInterpolator(new LinearInterpolator());
        spin.setDuration(1300);
        spin.setRepeatCount(ValueAnimator.INFINITE);
        spin.addUpdateListener(anim -> {
            angle = (Float) anim.getAnimatedValue();
            invalidate();
        });
    }

    void level(float db) {
        System.arraycopy(samples, 1, samples, 0, samples.length - 1);
        samples[samples.length - 1] = Math.max(0, Math.min(1, (db + 2) / 14));
        invalidate();
    }

    void state(boolean busy) {
        processing = busy;
        java.util.Arrays.fill(samples, 0);
        updateMotion();
        invalidate();
    }

    @Override protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        updateMotion();
    }

    @Override protected void onDetachedFromWindow() {
        spin.cancel();
        super.onDetachedFromWindow();
    }

    private void updateMotion() {
        if (processing && isAttachedToWindow() && ValueAnimator.areAnimatorsEnabled()) {
            if (!spin.isStarted()) spin.start();
        } else {
            spin.cancel();
            angle = 0;
        }
    }

    @Override protected void onDraw(Canvas canvas) {
        float scale = Math.min(getWidth(), getHeight()) / 72f;
        canvas.save();
        canvas.translate(getWidth() / 2f, getHeight() / 2f);
        canvas.scale(scale, scale);
        paint.setShader(glow);
        canvas.drawCircle(0, 0, 36, paint);
        canvas.save();
        canvas.rotate(angle);
        paint.setShader(light);
        canvas.drawCircle(0, 0, 25, paint);
        paint.setShader(sphere);
        canvas.drawCircle(0, 0, 22, paint);
        canvas.restore();
        paint.setShader(null);
        paint.setColor(0xffffffff);
        paint.setStrokeWidth(3.6f);
        for (int i = 0; i < samples.length; i++) {
            float x = (i - 2) * 6;
            if (processing) {
                if (i >= 1 && i <= 3) canvas.drawCircle(x * 1.3f, 0, 2.1f, paint);
            } else {
                float h = (i == 2 ? 8 : i == 1 || i == 3 ? 5 : 2) + samples[i] * 6;
                canvas.drawLine(x, -h, x, h, paint);
            }
        }
        canvas.restore();
    }
}
