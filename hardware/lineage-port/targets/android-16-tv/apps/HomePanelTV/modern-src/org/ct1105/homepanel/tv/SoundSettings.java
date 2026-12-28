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

import java.util.EnumMap;

import static org.ct1105.homepanel.tv.PanelActivity.*;
import org.ct1105.homepanel.tv.SoundTuner.Mode;

/** Settings > Display & sound. Focus previews a row, only OK changes the mix. */
final class SoundSettings {
    private final PanelActivity host;
    private final SoundTuner tuner;
    private final EnumMap<Mode, CheckedTextView> rows = new EnumMap<>(Mode.class);
    private final TextView status;
    private final AlertDialog dialog;
    private boolean busy = true;

    SoundSettings(PanelActivity host, SoundTuner tuner) {
        this.host = host;
        this.tuner = tuner;
        LinearLayout panel = new LinearLayout(host);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackground(host.rounded(CARD, 19));
        panel.setPadding(dp(22), dp(18), dp(22), dp(18));
        TextView title = new TextView(host);
        title.setText("음향 모드");
        title.setTextSize(22);
        title.setTextColor(WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        panel.addView(title);

        status = new TextView(host);
        status.setTextSize(15);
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
            row.setTextSize(17);
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(dp(15), dp(8), dp(12), dp(8));
            row.setMinHeight(dp(48));
            row.setFocusable(true);
            row.setCheckMarkDrawable(marker.resourceId);
            row.setCheckMarkTintList(tint);
            host.styleButton(row, KEY, 12, 1f);
            row.setOnClickListener(v -> choose(mode));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
            lp.topMargin = dp(7);
            list.addView(row, lp);
            rows.put(mode, row);
        }
        dialog = new AlertDialog.Builder(host).setView(panel).create();
    }

    void show() {
        host.showHomeDialog(dialog);
        Window window = dialog.getWindow();
        window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        window.setLayout(Math.min(dp(440), host.getResources().getDisplayMetrics().widthPixels - dp(32)), -2);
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

    private void render(SoundTuner.Result result, boolean first) {
        if (!dialog.isShowing() || host.isFinishing() || host.isDestroyed()) return;
        busy = false;
        for (Mode mode : Mode.values()) rows.get(mode).setChecked(mode == result.mode);
        if (first) rows.get(result.mode).requestFocus();
        status.setTextColor(result.warning == null ? MUTED : 0xffffcd8a);
        status.setText(result.warning != null ? result.warning : "현재 설정  ·  " + result.mode.label);
    }
}
