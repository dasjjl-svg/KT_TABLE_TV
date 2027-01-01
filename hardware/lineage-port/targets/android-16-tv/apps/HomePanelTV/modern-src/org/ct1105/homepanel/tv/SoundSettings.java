package org.ct1105.homepanel.tv;

import android.graphics.Typeface;
import android.util.TypedValue;
import android.view.KeyEvent;
import android.view.View;
import android.widget.CheckedTextView;
import android.widget.TextView;
import java.util.EnumMap;
import java.util.Locale;

import static org.ct1105.homepanel.tv.PanelActivity.*;
import org.ct1105.homepanel.tv.SoundTuner.Mode;

/**
 * Settings > Display & sound > QBS Sound Mode & Custom Tuning.
 * D-pad Up/Down navigates presets and sliders; OK selects a preset or action;
 * D-pad Left/Right or the +/- keys adjust bass, treble, vocal clarity and DRC.
 */
final class SoundSettings {
    private final PanelActivity host;
    private final SoundTuner tuner;
    private final EnumMap<Mode, CheckedTextView> rows = new EnumMap<>(Mode.class);
    private final TextView bassValue;
    private final TextView trebleValue;
    private final TextView vocalValue;
    private final TextView drcValue;
    private final TextView polarityButton;
    private final SettingsPane pane;
    private SoundTuner.Result latest;
    private boolean busy = true;

    SoundSettings(PanelActivity host, SoundTuner tuner) {
        this.host = host;
        this.tuner = tuner;
        pane = new SettingsPane(host, "음향 모드");
        pane.detail.setVisibility(View.GONE);
        pane.detail.setTextColor(0xffffcd8a);
        TypedValue marker = new TypedValue();
        host.getTheme().resolveAttribute(android.R.attr.listChoiceIndicatorSingle, marker, true);
        for (Mode mode : Mode.values()) {
            CheckedTextView row = new CheckedTextView(host);
            row.setText(mode.label);
            row.setCheckMarkDrawable(marker.resourceId);
            pane.styleRow(row);
            row.setOnClickListener(v -> choose(mode));
            pane.addRow(row);
            rows.put(mode, row);
        }

        TextView section = new TextView(host);
        section.setText("세부 조절  ·  리모컨 좌우 버튼으로 조절하세요");
        section.setTextSize(14);
        section.setTextColor(0xff9dc5ff);
        section.setTypeface(Typeface.DEFAULT_BOLD);
        section.setPadding(host.dp(4), host.dp(14), host.dp(4), host.dp(2));
        pane.addRow(section);

        bassValue = addStepperRow(0, 1);
        trebleValue = addStepperRow(1, 1);
        vocalValue = addStepperRow(2, 1);
        drcValue = addStepperRow(3, 5);
        polarityButton = pane.action("오른쪽 채널 위상 반전", this::togglePolarity);
        polarityButton.setTag("qbs_polarity");
        pane.action("기본 음향 설정 복원", this::resetAll).setTag("qbs_reset");
    }

    private TextView addStepperRow(int paramIdx, int step) {
        TextView row = pane.action("", () -> stepParam(paramIdx, step));
        row.setTag("qbs_stepper_" + paramIdx);
        row.setFontFeatureSettings("tnum");
        row.setOnKeyListener((v, code, event) -> {
            int delta;
            switch (code) {
                case KeyEvent.KEYCODE_DPAD_LEFT:
                case KeyEvent.KEYCODE_MINUS:
                case KeyEvent.KEYCODE_NUMPAD_SUBTRACT:
                    delta = -step;
                    break;
                case KeyEvent.KEYCODE_DPAD_RIGHT:
                case KeyEvent.KEYCODE_PLUS:
                case KeyEvent.KEYCODE_EQUALS:
                case KeyEvent.KEYCODE_NUMPAD_ADD:
                    delta = step;
                    break;
                default:
                    return false;
            }
            if (event.getAction() == KeyEvent.ACTION_DOWN) stepParam(paramIdx, delta);
            return true;
        });
        return row;
    }

    void show() {
        pane.show();
        tuner.current(result -> render(result, true));
    }

    private void choose(Mode mode) {
        if (busy) return;
        busy = true;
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
        tuner.adjustCustom(b, t, v, d, result -> render(result, false));
    }

    private void togglePolarity() {
        if (busy || latest == null) return;
        busy = true;
        tuner.setInvertRight(!latest.invertRight, result -> render(result, false));
    }

    private void resetAll() {
        if (busy) return;
        busy = true;
        tuner.resetDefaults(result -> render(result, false));
    }

    private static String formatDb(int dbX2) {
        return String.format(Locale.US, "◀  %+.1f dB  ▶", dbX2 * 0.5f);
    }

    private void render(SoundTuner.Result result, boolean first) {
        if (!pane.isShowing() || host.isFinishing() || host.isDestroyed()) return;
        busy = false;
        latest = result;
        for (Mode mode : Mode.values()) {
            rows.get(mode).setChecked(mode == result.mode);
        }
        if (first && rows.containsKey(result.mode)) {
            rows.get(result.mode).requestFocus();
        }
        bassValue.setText("저음      " + formatDb(result.bassDbX2));
        trebleValue.setText("고음      " + formatDb(result.trebleDbX2));
        vocalValue.setText("음성 명료도      " + formatDb(result.vocalDbX2));
        drcValue.setText(String.format(Locale.US, "음량 평준화      ◀  %d%%  ▶", result.drcStrength));
        polarityButton.setVisibility(result.qbsKernelActive ? View.VISIBLE : View.GONE);
        polarityButton.setText("오른쪽 채널 위상 반전  ·  " + (result.invertRight ? "켜짐" : "꺼짐"));

        pane.detail.setText(result.warning);
        pane.detail.setVisibility(result.warning == null ? View.GONE : View.VISIBLE);
    }
}
