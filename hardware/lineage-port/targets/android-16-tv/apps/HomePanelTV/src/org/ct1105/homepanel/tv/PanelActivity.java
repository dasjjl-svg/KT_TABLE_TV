package org.ct1105.homepanel.tv;

import android.animation.ObjectAnimator;
import android.animation.StateListAnimator;
import android.content.res.ColorStateList;
import android.animation.PropertyValuesHolder;
import android.view.animation.DecelerateInterpolator;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Set;
import java.util.concurrent.Callable;

/** Shared panel store and right-hand controls for the launcher shortcuts and TV Settings. */
abstract class PanelActivity extends HomePlatform {
    private static final long BRIGHTNESS_WRITE_DEBOUNCE_MS = 60L;
    final Handler handler = new Handler(Looper.getMainLooper());
    long lastConsumedEnterDownTime = -1L;
    private SettingsPane pane;
    private Toast actionStatusToast;

    final SharedPreferences panelPrefs() {
        return panelStoragePreferences();
    }

    // SharedPreferences owns this set. Edit a copy and commit only on confirmation.
    final Set<String> hiddenApps() {
        return panelPrefs().getStringSet(QuickSlots.HIDDEN_PREF, Collections.emptySet());
    }

    // Treat a temporarily unavailable client as hidden only for shortcut layout.
    // Never persist this synthetic entry in the app drawer's hidden list.
    final Set<String> hiddenShortcuts() {
        Set<String> hidden = hiddenApps();
        if (hidden.contains(QuickSlots.COUPANG) || customIntent(QuickSlots.COUPANG) != null) return hidden;
        Set<String> result = new java.util.HashSet<>(hidden);
        result.add(QuickSlots.COUPANG);
        return result;
    }

    final String shortcutOrder(QuickSlots slots, int[] order) {
        return slots.saveOrder(order, panelPrefs().getString(HomeLayoutEditor.APPS, null), hiddenShortcuts());
    }

    final PanelApiClient.Config activePanelConfig() {
        SharedPreferences prefs = panelPrefs();
        String savedUrl = PanelUrlPolicy.normalize(prefs.getString("panel_url", ""));
        String savedTok = prefs.getString("panel_token", "").trim();
        if (savedUrl != null) {
            String base = PanelApiClient.stripTrailingSlash(savedUrl);
            if (!savedTok.isEmpty()) {
                return new PanelApiClient.Config(base, savedTok);
            }
            PanelApiClient.Config provisioned = PanelApiClient.loadProvisionedConfig();
            if (provisioned != null && base.equals(provisioned.origin)) {
                savedTok = provisioned.deviceToken;
            }
            return new PanelApiClient.Config(base, savedTok);
        }
        return PanelApiClient.loadProvisionedConfig();
    }

    final int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    final void showActionToast(String text) {
        if (actionStatusToast != null) {
            actionStatusToast.cancel();
        }
        actionStatusToast = Toast.makeText(getApplicationContext(), text, Toast.LENGTH_SHORT);
        actionStatusToast.show();
    }

    static final int CANVAS = 0xFF000000;
    static final int CARD = 0xFF202632;
    static final int KEY = 0xFF353D4C;
    static final int BLUE = 0xFF3067ED;
    static final int ACCENT = 0xFF9BC3FF;
    static final int MUTED = 0xFFB0BBCE;
    static final int INK = 0xFF09152C;
    static final int WHITE = 0xFFF4F6FC;

    final GradientDrawable rounded(int fill, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    final ColorStateList focusText(int normal) {
        return new ColorStateList(new int[][] {{android.R.attr.state_pressed},
                {android.R.attr.state_focused}, {}}, new int[] {INK, WHITE, normal});
    }

    final void styleButton(View view, int fill, int radius, float scale) {
        StateListDrawable states = new StateListDrawable();
        states.addState(new int[] {android.R.attr.state_pressed}, rounded(ACCENT, radius));
        GradientDrawable selected = rounded(BLUE, radius);
        selected.setStroke(Math.max(1, dp(1)), 0xFFABC7FF);
        states.addState(new int[] {android.R.attr.state_focused}, selected);
        states.addState(new int[0], rounded(fill, radius));
        view.setBackground(states);
        if (view.getStateListAnimator() == null) {
            StateListAnimator animator = new StateListAnimator();
            animator.addState(new int[] {android.R.attr.state_pressed}, zoom(view, .974f, 72));
            animator.addState(new int[] {android.R.attr.state_focused}, zoom(view, scale, 145));
            animator.addState(new int[0], zoom(view, 1f, 120));
            view.setStateListAnimator(animator);
        }
    }

    private static ObjectAnimator zoom(View v, float scale, int duration) {
        ObjectAnimator animator = ObjectAnimator.ofPropertyValuesHolder(v,
                PropertyValuesHolder.ofFloat(View.SCALE_X, scale),
                PropertyValuesHolder.ofFloat(View.SCALE_Y, scale));
        animator.setDuration(duration);
        animator.setInterpolator(new DecelerateInterpolator());
        return animator;
    }

    final StateListDrawable focusableSurface(int normalBg, int focusedBg, int normalBorder, int radiusDp) {
        GradientDrawable focused = new GradientDrawable();
        focused.setColor(focusedBg);
        focused.setCornerRadius(dp(radiusDp));
        focused.setStroke(dp(2), Color.WHITE);

        GradientDrawable normal = new GradientDrawable();
        normal.setColor(normalBg);
        normal.setCornerRadius(dp(radiusDp));
        normal.setStroke(dp(1), normalBorder);

        StateListDrawable states = new StateListDrawable();
        states.addState(new int[]{android.R.attr.state_focused}, focused);
        states.addState(new int[]{android.R.attr.state_pressed}, focused);
        states.addState(new int[]{}, normal);
        return states;
    }

    final SettingsPane activePane() { return pane; }

    final void showSettingsPane(SettingsPane next) {
        if (isFinishing() || isDestroyed()) return;
        removeSettingsPane();
        pane = next;
        next.attach();
    }

    final void removeSettingsPane() {
        SettingsPane old = pane;
        pane = null;
        if (old != null) old.detach();
    }

    final void closeSettingsPane(SettingsPane current) {
        if (pane != current) return;
        removeSettingsPane();
        onPaneClosed();
    }

    void onPaneClosed() {}

    @Override public boolean dispatchKeyEvent(KeyEvent event) {
        if (pane != null) {
            if (handleRemoteShortcut(event)) return true;
            if (lastConsumedEnterDownTime > 0 && event.getDownTime() == lastConsumedEnterDownTime) {
                if (event.getAction() == KeyEvent.ACTION_UP) lastConsumedEnterDownTime = -1L;
                return true;
            }
        }
        return super.dispatchKeyEvent(event);
    }

    final void showNotice(String title, String message) {
        SettingsPane page = new SettingsPane(this, title);
        page.detail.setText(message);
        page.action("확인", page::dismiss);
        page.show();
    }

    final boolean handleRemoteShortcut(KeyEvent event) {
        int code = event.getKeyCode();
        if (code != KeyEvent.KEYCODE_MENU && code != KeyEvent.KEYCODE_PROG_GREEN) return false;
        InputDevice device = event.getDevice();
        if (device == null) return false;
        HomeRemotePolicy shortcut = HomeRemotePolicy.shortcut(device.getName(), code, event.getScanCode());
        if (shortcut == HomeRemotePolicy.NONE) return false;
        if (HomeRemotePolicy.firstPress(event.getAction(), event.getRepeatCount(), event.isCanceled())) {
            onRemoteShortcut(shortcut);
        }
        return true;
    }

    abstract void onRemoteShortcut(HomeRemotePolicy shortcut);

    abstract void openIntent(Intent intent);

    void onPanelConfigChanged() {
        PanelApiClient.invalidateProvisionedConfigCache();
    }

    @Override
    protected void onDestroy() {
        removeSettingsPane();
        super.onDestroy();
    }

    private boolean writeSystemBrightnessPwm(int pwm, boolean ensureManualMode) {
        try {
            if (ensureManualMode) {
                int curMode = Settings.System.getInt(getContentResolver(),
                        Settings.System.SCREEN_BRIGHTNESS_MODE, -1);
                if (curMode != Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL) {
                    if (!Settings.System.putInt(getContentResolver(),
                            Settings.System.SCREEN_BRIGHTNESS_MODE,
                            Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL)) return false;
                }
            }
            return Settings.System.putInt(getContentResolver(),
                    Settings.System.SCREEN_BRIGHTNESS,
                    pwm);
        } catch (SecurityException | IllegalArgumentException ex) {
            return false;
        }
    }

    private void showWriteSettingsPermissionNotice() {
        final Intent manageIntent = buildManageWriteSettingsIntent();
        SettingsPane page = new SettingsPane(this, "화면 밝기 권한");
        page.detail.setText("화면 밝기를 조절하려면 시스템 설정 변경 권한을 허용해 주세요.");
        if (manageIntent != null) {
            page.action("권한 설정 열기", () -> {
                page.dismiss();
                openIntent(manageIntent);
            });
        }
        page.action("닫기", page::dismiss);
        page.show();
    }

    final void openBrightnessPane() {
        if (!canWriteSystemSettings()) {
            showWriteSettingsPermissionNotice();
            return;
        }
        final int originalMode = Settings.System.getInt(getContentResolver(),
                Settings.System.SCREEN_BRIGHTNESS_MODE, Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL);
        final int originalPwm = Settings.System.getInt(
                getContentResolver(), Settings.System.SCREEN_BRIGHTNESS, 204);
        final int[] currentPct = new int[]{GenieCommandPolicy.brightnessPwmToPercent(originalPwm)};
        final boolean[] confirmed = new boolean[]{false};
        final boolean[] manualModeSet = new boolean[]{false};

        SettingsPane page = new SettingsPane(this, "화면 밝기 조절");
        page.detail.setText("좌우로 밝기를 조절하고 확인을 눌러 저장하세요.");

        LinearLayout sliderCard = new LinearLayout(this);
        sliderCard.setId(View.generateViewId());
        sliderCard.setOrientation(LinearLayout.VERTICAL);
        sliderCard.setGravity(Gravity.CENTER_HORIZONTAL);
        sliderCard.setFocusable(true);
        sliderCard.setClickable(true);
        sliderCard.setPadding(dp(18), dp(14), dp(18), dp(14));
        sliderCard.setBackground(focusableSurface(CARD, 0xFF1B2C52, KEY, 18));

        TextView valueView = new TextView(this);
        valueView.setTextColor(Color.WHITE);
        valueView.setTextSize(30f);
        valueView.setTypeface(Typeface.DEFAULT_BOLD);
        valueView.setGravity(Gravity.CENTER);
        sliderCard.addView(valueView);

        LinearLayout segRow = new LinearLayout(this);
        segRow.setOrientation(LinearLayout.HORIZONTAL);
        segRow.setPadding(0, dp(10), 0, dp(10));
        final GradientDrawable[] segDrawables = new GradientDrawable[10];
        float segCorner = dp(4);
        for (int i = 0; i < 10; i++) {
            View seg = new View(this);
            GradientDrawable segBg = new GradientDrawable();
            segBg.setCornerRadius(segCorner);
            segBg.setColor(0xFF243044);
            seg.setBackground(segBg);
            segDrawables[i] = segBg;
            LinearLayout.LayoutParams segLp = new LinearLayout.LayoutParams(0, dp(12), 1f);
            segLp.setMargins(dp(2), 0, dp(2), 0);
            seg.setLayoutParams(segLp);
            segRow.addView(seg);
        }
        sliderCard.addView(segRow, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        TextView guideView = new TextView(this);
        guideView.setText("◀ 어둡게 (-10%)   ·   밝게 (+10%) ▶   ·   ▼ 취소 / 확인 버튼 이동\nOK: 현재 밝기 적용   ·   취소 / 이전: 원래 밝기 복원");
        guideView.setTextColor(0xFF94A3B8);
        guideView.setTextSize(12.5f);
        guideView.setGravity(Gravity.CENTER);
        sliderCard.addView(guideView);

        page.addRow(sliderCard);

        Runnable refreshBrightnessUi = () -> {
            int pct = currentPct[0];
            int pwm = GenieCommandPolicy.brightnessPercentToPwm(pct);
            valueView.setText(pct + "%");
            int activeCount = pct / 10;
            for (int i = 0; i < 10; i++) {
                segDrawables[i].setColor(i < activeCount ? ACCENT : 0xFF243044);
            }
            sliderCard.setContentDescription("화면 밝기 " + pct + "퍼센트, 백라이트 " + pwm);
        };
        refreshBrightnessUi.run();

        final Runnable applyPreviewBrightness = () -> {
            if (isFinishing() || isDestroyed() || !page.isShowing()) return;
            int pwm = GenieCommandPolicy.brightnessPercentToPwm(currentPct[0]);
            if (writeSystemBrightnessPwm(pwm, !manualModeSet[0])) {
                manualModeSet[0] = true;
            } else {
                showWriteSettingsPermissionNotice();
            }
        };

        sliderCard.setOnClickListener(v -> {
            handler.removeCallbacks(applyPreviewBrightness);
            int pwm = GenieCommandPolicy.brightnessPercentToPwm(currentPct[0]);
            confirmed[0] = writeSystemBrightnessPwm(pwm, !manualModeSet[0]);
            if (confirmed[0]) {
                page.dismiss();
                showActionToast("화면 밝기를 " + currentPct[0] + "%로 설정했어요.");
            } else {
                showWriteSettingsPermissionNotice();
            }
        });

        sliderCard.setOnKeyListener((v, keyCode, event) -> {
            if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER
                    || keyCode == KeyEvent.KEYCODE_ENTER
                    || keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER) {
                if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                    v.performClick();
                }
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_RIGHT
                    || keyCode == KeyEvent.KEYCODE_PLUS
                    || keyCode == KeyEvent.KEYCODE_EQUALS
                    || keyCode == KeyEvent.KEYCODE_NUMPAD_ADD) {
                if (event.getAction() == KeyEvent.ACTION_DOWN) {
                    int next = Math.min(100, currentPct[0] + 10);
                    if (next != currentPct[0]) {
                        currentPct[0] = next;
                        refreshBrightnessUi.run();
                        handler.removeCallbacks(applyPreviewBrightness);
                        handler.postDelayed(applyPreviewBrightness, BRIGHTNESS_WRITE_DEBOUNCE_MS);
                    }
                }
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT
                    || keyCode == KeyEvent.KEYCODE_MINUS
                    || keyCode == KeyEvent.KEYCODE_NUMPAD_SUBTRACT) {
                if (event.getAction() == KeyEvent.ACTION_DOWN) {
                    int next = Math.max(10, currentPct[0] - 10);
                    if (next != currentPct[0]) {
                        currentPct[0] = next;
                        refreshBrightnessUi.run();
                        handler.removeCallbacks(applyPreviewBrightness);
                        handler.postDelayed(applyPreviewBrightness, BRIGHTNESS_WRITE_DEBOUNCE_MS);
                    }
                }
                return true;
            }
            return false;
        });

        TextView apply = page.action("확인", sliderCard::performClick);
        TextView cancel = page.action("취소", page::dismiss);
        sliderCard.setNextFocusDownId(apply.getId());
        apply.setNextFocusUpId(sliderCard.getId());
        cancel.setNextFocusUpId(apply.getId());
        page.show(() -> {
            handler.removeCallbacks(applyPreviewBrightness);
            if (!confirmed[0] && manualModeSet[0]) {
                writeSystemBrightnessPwm(originalPwm, false);
                if (originalMode == Settings.System.SCREEN_BRIGHTNESS_MODE_AUTOMATIC) {
                    try {
                        Settings.System.putInt(getContentResolver(), Settings.System.SCREEN_BRIGHTNESS_MODE, originalMode);
                    } catch (SecurityException | IllegalArgumentException unavailable) {
                        showActionToast("자동 밝기 설정을 복원할 수 없어요.");
                    }
                }
            }
        });
        sliderCard.requestFocus();
    }

    final Drawable defaultTileIcon(int index, int sizePx) {
        if (index == 3) {
            // The original square launcher asset in the bundled SOOP TV client.
            // The standalone javac build does not generate an R class.
            int asset = getResources().getIdentifier("soop_launcher", "drawable", getPackageName());
            if (asset != 0) return getDrawable(asset);
            return getPackageManager().getDefaultActivityIcon();
        }
        return new HomeActivity.BrandTileIcon(index, sizePx);
    }

    final Drawable loadRawPackageIcon(PackageManager pm, String pkg) {
        try {
            android.content.pm.ApplicationInfo info = pm.getApplicationInfo(pkg, 0);
            if (info.icon != 0) {
                Drawable raw = pm.getResourcesForApplication(info).getDrawableForDensity(
                        info.icon, getResources().getDisplayMetrics().densityDpi, null);
                if (raw != null && raw.getIntrinsicWidth() > 0 && raw.getIntrinsicHeight() > 0) {
                    return raw;
                }
                Drawable loaded = pm.getDrawable(pkg, info.icon, info);
                if (loaded != null && loaded.getIntrinsicWidth() > 0 && loaded.getIntrinsicHeight() > 0) {
                    return loaded;
                }
            }
        } catch (PackageManager.NameNotFoundException | RuntimeException ignored) {
        }
        return null;
    }

    final Drawable resolveTileIcon(int index, int sizePx) {
        if (index == 1 || index == 2 || index == 3 || index == 5 || index == GenieCommandPolicy.NETFLIX) {
            PackageManager pm = getPackageManager();
            for (String pkg : GenieCommandPolicy.TILE_PACKAGES[index]) {
                Drawable appIcon = loadRawPackageIcon(pm, pkg);
                if (appIcon != null) return normalizeAppIconToRoundedSquare(appIcon, sizePx);
            }
        }
        return defaultTileIcon(index, sizePx);
    }

    final Intent tileWebsite(int index) {
        String url = GenieCommandPolicy.TILE_FALLBACK_URLS[index];
        if (url == null) return null;
        Intent intent = new Intent(Intent.ACTION_VIEW, android.net.Uri.parse(url));
        intent.addCategory(Intent.CATEGORY_BROWSABLE);
        intent.putExtra("desktop_mode", GenieCommandPolicy.TILE_DESKTOP_MODE[index]);
        boolean immersive = GenieCommandPolicy.TILE_IMMERSIVE_WEB[index];
        intent.putExtra("immersive_app", immersive);
        if (immersive) intent.putExtra("cursor_mode", true);
        return intent.setPackage("org.ct1105.homebrowser.tv");
    }

    final List<Intent> nativeAppLaunchIntents(int index) {
        List<Intent> result = new ArrayList<>();
        if (index == GenieCommandPolicy.NETFLIX) {
            Intent mobile = mobileNetflixIntent();
            if (mobile != null) result.add(mobile);
            return result;
        }
        PackageManager pm = getPackageManager();
        for (String pkg : GenieCommandPolicy.TILE_PACKAGES[index]) {
            Intent tv = pm.getLeanbackLaunchIntentForPackage(pkg);
            if (tv != null) result.add(tv);
            Intent standard = pm.getLaunchIntentForPackage(pkg);
            if (standard != null && (tv == null || !standard.filterEquals(tv))) result.add(standard);
        }
        return result;
    }

    final String connectionReport(String status) {
        int nativeCount = 0;
        StringBuilder names = new StringBuilder();
        int[] tiles = availableMediaTiles();
        for (int i = 0; i < tiles.length; i++) {
            int tile = tiles[i];
            if (!nativeAppLaunchIntents(tile).isEmpty()) nativeCount++;
            if (i > 0) names.append(" · ");
            names.append(mediaLabel(tile));
        }
        PanelApiClient.Config cfg = activePanelConfig();

        return "• 설치된 미디어 앱: " + nativeCount + "/" + tiles.length
                + " (" + names + ")\n"
                + "• 홈패널 주소: " + (cfg != null ? cfg.origin : "미설정")
                + " (" + status + ")";
    }

    final SettingsPane showConnectionStatus(String status) {
        SettingsPane page = new SettingsPane(this, "연결 상태 확인");
        page.detail.setText(connectionReport(status));
        page.action("패널 주소 설정", this::configurePanel);
        page.action("닫기", page::dismiss);
        page.show();
        return page;
    }

    private void configureRemoteEditText(EditText editText, final Callable<View> upTarget,
                                         final Callable<View> downTarget) {
        editText.setOnKeyListener((v, keyCode, event) -> {
            if (keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
                if (event.getAction() == KeyEvent.ACTION_DOWN) {
                    InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
                    if (imm != null) imm.hideSoftInputFromWindow(v.getWindowToken(), 0);
                    try {
                        View next = downTarget != null ? downTarget.call() : null;
                        if (next != null) next.requestFocus();
                    } catch (Exception ignored) {
                    }
                }
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_UP) {
                if (event.getAction() == KeyEvent.ACTION_DOWN) {
                    InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
                    if (imm != null) imm.hideSoftInputFromWindow(v.getWindowToken(), 0);
                    try {
                        View prev = upTarget != null ? upTarget.call() : null;
                        if (prev != null) prev.requestFocus();
                    } catch (Exception ignored) {
                    }
                }
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER
                    || keyCode == KeyEvent.KEYCODE_ENTER
                    || keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER) {
                if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                    editText.setSelection(editText.getText().length());
                    InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
                    if (imm != null) {
                        imm.showSoftInput(editText, InputMethodManager.SHOW_IMPLICIT);
                    }
                }
                return true;
            }
            return false;
        });
    }

    final void configurePanel() {
        SettingsPane page = new SettingsPane(this, "패널 주소 설정");
        page.detail.setText("주소를 비우고 저장하면 기본 설정으로 돌아갑니다.");
        LinearLayout form = page.rows;
        PanelApiClient.Config active = activePanelConfig();

        TextView addrLabel = new TextView(this);
        addrLabel.setText("홈패널 서버 주소");
        addrLabel.setTextColor(0xFFCBD5E1);
        addrLabel.setTextSize(13f);
        addrLabel.setTypeface(Typeface.DEFAULT_BOLD);
        addrLabel.setPadding(0, 0, 0, dp(4));
        form.addView(addrLabel);

        EditText address = new EditText(this);
        address.setId(View.generateViewId());
        address.setSingleLine(true);
        address.setTextColor(Color.WHITE);
        address.setHintTextColor(0xFF64748B);
        address.setFilters(new InputFilter[]{new InputFilter.LengthFilter(256)});
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        address.setImeOptions(EditorInfo.IME_ACTION_NEXT);
        address.setPadding(dp(12), dp(9), dp(12), dp(9));
        address.setBackground(focusableSurface(CARD, 0xFF1B2C52, KEY, 16));
        address.setHint("192.168.x.x:4181 또는 HTTPS 주소");
        address.setText(active != null ? active.origin : "");
        form.addView(address);

        TextView tokLabel = new TextView(this);
        tokLabel.setText("기기 인증 토큰 (선택 · 비워 두면 기본 프로비저닝 토큰 자동 사용)");
        tokLabel.setTextColor(0xFFCBD5E1);
        tokLabel.setTextSize(13f);
        tokLabel.setTypeface(Typeface.DEFAULT_BOLD);
        tokLabel.setPadding(0, dp(10), 0, dp(4));
        form.addView(tokLabel);

        EditText tokenInput = new EditText(this);
        tokenInput.setId(View.generateViewId());
        tokenInput.setSingleLine(true);
        tokenInput.setTextColor(Color.WHITE);
        tokenInput.setHintTextColor(0xFF64748B);
        tokenInput.setFilters(new InputFilter[]{new InputFilter.LengthFilter(256)});
        tokenInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        tokenInput.setTypeface(Typeface.SANS_SERIF);
        tokenInput.setImeOptions(EditorInfo.IME_ACTION_DONE);
        tokenInput.setPadding(dp(12), dp(9), dp(12), dp(9));
        tokenInput.setBackground(focusableSurface(CARD, 0xFF1B2C52, KEY, 16));
        tokenInput.setHint("16~256자 토큰 (일반 사용 시 비워 둠)");
        final String savedToken = panelPrefs().getString("panel_token", "");
        tokenInput.setSaveEnabled(false);
        tokenInput.setText(savedToken);
        form.addView(tokenInput);

        TextView dpadHint = new TextView(this);
        dpadHint.setText("리모컨 ▲/▼로 항목 이동 · OK 버튼으로 키보드 열기");
        dpadHint.setTextColor(0xFF7E90A8);
        dpadHint.setTextSize(12f);
        dpadHint.setPadding(0, dp(6), 0, 0);
        form.addView(dpadHint);

        TextView errorHint = new TextView(this);
        errorHint.setTextColor(0xFFFCA5A5);
        errorHint.setTextSize(13.5f);
        errorHint.setTypeface(Typeface.DEFAULT_BOLD);
        errorHint.setPadding(0, dp(6), 0, 0);
        errorHint.setVisibility(View.GONE);
        form.addView(errorHint);

        address.setNextFocusDownId(tokenInput.getId());
        tokenInput.setNextFocusUpId(address.getId());

        Runnable saveAction = () -> {
            String raw = address.getText().toString().trim();
            String tok = tokenInput.getText().toString().trim();
            if (raw.isEmpty()) {
                panelPrefs().edit()
                        .remove("panel_url")
                        .remove("panel_token")
                        .apply();
                onPanelConfigChanged();
                page.dismiss();
                showActionToast("기본 홈패널 설정을 적용했어요.");
                return;
            }
            String normalized = PanelUrlPolicy.normalizeUserInput(raw);
            if (normalized == null) {
                errorHint.setText("사설 IPv4 주소(예: 192.168.x.x:4181) 또는 HTTPS 도메인을 입력해 주세요.");
                errorHint.setVisibility(View.VISIBLE);
                errorHint.post(() -> errorHint.requestRectangleOnScreen(
                        new android.graphics.Rect(0, 0, errorHint.getWidth(), errorHint.getHeight())));
                return;
            }
            if (!PanelUrlPolicy.isValidOptionalDeviceToken(tok)) {
                errorHint.setText("기기 토큰은 비워 두거나 공백 없는 16~256자 영문·숫자 형식이어야 합니다.");
                errorHint.setVisibility(View.VISIBLE);
                errorHint.post(() -> errorHint.requestRectangleOnScreen(
                        new android.graphics.Rect(0, 0, errorHint.getWidth(), errorHint.getHeight())));
                return;
            }
            String origin = PanelApiClient.stripTrailingSlash(normalized);
            if (!tok.isEmpty() && tok.equals(savedToken) && active != null && !origin.equals(active.origin)) {
                errorHint.setText("주소를 바꿀 때는 기존 토큰을 지우거나 새 토큰을 입력해 주세요.");
                errorHint.setVisibility(View.VISIBLE);
                errorHint.post(() -> errorHint.requestRectangleOnScreen(
                        new android.graphics.Rect(0, 0, errorHint.getWidth(), errorHint.getHeight())));
                tokenInput.requestFocus();
                return;
            }
            SharedPreferences.Editor ed = panelPrefs().edit().putString("panel_url", origin);
            if (tok.isEmpty()) ed.remove("panel_token");
            else ed.putString("panel_token", tok);
            ed.apply();
            onPanelConfigChanged();
            page.dismiss();
            showActionToast("패널 주소를 저장했어요.");
        };
        TextView save = page.action("저장", saveAction);
        page.action("취소", page::dismiss);
        page.action("기본 설정 복원", () -> {
            panelPrefs().edit().remove("panel_url").remove("panel_token").apply();
            onPanelConfigChanged();
            page.dismiss();
            showActionToast("기본 홈패널 설정으로 복원했어요.");
        });
        tokenInput.setNextFocusDownId(save.getId());
        save.setNextFocusUpId(tokenInput.getId());
        configureRemoteEditText(address, () -> address, () -> tokenInput);
        configureRemoteEditText(tokenInput, () -> address, () -> save);
        address.setOnEditorActionListener((tv, actionId, ev) -> {
            if (actionId != EditorInfo.IME_ACTION_NEXT) return false;
            tokenInput.requestFocus();
            return true;
        });
        tokenInput.setOnEditorActionListener((tv, actionId, ev) -> {
            if (actionId != EditorInfo.IME_ACTION_DONE) return false;
            saveAction.run();
            return true;
        });
        page.show();
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN
                | WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        address.requestFocus();
    }
}
