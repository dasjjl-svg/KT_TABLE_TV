package org.ct1105.input.tv;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Path;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.os.SystemClock;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.accessibility.AccessibilityManager;

final class RemoteKeyboardView extends View {
    interface Activate { void accept(KeyboardModel.Key key); }
    interface KeyHandler { boolean handle(int code, KeyEvent event); }

    private static final int ROWS = KeyboardModel.ROWS;
    private static final int COLS = KeyboardModel.UNITS;

    private final KeyboardModel model;
    private final Activate activate;
    private final KeyHandler handler;
    private final AccessibilityManager accessibilityManager;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint.FontMetrics metrics = new Paint.FontMetrics();
    private final Path glyph = new Path();
    private final RectF highlight = new RectF();
    private final Typeface medium = Typeface.create("sans-serif-medium", Typeface.NORMAL);
    private int lastIndex = -1;
    private long lastMove, focusStart;
    private final RectF[] cellBounds = new RectF[ROWS * COLS];
    private final float density;
    private final float scaledDensity;
    private int touchRow = -1;
    private int touchColumn = -1;

    RemoteKeyboardView(Context context, KeyboardModel model, Activate activate, KeyHandler handler) {
        super(context);
        this.model = model;
        this.activate = activate;
        this.handler = handler;
        this.accessibilityManager =
                (AccessibilityManager) context.getSystemService(Context.ACCESSIBILITY_SERVICE);
        for (int i = 0; i < cellBounds.length; i++) {
            cellBounds[i] = new RectF();
        }
        density = getResources().getDisplayMetrics().density;
        scaledDensity = getResources().getDisplayMetrics().scaledDensity;
        setFocusable(true);
        setFocusableInTouchMode(true);
        setClickable(true);
        setBackgroundColor(KeyboardStyle.BACKGROUND);
        paint.setTextAlign(Paint.Align.CENTER);
        paint.setStrokeCap(Paint.Cap.ROUND);
        paint.setStrokeJoin(Paint.Join.ROUND);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);
    }

    void refresh() {
        int index = model.isKeypadFocused() ? model.row() * COLS + model.column() : -1;
        if (index != lastIndex) {
            long now = SystemClock.uptimeMillis();
            // Always move the highlight on the input frame. Skip its short settling
            // animation during repeats, on software rendering and with motion disabled.
            focusStart = index >= 0 && lastIndex >= 0 && now - lastMove >= 160
                    && isHardwareAccelerated() && ValueAnimator.areAnimatorsEnabled() ? now : 0;
            lastMove = now;
            lastIndex = index;
        }
        if (accessibilityManager != null && accessibilityManager.isEnabled()) {
            KeyboardModel.Key sel = model.selected();
            setContentDescription(sel.label);
        }
        invalidate();
    }

    @Override
    protected void onMeasure(int width, int height) {
        setMeasuredDimension(MeasureSpec.getSize(width), resolveSize((int) (195 * density), height));
    }

    @Override
    protected void onSizeChanged(int w, int h, int oldw, int oldh) {
        super.onSizeChanged(w, h, oldw, oldh);
        recomputeCellBounds(w, h);
    }

    private void recomputeCellBounds(int w, int h) {
        float panelWidth = Math.max(0f, Math.min(w - 16 * density, 820 * density));
        float left = (w - panelWidth) * .5f;
        float unit = panelWidth / COLS;
        float top = Math.min(h * .04f, 7 * density);
        float cellH = (h - 2 * top) / ROWS;
        float gap = Math.min(2.5f * density, Math.min(cellH, unit) * .08f);
        for (int r = 0; r < model.rowCount(); r++) {
            float x = left;
            for (int c = 0; c < model.columnCount(r); c++) {
                float end = x + unit * model.key(r, c).units;
                cell(r, c).set(x + gap, top + r * cellH + gap,
                        end - gap, top + (r + 1) * cellH - gap);
                x = end;
            }
        }
    }

    private RectF cell(int row, int column) {
        return cellBounds[row * COLS + column];
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        float outset = 0;
        if (focusStart != 0) {
            float t = (SystemClock.uptimeMillis() - focusStart) / 76f;
            if (t < 1f) {
                outset = 1.6f * density * (1 - t) * (1 - t);
                postInvalidateOnAnimation();
            } else {
                focusStart = 0;
            }
        }
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(KeyboardStyle.EDGE);
        canvas.drawRect(0, 0, getWidth(), density, paint);
        for (int row = 0; row < model.rowCount(); row++) {
            for (int column = 0; column < model.columnCount(row); column++) {
                RectF rect = cell(row, column);
                if (rect.isEmpty()) continue;
                boolean active = model.isKeypadFocused() && row == model.row() && column == model.column();
                KeyboardModel.Key key = model.key(row, column);
                boolean primary = key.action == KeyboardModel.Action.ENTER
                        || (key.action == KeyboardModel.Action.SHIFT && model.shifted());
                boolean text = key.action == KeyboardModel.Action.TEXT || key.action == KeyboardModel.Action.SPACE;
                int background = active ? KeyboardStyle.FOCUS : primary ? KeyboardStyle.ACTION
                        : text && row != 0 ? KeyboardStyle.KEY : KeyboardStyle.FUNCTION;
                int foreground = active ? KeyboardStyle.INK : primary ? KeyboardStyle.FOCUS
                        : !text ? KeyboardStyle.ACCENT : row == 0 ? KeyboardStyle.SECONDARY : KeyboardStyle.TEXT;
                paint.setStyle(Paint.Style.FILL);
                highlight.set(rect);
                if (active) highlight.inset(-outset, -outset);
                float radius = Math.min((text ? 9 : 12) * density, rect.height() * .42f);
                paint.setColor(active ? KeyboardStyle.ACCENT : KeyboardStyle.SHADOW);
                canvas.drawRoundRect(highlight.left, highlight.top + density, highlight.right,
                        highlight.bottom + (active ? 2 : 1) * density, radius, radius, paint);
                paint.setColor(background);
                canvas.drawRoundRect(highlight, radius, radius, paint);
                paint.setColor(foreground);
                paint.setTypeface(active || primary ? Typeface.DEFAULT_BOLD : medium);
                drawKey(canvas, key, rect, row);
            }
        }
    }

    private void drawKey(Canvas c, KeyboardModel.Key key, RectF rect, int row) {
        float cx = rect.centerX(), cy = rect.centerY();
        switch (key.action) {
            case TEXT:
                drawLabel(c, key.label, rect, cx, row == 0 ? 16.5f : 19f);
                return;
            case SYMBOLS:
                drawLabel(c, model.mode() == KeyboardModel.Mode.SYMBOLS ? key.label : "!#1", rect, cx, 15f);
                return;
            case SPACE:
                drawLabel(c, key.label, rect, cx, 14f);
                paint.setStrokeWidth(1.5f * density);
                float half = Math.min(rect.width() * .19f, density * 22);
                float bottom = rect.bottom - 4 * density;
                c.drawLine(cx - half, bottom, cx + half, bottom, paint);
                return;
            case ENTER:
            case LANGUAGE:
                String text = key.action == KeyboardModel.Action.ENTER ? "확인" : key.label;
                // A narrow floating keyboard keeps the label at a readable size.
                if (rect.width() < 82 * density) {
                    drawLabel(c, text, rect, cx, 14f);
                    return;
                }
                float width = drawLabel(c, text, rect, cx + 12 * density, 15f);
                cx -= (width + 5 * density) / 2f;
                break;
            default:
                break;
        }

        // Construct line symbols in a common 24-unit square, with no dependency
        // on the device's optional symbol fonts. Keep key.label for accessibility.
        float unit = Math.min(density, Math.min(rect.height(), rect.width()) / 28f);
        c.save();
        c.translate(cx, cy);
        c.scale(unit, unit);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(1.9f);
        glyph.rewind();
        switch (key.action) {
            case DELETE:
                glyph.moveTo(-11, 0);
                glyph.lineTo(-5, -7);
                glyph.lineTo(8, -7);
                glyph.quadTo(10, -7, 10, -5);
                glyph.lineTo(10, 5);
                glyph.quadTo(10, 7, 8, 7);
                glyph.lineTo(-5, 7);
                glyph.close();
                c.drawLine(-1, -3, 5, 3, paint);
                c.drawLine(-1, 3, 5, -3, paint);
                break;
            case SHIFT:
                glyph.moveTo(0, -9);
                glyph.lineTo(-9, 0);
                glyph.lineTo(-4, 0);
                glyph.lineTo(-4, 7);
                glyph.lineTo(4, 7);
                glyph.lineTo(4, 0);
                glyph.lineTo(9, 0);
                glyph.close();
                if (model.shifted()) paint.setStyle(Paint.Style.FILL_AND_STROKE);
                break;
            case CURSOR_LEFT:
            case CURSOR_RIGHT:
                if (key.action == KeyboardModel.Action.CURSOR_RIGHT) c.scale(-1, 1);
                c.drawLine(-8, 0, 8, 0, paint);
                glyph.moveTo(-2, -6);
                glyph.lineTo(-8, 0);
                glyph.lineTo(-2, 6);
                break;
            case LANGUAGE:
                paint.setStrokeWidth(1.8f);
                c.drawCircle(0, 0, 8.5f, paint);
                c.drawOval(-3.8f, -8.5f, 3.8f, 8.5f, paint);
                c.drawLine(-8.5f, 0, 8.5f, 0, paint);
                break;
            case ENTER:
                glyph.moveTo(8, -6);
                glyph.lineTo(8, 0);
                glyph.quadTo(8, 3, 5, 3);
                glyph.lineTo(-8, 3);
                glyph.moveTo(-3, -2);
                glyph.lineTo(-8, 3);
                glyph.lineTo(-3, 8);
                break;
            case HIDE:
                c.drawRoundRect(-11, -10, 11, 4, 3, 3, paint);
                for (float x = -7; x <= 7; x += 3.5f) {
                    c.drawPoint(x, -6.5f, paint);
                    c.drawPoint(x, -3, paint);
                }
                c.drawLine(-4, .5f, 4, .5f, paint);
                glyph.moveTo(-4, 7.5f);
                glyph.lineTo(0, 10.5f);
                glyph.lineTo(4, 7.5f);
                break;
            default:
                break;
        }
        if (!glyph.isEmpty()) c.drawPath(glyph, paint);
        c.restore();
    }

    private float drawLabel(Canvas c, String label, RectF rect, float x, float sp) {
        paint.setTextSize(Math.min(sp * scaledDensity, rect.height() * .68f));
        float width = paint.measureText(label);
        float available = Math.max(1, rect.width() - 8 * density - 2 * Math.abs(x - rect.centerX()));
        if (width > available) {
            paint.setTextSize(paint.getTextSize() * available / width);
            width = available;
        }
        paint.getFontMetrics(metrics);
        c.drawText(label, x, rect.centerY() - (metrics.ascent + metrics.descent) / 2f, paint);
        return width;
    }

    @Override
    public boolean onKeyDown(int code, KeyEvent event) {
        return handler.handle(code, event) || super.onKeyDown(code, event);
    }

    @Override
    public boolean onKeyUp(int code, KeyEvent event) {
        return handler.handle(code, event) || super.onKeyUp(code, event);
    }

    @Override
    public boolean performClick() {
        super.performClick();
        activate.accept(model.selected());
        return true;
    }

    @Override
    public boolean onTouchEvent(MotionEvent event) {
        if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
            touchRow = touchColumn = -1;
            for (int r = 0; r < model.rowCount(); r++) {
                for (int c = 0; c < model.columnCount(r); c++) {
                    if (cell(r, c).contains(event.getX(), event.getY())) {
                        touchRow = r;
                        touchColumn = c;
                        model.setKeypadFocused(true);
                        model.select(r, c);
                        refresh();
                    }
                }
            }
            return true;
        }
        if (event.getActionMasked() == MotionEvent.ACTION_UP) {
            if (touchRow >= 0 && cell(touchRow, touchColumn).contains(event.getX(), event.getY())) {
                performClick();
            }
            touchRow = touchColumn = -1;
            return true;
        }
        if (event.getActionMasked() == MotionEvent.ACTION_CANCEL) {
            touchRow = touchColumn = -1;
        }
        return true;
    }
}
