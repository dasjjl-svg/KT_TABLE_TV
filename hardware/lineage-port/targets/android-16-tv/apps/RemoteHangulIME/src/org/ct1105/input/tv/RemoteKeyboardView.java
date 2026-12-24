package org.ct1105.input.tv;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;

final class RemoteKeyboardView extends View {
    interface Activate { void accept(KeyboardModel.Key key); }
    interface KeyHandler { boolean handle(int code, KeyEvent event); }

    private final KeyboardModel model;
    private final Activate activate;
    private final KeyHandler handler;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float density;
    private final float scaledDensity;
    private int touchRow = -1;
    private int touchColumn = -1;

    RemoteKeyboardView(Context context, KeyboardModel model, Activate activate, KeyHandler handler) {
        super(context);
        this.model = model;
        this.activate = activate;
        this.handler = handler;
        density = getResources().getDisplayMetrics().density;
        scaledDensity = getResources().getDisplayMetrics().scaledDensity;
        setFocusable(true);
        setFocusableInTouchMode(true);
        setClickable(true);
        setBackgroundColor(0xF20D1118);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);
    }

    void refresh() {
        KeyboardModel.Key sel = model.selected();
        setContentDescription("천지인 키패드, " + sel.label + ", 확인 또는 숫자키로 입력");
        invalidate();
    }

    @Override
    protected void onMeasure(int width, int height) {
        setMeasuredDimension(MeasureSpec.getSize(width), resolveSize((int) (172 * density), height));
    }

    private float headerHeight() {
        return 22 * density;
    }

    private float panelWidth() {
        return Math.min(getWidth() - 16 * density, 580 * density);
    }

    private float panelLeft() {
        return Math.max(8 * density, (getWidth() - panelWidth()) / 2f);
    }

    private RectF cell(int row, int column) {
        float leftBase = panelLeft();
        float widthTotal = panelWidth();
        // Columns 0..2 (3x4 numeric pad) get slightly wider proportion than action columns 3..4
        float[] weights = new float[]{1.18f, 1.18f, 1.18f, 0.98f, 0.98f};
        float weightSum = 5.50f;
        float xStart = leftBase;
        for (int c = 0; c < column; c++) {
            xStart += widthTotal * (weights[c] / weightSum);
        }
        float cellW = widthTotal * (weights[column] / weightSum);
        float bottomPad = 6 * density;
        float cellH = (getHeight() - headerHeight() - bottomPad) / model.rowCount();
        float gap = 2.5f * density;
        float extraLeftGap = (column == 3) ? 4 * density : 0f;
        return new RectF(
                xStart + gap + extraLeftGap,
                headerHeight() + row * cellH + gap,
                xStart + cellW - gap,
                headerHeight() + (row + 1) * cellH - gap
        );
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);

        // Subtle top separator line
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(0xFF253044);
        canvas.drawRect(0, 0, getWidth(), 1.5f * density, paint);

        String modeLabel = model.mode() == KeyboardModel.Mode.KOREAN
                ? "천지인 한글"
                : (model.mode() == KeyboardModel.Mode.ENGLISH ? "영문 (ABC)" : "숫자·기호 (123)");
        paint.setColor(0xFF9FB0C7);
        paint.setTypeface(Typeface.DEFAULT_BOLD);
        paint.setTextAlign(Paint.Align.LEFT);
        paint.setTextSize(11.5f * scaledDensity);
        String navHint = model.isKeypadFocused()
                ? "방향키+확인 입력  ·  맨 위 ▲ / 맨 아래 ▼: 입력칸·버튼 이동"
                : "리모컨 숫자키(0~9, *, #) 바로 입력  ·  확인(OK): 화면 키패드 선택";
        canvas.drawText(
                modeLabel + "  ·  " + navHint,
                panelLeft() + 4 * density,
                15.5f * density,
                paint
        );

        for (int row = 0; row < model.rowCount(); row++) {
            for (int column = 0; column < model.columnCount(row); column++) {
                RectF rect = cell(row, column);
                KeyboardModel.Key key = model.key(row, column);
                boolean selected = model.isKeypadFocused() && (row == model.row() && column == model.column());
                boolean isEnter = (key.action == KeyboardModel.Action.ENTER);
                boolean isNumericPad = (column < 3);

                paint.setStyle(Paint.Style.FILL);
                if (selected) {
                    paint.setColor(0xFF2D3B55);
                } else if (isEnter) {
                    paint.setColor(0xFF1A3352);
                } else if (isNumericPad) {
                    paint.setColor(0xFF161C27);
                } else {
                    paint.setColor(0xFF121620);
                }
                canvas.drawRoundRect(rect, 6 * density, 6 * density, paint);

                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth((selected ? 2.2f : 1f) * density);
                paint.setColor(selected ? Color.WHITE : (isEnter ? 0xFF3A6EA5 : 0xFF283246));
                canvas.drawRoundRect(rect, 6 * density, 6 * density, paint);

                paint.setStyle(Paint.Style.FILL);
                if (key.badge != null && !key.badge.isEmpty()) {
                    paint.setColor(0xFF7CC4FF);
                    paint.setTypeface(Typeface.DEFAULT_BOLD);
                    paint.setTextAlign(Paint.Align.LEFT);
                    paint.setTextSize(11f * scaledDensity);
                    canvas.drawText(key.badge, rect.left + 7 * density, rect.top + 13.5f * density, paint);
                }

                paint.setColor(Color.WHITE);
                paint.setTypeface(Typeface.DEFAULT_BOLD);
                paint.setTextAlign(Paint.Align.CENTER);
                boolean compactText = key.label.length() >= 4 || column >= 3;
                paint.setTextSize((compactText ? 13f : 16.5f) * scaledDensity);
                Paint.FontMetrics metrics = paint.getFontMetrics();
                float centerX = (key.badge != null && !key.badge.isEmpty())
                        ? rect.centerX() + 5 * density
                        : rect.centerX();
                canvas.drawText(
                        key.label,
                        centerX,
                        rect.centerY() - (metrics.ascent + metrics.descent) / 2f,
                        paint
                );
            }
        }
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
