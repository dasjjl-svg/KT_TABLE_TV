package org.ct1105.homepanel.tv;

import android.app.AlertDialog;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.widget.CheckedTextView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.ct1105.homepanel.tv.PanelActivity.*;

/** Settings > Display & sound dialogs for HiPQ Picture Mode and Eye-Care.
 *  D-pad focus highlights options without mutating hardware; OK applies. */
final class PqSettings<T extends Enum<T>> {
    interface Selector<T> {
        T currentValue(PqTuner.Result result);
        String labelOf(T option);
        void apply(PqTuner tuner, T option, java.util.function.Consumer<PqTuner.Result> done);
    }

    private final PanelActivity host;
    private final PqTuner tuner;
    private final T[] options;
    private final Selector<T> selector;
    private final Map<T, CheckedTextView> rows = new LinkedHashMap<>();
    private final TextView status;
    private final AlertDialog dialog;
    private boolean busy = true;

    static PqSettings<PqTuner.Preset> pictureMode(PanelActivity host, PqTuner tuner) {
        return new PqSettings<>(
                host,
                tuner,
                "화질 모드",
                PqTuner.Preset.values(),
                new Selector<PqTuner.Preset>() {
                    @Override
                    public PqTuner.Preset currentValue(PqTuner.Result result) {
                        return result.preset;
                    }

                    @Override
                    public String labelOf(PqTuner.Preset option) {
                        return option.label;
                    }

                    @Override
                    public void apply(PqTuner t, PqTuner.Preset option,
                                      java.util.function.Consumer<PqTuner.Result> done) {
                        t.selectPreset(option, done);
                    }
                });
    }

    static PqSettings<PqTuner.EyeCare> eyeCare(PanelActivity host, PqTuner tuner) {
        return new PqSettings<>(
                host,
                tuner,
                "시력 보호",
                PqTuner.EyeCare.values(),
                new Selector<PqTuner.EyeCare>() {
                    @Override
                    public PqTuner.EyeCare currentValue(PqTuner.Result result) {
                        return result.eyeCare;
                    }

                    @Override
                    public String labelOf(PqTuner.EyeCare option) {
                        return option.label;
                    }

                    @Override
                    public void apply(PqTuner t, PqTuner.EyeCare option,
                                      java.util.function.Consumer<PqTuner.Result> done) {
                        t.selectEyeCare(option, done);
                    }
                });
    }

    private PqSettings(PanelActivity host, PqTuner tuner, String heading,
                       T[] options, Selector<T> selector) {
        this.host = host;
        this.tuner = tuner;
        this.options = options;
        this.selector = selector;

        LinearLayout panel = new LinearLayout(host);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackground(host.rounded(CARD, 19));
        panel.setPadding(dp(22), dp(18), dp(22), dp(18));

        TextView title = new TextView(host);
        title.setText(heading);
        title.setTextSize(22);
        title.setTextColor(WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        panel.addView(title);

        status = new TextView(host);
        status.setTextSize(15);
        status.setTextColor(MUTED);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        status.setText("적용된 설정을 확인하고 있습니다…");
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

        for (T option : options) {
            CheckedTextView row = new CheckedTextView(host);
            row.setText(selector.labelOf(option));
            row.setTextColor(host.focusText(WHITE));
            row.setTextSize(17);
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(dp(15), dp(8), dp(12), dp(8));
            row.setMinHeight(dp(48));
            row.setFocusable(true);
            row.setCheckMarkDrawable(marker.resourceId);
            row.setCheckMarkTintList(tint);
            host.styleButton(row, KEY, 12, 1f);
            row.setOnClickListener(v -> choose(option));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
            lp.topMargin = dp(7);
            list.addView(row, lp);
            rows.put(option, row);
        }
        dialog = new AlertDialog.Builder(host).setView(panel).create();
    }

    void show() {
        host.showHomeDialog(dialog);
        Window window = dialog.getWindow();
        window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        window.setLayout(Math.min(dp(440),
                host.getResources().getDisplayMetrics().widthPixels - dp(32)), -2);
        window.setDimAmount(.64f);
        tuner.current(result -> render(result, true));
    }

    private int dp(int value) {
        return host.dp(value);
    }

    private void choose(T option) {
        if (busy) return;
        busy = true;
        status.setText("적용하고 있습니다…");
        selector.apply(tuner, option, result -> render(result, false));
    }

    private void render(PqTuner.Result result, boolean first) {
        if (!dialog.isShowing() || host.isFinishing() || host.isDestroyed()) return;
        busy = false;
        T selected = selector.currentValue(result);
        for (T option : options) {
            rows.get(option).setChecked(option == selected);
        }
        if (first && rows.containsKey(selected)) {
            rows.get(selected).requestFocus();
        }
        status.setTextColor(result.warning == null ? MUTED : 0xffffcd8a);
        status.setText(result.warning != null
                ? result.warning
                : "현재 설정  ·  " + selector.labelOf(selected));
    }
}
