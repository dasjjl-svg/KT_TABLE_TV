package com.android.tv.settings.ct1105;

import android.content.ContentResolver;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.LayoutInflater;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;
import androidx.appcompat.view.WindowCallbackWrapper;
import com.android.tv.twopanelsettings.slices.InfoFragment;

/** Inline preview in the two-panel Settings screen. The left list keeps focus. */
public final class BrightnessInfoFragment extends InfoFragment {
    private static final int TEXT = 0xFFE4F3FF;
    private static final int MUTED = 0xFFA4BBC9;
    private static final int BLUE = 0xFF91CCFF;
    private LinearLayout panel;
    private SeekBar slider;
    private TextView value, hint, apply, cancel;
    private Window window;
    private PanelInput input;
    private float previousOverride;
    private boolean editing;

    private int dp(int size) {
        return Math.round(size * panel.getResources().getDisplayMetrics().density);
    }

    private TextView text(String label, int sp, int color) {
        TextView view = new TextView(panel.getContext());
        view.setText(label);
        view.setTextSize(sp);
        view.setTextColor(color);
        view.setIncludeFontPadding(false);
        return view;
    }

    private TextView button(String label, int fill, int ink) {
        TextView view = text(label, 15, ink);
        view.setGravity(Gravity.CENTER);
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(24));
        shape.setColor(fill);
        view.setBackground(shape);
        view.setLayoutParams(new LinearLayout.LayoutParams(0, dp(48), 1));
        return view;
    }

    @Override public View onCreateView(LayoutInflater inflater, ViewGroup parent, Bundle state) {
        Context context = inflater.getContext();
        panel = new LinearLayout(context);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(dp(74), dp(66), dp(68), dp(20));
        panel.setDescendantFocusability(ViewGroup.FOCUS_BLOCK_DESCENDANTS);
        TextView heading = text("화면 밝기 조절", 27, TEXT);
        heading.setAccessibilityHeading(true);
        panel.addView(heading);
        value = text("", 50, TEXT);
        value.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        value.setPadding(0, dp(38), 0, dp(6));
        value.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        panel.addView(value);

        slider = new SeekBar(context);
        slider.setMax(9);
        slider.setSaveEnabled(false);
        slider.setContentDescription("화면 밝기");
        slider.setProgressTintList(ColorStateList.valueOf(BLUE));
        slider.setThumbTintList(ColorStateList.valueOf(BLUE));
        slider.setProgressBackgroundTintList(ColorStateList.valueOf(0xFF334C5C));
        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onStartTrackingTouch(SeekBar bar) {}
            public void onStopTrackingTouch(SeekBar bar) {}
            public void onProgressChanged(SeekBar bar, int step, boolean fromUser) {
                if (fromUser) preview(step);
            }
        });
        panel.addView(slider, new LinearLayout.LayoutParams(-1, dp(48)));
        hint = text("", 14, MUTED);
        hint.setMinLines(2);
        hint.setLineSpacing(dp(4), 1);
        hint.setPadding(0, dp(12), 0, dp(26));
        panel.addView(hint);
        LinearLayout actions = new LinearLayout(context);
        cancel = button("취소", 0xFF223542, TEXT);
        apply = button("적용", BLUE, 0xFF003351);
        ((LinearLayout.LayoutParams) apply.getLayoutParams()).leftMargin = dp(12);
        actions.addView(cancel);
        actions.addView(apply);
        panel.addView(actions);
        cancel.setOnClickListener(v -> reset());
        apply.setOnClickListener(v -> save());
        return panel;
    }

    @Override public void onResume() {
        super.onResume();
        window = getActivity().getWindow();
        previousOverride = window.getAttributes().screenBrightness;
        input = new PanelInput(window.getCallback());
        window.setCallback(input);
        reset();
    }

    @Override public void onPause() {
        if (editing) override(previousOverride);
        editing = false;
        if (window.getCallback() == input) window.setCallback(input.getWrapped());
        input = null;
        window = null;
        super.onPause();
    }

    @Override public void onDestroyView() {
        panel = null;
        slider = null;
        value = hint = apply = cancel = null;
        super.onDestroyView();
    }

    @Override public void updateInfoFragment() {
        if (window != null && !editing) reset();
    }

    private void override(float brightness) {
        WindowManager.LayoutParams attrs = window.getAttributes();
        attrs.screenBrightness = brightness;
        window.setAttributes(attrs);
    }

    private void render(int step) {
        slider.setProgress(step);
        String percent = BrightnessScale.percent(step) + "%";
        value.setText(percent);
        slider.setStateDescription(percent);
        apply.setAlpha(editing ? 1f : .52f);
        cancel.setAlpha(editing ? 1f : .52f);
        apply.setEnabled(editing);
        cancel.setEnabled(editing);
        hint.setText("◀  ▶   밝기 10%씩 조절\n확인으로 적용하고 뒤로가기로 취소합니다.");
    }

    private void reset() {
        if (editing) override(previousOverride);
        editing = false;
        int pwm = Settings.System.getInt(panel.getContext().getContentResolver(),
                Settings.System.SCREEN_BRIGHTNESS, 255);
        render(BrightnessScale.step(pwm));
    }

    private void preview(int step) {
        if (window == null) return;
        editing = true;
        int next = Math.max(0, Math.min(9, step));
        render(next);
        // Only this window is dimmed. Back, navigation and Home discard the preview.
        override((BrightnessScale.pwm(next) - 1f) / 254f);
    }

    private void save() {
        if (!editing || window == null) return;
        ContentResolver resolver = panel.getContext().getContentResolver();
        String modeKey = Settings.System.SCREEN_BRIGHTNESS_MODE;
        int mode = Settings.System.getInt(resolver, modeKey, 0);
        boolean manual = mode == Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL;
        boolean saved = false;
        try {
            if (manual || Settings.System.putInt(resolver, modeKey, 0)) {
                saved = Settings.System.putInt(resolver, Settings.System.SCREEN_BRIGHTNESS,
                        BrightnessScale.pwm(slider.getProgress()));
                if (!saved && !manual) Settings.System.putInt(resolver, modeKey, mode);
            }
        } catch (SecurityException ignored) {
            saved = false;
        }
        reset();
        hint.setText(saved ? "밝기를 적용했습니다.\n◀  ▶   밝기 10%씩 조절" : "밝기를 저장할 수 없습니다.");
    }

    // TvSettings consumes horizontal keys and preview touches above the item views.
    // Forward everything except local brightness controls to its original callback.
    private final class PanelInput extends WindowCallbackWrapper {
        private boolean tracking;
        private int consumed = -1;

        PanelInput(Window.Callback wrapped) { super(wrapped); }

        @Override public void onContentChanged() { getWrapped().onContentChanged(); }

        @Override public boolean dispatchKeyEvent(KeyEvent event) {
            int key = event.getKeyCode();
            if (event.getAction() == KeyEvent.ACTION_UP && consumed == key) {
                consumed = -1;
                return true;
            }
            if (this == input && panel.isShown() && event.getAction() == KeyEvent.ACTION_DOWN) {
                switch (key) {
                    case KeyEvent.KEYCODE_DPAD_LEFT:
                    case KeyEvent.KEYCODE_DPAD_RIGHT:
                        preview(slider.getProgress() + (key == KeyEvent.KEYCODE_DPAD_LEFT ? -1 : 1));
                        break;
                    case KeyEvent.KEYCODE_DPAD_CENTER:
                    case KeyEvent.KEYCODE_ENTER:
                    case KeyEvent.KEYCODE_NUMPAD_ENTER:
                        if (event.getRepeatCount() == 0) {
                            if (editing) save();
                            else preview(slider.getProgress());
                        }
                        break;
                    case KeyEvent.KEYCODE_BACK:
                        if (!editing) return super.dispatchKeyEvent(event);
                        reset();
                        break;
                    case KeyEvent.KEYCODE_DPAD_UP:
                    case KeyEvent.KEYCODE_DPAD_DOWN:
                        if (editing) reset();
                        return super.dispatchKeyEvent(event);
                    default:
                        return super.dispatchKeyEvent(event);
                }
                consumed = key;
                return true;
            }
            return super.dispatchKeyEvent(event);
        }

        @Override public boolean dispatchTouchEvent(MotionEvent event) {
            if (this != input || !panel.isShown()) return super.dispatchTouchEvent(event);
            int action = event.getActionMasked();
            if (action == MotionEvent.ACTION_DOWN) {
                Rect bounds = new Rect();
                tracking = panel.getGlobalVisibleRect(bounds)
                        && bounds.contains((int) event.getRawX(), (int) event.getRawY());
            }
            if (!tracking) return super.dispatchTouchEvent(event);
            int[] location = new int[2];
            panel.getLocationOnScreen(location);
            MotionEvent local = MotionEvent.obtain(event);
            local.setLocation(event.getRawX() - location[0], event.getRawY() - location[1]);
            panel.dispatchTouchEvent(local);
            local.recycle();
            if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) tracking = false;
            return true;
        }
    }
}
