package com.android.tv.settings.ct1105;

import android.app.Dialog;
import android.content.Context;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.Window;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.TextView;
import androidx.leanback.widget.VerticalGridView;
import androidx.preference.PreferenceGroupAdapter;
import androidx.preference.PreferenceScreen;

/** A focusable right column over the passive preview. NetworkFragment keeps its own selection. */
final class BluetoothPane extends Dialog {
    private final VerticalGridView list;
    private final Runnable leave, close;

    BluetoothPane(PreferenceScreen screen, Runnable leave, Runnable close) {
        super(screen.getContext(), android.R.style.Theme_Material_Dialog_NoActionBar);
        this.leave = leave;
        this.close = close;
        // Inflate preference cards with the same Leanback theme as the left column.
        Context context = screen.getContext();
        LinearLayout column = new LinearLayout(context);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(0, dp(30), 0, 0);
        TextView title = new TextView(context);
        title.setText("블루투스 연결");
        title.setTextSize(30);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextColor(0xffffffff);
        title.setAccessibilityHeading(true);
        title.setPadding(dp(48), 0, dp(38), dp(8));
        column.addView(title, -1, -2);
        list = new VerticalGridView(context);
        list.setNumColumns(1);
        list.setPadding(dp(48), dp(8), dp(38), dp(18));
        list.setClipToPadding(false);
        list.setAdapter(new PreferenceGroupAdapter(screen));
        list.setSelectedPosition(1); // The first row is the read-only local name.
        column.addView(list, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(column);
        setCanceledOnTouchOutside(true);

        Window window = getWindow();
        window.setTitle("블루투스 연결");
        window.setBackgroundDrawable(new ColorDrawable(0xff10141d));
        window.setDimAmount(.32f);
        window.setGravity(Gravity.RIGHT | Gravity.TOP);
        window.setWindowAnimations(0);
        int width = context.getSystemService(WindowManager.class).getCurrentWindowMetrics().getBounds().width();
        // Match the 504dp / 456dp split of TvSettings and HomePanel's SettingsPane.
        window.setLayout(width < dp(600) ? width : Math.round(width * (456f / 960f)), -1);
    }

    private int dp(int value) {
        return Math.round(value * getContext().getResources().getDisplayMetrics().density);
    }

    @Override protected void onStart() {
        super.onStart();
        list.requestFocus();
        list.setTranslationX(dp(24));
        list.animate().translationX(0).setDuration(160).start();
    }

    @Override public boolean dispatchKeyEvent(KeyEvent event) {
        if (event.getKeyCode() == KeyEvent.KEYCODE_DPAD_LEFT) {
            if (event.getAction() == KeyEvent.ACTION_UP && !event.isCanceled()) dismiss();
            return true;
        }
        return super.dispatchKeyEvent(event);
    }

    boolean hasWindowFocus() {
        return list.hasWindowFocus();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused) leave.run();
    }

    @Override protected void onStop() {
        list.setAdapter(null);
        close.run();
        super.onStop();
    }
}
