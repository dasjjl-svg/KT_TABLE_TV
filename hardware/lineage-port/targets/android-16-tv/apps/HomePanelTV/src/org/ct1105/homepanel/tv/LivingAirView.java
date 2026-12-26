package org.ct1105.homepanel.tv;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Read-only living room measurements. Only a running purifier has an icon. */
final class LivingAirView extends LinearLayout {
    private final TextView pm25, pm10, pm1;
    private final View purifier;

    LivingAirView(Context context) {
        super(context);
        setOrientation(VERTICAL);
        setGravity(Gravity.CENTER_VERTICAL);
        setDescendantFocusability(FOCUS_BLOCK_DESCENDANTS);

        LinearLayout heading = new LinearLayout(context);
        heading.setGravity(Gravity.CENTER_VERTICAL);
        heading.setBaselineAligned(false);
        heading.addView(label("미세먼지", 13, 0xFFDEE4F0));
        TextView units = label("µg/m³", 11.5f, 0xFFAAB5CA);
        units.setPadding(dp(6), 0, 0, 0);
        heading.addView(units, new LayoutParams(0, LayoutParams.WRAP_CONTENT, 1));
        purifier = new PurifierIcon(context);
        purifier.setContentDescription("공기청정기 켜짐");
        purifier.setVisibility(GONE);
        heading.addView(purifier, new LayoutParams(dp(22), dp(19)));
        addView(heading, new LayoutParams(LayoutParams.MATCH_PARENT, dp(20)));

        LinearLayout values = new LinearLayout(context);
        values.setGravity(Gravity.CENTER_VERTICAL);
        values.setBaselineAligned(false);
        values.setPadding(0, dp(5), 0, 0);
        pm25 = metric(values, "PM2.5");
        pm10 = metric(values, "PM10");
        pm1 = metric(values, "PM1");
        addView(values, new LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT));
    }

    private TextView label(String text, float size, int color) {
        TextView view = new TextView(getContext());
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setTypeface(Typeface.DEFAULT_BOLD);
        view.setSingleLine(true);
        view.setIncludeFontPadding(false);
        return view;
    }

    private TextView metric(LinearLayout row, String name) {
        LinearLayout cell = new LinearLayout(getContext());
        cell.setOrientation(VERTICAL);
        cell.setGravity(Gravity.CENTER_HORIZONTAL);
        if (row.getChildCount() > 0) {
            View divider = new View(getContext());
            divider.setBackgroundColor(0xFF393F4F);
            row.addView(divider, new LayoutParams(dp(1), dp(28)));
        }
        TextView caption = label(name, 12, 0xFFAAB5CA);
        caption.setGravity(Gravity.CENTER);
        cell.addView(caption);
        TextView value = label("—", 18, 0xFFF6F8FF);
        value.setPadding(0, dp(2), 0, 0);
        value.setGravity(Gravity.CENTER);
        cell.addView(value);
        row.addView(cell, new LayoutParams(0, LayoutParams.WRAP_CONTENT, 1));
        return value;
    }

    void bind(PanelApiClient.LivingAir air) {
        setReading(pm25, air.pm25);
        setReading(pm10, air.pm10);
        setReading(pm1, air.pm1);
        purifier.setVisibility(air.running ? VISIBLE : GONE);
    }

    private static void setReading(TextView view, Integer value) {
        String text = value == null ? "—" : value.toString();
        if (!TextUtils.equals(text, view.getText())) view.setText(text);
    }

    private int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }

    private static final class PurifierIcon extends View {
        private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path airflow = new Path();

        PurifierIcon(Context context) {
            super(context);
            ink.setStyle(Paint.Style.STROKE);
            ink.setStrokeWidth(2);
            ink.setStrokeCap(Paint.Cap.ROUND);
            ink.setColor(0xFF5DE2C8);
            airflow.moveTo(3, 7);
            airflow.lineTo(10, 7);
            airflow.cubicTo(14, 7, 13, .4f, 9.5f, 2.5f);
            airflow.moveTo(1.5f, 11);
            airflow.lineTo(19, 11);
            airflow.cubicTo(24.5f, 11, 23, 2, 17.8f, 5.4f);
            airflow.moveTo(5, 15);
            airflow.lineTo(14, 15);
            airflow.cubicTo(18.2f, 15, 17, 21.8f, 13, 19);
        }

        @Override protected void onDraw(Canvas canvas) {
            canvas.save();
            canvas.scale(getWidth() / 24f, getHeight() / 21f);
            canvas.drawPath(airflow, ink);
            canvas.restore();
        }
    }
}
