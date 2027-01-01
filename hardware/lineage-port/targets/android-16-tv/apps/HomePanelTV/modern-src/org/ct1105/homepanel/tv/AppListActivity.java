package org.ct1105.homepanel.tv;

import android.app.ActivityOptions;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.graphics.drawable.ShapeDrawable;
import android.graphics.drawable.shapes.Shape;
import android.os.Bundle;
import android.provider.Settings;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** The app drawer is in the home task. Internal players never expose a USB URI. */
public final class AppListActivity extends PanelActivity {
    private static final int FILL = ViewGroup.LayoutParams.MATCH_PARENT;
    private static final int WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    private final Map<String, AppCatalog.Entry> entries = new LinkedHashMap<>();
    private final Map<String, View> cards = new LinkedHashMap<>();
    private FrameLayout root;
    private LinearLayout page, contents;
    private TextView title, settings, hide;
    private Set<String> draftHidden;
    private boolean editing;
    private View lastCard;
    private View chooser, previousFocus, held;
    private long enterDown = -1;
    private QuickSlots slots;
    private int[] order;
    private String restoreKey;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        slots = new QuickSlots(panelPrefs().getString(QuickSlots.PREF, null));
        restoreKey = state == null ? null : state.getString("selected");
        if (state != null && state.containsKey("draftHidden"))
            draftHidden = new HashSet<>(state.getStringArrayList("draftHidden"));
        root = new FrameLayout(this);
        root.setClipChildren(false);
        root.setClipToPadding(false);
        root.setBackground(new PanelBackdrop(true));
        page = column();
        root.addView(page, new FrameLayout.LayoutParams(FILL, FILL));
        page.setPadding(dp(24), dp(10), dp(24), dp(8));
        page.setOnApplyWindowInsetsListener((v, insets) -> {
            v.setPadding(dp(24) + insets.getSystemWindowInsetLeft(), dp(10) + insets.getSystemWindowInsetTop(),
                    dp(24) + insets.getSystemWindowInsetRight(), dp(8) + insets.getSystemWindowInsetBottom());
            return insets;
        });

        LinearLayout header = row();
        TextView back = text("‹", 31, WHITE);
        back.setGravity(Gravity.CENTER);
        back.setContentDescription("뒤로");
        back.setFocusable(true);
        back.setTextColor(focusText(WHITE));
        styleButton(back, KEY, 18, 1.05f);
        back.setOnClickListener(v -> back());
        header.addView(back, dp(36), dp(36));
        title = text("", 22, WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setLetterSpacing(-.025f);
        title.setPadding(dp(14), 0, 0, 0);
        header.addView(title, new LinearLayout.LayoutParams(0, WRAP, 1f));
        hide = headerAction("앱 숨기기");
        hide.setOnClickListener(v -> {
            if (draftHidden != null) finishHiding(false);
            else {
                draftHidden = new HashSet<>(hiddenApps());
                showCards();
            }
        });
        LinearLayout.LayoutParams hideParams = new LinearLayout.LayoutParams(WRAP, dp(36));
        hideParams.setMarginEnd(dp(8));
        header.addView(hide, hideParams);
        settings = headerAction("앱 바로가기 설정");
        settings.setOnClickListener(v -> {
            if (draftHidden != null) {
                finishHiding(true);
                return;
            }
            editMode(!editing);
            if (lastCard != null) lastCard.requestFocus();
        });
        header.addView(settings, WRAP, dp(36));
        header.setPadding(dp(5), 0, dp(5), 0);
        page.addView(header, FILL, dp(56));
        ScrollView scroll = new ScrollView(this);
        scroll.setFocusable(false);
        scroll.setVerticalScrollBarEnabled(false);
        scroll.setClipToPadding(false);
        contents = column();
        scroll.addView(contents, new ScrollView.LayoutParams(FILL, WRAP));
        page.addView(scroll, new LinearLayout.LayoutParams(FILL, 0, 1f));

        contents.setPadding(0, dp(6), 0, dp(6));
        setContentView(root);
        registerHomeBack(this::back);
        hide.setEnabled(false);
        settings.setEnabled(false);
        int size = dp(30);
        new Thread(() -> {
            List<AppCatalog.Entry> installed = AppCatalog.installed(this, size);
            handler.post(() -> {
                if (isFinishing() || isDestroyed()) return;
                for (AppCatalog.Entry entry : installed) entries.put(entry.key, entry);
                hide.setEnabled(true);
                settings.setEnabled(true);
                showCards();
            });
        }, "LauncherApps").start();
    }

    private TextView headerAction(String name) {
        TextView button = text(name, 15, WHITE);
        button.setId(View.generateViewId());
        button.setFocusable(true);
        button.setGravity(Gravity.CENTER);
        button.setPadding(dp(17), 0, dp(17), 0);
        button.setTextColor(focusText(ACCENT));
        button.setTypeface(Typeface.DEFAULT_BOLD);
        styleButton(button, 0xFF1D273A, 18, 1.03f);
        return button;
    }

    private void showCards() {
        cancelHold();
        if (lastCard != null) restoreKey = (String) lastCard.getTag();
        lastCard = null;
        contents.removeAllViews();
        cards.clear();
        Set<String> hidden = hiddenApps();
        boolean hiding = draftHidden != null;
        hide.setText(hiding ? "취소" : "앱 숨기기");
        settings.setText(hiding ? "완료" : "앱 바로가기 설정");
        hide.setNextFocusDownId(View.NO_ID);
        settings.setNextFocusDownId(View.NO_ID);
        int columns = Math.max(2, Math.min(7, getResources().getConfiguration().screenWidthDp / 186));
        LinearLayout line = null;
        int i = 0;
        for (AppCatalog.Entry entry : entries.values()) {
            if (!hiding && hidden.contains(entry.key)) continue;
            if (i++ % columns == 0) {
                line = row();
                contents.addView(line, FILL, WRAP);
            }
            addCard(line, entry, i <= columns);
        }
        while (i % columns != 0) {
            line.addView(new View(this), cellParams());
            i++;
        }
        updateHideTitle();
        settings.setVisibility(cards.isEmpty() ? View.GONE : View.VISIBLE);
        if (cards.isEmpty()) {
            TextView empty = text("표시할 앱이 없습니다. 앱 숨기기에서 다시 표시할 수 있어요.", 16, MUTED);
            empty.setGravity(Gravity.CENTER);
            contents.addView(empty, FILL, dp(160));
            hide.requestFocus();
        } else {
            lastCard = cards.get(restoreKey);
            if (lastCard == null) lastCard = cards.values().iterator().next();
            lastCard.requestFocus();
        }
        restoreKey = null;
    }

    private void updateHideTitle() {
        if (draftHidden == null) {
            title.setText("");
            return;
        }
        int count = 0;
        for (String key : entries.keySet()) if (draftHidden.contains(key)) count++;
        title.setText("숨길 앱 선택   " + count + "개");
    }

    private void finishHiding(boolean save) {
        if (save && !draftHidden.equals(hiddenApps())) {
            SharedPreferences.Editor prefs = panelPrefs().edit();
            if (draftHidden.isEmpty()) prefs.remove(QuickSlots.HIDDEN_PREF);
            else prefs.putStringSet(QuickSlots.HIDDEN_PREF, new HashSet<>(draftHidden));
            prefs.apply();
        }
        draftHidden = null;
        showCards();
    }

    private int[] currentOrder() {
        return GenieCommandPolicy.restoreTileOrder(slots.visible(availableMediaTiles(), hiddenShortcuts()),
                panelPrefs().getString(HomeLayoutEditor.APPS, null));
    }

    private TextView text(String label, int sp, int color) {
        TextView v = new TextView(this);
        v.setText(label);
        v.setSingleLine();
        v.setEllipsize(TextUtils.TruncateAt.END);
        v.setIncludeFontPadding(false);
        v.setTextSize(sp);
        v.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        v.setTextColor(color);
        return v;
    }

    private static void allowTwoLineName(TextView label, String name) {
        label.setSingleLine(false);
        label.setMaxLines(2);
        label.setIncludeFontPadding(false);
        // Keep the product name together and the localized suffix on the second line.
        String prefix = "Google Play ";
        if (name.startsWith(prefix)) label.setText("Google Play\n" + name.substring(prefix.length()));
    }

    private LinearLayout row() {
        LinearLayout v = new LinearLayout(this);
        v.setGravity(Gravity.CENTER_VERTICAL);
        v.setClipChildren(false);
        v.setClipToPadding(false);
        return v;
    }

    private LinearLayout column() {
        LinearLayout v = new LinearLayout(this);
        v.setOrientation(LinearLayout.VERTICAL);
        v.setClipChildren(false);
        v.setClipToPadding(false);
        return v;
    }

    private LinearLayout.LayoutParams cellParams() {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(54), 1f);
        lp.setMargins(dp(5), dp(5), dp(5), dp(5));
        return lp;
    }

    private void addCard(LinearLayout line, AppCatalog.Entry entry, boolean firstRow) {
        String key = entry.key;
        LinearLayout card = row();
        cards.put(key, card);
        card.setTag(key);
        card.setId(View.generateViewId());
        card.setContentDescription(entry.title);
        card.setFocusable(true);
        card.setPadding(dp(12), 0, dp(10), 0);
        styleButton(card, 0xF026272D, 19, 1.025f);
        ImageView icon = new ImageView(this);
        icon.setImageDrawable(entry.icon);
        if (draftHidden == null) {
            card.addView(icon, dp(30), dp(30));
        } else {
            FrameLayout badge = new FrameLayout(this);
            badge.addView(icon, new FrameLayout.LayoutParams(dp(30), dp(30), Gravity.CENTER));
            View check = new View(this);
            check.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            badge.addView(check, new FrameLayout.LayoutParams(dp(17), dp(17), Gravity.END | Gravity.BOTTOM));
            card.addView(badge, dp(38), dp(38));
            updateSelection(entry, card, icon, check);
            card.setOnClickListener(v -> {
                if (!draftHidden.remove(key)) draftHidden.add(key);
                updateSelection(entry, card, icon, check);
                updateHideTitle();
            });
        }
        TextView label = text(entry.title, 15, WHITE);
        allowTwoLineName(label, entry.title);
        label.setBreakStrategy(android.text.Layout.BREAK_STRATEGY_BALANCED);
        label.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        label.setTypeface(Typeface.DEFAULT_BOLD);
        label.setDuplicateParentStateEnabled(true);
        label.setTextColor(focusText(WHITE));
        label.setPadding(dp(10), 0, 0, 0);
        card.addView(label, new LinearLayout.LayoutParams(0, WRAP, 1f));
        if (firstRow) card.setNextFocusUpId(settings.getId());
        card.setOnFocusChangeListener((v, focused) -> {
            if (focused) {
                lastCard = v;
                settings.setNextFocusDownId(v.getId());
                hide.setNextFocusDownId(v.getId());
            }
        });
        if (draftHidden == null) {
            card.setOnClickListener(v -> {
                if (editing) chooseSlot(entry, v);
                else launch(key);
            });
        }
        card.setOnLongClickListener(v -> {
            if (draftHidden != null) v.performClick();
            else chooseSlot(entry, v);
            return true;
        });
        line.addView(card, cellParams());
    }

    private void updateSelection(AppCatalog.Entry app, View card, ImageView icon, View check) {
        boolean checked = draftHidden.contains(app.key);
        card.setContentDescription(app.title + (checked ? ", 숨김 선택됨" : ", 표시"));
        icon.setAlpha(checked ? .5f : 1f);
        check.setBackground(new ShapeDrawable(new Shape() {
            private final Path tick = new Path();
            @Override public void draw(Canvas c, Paint p) {
                c.save();
                c.scale(getWidth() / 18f, getHeight() / 18f);
                p.setAntiAlias(true);
                p.setStyle(Paint.Style.FILL);
                p.setColor(checked ? BLUE : 0xff242630);
                c.drawCircle(9, 9, 8, p);
                p.setStyle(Paint.Style.STROKE);
                p.setStrokeWidth(1.4f);
                p.setColor(checked ? WHITE : MUTED);
                c.drawCircle(9, 9, 8, p);
                if (checked) {
                    tick.rewind();
                    tick.moveTo(5, 9);
                    tick.lineTo(8, 12);
                    tick.lineTo(13, 6.5f);
                    p.setStrokeWidth(2);
                    p.setStrokeCap(Paint.Cap.ROUND);
                    p.setStrokeJoin(Paint.Join.ROUND);
                    c.drawPath(tick, p);
                }
                c.restore();
            }
        }));
    }

    private void editMode(boolean active) {
        editing = active;
        hide.setVisibility(active ? View.GONE : View.VISIBLE);
        title.setText(active ? "홈에 넣을 앱을 선택하세요" : "");
        settings.setText(active ? "취소" : "앱 바로가기 설정");
    }

    private void chooseSlot(AppCatalog.Entry app, View from) {
        if (chooser != null) return;
        order = currentOrder();
        previousFocus = from;
        FrameLayout shade = new FrameLayout(this);
        chooser = shade;
        shade.setBackgroundColor(0xB8000000);
        shade.setOnClickListener(v -> back());
        LinearLayout sheet = column();
        sheet.setClickable(true);
        sheet.setBackground(rounded(0xFF202023, 28));
        sheet.setPadding(dp(18), dp(22), dp(18), dp(18));
        TextView title = text("앱 바로가기 설정    " + order.length + " / " + QuickSlots.MAX, 22, WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);
        sheet.addView(title, FILL, WRAP);
        int existing = slots.position(order, app.key);
        boolean canAdd = existing < 0 && order.length < QuickSlots.MAX;
        String action = existing >= 0 ? "위치를 바꾸거나 홈에서 뺄 수 있습니다"
                : order.length == 0 ? "홈에 첫 바로가기를 추가하세요"
                : canAdd ? "맨 뒤에 추가하거나 교체할 자리를 선택하세요" : "교체할 자리를 선택하세요";
        TextView message = text(app.title + "   ·   " + action, 15, 0xFFCCCCD3);
        message.setGravity(Gravity.CENTER);
        message.setPadding(0, dp(8), 0, dp(18));
        sheet.addView(message, FILL, WRAP);
        LinearLayout targets = row();
        boolean compact = order.length > 10;
        View focus = null;
        for (int i = 0; i < order.length; i++) {
            int slot = order[i], number = i + 1;
            String key = slots.get(slot);
            LinearLayout option = column();
            option.setGravity(Gravity.CENTER);
            option.setFocusable(true);
            option.setBackground(focusableSurface(i == existing ? 0xFF253A59 : KEY, BLUE, KEY, 20));
            int inset = dp(compact ? 2 : 6);
            option.setPadding(inset, dp(8), inset, dp(8));
            String position = QuickSlots.positionLabel(number);
            option.addView(text(position, compact ? 12 : 14, 0xFFCCE2FF), WRAP, WRAP);
            ImageView icon = new ImageView(this);
            AppCatalog.Entry old = entries.get(key);
            if (old == null || old.icon.getConstantState() == null)
                old = new AppCatalog.Entry(this, key, dp(36));
            android.graphics.drawable.Drawable.ConstantState state = old.icon.getConstantState();
            icon.setImageDrawable(state == null ? old.icon : state.newDrawable(getResources()));
            LinearLayout.LayoutParams ip = new LinearLayout.LayoutParams(dp(36), dp(36));
            ip.topMargin = ip.bottomMargin = dp(8);
            option.addView(icon, ip);
            String name = AppCatalog.label(this, key);
            TextView label = text(name, order.length > 8 ? 11 : 13, WHITE);
            allowTwoLineName(label, name);
            label.setGravity(Gravity.CENTER);
            option.addView(label, FILL, dp(32));
            option.setContentDescription(position + " " + name);
            option.setOnClickListener(v -> {
                slots.assign(slot, app.key);
                saveSlots(order, "홈 " + number + "번에 " + app.title + " 지정");
            });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(124), 1f);
            int margin = dp(compact ? 2 : 4);
            lp.setMargins(margin, 0, margin, 0);
            targets.addView(option, lp);
            if (i == Math.max(0, existing)) focus = option;
        }
        sheet.addView(targets, FILL, WRAP);
        LinearLayout actions = row();
        actions.setGravity(Gravity.CENTER);
        actions.setPadding(0, dp(16), 0, 0);
        addAction(actions, "취소", WHITE, this::back);
        if (canAdd) {
            focus = addAction(actions, "＋  홈에 추가", ACCENT, () -> {
                int slot = slots.add(order, app.key);
                if (slot < 0) return;
                int[] expanded = Arrays.copyOf(order, order.length + 1);
                expanded[order.length] = slot;
                saveSlots(expanded, app.title + " 바로가기를 추가했습니다");
            });
        } else if (existing >= 0) {
            addAction(actions, "홈에서 빼기", 0xFFFF9999, () -> {
                slots.remove(order[existing]);
                int[] reduced = new int[order.length - 1];
                System.arraycopy(order, 0, reduced, 0, existing);
                System.arraycopy(order, existing + 1, reduced, existing, reduced.length - existing);
                saveSlots(reduced, app.title + " 바로가기를 홈에서 뺐습니다");
            });
        }
        sheet.addView(actions, FILL, WRAP);
        FrameLayout.LayoutParams bounds = new FrameLayout.LayoutParams(FILL, WRAP, Gravity.BOTTOM);
        bounds.leftMargin = bounds.rightMargin = dp(26);
        bounds.bottomMargin = dp(22);
        shade.addView(sheet, bounds);
        page.setDescendantFocusability(ViewGroup.FOCUS_BLOCK_DESCENDANTS);
        page.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        root.addView(shade, new FrameLayout.LayoutParams(FILL, FILL));
        if (focus != null) focus.requestFocus();
    }

    private TextView addAction(LinearLayout parent, String title, int color, Runnable action) {
        TextView button = text(title, 15, color);
        button.setGravity(Gravity.CENTER);
        button.setTextColor(focusText(color));
        button.setFocusable(true);
        styleButton(button, KEY, 20, 1.03f);
        button.setOnClickListener(v -> action.run());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(dp(144), dp(40));
        lp.setMargins(dp(5), 0, dp(5), 0);
        parent.addView(button, lp);
        return button;
    }

    private void saveSlots(int[] displayOrder, String message) {
        SharedPreferences.Editor edit = panelPrefs().edit();
        String value = slots.encode();
        if (value.equals(new QuickSlots(null).encode())) edit.remove(QuickSlots.PREF);
        else edit.putString(QuickSlots.PREF, value);
        edit.putString(HomeLayoutEditor.APPS, shortcutOrder(slots, displayOrder)).apply();
        editMode(false);
        back();
        showActionToast(message);
    }

    private void back() {
        if (chooser == null) {
            if (draftHidden != null) finishHiding(false);
            else if (editing) editMode(false);
            else finish();
            return;
        }
        root.removeView(chooser);
        chooser = null;
        page.setDescendantFocusability(ViewGroup.FOCUS_AFTER_DESCENDANTS);
        page.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_AUTO);
        previousFocus.requestFocus();
        previousFocus = null;
    }

    private void launch(String key) {
        int tile = QuickSlots.tileId(key);
        if (tile < 0) {
            Intent i = customIntent(key);
            if (i != null && !key.startsWith("pkg:")) {
                startActivity(i);
                return;
            }
            if (i != null && openExternal(i)) return;
        } else {
            for (Intent i : nativeAppLaunchIntents(tile)) if (openExternal(i)) return;
        }
        showActionToast("앱을 열 수 없습니다.");
    }

    private boolean openExternal(Intent intent) {
        try {
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            String pkg = intent.getComponent() == null ? intent.getPackage() : intent.getComponent().getPackageName();
            if (!GenieCommandPolicy.isMusicPackage(pkg)) intent.addFlags(Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
            if (supportsPanelWindow()) {
                try {
                    startActivity(intent, mediaOptions(ActivityOptions.makeBasic(), null, pkg));
                    return true;
                } catch (IllegalArgumentException | SecurityException unsupported) {}
            }
            startActivity(intent);
            return true;
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            return false;
        }
    }

    @Override void openIntent(Intent intent) {
        if (!openExternal(intent)) showActionToast("앱을 열 수 없습니다.");
    }

    @Override void onRemoteShortcut(HomeRemotePolicy action) {
        if (action == HomeRemotePolicy.ANDROID_SETTINGS) openIntent(new Intent(Settings.ACTION_SETTINGS));
        else finish();
    }

    // Some IR remotes issue only DOWN/UP. Capture the entire press so the release
    // after a long hold can never confirm the first position in the new chooser.
    private final Runnable hold = () -> {
        if (held != null && held.hasFocus() && hasWindowFocus()) {
            View target = held;
            held = null;
            target.setPressed(false);
            target.performLongClick();
        }
    };

    private void cancelHold() {
        handler.removeCallbacks(hold);
        if (held != null) held.setPressed(false);
        held = null;
    }

    @Override public boolean dispatchKeyEvent(KeyEvent event) {
        int code = event.getKeyCode();
        boolean down = event.getAction() == KeyEvent.ACTION_DOWN;
        if (code == KeyEvent.KEYCODE_DPAD_CENTER || code == KeyEvent.KEYCODE_ENTER
                || code == KeyEvent.KEYCODE_NUMPAD_ENTER) {
            View focus = getCurrentFocus();
            if (down && event.getRepeatCount() == 0 && chooser == null && focus != null
                    && focus.isLongClickable() && !event.isCanceled()) {
                cancelHold();
                enterDown = event.getDownTime();
                held = focus;
                held.setPressed(true);
                handler.postAtTime(hold, enterDown + ViewConfiguration.getLongPressTimeout());
            }
            if (enterDown == event.getDownTime()) {
                if (!down) {
                    View target = held;
                    cancelHold();
                    enterDown = -1;
                    if (!event.isCanceled() && target != null && focus == target) {
                        if (event.getEventTime() - event.getDownTime() >= ViewConfiguration.getLongPressTimeout())
                            target.performLongClick();
                        else target.performClick();
                    }
                }
                return true;
            }
        } else if (down) {
            cancelHold();
        }
        if (code == KeyEvent.KEYCODE_ESCAPE) {
            if (down && event.getRepeatCount() == 0) back();
            return true;
        }
        return handleRemoteShortcut(event) || super.dispatchKeyEvent(event);
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        if (draftHidden != null) state.putStringArrayList("draftHidden", new ArrayList<>(draftHidden));
        View focus = previousFocus == null ? getCurrentFocus() : previousFocus;
        if (focus != null && focus.getTag() instanceof String) state.putString("selected", (String) focus.getTag());
        super.onSaveInstanceState(state);
    }

    @Override protected void onPause() {
        cancelHold();
        enterDown = -1;
        super.onPause();
    }

    @Override public void onBackPressed() { back(); }
    @Override protected void onDestroy() {
        unregisterHomeBack();
        super.onDestroy();
    }
}
