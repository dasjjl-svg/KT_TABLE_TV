package org.ct1105.homepanel.tv;

import android.util.TypedValue;
import android.view.View;
import android.widget.CheckedTextView;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.ct1105.homepanel.tv.PanelActivity.*;

/** HiPQ picture and eye-care settings in the TV settings pane.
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
    private final boolean showStatus;
    private final SettingsPane pane;
    private boolean busy = true;

    static PqSettings<PqTuner.Preset> pictureMode(PanelActivity host, PqTuner tuner) {
        return new PqSettings<>(
                host,
                tuner,
                "화질 모드", /* showStatus= */ false,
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
                "시력 보호", /* showStatus= */ true,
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

    private PqSettings(PanelActivity host, PqTuner tuner, String heading, boolean showStatus,
                       T[] options, Selector<T> selector) {
        this.host = host;
        this.tuner = tuner;
        this.options = options;
        this.selector = selector;
        this.showStatus = showStatus;

        pane = new SettingsPane(host, heading);
        setStatus("현재 설정을 확인하고 있습니다…", null);
        TypedValue marker = new TypedValue();
        host.getTheme().resolveAttribute(android.R.attr.listChoiceIndicatorSingle, marker, true);
        for (T option : options) {
            CheckedTextView row = new CheckedTextView(host);
            row.setText(selector.labelOf(option));
            row.setCheckMarkDrawable(marker.resourceId);
            pane.styleRow(row);
            row.setOnClickListener(v -> choose(option));
            pane.addRow(row);
            rows.put(option, row);
        }
    }

    void show() {
        pane.show();
        tuner.current(result -> render(result, true));
    }

    private void choose(T option) {
        if (busy) return;
        busy = true;
        setStatus("적용하고 있습니다…", null);
        selector.apply(tuner, option, result -> render(result, false));
    }

    private void render(PqTuner.Result result, boolean first) {
        if (!pane.isShowing() || host.isFinishing() || host.isDestroyed()) return;
        busy = false;
        T selected = selector.currentValue(result);
        for (T option : options) {
            rows.get(option).setChecked(option == selected);
        }
        if (first && rows.containsKey(selected)) {
            rows.get(selected).requestFocus();
        }
        setStatus("사용 중  ·  " + selector.labelOf(selected), result.warning);
    }

    private void setStatus(String message, String warning) {
        pane.detail.setVisibility(showStatus || warning != null ? View.VISIBLE : View.GONE);
        pane.detail.setTextColor(warning == null ? 0xff9dc5ff : 0xffffcd8a);
        pane.detail.setText(warning != null ? warning : (showStatus ? message : null));
    }
}
