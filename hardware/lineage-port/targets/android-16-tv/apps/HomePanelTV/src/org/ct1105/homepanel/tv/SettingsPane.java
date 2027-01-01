package org.ct1105.homepanel.tv;

import android.animation.ObjectAnimator;
import android.animation.PropertyValuesHolder;
import android.animation.StateListAnimator;
import android.content.res.ColorStateList;
import android.view.animation.DecelerateInterpolator;
import android.graphics.Typeface;
import android.graphics.drawable.StateListDrawable;
import android.os.Build;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.InputMethodManager;
import android.widget.CheckedTextView;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** A normal child of the activity. Dim the left list slightly while the right controls have focus. */
final class SettingsPane extends FrameLayout {
    private final PanelActivity host;
    private final LinearLayout column;
    private View preview;
    final TextView title, detail;
    final ScrollView scroll;
    final LinearLayout rows;
    private Runnable cleanup, back;
    private View previousFocus;
    private int oldInputMode;
    private boolean closingLeft;

    SettingsPane(PanelActivity host, String heading) {
        super(host);
        this.host = host;
        setBackgroundColor(0x60090b10);
        setOnClickListener(v -> navigateBack());
        setFocusable(false);
        column = new LinearLayout(host);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setClickable(true);
        column.setBackgroundColor(0xff10141d);
        addView(column, new FrameLayout.LayoutParams(-1, -1, Gravity.RIGHT));
        title = new TextView(host);
        title.setText(heading);
        title.setTextSize(30);
        title.setTextColor(0xffffffff);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        setAccessibilityProperty(title, "setAccessibilityHeading", boolean.class, true);
        column.addView(title, new LinearLayout.LayoutParams(-1, -2));
        detail = new TextView(host);
        detail.setTextSize(15);
        detail.setTextColor(0xffb0bbce);
        detail.setAccessibilityLiveRegion(ACCESSIBILITY_LIVE_REGION_POLITE);
        detail.setPadding(0, host.dp(4), 0, host.dp(7));
        column.addView(detail, new LinearLayout.LayoutParams(-1, -2));
        scroll = new ScrollView(host);
        column.setClipToPadding(false);
        column.setClipChildren(false);
        scroll.setVerticalScrollBarEnabled(true);
        scroll.setClipToPadding(false);
        scroll.setScrollBarStyle(SCROLLBARS_OUTSIDE_OVERLAY);
        scroll.setFocusable(false);
        rows = new LinearLayout(host);
        rows.setOrientation(LinearLayout.VERTICAL);
        rows.setClipChildren(false);
        rows.setClipToPadding(false);
        rows.setPadding(host.dp(12), 0, host.dp(12), host.dp(24));
        scroll.addView(rows, new ScrollView.LayoutParams(-1, -2));
        LinearLayout.LayoutParams list = new LinearLayout.LayoutParams(-1, 0, 1);
        list.setMargins(-host.dp(12), 0, -host.dp(12), 0);
        column.addView(scroll, list);
    }

    // The stock launcher also compiles this file against the API 22 android.jar.
    private static void setAccessibilityProperty(View view, String method, Class<?> type, Object value) {
        if (Build.VERSION.SDK_INT < 28) return;
        try {
            View.class.getMethod(method, type).invoke(view, value);
        } catch (ReflectiveOperationException e) {
            android.util.Log.w("SettingsPane", "Could not apply " + method, e);
        }
    }

    void setPreview(View content) {
        preview = content;
        addView(content, 0, new FrameLayout.LayoutParams(0, -1, Gravity.LEFT));
    }

    @Override protected void onMeasure(int w, int h) {
        int width = MeasureSpec.getSize(w);
        int height = MeasureSpec.getSize(h);
        // The TwoPanel menu boundary is 504dp on the 960dp television canvas.
        int paneWidth = width < host.dp(600) ? width : Math.round(width * (456f / 960f));
        FrameLayout.LayoutParams params = (FrameLayout.LayoutParams) column.getLayoutParams();
        params.width = paneWidth;
        if (preview != null) preview.getLayoutParams().width = width - paneWidth;
        boolean compact = height < host.dp(355);
        int start = Math.min(host.dp(48), paneWidth / 8);
        int end = Math.min(host.dp(38), paneWidth / 12);
        column.setPadding(start, host.dp(compact ? 10 : 30), end, 0);
        super.onMeasure(w, h);
    }

    void addRow(View view) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = host.dp(8);
        rows.addView(view, lp);
    }

    void styleRow(TextView row) {
        int[][] states = {{android.R.attr.state_pressed}, {android.R.attr.state_focused},
                {android.R.attr.state_checked}, {}};
        int[] fills = {0xff9bc3ff, 0xfff8faff, 0xff234f9b, 0xff202632};
        StateListDrawable bg = new StateListDrawable();
        for (int i = 0; i < fills.length; ++i) bg.addState(states[i], host.rounded(fills[i], 19));
        row.setBackground(bg);
        row.setTextColor(new ColorStateList(states, new int[] {
                0xff102444, 0xff102444, 0xffffffff, 0xfff6f8ff}));
        if (row instanceof CheckedTextView) {
            ((CheckedTextView) row).setCheckMarkTintList(new ColorStateList(states,
                    new int[]{0xff102444, 0xff1f61cb, 0xffffffff, 0xffbac3d5}));
        }
        row.setTextSize(16);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinHeight(host.dp(56));
        row.setPadding(host.dp(25), host.dp(9), host.dp(16), host.dp(9));
        row.setFocusable(true);
        StateListAnimator lift = new StateListAnimator();
        lift.addState(states[0], scale(row, .99f, 70));
        lift.addState(states[1], scale(row, 1.045f, 130));
        lift.addState(new int[0], scale(row, 1f, 120));
        row.setStateListAnimator(lift);
        if (row.getId() == NO_ID) row.setId(generateViewId());
    }

    private static ObjectAnimator scale(View view, float factor, long duration) {
        ObjectAnimator anim = ObjectAnimator.ofPropertyValuesHolder(view,
                PropertyValuesHolder.ofFloat(View.SCALE_X, factor),
                PropertyValuesHolder.ofFloat(View.SCALE_Y, factor));
        anim.setInterpolator(new DecelerateInterpolator());
        anim.setDuration(duration);
        return anim;
    }

    TextView action(String label, Runnable click) {
        TextView row = new TextView(host);
        row.setText(label);
        styleRow(row);
        row.setOnClickListener(v -> { if (isShowing()) click.run(); });
        addRow(row);
        return row;
    }

    void show() { show(null); }
    void show(Runnable onDismiss) {
        cleanup = onDismiss;
        host.showSettingsPane(this);
    }

    void attach() {
        previousFocus = host.getCurrentFocus();
        oldInputMode = host.getWindow().getAttributes().softInputMode;
        host.addContentView(this, new ViewGroup.LayoutParams(-1, -1));
        setAccessibilityProperty(this, "setAccessibilityPaneTitle", CharSequence.class, title.getText());
        rows.requestFocus(FOCUS_DOWN);
        rows.setAlpha(0f);
        rows.setTranslationX(host.dp(14));
        rows.animate().alpha(1f).translationX(0f).setDuration(160)
                .setInterpolator(new DecelerateInterpolator()).start();
    }

    void detach() {
        if (findFocus() instanceof EditText) {
            InputMethodManager ime = (InputMethodManager) host.getSystemService("input_method");
            if (ime != null) ime.hideSoftInputFromWindow(getWindowToken(), 0);
        }
        if (getParent() instanceof ViewGroup) ((ViewGroup) getParent()).removeView(this);
        host.getWindow().setSoftInputMode(oldInputMode);
        if (previousFocus != null && previousFocus.isAttachedToWindow()) previousFocus.requestFocus();
        if (cleanup != null) {
            Runnable callback = cleanup;
            cleanup = null;
            callback.run();
        }
    }

    boolean isShowing() { return host.activePane() == this && !host.isFinishing() && !host.isDestroyed(); }
    void dismiss() { host.closeSettingsPane(this); }
    void onBack(Runnable action) { back = action; }
    void navigateBack() {
        if (back != null) back.run();
        else dismiss();
    }

    @Override public boolean dispatchKeyEvent(KeyEvent event) {
        int key = event.getKeyCode();
        if (key == KeyEvent.KEYCODE_BACK) {
            if (event.getAction() == KeyEvent.ACTION_UP && !event.isCanceled()) navigateBack();
            return true;
        }
        // Let text editing, brightness and sound steppers consume their own arrows.
        if (super.dispatchKeyEvent(event)) return true;
        if (key == KeyEvent.KEYCODE_DPAD_LEFT && !(findFocus() instanceof EditText)) {
            if (event.getAction() == KeyEvent.ACTION_DOWN) closingLeft = true;
            if (event.getAction() == KeyEvent.ACTION_UP) {
                boolean close = closingLeft && !event.isCanceled();
                closingLeft = false;
                if (close) navigateBack();
            }
            return true;
        }
        return false;
    }
}
