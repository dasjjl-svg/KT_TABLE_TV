package org.ct1105.homepanel.tv;

import android.app.AlertDialog;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.Window;
import android.widget.CheckedTextView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.EnumMap;
import java.util.Locale;

import static org.ct1105.homepanel.tv.PanelActivity.*;
import org.ct1105.homepanel.tv.SoundTuner.Mode;

/**
 * Settings > Display & sound > QBS Sound Mode & Custom Tuning.
 * D-pad Up/Down navigates presets and sliders; OK selects a preset or action;
 * D-pad Left/Right (or - / + tap) adjusts Bass, Treble, Vocal Clarity, and DRC.
 */
final class SoundSettings {
    private final PanelActivity host;
    private final SoundTuner tuner;
    private final EnumMap<Mode, CheckedTextView> rows = new EnumMap<>(Mode.class);
    private final TextView status;
    private final LinearLayout bassRow;
    private final LinearLayout trebleRow;
    private final LinearLayout vocalRow;
    private final LinearLayout drcRow;
    private final TextView bassValue;
    private final TextView trebleValue;
    private final TextView vocalValue;
    private final TextView drcValue;
    private final TextView polarityButton;
    private final TextView resetButton;
    private final AlertDialog dialog;
    private SoundTuner.Result latest;
    private boolean busy = true;

    SoundSettings(PanelActivity host, SoundTuner tuner) {
        this.host = host;
        this.tuner = tuner;
        LinearLayout panel = new LinearLayout(host);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackground(host.rounded(CARD, 19));
        panel.setPadding(dp(22), dp(18), dp(22), dp(18));

        TextView title = new TextView(host);
        title.setText("음향 모드 (QBS)");
        title.setTextSize(22);
        title.setTextColor(WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        panel.addView(title);

        status = new TextView(host);
        status.setTextSize(14);
        status.setTextColor(MUTED);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        status.setText("적용된 모드를 확인하고 있습니다…");
        status.setPadding(0, dp(6), 0, dp(8));
        panel.addView(status);

        ScrollView scroll = new ScrollView(host);
        LinearLayout list = new LinearLayout(host);
        list.setOrientation(LinearLayout.VERTICAL);
        scroll.addView(list);
        panel.addView(scroll, new LinearLayout.LayoutParams(-1, -2, 1));

        TypedValue marker = new TypedValue();
        host.getTheme().resolveAttribute(android.R.attr.listChoiceIndicatorSingle, marker, true);
        ColorStateList tint = new ColorStateList(new int[][] {
                {android.R.attr.state_focused}, {android.R.attr.state_checked}, {}
        }, new int[] {WHITE, ACCENT, MUTED});

        for (Mode mode : Mode.values()) {
            CheckedTextView row = new CheckedTextView(host);
            row.setText(mode.label);
            row.setTextColor(host.focusText(WHITE));
            row.setTextSize(16);
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(dp(15), dp(7), dp(12), dp(7));
            row.setMinHeight(dp(44));
            row.setFocusable(true);
            row.setCheckMarkDrawable(marker.resourceId);
            row.setCheckMarkTintList(tint);
            host.styleButton(row, KEY, 12, 1f);
            row.setOnClickListener(v -> choose(mode));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
            lp.topMargin = dp(6);
            list.addView(row, lp);
            rows.put(mode, row);
        }

        TextView section = new TextView(host);
        section.setText("세부 튜닝 (리모컨 좌/우 조절)");
        section.setTextSize(13);
        section.setTextColor(MUTED);
        section.setTypeface(Typeface.DEFAULT_BOLD);
        section.setPadding(dp(4), dp(14), dp(4), dp(2));
        list.addView(section);

        bassValue = new TextView(host);
        bassRow = addStepperRow(list, "저음 (우퍼 <300Hz)", bassValue, -1, 1, 0);

        trebleValue = new TextView(host);
        trebleRow = addStepperRow(list, "고음 (트위터 >300Hz)", trebleValue, -1, 1, 1);

        vocalValue = new TextView(host);
        vocalRow = addStepperRow(list, "음성 명료도 (2.5kHz)", vocalValue, -1, 1, 2);

        drcValue = new TextView(host);
        drcRow = addStepperRow(list, "멀티밴드 압축 (DRC)", drcValue, -5, 5, 3);

        polarityButton = addActionRow(list, "우측 위상 반전 (순정 DAC): 켜짐", v -> togglePolarity());
        polarityButton.setTag("qbs_polarity");

        resetButton = addActionRow(list, "순정 QBS 기본값 복원", v -> resetAll());
        resetButton.setTag("qbs_reset");

        dialog = new AlertDialog.Builder(host).setView(panel).create();
    }

    private LinearLayout addStepperRow(LinearLayout parent, String labelText,
                                       TextView valView, final int decStep,
                                       final int incStep, final int paramIdx) {
        LinearLayout row = new LinearLayout(host) {
            @Override
            public boolean dispatchKeyEvent(KeyEvent event) {
                if (event.getAction() == KeyEvent.ACTION_DOWN) {
                    int keyCode = event.getKeyCode();
                    if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT || keyCode == KeyEvent.KEYCODE_MINUS) {
                        stepParam(paramIdx, decStep);
                        return true;
                    }
                    if (keyCode == KeyEvent.KEYCODE_DPAD_RIGHT || keyCode == KeyEvent.KEYCODE_PLUS
                            || keyCode == KeyEvent.KEYCODE_EQUALS) {
                        stepParam(paramIdx, incStep);
                        return true;
                    }
                }
                return super.dispatchKeyEvent(event);
            }
        };
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(dp(15), dp(7), dp(14), dp(7));
        row.setMinimumHeight(dp(44));
        row.setFocusable(true);
        row.setClickable(true);
        row.setDescendantFocusability(LinearLayout.FOCUS_BLOCK_DESCENDANTS);
        row.setTag("qbs_stepper_" + paramIdx);
        host.styleButton(row, KEY, 12, 1f);

        TextView label = new TextView(host);
        label.setText(labelText);
        label.setTextColor(WHITE);
        label.setTextSize(15);
        row.addView(label, new LinearLayout.LayoutParams(0, -2, 1f));

        valView.setTextColor(ACCENT);
        valView.setTextSize(15);
        valView.setTypeface(Typeface.DEFAULT_BOLD);
        valView.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        row.addView(valView, new LinearLayout.LayoutParams(-2, -2));

        row.setOnClickListener(v -> stepParam(paramIdx, incStep));

        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(6);
        parent.addView(row, lp);
        return row;
    }

    private TextView addActionRow(LinearLayout parent, String text, View.OnClickListener click) {
        TextView btn = new TextView(host);
        btn.setText(text);
        btn.setTextColor(host.focusText(WHITE));
        btn.setTextSize(15);
        btn.setGravity(Gravity.CENTER_VERTICAL);
        btn.setPadding(dp(15), dp(7), dp(14), dp(7));
        btn.setMinHeight(dp(44));
        btn.setFocusable(true);
        btn.setClickable(true);
        host.styleButton(btn, KEY, 12, 1f);
        btn.setOnClickListener(click);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(6);
        parent.addView(btn, lp);
        return btn;
    }

    void show() {
        host.showHomeDialog(dialog);
        Window window = dialog.getWindow();
        window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        window.setLayout(Math.min(dp(480),
                host.getResources().getDisplayMetrics().widthPixels - dp(32)), -2);
        window.setDimAmount(.64f);
        tuner.current(result -> render(result, true));
    }

    private int dp(int value) { return host.dp(value); }

    private void choose(Mode mode) {
        if (busy) return;
        busy = true;
        status.setText("적용하고 있습니다…");
        tuner.select(mode, result -> render(result, false));
    }

    private void stepParam(int paramIdx, int delta) {
        if (busy || latest == null) return;
        int b = latest.bassDbX2;
        int t = latest.trebleDbX2;
        int v = latest.vocalDbX2;
        int d = latest.drcStrength;
        if (paramIdx == 0) b = Math.max(QbsClient.TRIM_MIN, Math.min(QbsClient.TRIM_MAX, b + delta));
        else if (paramIdx == 1) t = Math.max(QbsClient.TRIM_MIN, Math.min(QbsClient.TRIM_MAX, t + delta));
        else if (paramIdx == 2) v = Math.max(QbsClient.TRIM_MIN, Math.min(QbsClient.TRIM_MAX, v + delta));
        else d = Math.max(0, Math.min(QbsClient.DRC_MAX, d + delta));

        busy = true;
        status.setText("세부 튜닝을 적용하고 있습니다…");
        tuner.adjustCustom(b, t, v, d, result -> render(result, false));
    }

    private void togglePolarity() {
        if (busy || latest == null) return;
        busy = true;
        status.setText("위상 설정을 적용하고 있습니다…");
        tuner.setInvertRight(!latest.invertRight, result -> render(result, false));
    }

    private void resetAll() {
        if (busy) return;
        busy = true;
        status.setText("순정 QBS 기본값을 복원하고 있습니다…");
        tuner.resetDefaults(result -> render(result, false));
    }

    private static String formatDb(int dbX2) {
        return String.format(Locale.US, "◀  %+.1f dB  ▶", dbX2 * 0.5f);
    }

    private void render(SoundTuner.Result result, boolean first) {
        if (!dialog.isShowing() || host.isFinishing() || host.isDestroyed()) return;
        busy = false;
        latest = result;
        for (Mode mode : Mode.values()) {
            rows.get(mode).setChecked(mode == result.mode);
        }
        if (first && rows.containsKey(result.mode)) {
            rows.get(result.mode).requestFocus();
        }
        bassValue.setText(formatDb(result.bassDbX2));
        trebleValue.setText(formatDb(result.trebleDbX2));
        vocalValue.setText(formatDb(result.vocalDbX2));
        drcValue.setText(String.format(Locale.US, "◀  %d%%  ▶", result.drcStrength));
        polarityButton.setText("우측 위상 반전 (순정 DAC): " + (result.invertRight ? "켜짐" : "꺼짐"));

        status.setTextColor(result.warning == null ? MUTED : 0xffffcd8a);
        if (result.warning != null) {
            status.setText(result.warning);
        } else {
            String engine = result.qbsKernelActive ? " · 순정 QBS 엔진"
                    : (result.mode == Mode.FLAT ? "" : " · 소프트웨어 EQ");
            status.setText("현재 설정  ·  " + result.mode.label + engine);
        }
    }
}
