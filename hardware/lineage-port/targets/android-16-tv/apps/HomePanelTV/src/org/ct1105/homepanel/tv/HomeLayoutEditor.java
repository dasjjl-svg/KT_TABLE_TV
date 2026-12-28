package org.ct1105.homepanel.tv;

import android.content.SharedPreferences;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.LinearLayout.LayoutParams;
import android.widget.TextView;

/** Owns the order of the live views. Only an explicit confirmation commits a preview. */
final class HomeLayoutEditor {
    static final String APPS = "shortcut_order";
    private static final String BED_FIRST = "bedroom_first";
    private final HomeActivity home;
    private final LinearLayout apps, rooms;
    private final View settings, living, bedroom;
    private final Button[] livingAC, bedroomAC, fan;
    private final View[] byId = new View[QuickSlots.MAX];
    private final int[] order;
    private View lastShortcut;
    private View pressed, pending;
    private long pressedAt, releasedAt;
    private boolean secondTap;
    private final Runnable single = this::openPanel;
    private final Runnable hold = this::startHold;

    private LinearLayout guide;
    private TextView heading, count, previous, next, switchGroup;
    private View selected, origin;
    private Drawable originalBackground;
    private int[] savedOrder;
    private boolean savedRooms;

    HomeLayoutEditor(HomeActivity home, LinearLayout apps, LinearLayout rooms, View settings,
                     LinearLayout dashboard, Button[] livingAC, Button[] bedroomAC, Button[] fan) {
        this.home = home;
        this.apps = apps;
        this.rooms = rooms;
        this.settings = settings;
        this.livingAC = livingAC;
        this.bedroomAC = bedroomAC;
        this.fan = fan;
        living = rooms.getChildAt(0);
        bedroom = rooms.getChildAt(1);
        SharedPreferences prefs = home.panelPrefs();
        String savedOrderCsv = prefs.getString(APPS, null);
        // Filter absent apps for display only. A temporarily unavailable
        // mobile client must not lose its saved position on boot or update.
        order = GenieCommandPolicy.restoreTileOrder(home.mediaTiles, savedOrderCsv);
        for (int i = 0; i < order.length; i++) {
            View tile = apps.getChildAt(i);
            byId[home.mediaTiles[i]] = tile;
            tile.setNextFocusUpId(settings.getId());
            tile.setOnFocusChangeListener((v, focused) -> {
                if (focused) {
                    lastShortcut = v;
                    linkTop();
                } else {
                    if (pressed == v || pending == v) clearPress();
                    v.setPressed(false);
                }
            });
            tile.setOnTouchListener((v, e) -> {
                if (e.getActionMasked() == MotionEvent.ACTION_DOWN) {
                    beginTap(v, e.getDownTime());
                } else if (e.getActionMasked() == MotionEvent.ACTION_CANCEL) {
                    clearPress();
                }
                return false;
            });
            tile.setOnClickListener(v -> {
                if (selected == null) tap(v, SystemClock.uptimeMillis());
                else if (isApp(selected)) moveTo(apps.indexOfChild(v));
            });
            tile.setOnLongClickListener(v -> { beginEdit(v); return true; });
        }
        lastShortcut = order.length == 0 ? null : byId[order[0]];
        restoreViews(prefs.getBoolean(BED_FIRST, false));
        for (View room : new View[] {living, bedroom}) {
            room.setOnLongClickListener(v -> { beginEdit(v); return true; });
        }
        for (Button[] row : new Button[][] {livingAC, bedroomAC, fan}) {
            for (Button button : row) {
                button.setOnLongClickListener(v -> { beginEdit(v); return true; });
            }
        }
        buildGuide(dashboard);
    }

    int appAt(int position) { return order[position]; }

    int positionOf(int id) {
        return id < 0 || id >= byId.length || byId[id] == null ? -1 : apps.indexOfChild(byId[id]);
    }

    private boolean bedroomFirst() { return rooms.getChildAt(0) == bedroom; }
    private boolean isApp(View v) { return v != null && v.getParent() == apps; }

    private void restoreViews(boolean bedFirst) {
        for (int i = 0; i < order.length; i++) place(apps, byId[order[i]], i);
        place(rooms, bedFirst ? bedroom : living, 0);
        linkFocus();
    }

    private static void place(LinearLayout row, View item, int position) {
        if (row.indexOfChild(item) == position) return;
        row.removeView(item);
        row.addView(item, position);
    }

    private void linkTop() {
        Button[] firstRoom = bedroomFirst() ? bedroomAC : livingAC;
        settings.setNextFocusDownId(lastShortcut == null ? firstRoom[0].getId() : lastShortcut.getId());
        for (Button b : firstRoom) b.setNextFocusUpId(lastShortcut == null ? settings.getId() : lastShortcut.getId());
    }

    private void linkFocus() {
        Button[][] rows = bedroomFirst() ? new Button[][] {bedroomAC, fan, livingAC}
                                       : new Button[][] {livingAC, bedroomAC, fan};
        for (int i = 0; i < order.length; i++) {
            View v = apps.getChildAt(i);
            v.setNextFocusLeftId(apps.getChildAt(Math.max(i - 1, 0)).getId());
            v.setNextFocusRightId(apps.getChildAt(Math.min(i + 1, order.length - 1)).getId());
            v.setNextFocusDownId(rows[0][0].getId());
        }
        for (int r = 0; r < rows.length; r++) {
            for (int c = 0; c < rows[r].length; c++) {
                Button btn = rows[r][c];
                if (r > 0) btn.setNextFocusUpId(rows[r - 1][c].getId());
                btn.setNextFocusDownId(rows[Math.min(r + 1, rows.length - 1)][c].getId());
            }
        }
        linkTop();
    }

    private void clearPress() {
        home.handler.removeCallbacks(single);
        home.handler.removeCallbacks(hold);
        if (pressed != null) pressed.setPressed(false);
        pending = pressed = null;
        secondTap = false;
    }

    // Claim the second tap on DOWN so the pending mini panel cannot open
    // while the user is still holding OK for the second time.
    private void beginTap(View v, long down) {
        boolean twice = pending == v && down >= releasedAt
                && down - releasedAt <= ViewConfiguration.getDoubleTapTimeout();
        clearPress();
        secondTap = twice;
    }

    private void tap(View tile, long up) {
        boolean full = secondTap;
        clearPress();
        if (full || !home.supportsPanelWindow()) {
            home.launchTile(appAt(apps.indexOfChild(tile)), false);
            return;
        }
        pending = tile;
        releasedAt = up;
        home.handler.postAtTime(single, up + ViewConfiguration.getDoubleTapTimeout());
    }

    private void openPanel() {
        View tile = pending;
        pending = null;
        if (isApp(tile) && selected == null && home.hasWindowFocus() && tile.isShown()) {
            home.launchTile(appAt(apps.indexOfChild(tile)), true);
        }
    }

    private void startHold() {
        if (pressed != null && pressed.hasFocus() && home.hasWindowFocus()) beginEdit(pressed);
    }

    boolean dispatch(KeyEvent event) {
        int key = event.getKeyCode();
        boolean enter = key == KeyEvent.KEYCODE_DPAD_CENTER || key == KeyEvent.KEYCODE_ENTER
                || key == KeyEvent.KEYCODE_NUMPAD_ENTER;
        boolean down = event.getAction() == KeyEvent.ACTION_DOWN;
        if (selected != null) {
            if (key == KeyEvent.KEYCODE_VOLUME_UP || key == KeyEvent.KEYCODE_VOLUME_DOWN
                    || key == KeyEvent.KEYCODE_VOLUME_MUTE) return false;
            if (down && !event.isCanceled() && event.getRepeatCount() == 0) {
                if (enter) {
                    home.lastConsumedEnterDownTime = event.getDownTime();
                    finish(true);
                } else if (key == KeyEvent.KEYCODE_BACK || key == KeyEvent.KEYCODE_ESCAPE) {
                    finish(false);
                } else if (isApp(selected)) {
                    if (key == KeyEvent.KEYCODE_DPAD_LEFT) step(-1);
                    if (key == KeyEvent.KEYCODE_DPAD_RIGHT) step(1);
                    if (key == KeyEvent.KEYCODE_DPAD_DOWN) switchSection();
                } else {
                    if (key == KeyEvent.KEYCODE_DPAD_UP) step(-1);
                    if (key == KeyEvent.KEYCODE_DPAD_DOWN) step(1);
                    if (key == KeyEvent.KEYCODE_DPAD_RIGHT) switchSection();
                }
            }
            return true;
        }
        if (!enter) {
            if (down && (pending != null || pressed != null)) clearPress();
            return false;
        }
        View v = home.getCurrentFocus();
        if (!isApp(v) && !rooms.hasFocus()) return false;
        if (down && event.getRepeatCount() == 0 && !event.isCanceled()) {
            beginTap(v, event.getDownTime());
            pressed = v;
            pressedAt = event.getDownTime();
            v.setPressed(true);
            home.handler.postAtTime(hold, pressedAt + ViewConfiguration.getLongPressTimeout());
        } else if (event.getAction() == KeyEvent.ACTION_UP && event.getDownTime() == pressedAt) {
            if (event.isCanceled() || v != pressed) {
                clearPress();
            } else if (event.getEventTime() - pressedAt >= ViewConfiguration.getLongPressTimeout()) {
                beginEdit(v);
            } else if (isApp(v)) {
                tap(v, event.getEventTime());
            } else {
                // Never send a command to an appliance before a short press is confirmed.
                clearPress();
                v.performClick();
            }
        }
        return true;
    }


    private void beginEdit(View from) {
        if (selected != null) return;
        clearPress();
        savedOrder = order.clone();
        savedRooms = bedroomFirst();
        origin = from;
        View item;
        if (isApp(from)) {
            lastShortcut = item = from;
        } else {
            item = from == living || belongsTo(from, living) ? living : bedroom;
        }
        guide.setVisibility(View.VISIBLE);
        guide.setTranslationY(home.dp(9));
        guide.animate().translationY(0).setDuration(160).start();
        guide.requestFocus();
        settings.setEnabled(false);
        enableControls(false);
        select(item);
    }

    private static boolean belongsTo(View child, View parent) {
        while (child.getParent() instanceof View) {
            child = (View) child.getParent();
            if (child == parent) return true;
        }
        return false;
    }

    private void enableControls(boolean enabled) {
        for (Button[] row : new Button[][] {livingAC, bedroomAC, fan}) {
            for (Button button : row) button.setEnabled(enabled);
        }
    }

    private void select(View item) {
        if (selected != null) selected.setBackground(originalBackground);
        selected = item;
        originalBackground = selected.getBackground();
        boolean app = isApp(item);
        selected.setBackground(surface(HomeActivity.BLUE, HomeActivity.WHITE, app ? 18 : 25, 2));
        previous.setText(app ? "←" : "↑");
        next.setText(app ? "→" : "↓");
        switchGroup.setVisibility(lastShortcut == null ? View.GONE : View.VISIBLE);
        switchGroup.setText(app ? "↓  방 순서" : "→  앱 순서");
        updateGuide();
    }

    private void switchSection() {
        if (lastShortcut != null) select(isApp(selected) ? rooms.getChildAt(0) : lastShortcut);
    }

    private int position() {
        return (isApp(selected) ? apps : rooms).indexOfChild(selected);
    }

    private void step(int delta) { moveTo(position() + delta); }

    private void moveTo(int target) {
        if (isApp(selected)) {
            if (!GenieCommandPolicy.moveTile(order, position(), target)) return;
            place(apps, selected, target);
        } else {
            if (target < 0 || target > 1 || position() == target) return;
            place(rooms, selected, target);
        }
        updateGuide();
    }

    private void updateGuide() {
        int pos = position();
        boolean app = isApp(selected);
        int size = app ? order.length : 2;
        String name = app ? home.quickLabel(appAt(pos)) : selected == living ? "거실" : "안방";
        heading.setText(name + " 위치 이동");
        count.setText((pos + 1) + " / " + size);
        previous.setTextColor(pos > 0 ? HomeActivity.WHITE : 0xFF697080);
        next.setTextColor(pos + 1 < size ? HomeActivity.WHITE : 0xFF697080);
    }

    boolean cancel() {
        boolean active = selected != null || pressed != null || pending != null;
        clearPress();
        if (selected != null) finish(false);
        return active;
    }

    private void finish(boolean save) {
        selected.setBackground(originalBackground);
        selected = null;
        if (save) {
            home.panelPrefs().edit()
                    .putString(APPS, home.shortcutOrder(order))
                    .putBoolean(BED_FIRST, bedroomFirst()).apply();
            linkFocus();
        } else {
            System.arraycopy(savedOrder, 0, order, 0, order.length);
            restoreViews(savedRooms);
        }
        settings.setEnabled(true);
        enableControls(true);
        if (lastShortcut != null) home.rememberShortcut(apps.indexOfChild(lastShortcut));
        View focus = origin == living ? livingAC[0] : origin == bedroom ? bedroomAC[0] : origin;
        focus.requestFocus();
        guide.animate().cancel();
        guide.setVisibility(View.GONE);
        savedOrder = null;
        origin = null;
        originalBackground = null;
    }

    private GradientDrawable surface(int fill, int stroke, int radius, int border) {
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(fill);
        bg.setCornerRadius(home.dp(radius));
        bg.setStroke(home.dp(border), stroke);
        return bg;
    }

    private TextView label(String text, int size, int color) {
        TextView t = new TextView(home);
        t.setText(text);
        t.setTextSize(size);
        t.setTextColor(color);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setSingleLine(true);
        t.setGravity(Gravity.CENTER_VERTICAL);
        return t;
    }

    private TextView action(LinearLayout row, String text, int width, Runnable click) {
        TextView button = label(text, 15, 0xFFE6F1FF);
        button.setGravity(Gravity.CENTER);
        button.setBackground(home.rounded(HomeActivity.KEY, 18));
        button.setOnClickListener(v -> click.run());
        button.setFocusable(false);
        LayoutParams lp = new LayoutParams(home.dp(width), home.dp(36));
        if (row.getChildCount() > 0) lp.setMarginStart(home.dp(8));
        row.addView(button, lp);
        return button;
    }

    private void buildGuide(LinearLayout dashboard) {
        guide = new LinearLayout(home);
        guide.setOrientation(LinearLayout.VERTICAL);
        guide.setFocusableInTouchMode(true);
        guide.setPadding(home.dp(18), home.dp(14), home.dp(18), home.dp(16));
        guide.setBackground(home.rounded(HomeActivity.CARD, 25));
        LinearLayout title = new LinearLayout(home);
        title.setGravity(Gravity.CENTER_VERTICAL);
        heading = label("", 19, 0xFFF1F6FF);
        heading.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        count = label("", 15, HomeActivity.ACCENT);
        title.addView(heading, new LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f));
        title.addView(count);
        guide.addView(title, new LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT));
        LinearLayout row = new LinearLayout(home);
        row.setPadding(0, home.dp(12), 0, 0);
        previous = action(row, "←", 44, () -> step(-1));
        next = action(row, "→", 44, () -> step(1));
        switchGroup = action(row, "", 104, this::switchSection);
        action(row, "확인  저장", 100, () -> finish(true)).setTextColor(HomeActivity.ACCENT);
        action(row, "뒤로  취소", 100, () -> finish(false));
        guide.addView(row);
        LayoutParams lp = new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT);
        lp.setMargins(home.dp(8), home.dp(3), home.dp(4), 0);
        guide.setVisibility(View.GONE);
        dashboard.addView(guide, lp);
    }
}
