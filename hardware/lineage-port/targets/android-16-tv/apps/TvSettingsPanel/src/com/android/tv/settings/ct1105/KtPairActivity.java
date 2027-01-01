package com.android.tv.settings.ct1105;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothDevice;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.List;

/** Private, one-shot remote pairing UI. All Bluetooth work ends with this flow. */
public final class KtPairActivity extends Activity implements KtPairSession.Screen {
    private static final int NEARBY = 36;
    private static final String[] PERMISSIONS = {
            Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT
    };
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable done = this::finish;
    private KtPairSession session;
    private KtRemoteGatt battery;
    private TextView title, detail;
    private ProgressBar busy;
    private LinearLayout actions;
    private boolean asking, terminal;

    @Override protected void onCreate(Bundle state) {
        setTheme(android.R.style.Theme_Material_NoActionBar);
        super.onCreate(state);
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        if (state != null) {
            finish(); // Never restart a scan on task restoration without a new physical command.
            return;
        }
        layout();
        begin();
    }

    private boolean permitted() {
        for (String permission : PERMISSIONS)
            if (checkSelfPermission(permission) != PackageManager.PERMISSION_GRANTED) return false;
        return true;
    }

    private void begin() {
        if (asking || isFinishing()) return;
        cleanup();
        terminal = false;
        if (!KtRemote.allowed(this)) {
            failed("블루투스 설정이 제한되어 있습니다.");
            return;
        }
        if (!permitted()) {
            asking = true;
            progress("주변 기기 권한", "KT 리모컨을 검색하려면 권한을 허용해 주세요.");
            requestPermissions(PERMISSIONS, NEARBY);
            return;
        }
        session = new KtPairSession(this, this);
        session.start();
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (terminal) begin();
    }

    @Override public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        super.onRequestPermissionsResult(code, names, results);
        if (code != NEARBY || !asking || isFinishing()) return;
        asking = false;
        if (permitted()) begin();
        else failed("주변 기기 권한을 허용한 뒤 다시 시도해 주세요.");
    }

    @Override public void progress(String heading, String message) {
        render(heading, message, true);
        button("취소", v -> finish()).requestFocus();
    }

    @Override public void choose(List<BluetoothDevice> devices) {
        render("연결할 리모컨 선택", "여러 대가 발견됐어요. 사용할 리모컨을 선택해 주세요.", false);
        for (BluetoothDevice device : devices) {
            String address = device.getAddress();
            button("KT 리모컨   " + address.substring(Math.max(0, address.length() - 5)),
                    v -> session.select(device));
        }
        button("취소", v -> finish());
        actions.getChildAt(0).requestFocus();
    }

    @Override public void failed(String explanation) {
        terminal = true;
        render("연결을 완료하지 못했어요", explanation, false);
        button("다시 검색", v -> begin()).requestFocus();
        button("닫기", v -> finish());
    }

    @Override public void connected(BluetoothDevice device) {
        terminal = true;
        render("리모컨 연결 완료", "배터리 잔량을 확인하고 있어요.", false);
        button("완료", v -> finish()).requestFocus();
        battery = new KtRemoteGatt(this, device, (level, finding, message) -> {
            if (isFinishing() || battery == null || !battery.isIdle()) return;
            detail.setText((level < 0 ? "배터리 정보 없음" : "배터리 " + level + "%")
                    + "\n설정의 블루투스 연결에서 리모컨을 찾을 수 있어요.");
            main.removeCallbacks(done);
            main.postDelayed(done, 4_000);
        });
        main.postDelayed(done, 15_000);
        battery.read();
    }

    private void cleanup() {
        main.removeCallbacks(done);
        if (session != null) session.close();
        if (battery != null) battery.close();
        battery = null;
        session = null;
    }

    @Override protected void onStop() {
        super.onStop();
        if (!asking && (session == null || !session.waitingForBond() || isFinishing())) {
            cleanup();
            if (!isFinishing()) finish();
        }
    }

    @Override protected void onDestroy() {
        cleanup();
        super.onDestroy();
    }

    private int dp(int d) { return Math.round(d * getResources().getDisplayMetrics().density); }

    private TextView text(LinearLayout parent, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setGravity(Gravity.CENTER);
        if (bold) view.setTypeface(Typeface.DEFAULT_BOLD);
        view.setPadding(0, dp(6), 0, dp(6));
        parent.addView(view, new LinearLayout.LayoutParams(-1, -2));
        return view;
    }

    private void layout() {
        FrameLayout scene = new FrameLayout(this);
        scene.setBackground(new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{0xff12283b, 0xff08111f, 0xff0b1420}));
        ScrollView scroll = new ScrollView(this);
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        panel.setPadding(dp(30), dp(24), dp(30), dp(22));
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xff172739);
        bg.setStroke(dp(1), 0xff345067);
        bg.setCornerRadius(dp(22));
        panel.setBackground(bg);
        text(panel, 15, 0xff8bd5ff, true).setText("KT 리모컨   ·   블루투스");
        title = text(panel, 26, Color.WHITE, true);
        detail = text(panel, 17, 0xffcfdfec, false);
        detail.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        busy = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        busy.setIndeterminate(true);
        LinearLayout.LayoutParams line = new LinearLayout.LayoutParams(-1, dp(8));
        line.setMargins(dp(32), dp(10), dp(32), dp(8));
        panel.addView(busy, line);
        actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.VERTICAL);
        actions.setGravity(Gravity.CENTER);
        panel.addView(actions, new LinearLayout.LayoutParams(-1, -2));
        scroll.addView(panel, new FrameLayout.LayoutParams(-1, -2));
        int width = Math.min(dp(490), getResources().getDisplayMetrics().widthPixels - dp(36));
        scene.addView(scroll, new FrameLayout.LayoutParams(width, -2, Gravity.CENTER));
        setContentView(scene);
    }

    private void render(String heading, String message, boolean pending) {
        title.setText(heading);
        detail.setText(message);
        busy.setVisibility(pending ? View.VISIBLE : View.GONE);
        actions.removeAllViews();
    }

    private Button button(String label, View.OnClickListener action) {
        Button view = new Button(this);
        view.setText(label);
        view.setTextSize(17);
        view.setAllCaps(false);
        view.setFocusable(true);
        view.setOnClickListener(action);
        view.setOnFocusChangeListener((v, focus) -> style(view, focus));
        style(view, false);
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1, dp(48));
        p.setMargins(dp(14), dp(10), dp(14), 0);
        actions.addView(view, p);
        return view;
    }

    private void style(Button view, boolean focus) {
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(24));
        shape.setColor(focus ? 0xffc3e8ff : 0xff293e54);
        view.setTextColor(focus ? 0xff0b2437 : Color.WHITE);
        view.setBackground(shape);
    }
}
