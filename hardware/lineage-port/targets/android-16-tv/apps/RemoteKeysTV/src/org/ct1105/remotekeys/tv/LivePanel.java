package org.ct1105.remotekeys.tv;

import android.app.ActivityManager;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioManager;
import android.os.Handler;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.List;

import static android.view.KeyEvent.*;

/** Hold only the visible live slot. The broadcaster keeps running at the live edge. */
final class LivePanel {
    private static final String SOOP = "kr.co.afreecatv.atv";
    private static final String CHZZK = "com.navercorp.game.android.community";
    private static final String NOTICE = "이 생방송은 시간 이동을 지원하지 않아요";
    private final RemoteKeysService service;
    private final Handler main;
    private LiveAudio audio;
    private String owner;
    private int task, window, uid;
    private long down = -1;
    private int heldKey;
    private View shade;
    private TextView message;
    private final Runnable refresh = this::check;
    private final Runnable dismiss = this::hideMessage;

    LivePanel(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
    }

    @SuppressWarnings("deprecation")
    private boolean matches(String pkg, boolean start) throws Exception {
        if (!pkg.equals(service.mediaOwner())) return false;
        List<ActivityManager.RunningTaskInfo> tasks =
                service.getSystemService(ActivityManager.class).getRunningTasks(1);
        if (tasks.isEmpty()) return false;
        ActivityManager.RunningTaskInfo top = tasks.get(0);
        if (top.topActivity == null || !pkg.equals(top.topActivity.getPackageName())) return false;
        String cls = top.topActivity.getClassName();
        if (!(SOOP.equals(pkg) ? "ui.activity.live.LiveVideoActivity".equals(cls)
                : CHZZK.equals(pkg) && (CHZZK + ".tv.ui.TvActivity").equals(cls))) return false;
        // SOOP has a dedicated LiveVideoActivity. Its view tree can stop
        // answering after a pre-roll. This feature sends no keys into that tree.
        // CHZZK uses one Activity for its entire UI, so also pin its active window.
        int active = -1;
        if (CHZZK.equals(pkg)) {
            if (start) service.clearCache();
            AccessibilityNodeInfo root = service.getRootInActiveWindow(0);
            if (root == null || !pkg.equals(root.getPackageName())) return false;
            active = root.getWindowId();
        }
        if (start) {
            int id = service.getPackageManager().getApplicationInfo(pkg, 0).uid;
            if (id < 10000) return false;
            uid = id;
            task = top.taskId;
            window = active;
            owner = pkg;
        }
        return pkg.equals(owner) && task == top.taskId && window == active;
    }

    boolean handle(String pkg, int command) {
        if (!SOOP.equals(pkg) && !CHZZK.equals(pkg)) return false;
        try {
            if (owner != null && (!owner.equals(pkg) || !matches(pkg, false))) clear();
            if (!matches(pkg, owner == null)) {
                Log.d("LivePanel", "No active live window");
                clear();
                return false;
            }
            boolean toggle = command == KEYCODE_MEDIA_PLAY_PAUSE;
            if (toggle && shade != null) { clear(); return true; }
            if (audio == null) audio = new LiveAudio();
            if (!audio.sync(service.getSystemService(AudioManager.class), uid, toggle)) {
                Log.d("LivePanel", "No active media track");
                clear();
                return false;
            }
            if (toggle) {
                showPause();
                hideMessage();
            } else {
                showMessage();
            }
            Log.d("LivePanel", toggle ? "Live hold" : "Live notice");
            main.removeCallbacks(refresh);
            main.postDelayed(refresh, 450);
            return true;
        } catch (Exception unavailable) {
            clear();
            Log.w("LivePanel", "Live controls unavailable", unavailable);
            return false;
        }
    }

    private void check() {
        try {
            if (owner != null && matches(owner, false) && (shade == null
                    || audio.sync(service.getSystemService(AudioManager.class), uid, true))) {
                main.postDelayed(refresh, 450);
                return;
            }
        } catch (Exception ignored) { /* task or player disappeared */ }
        clear();
    }

    boolean beforeKey(KeyEvent e, boolean first) {
        if (down == e.getDownTime() && heldKey == e.getKeyCode()) {
            if (e.getAction() == ACTION_UP || e.isCanceled()) down = -1;
            return true;
        }
        if (!first || owner == null) return false;
        int k = e.getKeyCode();
        switch (k) {
            case KEYCODE_MEDIA_PLAY_PAUSE: case KEYCODE_MEDIA_FAST_FORWARD: case KEYCODE_MEDIA_REWIND:
            case KEYCODE_MEDIA_PREVIOUS: case KEYCODE_MEDIA_NEXT:
            case KEYCODE_VOLUME_UP: case KEYCODE_VOLUME_DOWN: case KEYCODE_VOLUME_MUTE: return false;
            default: if (RemotePolicy.isTrackKey(e.getScanCode())) return false;
        }
        boolean resume = shade != null && (k == KEYCODE_DPAD_CENTER || k == KEYCODE_ENTER ||
                k == KEYCODE_BACK || k == KEYCODE_MEDIA_PLAY);
        try { resume = resume && matches(owner, false); }
        catch (Exception ignored) { resume = false; }
        clear();
        if (resume) { heldKey = k; down = e.getDownTime(); }
        return resume;
    }

    private void hideMessage() {
        main.removeCallbacks(dismiss);
        remove(message);
        message = null;
        if (shade == null) {
            owner = null;
            main.removeCallbacks(refresh);
        }
    }

    void clear() {
        main.removeCallbacks(refresh);
        if (audio != null) audio.release();
        remove(shade);
        shade = null;
        hideMessage();
    }

    private WindowManager windows() { return service.getSystemService(WindowManager.class); }
    private int dp(int v) { return Math.round(service.getResources().getDisplayMetrics().density * v); }

    private void remove(View view) {
        if (view != null) try { windows().removeViewImmediate(view); }
        catch (RuntimeException ignored) { /* already detached */ }
    }

    private WindowManager.LayoutParams layout(int w, int h, int x, int y, String name) {
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(w, h,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN, PixelFormat.TRANSLUCENT);
        lp.setFitInsetsTypes(0);
        lp.gravity = Gravity.LEFT | Gravity.TOP;
        lp.x = x;
        lp.y = y;
        lp.windowAnimations = 0;
        lp.setTitle(name);
        return lp;
    }

    private TextView text(String msg, int size, int color) {
        TextView v = new TextView(service);
        v.setText(msg);
        v.setGravity(Gravity.CENTER);
        v.setTextSize(TypedValue.COMPLEX_UNIT_SP, size);
        v.setTextColor(color);
        return v;
    }

    private GradientDrawable background(int color, int radius) {
        GradientDrawable d = new GradientDrawable();
        d.setCornerRadius(dp(radius));
        d.setColor(color);
        return d;
    }

    private void showMessage() {
        if (message == null) {
            Rect box = service.panelArea();
            TextView note = text(NOTICE, 16, Color.WHITE);
            note.setBackground(background(0xff282d3b, 22));
            int width = Math.min(box.width(), dp(330));
            windows().addView(note, layout(width, dp(42), box.centerX() - width / 2,
                    box.bottom - dp(72), "RemoteLiveHint"));
            message = note;
        }
        main.removeCallbacks(dismiss);
        main.postDelayed(dismiss, 2100);
    }

    private void showPause() {
        Rect box = service.panelArea();
        LinearLayout card = new LinearLayout(service);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER);
        card.setBackgroundColor(0xff10141e);
        LinearLayout mark = new LinearLayout(service);
        mark.setGravity(Gravity.CENTER);
        mark.setBackground(background(0xff243048, 35));
        for (int i = 0; i < 2; i++) {
            View bar = new View(service);
            bar.setBackground(background(0xffc0d7ff, 2));
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(dp(6), dp(24));
            p.setMargins(dp(3), 0, dp(3), 0);
            mark.addView(bar, p);
        }
        card.addView(mark, dp(64), dp(64));
        TextView title = text("일시정지", 23, Color.WHITE);
        title.setPadding(0, dp(14), 0, dp(6));
        card.addView(title);
        card.addView(text("재생 또는 확인을 누르면 현재 생방송으로 돌아갑니다", 15, 0xffb3bed2));
        windows().addView(card, layout(box.width(), box.height(), box.left, box.top, "RemoteLivePause"));
        shade = card;
    }
}
