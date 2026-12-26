package org.ct1105.homebrowser.tv;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ComponentCallbacks2;
import android.content.Context;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewTreeObserver;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.CookieManager;
import android.webkit.GeolocationPermissions;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONException;

public final class BrowserActivity extends Activity {
    private static final int MAX_TABS = 4;
    private static final int FULLSCREEN_PROBE_RETRIES = 5;
    private static final long FULLSCREEN_CONFIRM_MS = 1000L;
    private static final long TOP_SCROLLER_PROBE_INTERVAL_MS = 250L;
    private static final ExecutorService COOKIE_FLUSH_EXECUTOR = Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "HomeBrowserCookieFlush");
        t.setDaemon(true);
        return t;
    });
    private final ArrayList<Tab> tabs = new ArrayList<>();
    private int selected;
    private WebView web;
    private LinearLayout rootLayout;
    private LinearLayout toolbar;
    private LinearLayout tabBar;
    private FrameLayout page;
    private LinearLayout errorOverlay;
    private FrameLayout fullscreenHolder;
    private View customVideoView;
    private WebChromeClient.CustomViewCallback customViewCallback;
    private PointerOverlayView pointerOverlay;
    private TextView hudPillView;
    private final Handler uiHandler = new Handler(Looper.getMainLooper());
    private final Runnable hideHudRunnable = () -> {
        if (hudPillView != null) hudPillView.setVisibility(View.GONE);
    };
    private Button address;
    private Button back;
    private Button forward;
    private Button cursorToggle;
    private Button desktopToggle;
    private ProgressBar progress;
    private AlertDialog addressDialog;
    private int previousTabBeforeNew = -1;
    private boolean resumed;
    private boolean deferredCreateNavigation;
    private boolean pageFailed;
    private boolean desktopMode;
    private boolean cursorMode;
    private String navigationScript;
    private int navigationGeneration;
    private boolean immersiveAppMode;
    private boolean fullscreenVideoKeys;
    private boolean toolbarFocusAfterFullscreen;
    private boolean immersiveHintShown;
    private boolean innerScrollerAtTop = true;
    private long lastTopProbeUptimeMs;
    private float cursorX = -1f;
    private float cursorY = -1f;
    private long lastToolbarActionMs;
    private long consumedSelectDownTime = Long.MIN_VALUE;
    private String defaultUserAgent;
    private OnBackInvokedCallback backCallback;
    private final BrowserKeyPolicy.Router keyRouter = new BrowserKeyPolicy.Router();

    private static final class Tab {
        String url;
        String title = "새 탭";
        Bundle history;
    }

    private final class PointerOverlayView extends View {
        private final Paint fillPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint ringPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint dotPaint = new Paint(Paint.ANTI_ALIAS_FLAG);

        PointerOverlayView(Context context) {
            super(context);
            setClickable(false);
            setFocusable(false);
            fillPaint.setStyle(Paint.Style.FILL);
            fillPaint.setColor(0x6600A8E8);
            ringPaint.setStyle(Paint.Style.STROKE);
            ringPaint.setStrokeWidth(dp(2));
            ringPaint.setColor(Color.WHITE);
            dotPaint.setStyle(Paint.Style.FILL);
            dotPaint.setColor(Color.WHITE);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            float cx = getWidth() * 0.5f;
            float cy = getHeight() * 0.5f;
            float r = dp(10);
            canvas.drawCircle(cx, cy, r, fillPaint);
            canvas.drawCircle(cx, cy, r, ringPaint);
            canvas.drawCircle(cx, cy, dp(2), dotPaint);
        }
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Color.BLACK);
        getWindow().setNavigationBarColor(Color.BLACK);
        if (Build.VERSION.SDK_INT >= 33) {
            backCallback = this::handleBack;
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, backCallback);
        }
        cursorMode = getPreferences(MODE_PRIVATE).getBoolean("cursor_mode", false);
        createLayout();
        if (state != null) {
            desktopMode = state.getBoolean("desktop_mode", false);
            cursorMode = state.getBoolean("cursor_mode", cursorMode);
            immersiveAppMode = state.getBoolean("immersive_mode", false);
            applyChromePadding();
            ArrayList<String> savedUrls = state.getStringArrayList("tab_urls");
            ArrayList<String> savedTitles = state.getStringArrayList("tab_titles");
            if (savedUrls != null && !savedUrls.isEmpty()) {
                for (int i = 0; i < Math.min(MAX_TABS, savedUrls.size()); i++) {
                    Tab t = new Tab();
                    String u = savedUrls.get(i);
                    t.url = (u == null || u.isEmpty()) ? null : BrowserUrlPolicy.navigation(u);
                    if (savedTitles != null && i < savedTitles.size() && savedTitles.get(i) != null) {
                        t.title = savedTitles.get(i);
                    }
                    tabs.add(t);
                }
            }
            if (tabs.isEmpty()) tabs.add(new Tab());
            int restoredSel = Math.max(0, Math.min(tabs.size() - 1, state.getInt("selected_tab", 0)));
            showTab(restoredSel);
        } else {
            tabs.add(new Tab());
            showTab(0);
            acceptIntent(getIntent(), true);
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        saveTab();
        ArrayList<String> urls = new ArrayList<>();
        ArrayList<String> titles = new ArrayList<>();
        for (Tab t : tabs) {
            urls.add(t.url == null ? "" : t.url);
            titles.add(t.title == null ? "새 탭" : t.title);
        }
        outState.putStringArrayList("tab_urls", urls);
        outState.putStringArrayList("tab_titles", titles);
        outState.putInt("selected_tab", selected);
        outState.putBoolean("desktop_mode", desktopMode);
        outState.putBoolean("cursor_mode", cursorMode);
        outState.putBoolean("immersive_mode", immersiveAppMode);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        acceptIntent(intent);
    }

    private boolean throttleToolbarAction() {
        long now = SystemClock.elapsedRealtime();
        if (now - lastToolbarActionMs < 300L) return true;
        lastToolbarActionMs = now;
        return false;
    }

    private void acceptIntent(Intent intent) {
        acceptIntent(intent, false);
    }

    private void acceptIntent(Intent intent, boolean fromCreate) {
        if (intent == null) return;
        if (intent.hasExtra("immersive_app")) {
            setImmersiveAppMode(intent.getBooleanExtra("immersive_app", false));
        } else {
            setImmersiveAppMode(false);
        }
        if (intent.hasExtra("desktop_mode")) {
            setDesktopMode(intent.getBooleanExtra("desktop_mode", false), false);
        }
        boolean preference = getPreferences(MODE_PRIVATE).getBoolean("cursor_mode", false);
        setCursorMode(intent.getBooleanExtra("cursor_mode", immersiveAppMode || preference));
        if (Intent.ACTION_VIEW.equals(intent.getAction())) {
            String url = BrowserUrlPolicy.navigation(intent.getDataString());
            if (url == null) message("HTTP 또는 HTTPS 주소만 열 수 있어요.");
            // A YouTube video link goes straight to the YouTube app when it is installed; otherwise it loads
            // in a WebView after the first frame like any other page (navigate() retries the app first).
            else if (fromCreate && !openYouTubeVideo(url)) navigateAfterFirstFrame(url);
            else navigate(url);
        }
    }

    // Only for the VIEW intent that created the activity: new WebView starts Chromium, which takes long
    // enough here to hold back the first frame. Address and progress show now, the page loads after that frame.
    private void navigateAfterFirstFrame(String url) {
        final Tab tab = tabs.get(selected);
        tab.url = url;
        address.setText(url);
        // The empty tab card would otherwise show until the WebView replaces it
        page.removeAllViews();
        progress.setVisibility(View.VISIBLE);
        address.requestFocus();
        deferredCreateNavigation = true;
        runAfterFirstFrame(() -> {
            deferredCreateNavigation = false;
            // The tab was switched, closed or navigated meanwhile (onNewIntent, toolbar): leave it alone
            if (web != null || selected >= tabs.size() || tabs.get(selected) != tab || !url.equals(tab.url)) {
                if (web == null) progress.setVisibility(View.GONE);
                return;
            }
            navigate(url);
        });
    }

    private void runAfterFirstFrame(Runnable action) {
        final View root = rootLayout;
        root.getViewTreeObserver().addOnDrawListener(new ViewTreeObserver.OnDrawListener() {
            private boolean posted;
            @Override public void onDraw() {
                if (posted) return;
                posted = true;
                // The frame goes to the render thread once onDraw returns, and a draw listener must not
                // remove itself inside onDraw: both the removal and the action wait for the next message
                final ViewTreeObserver.OnDrawListener self = this;
                uiHandler.post(() -> {
                    root.getViewTreeObserver().removeOnDrawListener(self);
                    if (isFinishing() || isDestroyed()) return;
                    action.run();
                });
            }
        });
    }

    private int dp(int size) { return Math.round(size * getResources().getDisplayMetrics().density); }

    private GradientDrawable background(boolean focus, int radiusDp, boolean primary) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(focus ? (primary ? 0xFF2B4C7E : 0xFF283246) : (primary ? 0xFF1D3557 : 0xFF141821));
        shape.setCornerRadius(dp(radiusDp));
        shape.setStroke(dp(focus ? 2 : 1), focus ? Color.WHITE : (primary ? 0xFF3B6EA5 : 0xFF2C3446));
        return shape;
    }

    private static boolean isSelectKey(int keyCode) {
        return keyCode == KeyEvent.KEYCODE_DPAD_CENTER
                || keyCode == KeyEvent.KEYCODE_ENTER
                || keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER;
    }

    private void bindInstantKeyClick(View view) {
        if (view == null) return;
        final long[] activeDownTime = {Long.MIN_VALUE};
        view.setOnKeyListener((v, key, event) -> {
            if (!isSelectKey(key)) return false;
            if (event.getAction() == KeyEvent.ACTION_DOWN) {
                if (event.getRepeatCount() == 0 && !event.isCanceled()) {
                    activeDownTime[0] = event.getDownTime();
                    consumedSelectDownTime = event.getDownTime();
                    v.performClick();
                }
                return true;
            }
            if (event.getAction() == KeyEvent.ACTION_UP) {
                if (activeDownTime[0] == event.getDownTime()) {
                    activeDownTime[0] = Long.MIN_VALUE;
                }
                return true;
            }
            return false;
        });
    }

    private Button compactButton(String label, String description, int minWidthDp, float weight, int heightDp, Runnable action) {
        Button value = new Button(this);
        value.setId(View.generateViewId());
        value.setText(label);
        value.setTextColor(Color.WHITE);
        value.setTextSize(12f);
        value.setAllCaps(false);
        value.setSingleLine(true);
        value.setEllipsize(TextUtils.TruncateAt.END);
        value.setFocusable(true);
        value.setMinWidth(0);
        value.setMinimumWidth(dp(minWidthDp));
        value.setMinHeight(0);
        value.setMinimumHeight(0);
        value.setPadding(dp(7), 0, dp(7), 0);
        if (description != null) value.setContentDescription(description);
        StateListDrawable states = new StateListDrawable();
        states.addState(new int[]{android.R.attr.state_focused}, background(true, 6, false));
        states.addState(new int[]{android.R.attr.state_pressed}, background(true, 6, false));
        states.addState(new int[]{}, background(false, 6, false));
        value.setBackground(states);
        value.setOnClickListener(v -> action.run());
        bindInstantKeyClick(value);
        LinearLayout.LayoutParams size = weight > 0f
                ? new LinearLayout.LayoutParams(0, dp(heightDp), weight)
                : new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(heightDp));
        size.setMargins(dp(2), dp(2), dp(2), dp(2));
        value.setLayoutParams(size);
        return value;
    }

    private Button cardButton(String label, boolean primary, Runnable action) {
        Button btn = new Button(this);
        btn.setId(View.generateViewId());
        btn.setText(label);
        btn.setTextColor(Color.WHITE);
        btn.setTextSize(14.5f);
        btn.setTypeface(Typeface.DEFAULT_BOLD);
        btn.setAllCaps(false);
        btn.setSingleLine(true);
        btn.setPadding(dp(18), dp(8), dp(18), dp(8));
        StateListDrawable states = new StateListDrawable();
        states.addState(new int[]{android.R.attr.state_focused}, background(true, 10, primary));
        states.addState(new int[]{android.R.attr.state_pressed}, background(true, 10, primary));
        states.addState(new int[]{}, background(false, 10, primary));
        btn.setBackground(states);
        btn.setOnClickListener(v -> action.run());
        bindInstantKeyClick(btn);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(42));
        lp.setMargins(dp(5), 0, dp(5), 0);
        btn.setLayoutParams(lp);
        return btn;
    }

    private void createLayout() {
        FrameLayout outer = new FrameLayout(this);
        outer.setBackgroundColor(Color.BLACK);

        rootLayout = new LinearLayout(this);
        rootLayout.setOrientation(LinearLayout.VERTICAL);
        rootLayout.setBackgroundColor(Color.BLACK);
        applyChromePadding();
        rootLayout.setOnApplyWindowInsetsListener((v, insets) -> {
            int padH = immersiveAppMode ? 0 : dp(6);
            int padTop = immersiveAppMode ? 0 : dp(2);
            v.setPadding(padH + insets.getSystemWindowInsetLeft(), padTop + insets.getSystemWindowInsetTop(),
                    padH + insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });

        toolbar = new LinearLayout(this);
        toolbar.setOrientation(LinearLayout.HORIZONTAL);
        toolbar.setGravity(Gravity.CENTER_VERTICAL);
        toolbar.setPadding(0, 0, dp(30), 0);

        back = compactButton("◀", "뒤로", 28, 0f, 28, () -> { if (web != null && web.canGoBack()) web.goBack(); });
        forward = compactButton("▶", "앞으로", 28, 0f, 28, () -> { if (web != null && web.canGoForward()) web.goForward(); });
        Button reloadBtn = compactButton("↻", "새로고침", 28, 0f, 28, () -> {
            if (throttleToolbarAction()) return;
            retryCurrentPage();
        });
        address = compactButton("주소·검색 입력", "주소 또는 검색어 입력", 120, 1f, 28, this::editAddress);
        address.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        address.setPadding(dp(10), 0, dp(10), 0);

        cursorToggle = compactButton(cursorLabel(), "칸 이동과 커서 전환", 56, 0f, 28, this::toggleNavigation);
        desktopToggle = compactButton(desktopLabel(), "데스크톱 모드 전환", 46, 0f, 28, () -> setDesktopMode(!desktopMode, true));
        Button fullscreenBtn = compactButton("전체", "영상 전체화면 전환", 34, 0f, 28, () -> {
            if (!throttleToolbarAction()) executeOttAction(BrowserUrlPolicy.OttMediaAction.TOGGLE_FULLSCREEN);
        });
        Button newTabBtn = compactButton("+탭", "새 탭", 34, 0f, 28, () -> {
            if (!throttleToolbarAction()) addTab();
        });
        Button closeTabBtn = compactButton("✕", "탭 닫기", 28, 0f, 28, () -> {
            if (!throttleToolbarAction()) closeTab();
        });

        toolbar.addView(back);
        toolbar.addView(forward);
        toolbar.addView(reloadBtn);
        toolbar.addView(address);
        toolbar.addView(cursorToggle);
        toolbar.addView(desktopToggle);
        toolbar.addView(fullscreenBtn);
        toolbar.addView(newTabBtn);
        toolbar.addView(closeTabBtn);
        rootLayout.addView(toolbar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        tabBar = new LinearLayout(this);
        tabBar.setOrientation(LinearLayout.HORIZONTAL);
        tabBar.setVisibility(View.GONE);
        rootLayout.addView(tabBar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setMax(100);
        progress.setProgressTintList(ColorStateList.valueOf(0xFF38BDF8));
        progress.setProgressBackgroundTintList(ColorStateList.valueOf(0xFF1E293B));
        progress.setVisibility(View.GONE);
        rootLayout.addView(progress, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(2)));

        page = new FrameLayout(this);
        page.setBackgroundColor(0xFF07090E);
        pointerOverlay = new PointerOverlayView(this);
        rootLayout.addView(page, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        fullscreenHolder = new FrameLayout(this);
        fullscreenHolder.setBackgroundColor(Color.BLACK);
        fullscreenHolder.setVisibility(View.GONE);

        hudPillView = new TextView(this);
        hudPillView.setTextColor(Color.WHITE);
        hudPillView.setTextSize(14f);
        hudPillView.setTypeface(Typeface.DEFAULT_BOLD);
        hudPillView.setSingleLine(false);
        hudPillView.setGravity(Gravity.CENTER);
        hudPillView.setPadding(dp(18), dp(9), dp(18), dp(9));
        GradientDrawable hudBg = new GradientDrawable();
        hudBg.setColor(0xE60F172A);
        hudBg.setCornerRadius(dp(999));
        hudBg.setStroke(dp(1), 0xFF38BDF8);
        hudPillView.setBackground(hudBg);
        hudPillView.setVisibility(View.GONE);
        FrameLayout.LayoutParams hudLp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        hudLp.setMargins(dp(24), 0, dp(24), dp(26));

        outer.addView(rootLayout, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        outer.addView(fullscreenHolder, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        outer.addView(hudPillView, hudLp);
        setContentView(outer);
    }

    private void showHudPill(String text, long durationMs) {
        if (hudPillView == null || text == null || text.isEmpty()) return;
        uiHandler.removeCallbacks(hideHudRunnable);
        hudPillView.setText(text);
        hudPillView.setVisibility(View.VISIBLE);
        hudPillView.bringToFront();
        uiHandler.postDelayed(hideHudRunnable, durationMs);
    }

    private void retryCurrentPage() {
        hideErrorOverlay();
        if (web != null) {
            web.setVisibility(View.VISIBLE);
            web.reload();
            web.requestFocus();
        } else if (!tabs.isEmpty() && tabs.get(selected).url != null) {
            navigate(tabs.get(selected).url);
        } else {
            editAddress();
        }
    }

    private boolean isErrorOverlayVisible() {
        return errorOverlay != null && errorOverlay.getVisibility() == View.VISIBLE;
    }

    private void hideErrorOverlay() {
        if (errorOverlay != null) {
            if (errorOverlay.getParent() instanceof ViewGroup) {
                ((ViewGroup) errorOverlay.getParent()).removeView(errorOverlay);
            }
            errorOverlay = null;
            syncPointerOverlay();
        }
    }

    // Measure against the actual content width on every resize. A freeform
    // launch can reuse the same activity after a fullscreen session.
    private LinearLayout centeredCard(int maxWidthDp) {
        return new LinearLayout(this) {
            @Override protected void onMeasure(int widthSpec, int heightSpec) {
                int width = dp(maxWidthDp);
                if (MeasureSpec.getMode(widthSpec) != MeasureSpec.UNSPECIFIED) {
                    width = Math.min(width, MeasureSpec.getSize(widthSpec));
                }
                super.onMeasure(MeasureSpec.makeMeasureSpec(width, MeasureSpec.EXACTLY), heightSpec);
            }
        };
    }

    private void showErrorOverlay(String titleText, String detailText) {
        hideErrorOverlay();
        if (web != null) web.setVisibility(View.INVISIBLE);
        progress.setVisibility(View.GONE);

        LinearLayout center = new LinearLayout(this);
        center.setOrientation(LinearLayout.VERTICAL);
        center.setGravity(Gravity.CENTER);
        center.setBackgroundColor(0xFF07090E);
        center.setPadding(dp(32), dp(24), dp(32), dp(24));

        LinearLayout card = centeredCard(540);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER_HORIZONTAL);
        GradientDrawable cardBg = new GradientDrawable();
        cardBg.setColor(0xFF111621);
        cardBg.setCornerRadius(dp(16));
        cardBg.setStroke(dp(1), 0xFF28354D);
        card.setBackground(cardBg);
        card.setPadding(dp(28), dp(24), dp(28), dp(24));

        TextView title = new TextView(this);
        title.setText(titleText);
        title.setTextColor(Color.WHITE);
        title.setTextSize(21f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);
        card.addView(title);

        TextView detail = new TextView(this);
        detail.setText(detailText);
        detail.setTextColor(0xFF94A3B8);
        detail.setTextSize(14.5f);
        detail.setGravity(Gravity.CENTER);
        detail.setMaxLines(3);
        detail.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        detail.setPadding(0, dp(10), 0, dp(18));
        card.addView(detail);

        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.HORIZONTAL);
        actions.setGravity(Gravity.CENTER);

        Button retryBtn = cardButton("다시 시도", true, this::retryCurrentPage);
        Button addrBtn = cardButton("주소·검색 입력", false, this::editAddress);
        Button homeBtn = cardButton("브라우저 닫기", false, this::finish);
        actions.addView(retryBtn);
        actions.addView(addrBtn);
        actions.addView(homeBtn);
        card.addView(actions);

        center.addView(card, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        errorOverlay = center;
        page.addView(center, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        syncPointerOverlay();
        retryBtn.requestFocus();
    }

    private View buildEmptyTabView() {
        LinearLayout center = new LinearLayout(this);
        center.setOrientation(LinearLayout.VERTICAL);
        center.setGravity(Gravity.CENTER);
        center.setBackgroundColor(0xFF07090E);
        center.setPadding(dp(28), dp(20), dp(28), dp(20));

        LinearLayout card = centeredCard(620);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER_HORIZONTAL);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xFF111621);
        bg.setCornerRadius(dp(16));
        bg.setStroke(dp(1), 0xFF232C3F);
        card.setBackground(bg);
        card.setPadding(dp(28), dp(22), dp(28), dp(22));

        TextView title = new TextView(this);
        title.setText("인터넷 · 빠른 시작");
        title.setTextColor(Color.WHITE);
        title.setTextSize(21f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        card.addView(title);

        TextView guide = new TextView(this);
        guide.setText("방향키로 검색 결과를 한 칸씩 이동하고 확인을 눌러 여세요.\n"
                + "＊ 칸 이동 ↔ 커서   ·   0 주소·검색   ·   빨간 버튼 상단바   ·   ＃ PC·모바일");
        guide.setTextColor(0xFF94A3B8);
        guide.setTextSize(14f);
        guide.setGravity(Gravity.CENTER);
        guide.setLineSpacing(dp(3), 1.0f);
        guide.setPadding(0, dp(8), 0, dp(18));
        card.addView(guide);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER);

        Button searchBtn = cardButton("주소·검색어 입력", true, this::editAddress);
        Button googleBtn = cardButton("Google", false, () -> navigate("https://www.google.com/"));
        Button naverBtn = cardButton("NAVER", false, () -> navigate("https://www.naver.com/"));
        row.addView(searchBtn);
        row.addView(googleBtn);
        row.addView(naverBtn);
        card.addView(row);

        center.addView(card, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        center.setTag(searchBtn);
        return center;
    }

    private void applyChromePadding() {
        if (rootLayout == null) return;
        if (immersiveAppMode) {
            rootLayout.setPadding(0, 0, 0, 0);
            if (toolbar != null) toolbar.setVisibility(View.GONE);
            if (tabBar != null) tabBar.setVisibility(View.GONE);
        } else {
            rootLayout.setPadding(dp(6), dp(2), dp(6), 0);
            if (toolbar != null) toolbar.setVisibility(View.VISIBLE);
        }
    }

    private void setImmersiveAppMode(boolean immersive) {
        this.immersiveAppMode = immersive;
        applyChromePadding();
    }

    private String cursorLabel() {
        return cursorMode ? "＊ 커서" : "＊ 칸 이동";
    }

    private void setCursorMode(boolean enabled) {
        if (enabled && !cursorMode) clearCell();
        this.cursorMode = enabled;
        if (cursorToggle != null) cursorToggle.setText(cursorLabel());
        syncPointerOverlay();
    }

    private void toggleNavigation() {
        setCursorMode(!cursorMode);
        if (!immersiveAppMode) getPreferences(MODE_PRIVATE).edit().putBoolean("cursor_mode", cursorMode).apply();
        if (web != null && !isErrorOverlayVisible() && customVideoView == null) {
            web.requestFocus();
            if (!cursorMode) moveCell("enter");
        }
        showHudPill(cursorMode ? "커서 · 방향키로 이동하고 확인으로 클릭"
                               : "칸 이동 · 방향키로 항목을 고르고 확인으로 열기", 1700L);
    }

    private void syncPointerOverlay() {
        if (pointerOverlay == null) return;
        boolean visible = cursorMode && web != null && web.hasFocus() && !isErrorOverlayVisible();
        if (!visible) {
            pointerOverlay.setVisibility(View.GONE);
            return;
        }
        if ((cursorX < 0f || cursorY < 0f) && page != null && page.getWidth() > 0 && page.getHeight() > 0) {
            cursorX = page.getWidth() * 0.5f;
            cursorY = page.getHeight() * 0.5f;
        }
        if (cursorX < 0f || cursorY < 0f) {
            pointerOverlay.setVisibility(View.INVISIBLE);
            if (page != null) page.post(this::syncPointerOverlay);
            return;
        }
        float half = dp(12);
        pointerOverlay.setTranslationX(cursorX - half);
        pointerOverlay.setTranslationY(cursorY - half);
        if (pointerOverlay.getVisibility() != View.VISIBLE) {
            pointerOverlay.setVisibility(View.VISIBLE);
        }
    }

    private void attachPointerOverlay() {
        if (pointerOverlay == null || page == null) return;
        if (pointerOverlay.getParent() instanceof ViewGroup) {
            ((ViewGroup) pointerOverlay.getParent()).removeView(pointerOverlay);
        }
        int size = dp(24);
        page.addView(pointerOverlay, new FrameLayout.LayoutParams(size, size, Gravity.TOP | Gravity.LEFT));
        pointerOverlay.bringToFront();
        syncPointerOverlay();
    }

    private void drawTabs() {
        if (immersiveAppMode || tabs.size() <= 1) {
            tabBar.removeAllViews();
            tabBar.setVisibility(View.GONE);
            return;
        }
        int focused = -1;
        for (int i = 0; i < tabBar.getChildCount(); i++) if (tabBar.getChildAt(i).hasFocus()) focused = i;
        tabBar.removeAllViews();
        tabBar.setVisibility(View.VISIBLE);
        for (int i = 0; i < tabs.size(); i++) {
            final int index = i;
            Tab tab = tabs.get(i);
            Button item = compactButton((i == selected ? "● " : "") + (i + 1) + " " + tab.title,
                    "탭 " + (i + 1) + ", " + tab.title, 60, 1f, 24, () -> {
                        if (index != selected) { saveTab(); showTab(index); }
                        address.requestFocus();
                    });
            item.setTextSize(11f);
            tabBar.addView(item);
        }
        if (focused >= 0 && focused < tabBar.getChildCount()) tabBar.getChildAt(focused).requestFocus();
    }

    private void saveTab() {
        if (web == null || tabs.isEmpty()) return;
        Tab tab = tabs.get(selected); tab.history = new Bundle(); web.saveState(tab.history);
        String url = BrowserUrlPolicy.navigation(web.getUrl());
        if (url != null) tab.url = url;
    }

    private void disposeWeb() {
        exitCustomFullscreen();
        hideErrorOverlay();
        if (web == null) return;
        WebView previous = web; web = null;
        previous.stopLoading(); previous.onPause(); page.removeView(previous);
        previous.setWebChromeClient(null); previous.setWebViewClient(new WebViewClient()); previous.destroy();
    }

    private void showTab(int index) {
        disposeWeb(); selected = index; page.removeAllViews();
        innerScrollerAtTop = true;
        lastTopProbeUptimeMs = 0L;
        Tab tab = tabs.get(selected);
        if (tab.url == null) {
            View emptyView = buildEmptyTabView();
            page.addView(emptyView, new FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
            address.setText("주소·검색 입력");
            drawTabs(); updateControls();
            if (emptyView.getTag() instanceof View) {
                ((View) emptyView.getTag()).requestFocus();
            } else {
                address.requestFocus();
            }
        } else {
            address.setText(tab.url);
            if (createWeb()) {
                if (tab.history == null || web.restoreState(tab.history) == null) web.loadUrl(tab.url);
                web.requestFocus();
            }
            drawTabs(); updateControls();
        }
    }

    private void addTab() {
        if (tabs.size() == MAX_TABS) { message("탭은 최대 4개까지 열 수 있어요."); return; }
        saveTab();
        previousTabBeforeNew = selected;
        tabs.add(new Tab());
        showTab(tabs.size() - 1);
        editAddress();
    }

    private void closeTab() {
        previousTabBeforeNew = -1;
        disposeWeb(); tabs.remove(selected);
        if (tabs.isEmpty()) tabs.add(new Tab());
        showTab(Math.min(selected, tabs.size() - 1));
    }

    private String desktopLabel() {
        return desktopMode ? "PC:켬" : "PC:끔";
    }

    private void applyUserAgent(WebSettings settings) {
        if (settings == null) return;
        if (defaultUserAgent == null) defaultUserAgent = settings.getUserAgentString();
        settings.setUserAgentString(desktopMode ? BrowserUrlPolicy.DESKTOP_USER_AGENT : defaultUserAgent);
        settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true);
    }

    private void setDesktopMode(boolean enabled, boolean reloadIfOpen) {
        desktopMode = enabled;
        if (desktopToggle != null) desktopToggle.setText(desktopLabel());
        if (web != null) {
            applyUserAgent(web.getSettings());
            if (reloadIfOpen) retryCurrentPage();
        }
    }

    private void updateControls() {
        boolean canBack = web != null && web.canGoBack();
        boolean canForward = web != null && web.canGoForward();
        if ((!canBack && back != null && back.hasFocus())
                || (!canForward && forward != null && forward.hasFocus())) {
            if (address != null) address.requestFocus();
        }
        back.setEnabled(canBack);
        forward.setEnabled(canForward);
        back.setAlpha(canBack ? 1.0f : 0.45f);
        forward.setAlpha(canForward ? 1.0f : 0.45f);
        if (desktopToggle != null) desktopToggle.setText(desktopLabel());
        if (cursorToggle != null) cursorToggle.setText(cursorLabel());
    }

    private void exitCustomFullscreen() {
        if (customVideoView == null) return;
        rootLayout.setDescendantFocusability(ViewGroup.FOCUS_BEFORE_DESCENDANTS);
        // Hand the focus back to the page before the fullscreen view that holds it goes away
        if (fullscreenHolder.hasFocus() && web != null && !isErrorOverlayVisible()) web.requestFocus();
        fullscreenHolder.removeAllViews();
        fullscreenHolder.setVisibility(View.GONE);
        customVideoView = null;
        fullscreenVideoKeys = false;
        if (customViewCallback != null) {
            customViewCallback.onCustomViewHidden();
            customViewCallback = null;
        }
    }

    private boolean createWeb() {
        page.removeAllViews();
        errorOverlay = null;
        WebView current;
        try {
            current = new WebView(this);
        } catch (RuntimeException error) {
            web = null; pageFailed = true;
            progress.setVisibility(View.GONE);
            showErrorOverlay("WebView를 시작하지 못했어요", "잠시 후 다시 시도하거나 브라우저를 다시 열어 주세요.");
            updateControls();
            return false;
        }
        web = current;
        current.setOnFocusChangeListener((view, focused) -> {
            if (web != view) return;
            if (!cursorMode) {
                if (focused) moveCell("enter");
                else clearCell();
            }
            syncPointerOverlay();
        });
        current.setId(View.generateViewId()); current.setFocusable(true); current.setFocusableInTouchMode(true);
        current.setBackgroundColor(Color.BLACK);
        WebSettings settings = current.getSettings();
        settings.setJavaScriptEnabled(true); settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(false); settings.setAllowContentAccess(false);
        settings.setAllowFileAccessFromFileURLs(false); settings.setAllowUniversalAccessFromFileURLs(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setJavaScriptCanOpenWindowsAutomatically(false); settings.setSupportMultipleWindows(false);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setSafeBrowsingEnabled(false);
        settings.setGeolocationEnabled(false);
        applyUserAgent(settings);
        WebView.setWebContentsDebuggingEnabled(false);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(current, false);
        current.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                boolean blocked = BrowserUrlPolicy.navigation(request.getUrl().toString()) == null;
                if (blocked && request.isForMainFrame()) message("보안 정책상 HTTP/HTTPS 주소만 이동할 수 있어요.");
                return blocked || (request.isForMainFrame() && request.hasGesture()
                        && openYouTubeVideo(request.getUrl().toString()));
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return BrowserUrlPolicy.navigation(url) == null;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                if (BrowserUrlPolicy.navigation(request.getUrl().toString()) != null) return null;
                return new WebResourceResponse("text/plain", "UTF-8", 403, "Blocked", null, new ByteArrayInputStream(new byte[0]));
            }
            @Override public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
                handler.cancel();
                if (view == web) {
                    pageFailed = true;
                    String failing = error != null && error.getUrl() != null ? error.getUrl() : "";
                    showErrorOverlay("보안 인증서를 확인할 수 없어요",
                            "안전하지 않은 인증서로 인해 연결을 차단했습니다.\n" + failing);
                }
            }
            @Override public void onPageStarted(WebView view, String url, Bitmap icon) {
                if (view != web) return;
                navigationGeneration++;
                String valid = BrowserUrlPolicy.navigation(url);
                if (valid == null) { view.stopLoading(); return; }
                pageFailed = false;
                innerScrollerAtTop = true;
                lastTopProbeUptimeMs = 0L;
                hideErrorOverlay();
                view.setVisibility(View.VISIBLE);
                tabs.get(selected).url = valid; address.setText(valid); progress.setVisibility(View.VISIBLE);
                updateControls();
            }
            @Override public void onPageFinished(WebView view, String url) {
                if (view != web) return;
                if (!pageFailed) view.setVisibility(View.VISIBLE);
                updateControls(); progress.setVisibility(View.GONE);
                if (!pageFailed && !cursorMode) moveCell("enter");
                if (immersiveAppMode && !immersiveHintShown && !pageFailed) {
                    immersiveHintShown = true;
                    showHudPill("4/6 ±10초 · 5 전체화면 · 7 자막 · 8/노랑 건너뛰기 · 9 도움말 · 빨간 버튼 상단바", 3200L);
                }
            }
            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (view == web && request != null && request.isForMainFrame()) {
                    pageFailed = true;
                    String target = request.getUrl() != null ? request.getUrl().toString() : "";
                    showErrorOverlay("페이지에 연결하지 못했어요",
                            "네트워크 연결 상태 또는 주소 철자를 확인한 뒤 다시 시도해 주세요.\n" + target);
                }
            }
            @Override public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
                if (view == web && request != null && request.isForMainFrame() && response != null && response.getStatusCode() >= 500) {
                    pageFailed = true;
                }
            }
            @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                if (view != web) {
                    if (view != null) {
                        if (view.getParent() instanceof ViewGroup) {
                            ((ViewGroup) view.getParent()).removeView(view);
                        }
                        view.destroy();
                    }
                    return true;
                }
                String lastUrl = BrowserUrlPolicy.navigation(view.getUrl());
                if (lastUrl != null && !tabs.isEmpty() && selected < tabs.size()) {
                    tabs.get(selected).url = lastUrl;
                }
                exitCustomFullscreen();
                web = null;
                pageFailed = true;
                if (view.getParent() instanceof ViewGroup) {
                    ((ViewGroup) view.getParent()).removeView(view);
                }
                view.setWebChromeClient(null);
                view.setWebViewClient(new WebViewClient());
                view.destroy();
                updateControls();
                boolean crashed = detail != null && detail.didCrash();
                showErrorOverlay(
                        crashed ? "웹 페이지 프로세스가 종료되었어요" : "메모리 부족으로 페이지를 정리했어요",
                        "다시 시도를 누르면 현재 페이지를 새로 불러옵니다."
                                + (lastUrl != null ? ("\n" + lastUrl) : ""));
                return true;
            }
        });
        current.setWebChromeClient(new WebChromeClient() {
            @Override public void onProgressChanged(WebView view, int value) {
                if (view == web) progress.setProgress(value);
            }
            @Override public void onReceivedTitle(WebView view, String title) {
                if (view != web) return;
                tabs.get(selected).title = title == null || title.trim().isEmpty() ? "페이지" : title;
                drawTabs();
            }
            @Override public void onShowCustomView(View view, CustomViewCallback callback) {
                if (customVideoView != null) {
                    callback.onCustomViewHidden();
                    return;
                }
                customVideoView = view;
                customViewCallback = callback;
                fullscreenHolder.removeAllViews();
                fullscreenHolder.addView(view, new FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
                fullscreenHolder.setVisibility(View.VISIBLE);
                // The fullscreen view covers toolbar and page: it takes the focus and keeps it until it is hidden
                rootLayout.setDescendantFocusability(ViewGroup.FOCUS_BLOCK_DESCENDANTS);
                if (!view.hasFocus()) view.requestFocus();
                // D-pad transport stays on, as before, unless the probe finds something else than a video
                fullscreenVideoKeys = true;
                toolbarFocusAfterFullscreen = false;
                probeFullscreenVideo(view, FULLSCREEN_PROBE_RETRIES);
            }
            @Override public void onHideCustomView() {
                exitCustomFullscreen();
                // Chromium hands the focus back to the WebView right before this call
                if (toolbarFocusAfterFullscreen && toolbar != null && toolbar.getVisibility() == View.VISIBLE) {
                    address.requestFocus();
                }
                toolbarFocusAfterFullscreen = false;
            }
            @Override public void onPermissionRequest(PermissionRequest request) {
                if (request == null) return;
                String origin = request.getOrigin() == null ? null : request.getOrigin().toString();
                String[] allowed = BrowserUrlPolicy.filterWebPermissions(origin, request.getResources());
                if (allowed.length > 0) request.grant(allowed);
                else request.deny();
            }
            @Override public void onGeolocationPermissionsShowPrompt(String origin, GeolocationPermissions.Callback callback) {
                callback.invoke(origin, false, false);
            }
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<android.net.Uri[]> callback, FileChooserParams params) {
                callback.onReceiveValue(null); message("파일 업로드는 지원하지 않아요."); return true;
            }
        });
        current.setDownloadListener((url, agent, disposition, mime, size) -> message("파일 다운로드는 지원하지 않아요."));
        page.addView(current, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        attachPointerOverlay();
        return true;
    }

    private boolean openYouTubeVideo(String url) {
        if (!BrowserUrlPolicy.isYouTubeVideoLink(url)) return false;
        android.net.Uri uri = android.net.Uri.parse(url);
        for (String pkg : new String[]{"org.smarttube.stable", "com.teamsmart.videomanager.tv",
                "com.google.android.youtube.tv"}) {
            Intent view = new Intent(Intent.ACTION_VIEW, uri);
            view.addCategory(Intent.CATEGORY_BROWSABLE);
            view.setPackage(pkg);
            try {
                startActivity(view);
                return true;
            } catch (android.content.ActivityNotFoundException | SecurityException ignored) {
            }
        }
        return false;
    }

    private void navigate(String url) {
        String normalized = BrowserUrlPolicy.navigation(url);
        if (normalized == null) { message("주소를 확인해 주세요."); return; }
        previousTabBeforeNew = -1;
        innerScrollerAtTop = true;
        lastTopProbeUptimeMs = 0L;
        if (openYouTubeVideo(normalized)) return;
        tabs.get(selected).url = normalized;
        address.setText(normalized);
        hideErrorOverlay();
        if (web == null && !createWeb()) return;
        web.setVisibility(View.VISIBLE);
        web.loadUrl(normalized); web.requestFocus();
    }

    private boolean isTabBarVisible() {
        return tabBar != null && tabBar.getVisibility() == View.VISIBLE && tabBar.getChildCount() > 0;
    }

    private boolean isTabBarFocused() {
        return isTabBarVisible() && tabBar.hasFocus();
    }

    private boolean isTopToolbarBarFocused() {
        return toolbar != null && toolbar.getVisibility() == View.VISIBLE && toolbar.hasFocus();
    }

    private boolean isToolbarFocused() {
        return isTopToolbarBarFocused() || isTabBarFocused();
    }

    private boolean focusSelectedTab() {
        if (!isTabBarVisible()) return false;
        int idx = (selected >= 0 && selected < tabBar.getChildCount()) ? selected : 0;
        View target = tabBar.getChildAt(idx);
        return target != null && target.requestFocus();
    }

    private void dispatchVerticalWheelScroll(float x, float y, float vscroll, int fallbackDeltaY) {
        if (web == null) return;
        long now = SystemClock.uptimeMillis();
        MotionEvent.PointerProperties props = new MotionEvent.PointerProperties();
        props.id = 0;
        props.toolType = MotionEvent.TOOL_TYPE_MOUSE;
        MotionEvent.PointerCoords coords = new MotionEvent.PointerCoords();
        coords.x = x;
        coords.y = y;
        coords.setAxisValue(MotionEvent.AXIS_VSCROLL, vscroll);
        MotionEvent scroll = MotionEvent.obtain(
                now, now, MotionEvent.ACTION_SCROLL, 1,
                new MotionEvent.PointerProperties[]{props},
                new MotionEvent.PointerCoords[]{coords},
                0, 0, 1.0f, 1.0f, 0, 0, InputDevice.SOURCE_MOUSE, 0);
        boolean handled = false;
        try {
            handled = web.dispatchGenericMotionEvent(scroll);
        } finally {
            scroll.recycle();
        }
        if (!handled) {
            web.scrollBy(0, fallbackDeltaY);
        }
        if (fallbackDeltaY > 0) {
            innerScrollerAtTop = false;
        } else if (fallbackDeltaY < 0) {
            probeInnerScrollerAtTop(x, y);
        }
    }

    private void probeInnerScrollerAtTop(float viewX, float viewY) {
        if (web == null || web.getWidth() <= 0 || web.getHeight() <= 0) {
            innerScrollerAtTop = true;
            return;
        }
        if (web.getScrollY() > 0) {
            innerScrollerAtTop = false;
            return;
        }
        long now = SystemClock.uptimeMillis();
        if (now - lastTopProbeUptimeMs < TOP_SCROLLER_PROBE_INTERVAL_MS) {
            return;
        }
        lastTopProbeUptimeMs = now;
        final WebView targetWeb = web;
        final float rx = Math.max(0f, Math.min(1f, viewX / (float) targetWeb.getWidth()));
        final float ry = Math.max(0f, Math.min(1f, viewY / (float) targetWeb.getHeight()));
        targetWeb.evaluateJavascript(
                "(function(){var x=Math.round((window.innerWidth||0)*" + rx + "),y=Math.round((window.innerHeight||0)*" + ry + ");"
                + "var el=document.elementFromPoint(x,y);"
                + "while(el&&el!==document.body&&el!==document.documentElement){"
                + "if(el.scrollTop>1){var s=window.getComputedStyle(el);"
                + "if(s&&(s.overflowY==='auto'||s.overflowY==='scroll'||s.overflowY==='overlay'))return '0';}"
                + "el=el.parentElement;}"
                + "return ((window.scrollY||document.documentElement.scrollTop||document.body.scrollTop||0)>1)?'0':'1';})()",
                res -> {
                    if (web == targetWeb) {
                        innerScrollerAtTop = !"\"0\"".equals(res);
                    }
                });
    }

    private boolean moveVirtualPointer(int keyCode, int repeatCount) {
        if (web == null || page == null || page.getWidth() <= 0 || page.getHeight() <= 0) return false;
        if (cursorX < 0f || cursorY < 0f) {
            cursorX = page.getWidth() * 0.5f;
            cursorY = page.getHeight() * 0.5f;
        }
        float step = dp(repeatCount > 5 ? 46 : (repeatCount > 1 ? 30 : 18));
        int scrollStep = dp(repeatCount > 3 ? 110 : 64);
        float wheelTicks = repeatCount > 3 ? 1.8f : 1.0f;

        if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT) {
            cursorX = Math.max(dp(6), cursorX - step);
        } else if (keyCode == KeyEvent.KEYCODE_DPAD_RIGHT) {
            cursorX = Math.min(page.getWidth() - dp(6), cursorX + step);
        } else if (keyCode == KeyEvent.KEYCODE_DPAD_UP) {
            if (cursorY <= dp(32)) {
                if (!immersiveAppMode && toolbar != null && toolbar.getVisibility() == View.VISIBLE
                        && web.getScrollY() == 0 && innerScrollerAtTop) {
                    if (!focusSelectedTab()) {
                        address.requestFocus();
                    }
                    return true;
                }
                dispatchVerticalWheelScroll(cursorX, cursorY, wheelTicks, -scrollStep);
            } else {
                cursorY = Math.max(dp(10), cursorY - step);
                if (cursorY <= dp(48)) probeInnerScrollerAtTop(cursorX, cursorY);
            }
        } else if (keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
            if (cursorY >= page.getHeight() - dp(32)) {
                innerScrollerAtTop = false;
                dispatchVerticalWheelScroll(cursorX, cursorY, -wheelTicks, scrollStep);
            } else {
                cursorY = Math.min(page.getHeight() - dp(10), cursorY + step);
            }
        } else {
            return false;
        }

        long now = SystemClock.uptimeMillis();
        MotionEvent hover = MotionEvent.obtain(now, now, MotionEvent.ACTION_HOVER_MOVE, cursorX, cursorY, 0);
        hover.setSource(InputDevice.SOURCE_MOUSE);
        web.dispatchGenericMotionEvent(hover);
        hover.recycle();
        syncPointerOverlay();
        return true;
    }

    private void clearCell() {
        navigationGeneration++;
        if (web != null && navigationScript != null) {
            web.evaluateJavascript(navigationScript + "('clear')", null);
        }
    }

    private void moveCell(String command) {
        if (web == null || cursorMode || !web.hasFocus() || isErrorOverlayVisible()
                || customVideoView != null || ("enter".equals(command) && isPageEditableFocused())) return;
        if (navigationScript == null) {
            try (InputStreamReader reader = new InputStreamReader(
                    getAssets().open("spatial-navigation.js"), StandardCharsets.UTF_8)) {
                StringBuilder script = new StringBuilder();
                char[] buffer = new char[2048];
                int size;
                while ((size = reader.read(buffer)) != -1) script.append(buffer, 0, size);
                navigationScript = script.toString();
            } catch (IOException error) {
                setCursorMode(true);
                message("칸 이동을 불러오지 못해 커서로 전환했어요.");
                return;
            }
        }
        final WebView target = web;
        final int generation = navigationGeneration;
        target.evaluateJavascript(navigationScript + "('" + command + "')", result -> {
            if (generation != navigationGeneration || web != target || !resumed || cursorMode || !target.hasFocus()
                    || customVideoView != null || isErrorOverlayVisible() || !hasWindowFocus()) return;
            if ("up".equals(command) && "\"toolbar\"".equals(result) && !immersiveAppMode) {
                if (!focusSelectedTab()) address.requestFocus();
            } else if ("activate".equals(command) && result != null && result.startsWith("[") && result.length() < 96) {
                // A page can tamper with its JS state. Only OK can dispatch a tap,
                // and only to a point strictly within the same focused WebView.
                try {
                    JSONArray point = new JSONArray(result);
                    double x = point.getDouble(0), y = point.getDouble(1);
                    if (x > 0 && x < 1 && y > 0 && y < 1) {
                        tapWeb((float) (target.getWidth() * x), (float) (target.getHeight() * y));
                    }
                } catch (JSONException ignored) {
                }
            }
        });
    }

    private void clickVirtualPointer() {
        if (web == null || page == null) return;
        if (cursorX < 0f || cursorY < 0f) {
            cursorX = page.getWidth() * 0.5f;
            cursorY = page.getHeight() * 0.5f;
        }
        web.requestFocus();
        tapWeb(cursorX, cursorY);
    }

    private void tapWeb(float x, float y) {
        final WebView target = web;
        long downTime = SystemClock.uptimeMillis();
        MotionEvent down = MotionEvent.obtain(downTime, downTime, MotionEvent.ACTION_DOWN, x, y, 0);
        down.setSource(InputDevice.SOURCE_TOUCHSCREEN);
        web.dispatchTouchEvent(down);
        down.recycle();

        long upTime = downTime + 35L;
        MotionEvent up = MotionEvent.obtain(downTime, upTime, MotionEvent.ACTION_UP, x, y, 0);
        up.setSource(InputDevice.SOURCE_TOUCHSCREEN);
        web.dispatchTouchEvent(up);
        up.recycle();

        web.evaluateJavascript(
                "(function(){var a=document.activeElement;return a&&(a.tagName==='INPUT'||a.tagName==='TEXTAREA'||a.tagName==='SELECT'||a.isContentEditable)?'1':'0';})()",
                res -> {
                    if (web == target && target.hasFocus() && resumed && "\"1\"".equals(res)) {
                        InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
                        if (imm != null) imm.showSoftInput(web, InputMethodManager.SHOW_IMPLICIT);
                    }
                });
    }

    private void probeFullscreenVideo(View probed, int retries) {
        if (web == null || customVideoView != probed) return;
        web.evaluateJavascript("(function(){" + JS_MEDIA_HELPER + "return fsEl()?(fsVideo()?'V':'O'):'P';})()", raw -> {
            if (customVideoView != probed) return;
            String kind = unquoteJsResult(raw);
            if ("V".equals(kind)) {
                fullscreenVideoKeys = true;
            } else if ("O".equals(kind)) {
                fullscreenVideoKeys = false;
            } else if ("P".equals(kind) && retries > 0) {
                // The page learns that it went fullscreen only after onShowCustomView returned: ask again
                uiHandler.postDelayed(() -> probeFullscreenVideo(probed, retries - 1),
                        150L << (FULLSCREEN_PROBE_RETRIES - retries));
            }
        });
    }

    private boolean isPageFocused() {
        if (customVideoView != null) return fullscreenHolder.hasFocus();
        return web != null && web.hasFocus();
    }

    private boolean isPageEditableFocused() {
        if (!isPageFocused()) return false;
        // Chromium reports the text input type of the focused element (any frame) synchronously:
        // onCheckIsTextEditor() is what the IME is told when it binds. The fullscreen view lacks that
        // override, so there only an input connection that is actually served tells.
        if (customVideoView == null && web.onCheckIsTextEditor()) return true;
        InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
        return imm != null && imm.isAcceptingText();
    }

    private int keyState() {
        int state = 0;
        if (web != null) state |= BrowserKeyPolicy.STATE_WEB;
        if (isPageFocused()) state |= BrowserKeyPolicy.STATE_PAGE_FOCUSED;
        if (isToolbarFocused()) state |= BrowserKeyPolicy.STATE_TOOLBAR_FOCUSED;
        if (cursorMode) state |= BrowserKeyPolicy.STATE_CURSOR_MODE;
        if (immersiveAppMode) state |= BrowserKeyPolicy.STATE_IMMERSIVE;
        if (customVideoView != null) state |= BrowserKeyPolicy.STATE_FULLSCREEN;
        if (fullscreenVideoKeys) state |= BrowserKeyPolicy.STATE_FULLSCREEN_VIDEO;
        if (isPageEditableFocused()) {
            state |= BrowserKeyPolicy.STATE_EDITABLE;
            if (Build.VERSION.SDK_INT >= 30 && web != null && !cursorMode) {
                WindowInsets insets = web.getRootWindowInsets();
                if (insets != null && !insets.isVisible(WindowInsets.Type.ime())) {
                    state |= BrowserKeyPolicy.STATE_IME_HIDDEN;
                }
            }
        }
        if (isErrorOverlayVisible()) state |= BrowserKeyPolicy.STATE_ERROR_OVERLAY;
        return state;
    }

    private void runKeyCommand(BrowserKeyPolicy.Decision decision, KeyEvent event) {
        switch (decision.command) {
            case FOCUS_TOOLBAR:
                if (customVideoView != null) {
                    toolbarFocusAfterFullscreen = true;
                    exitCustomFullscreen();
                }
                if (toolbar != null && toolbar.getVisibility() != View.VISIBLE) {
                    toolbar.setVisibility(View.VISIBLE);
                }
                if (address != null) address.requestFocus();
                return;
            case EDIT_ADDRESS:
                if (toolbar != null && toolbar.getVisibility() != View.VISIBLE) {
                    toolbar.setVisibility(View.VISIBLE);
                }
                address.requestFocus();
                editAddress();
                return;
            case TOGGLE_CURSOR:
                toggleNavigation();
                return;
            case TOGGLE_DESKTOP:
                setDesktopMode(!desktopMode, true);
                showHudPill(desktopMode ? "🖥 PC 화면 모드" : "📱 모바일 화면 모드", 1500L);
                return;
            case RELOAD:
                retryCurrentPage();
                return;
            case NEW_TAB:
                addTab();
                return;
            case PAGE_UP:
                if (web != null) web.pageUp(false);
                return;
            case PAGE_DOWN:
                if (web != null) web.pageDown(false);
                return;
            case POINTER_MOVE:
                moveVirtualPointer(event.getKeyCode(), event.getRepeatCount());
                return;
            case CELL_MOVE:
                switch (event.getKeyCode()) {
                    case KeyEvent.KEYCODE_DPAD_LEFT: moveCell("left"); break;
                    case KeyEvent.KEYCODE_DPAD_RIGHT: moveCell("right"); break;
                    case KeyEvent.KEYCODE_DPAD_UP: moveCell("up"); break;
                    case KeyEvent.KEYCODE_DPAD_DOWN: moveCell("down"); break;
                }
                return;
            case CELL_CLICK:
                moveCell("activate");
                return;
            case POINTER_CLICK:
                clickVirtualPointer();
                return;
            case FOCUS_PAGE:
                if (isTopToolbarBarFocused() && focusSelectedTab()) {
                    return;
                }
                if (immersiveAppMode && toolbar != null) {
                    toolbar.setVisibility(View.GONE);
                }
                if (web != null) web.requestFocus();
                return;
            case MEDIA:
                executeOttAction(decision.media);
                return;
            default:
                return;
        }
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (event == null) return false;
        if (event.getAction() == KeyEvent.ACTION_UP && isSelectKey(event.getKeyCode())
                && event.getDownTime() == consumedSelectDownTime) {
            consumedSelectDownTime = Long.MIN_VALUE;
            return true;
        }
        // Shortcuts are decided here, before the view hierarchy: a focused WebView consumes nearly every key
        BrowserKeyPolicy.Decision decision = keyRouter.route(event.getKeyCode(), event.getAction(),
                event.getRepeatCount(), event.getDownTime(), event.isCanceled(), keyState());
        if (decision.route != BrowserKeyPolicy.Route.CONSUME) {
            // Ensure DPAD_DOWN from toolbar focuses the selected tab in tabBar even on empty/error tabs
            if (event.getKeyCode() == KeyEvent.KEYCODE_DPAD_DOWN && isTopToolbarBarFocused() && isTabBarVisible()) {
                if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                    focusSelectedTab();
                }
                return true;
            }
            // Fullscreen content that was not a video keeps its keys, but may have turned into one since
            if (customVideoView != null && !fullscreenVideoKeys && event.getAction() == KeyEvent.ACTION_DOWN
                    && event.getRepeatCount() == 0 && BrowserKeyPolicy.isFullscreenTransportKey(event.getKeyCode())) {
                probeFullscreenVideo(customVideoView, 0);
            }
            return super.dispatchKeyEvent(event);
        }
        runKeyCommand(decision, event);
        return true;
    }

    private void editAddress() {
        if (addressDialog != null && addressDialog.isShowing()) return;
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(20), dp(12), dp(20), dp(4));

        EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setTextColor(Color.WHITE);
        input.setHintTextColor(0xFF64748B);
        input.setInputType(InputType.TYPE_CLASS_TEXT);
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(4096)});
        input.setImeOptions(EditorInfo.IME_ACTION_GO);
        input.setPadding(dp(14), dp(10), dp(14), dp(10));
        StateListDrawable inputBg = new StateListDrawable();
        inputBg.addState(new int[]{android.R.attr.state_focused}, background(true, 8, false));
        inputBg.addState(new int[]{}, background(false, 8, false));
        input.setBackground(inputBg);
        input.setHint("검색어 또는 주소 입력");
        input.setSelectAllOnFocus(true);
        input.setText(tabs.get(selected).url == null ? "" : tabs.get(selected).url);
        input.selectAll();
        form.addView(input);

        TextView errorHint = new TextView(this);
        errorHint.setTextColor(0xFFFCA5A5);
        errorHint.setTextSize(13.5f);
        errorHint.setTypeface(Typeface.DEFAULT_BOLD);
        errorHint.setPadding(dp(4), dp(8), dp(4), 0);
        errorHint.setVisibility(View.GONE);
        form.addView(errorHint);

        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle("주소·검색 입력")
                .setView(form)
                .setNegativeButton("취소", null)
                .setNeutralButton("입력 지우기", null)
                .setPositiveButton("이동", null)
                .create();
        addressDialog = dialog;
        dialog.setOnDismissListener(d -> {
            if (addressDialog == d) addressDialog = null;
        });
        if (dialog.getWindow() != null) {
            dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE);
        }
        dialog.setOnShowListener(v -> {
            Runnable submit = () -> {
                String raw = input.getText().toString();
                if (raw.trim().isEmpty()) {
                    errorHint.setText("검색어나 웹사이트 주소를 입력해 주세요.");
                    errorHint.setVisibility(View.VISIBLE);
                    return;
                }
                String url = BrowserUrlPolicy.input(raw);
                if (url == null) {
                    errorHint.setText("지원하지 않는 주소 형식입니다. 검색어 또는 HTTP/HTTPS 주소를 입력해 주세요.");
                    errorHint.setVisibility(View.VISIBLE);
                    return;
                }
                dialog.dismiss();
                navigate(url);
            };
            Button positiveBtn = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
            Button neutralBtn = dialog.getButton(AlertDialog.BUTTON_NEUTRAL);
            Button negativeBtn = dialog.getButton(AlertDialog.BUTTON_NEGATIVE);
            if (positiveBtn != null) {
                positiveBtn.setOnClickListener(button -> submit.run());
                bindInstantKeyClick(positiveBtn);
            }
            if (neutralBtn != null) {
                neutralBtn.setOnClickListener(button -> {
                    input.setText("");
                    errorHint.setVisibility(View.GONE);
                    input.requestFocus();
                });
                bindInstantKeyClick(neutralBtn);
            }
            if (negativeBtn != null) {
                negativeBtn.setOnClickListener(button -> dialog.dismiss());
                bindInstantKeyClick(negativeBtn);
            }
            input.setOnEditorActionListener((view, action, event) -> {
                boolean enterKey = event != null && (event.getKeyCode() == KeyEvent.KEYCODE_ENTER
                        || event.getKeyCode() == KeyEvent.KEYCODE_NUMPAD_ENTER);
                if (action == EditorInfo.IME_ACTION_GO
                        || action == EditorInfo.IME_ACTION_SEARCH
                        || action == EditorInfo.IME_ACTION_DONE
                        || enterKey) {
                    if (event == null || (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0)) {
                        if (event != null) consumedSelectDownTime = event.getDownTime();
                        submit.run();
                    }
                    return true;
                }
                return false;
            });
            input.requestFocus();
            input.post(() -> {
                InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
                if (imm != null) imm.showSoftInput(input, InputMethodManager.SHOW_IMPLICIT);
            });
        });
        dialog.show();
    }

    private void message(String value) { Toast.makeText(this, value, Toast.LENGTH_SHORT).show(); }

    private void handleBack() {
        if (addressDialog != null && addressDialog.isShowing()) {
            addressDialog.dismiss();
            return;
        }
        if (customVideoView != null) {
            exitCustomFullscreen();
            return;
        }
        if (web != null && web.canGoBack()) {
            hideErrorOverlay();
            web.setVisibility(View.VISIBLE);
            web.goBack();
            return;
        }
        if (tabs.size() > 1 && (web == null || tabs.get(selected).url == null)) {
            int fallbackTab = previousTabBeforeNew;
            previousTabBeforeNew = -1;
            disposeWeb();
            tabs.remove(selected);
            int target = (fallbackTab >= 0 && fallbackTab < tabs.size())
                    ? fallbackTab : Math.min(selected, tabs.size() - 1);
            showTab(target);
            return;
        }
        if (!immersiveAppMode && web != null && !isToolbarFocused() && toolbar != null && toolbar.getVisibility() == View.VISIBLE) {
            address.requestFocus();
            return;
        }
        finish();
    }

    @Override public void onBackPressed() { handleBack(); }

    private static final String JS_MEDIA_HELPER =
            "function isEdit(){var a=document.activeElement;if(!a)return false;if(a.isContentEditable||a.tagName==='TEXTAREA')return true;"
            + "if(a.tagName!=='INPUT')return false;var t=String(a.type||'text').toLowerCase();"
            + "return ['button','checkbox','color','date','datetime-local','file','hidden','image','month','radio','range','reset','submit','time','week'].indexOf(t)<0;}"
            + "function fmt(s){if(!isFinite(s)||s<0)return '';var m=Math.floor(s/60),sec=Math.floor(s%60);return m+':'+(sec<10?'0':'')+sec;}"
            + "function fsEl(){return document.fullscreenElement||document.webkitFullscreenElement||null;}"
            + "function fsVideo(){var f=fsEl();if(!f)return null;if(f.tagName==='VIDEO')return f;if(!f.querySelectorAll)return null;"
            + "var w=window.innerWidth||0,h=window.innerHeight||0,list=f.querySelectorAll('video'),best=null,bestArea=0;"
            + "for(var i=0;i<list.length;i++){var r=list[i].getBoundingClientRect();"
            + "var area=Math.max(0,Math.min(r.right,w)-Math.max(r.left,0))*Math.max(0,Math.min(r.bottom,h)-Math.max(r.top,0));"
            + "if(area>bestArea){bestArea=area;best=list[i];}}return best&&bestArea*4>=w*h?best:null;}"
            + "function pickVideo(){var f=fsEl();var list=!f?document.querySelectorAll('video,audio')"
            + ":(f.tagName==='VIDEO'||f.tagName==='AUDIO'?[f]:f.querySelectorAll('video,audio'));var best=null,bestArea=-1;"
            + "for(var i=0;i<list.length;i++){var v=list[i];if(!v.paused&&!v.ended&&v.readyState>0)return v;"
            + "var r=v.getBoundingClientRect?v.getBoundingClientRect():{width:0,height:0};"
            + "var area=(r.width||0)*(r.height||0)+(v.duration>0?1000:0);if(area>bestArea){bestArea=area;best=v;}}return best;}"
            + "function visible(el){if(!el||!el.getBoundingClientRect)return false;var s=window.getComputedStyle(el);"
            + "if(s&&(s.display==='none'||s.visibility==='hidden'||parseFloat(s.opacity)===0))return false;"
            + "var r=el.getBoundingClientRect();return r.width>4&&r.height>4;}";

    private static String unquoteJsResult(String res) {
        if (res == null || "null".equals(res) || res.length() < 2) return "";
        if (res.startsWith("\"") && res.endsWith("\"")) {
            return res.substring(1, res.length() - 1).replace("\\\"", "\"").replace("\\n", "\n");
        }
        return res;
    }

    private void runOttScript(String bodyJs) {
        if (web == null) return;
        View fullscreen = customVideoView;
        web.evaluateJavascript("(function(){" + JS_MEDIA_HELPER + bodyJs + "})()", raw -> {
            String msg = unquoteJsResult(raw);
            if ("EDITABLE".equals(msg)) return;
            if ("NOVIDEO".equals(msg)) {
                // Nothing here to seek or pause: the fullscreen view gets its D-pad keys from now on
                if (fullscreen != null && fullscreen == customVideoView) fullscreenVideoKeys = false;
                msg = "재생 중인 영상이 없어요";
            } else if ("FSREQ".equals(msg)) {
                // Only onShowCustomView proves that the page went fullscreen, and it comes after this result.
                // A script runs without a user gesture, so the page may well be refused.
                uiHandler.postDelayed(() -> showHudPill(customVideoView != null
                        ? "⛶ 전체화면 전환" : "전체화면으로 바뀌지 않았어요", 1600L), FULLSCREEN_CONFIRM_MS);
                return;
            }
            if (!msg.isEmpty() && !"IGNORE".equals(msg)) {
                showHudPill(msg, 1600L);
            }
        });
    }

    private void executeOttAction(BrowserUrlPolicy.OttMediaAction action) {
        if (action == null || action == BrowserUrlPolicy.OttMediaAction.NONE) return;
        switch (action) {
            case SHOW_SHORTCUT_GUIDE:
                showHudPill("4/6 ±10초(길게 ±30초) · 5 전체화면 · 7 자막·오디오 · 8/노랑 건너뛰기 · ＊ 칸 이동/커서 · 빨간 버튼 상단바", 4200L);
                return;
            case TOGGLE_PLAY_PAUSE:
                runOttScript("var v=pickVideo();if(!v)return 'NOVIDEO';"
                        + "if(v.paused){v.play();return '▶ 재생'+(v.currentTime>0?' · '+fmt(v.currentTime):'');}"
                        + "else{v.pause();return '⏸ 일시정지'+(v.currentTime>0?' · '+fmt(v.currentTime):'');}");
                return;
            case PLAY:
                runOttScript("var v=pickVideo();if(!v)return '';v.play();return '▶ 재생';");
                return;
            case PAUSE:
                runOttScript("var v=pickVideo();if(!v)return '';v.pause();return '⏸ 일시정지';");
                return;
            case SEEK_BACK_10:
            case SEEK_BACK_30: {
                int sec = (action == BrowserUrlPolicy.OttMediaAction.SEEK_BACK_30) ? 30 : 10;
                runOttScript("if(isEdit())return 'EDITABLE';var v=pickVideo();if(!v)return 'NOVIDEO';"
                        + "var before=v.currentTime||0;var target=Math.max(0,before-" + sec + ");"
                        + "if(location.hostname.indexOf('netflix.com')>=0){"
                        + "document.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowLeft',keyCode:37,which:37,bubbles:true}));"
                        + "document.dispatchEvent(new KeyboardEvent('keyup',{key:'ArrowLeft',keyCode:37,which:37,bubbles:true}));}"
                        + "else{v.currentTime=target;}return '⏪ -" + sec + "초 · '+fmt(target);");
                return;
            }
            case SEEK_FORWARD_10:
            case SEEK_FORWARD_30: {
                int sec = (action == BrowserUrlPolicy.OttMediaAction.SEEK_FORWARD_30) ? 30 : 10;
                runOttScript("if(isEdit())return 'EDITABLE';var v=pickVideo();if(!v)return 'NOVIDEO';"
                        + "var dur=isFinite(v.duration)&&v.duration>0?v.duration:1e9;"
                        + "var target=Math.min(dur,(v.currentTime||0)+" + sec + ");"
                        + "if(location.hostname.indexOf('netflix.com')>=0){"
                        + "document.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',keyCode:39,which:39,bubbles:true}));"
                        + "document.dispatchEvent(new KeyboardEvent('keyup',{key:'ArrowRight',keyCode:39,which:39,bubbles:true}));}"
                        + "else{v.currentTime=target;}return '⏩ +" + sec + "초 · '+fmt(target);");
                return;
            }
            case TOGGLE_FULLSCREEN:
                if (customVideoView != null) {
                    exitCustomFullscreen();
                    showHudPill("⛶ 전체화면 종료", 1500L);
                    return;
                }
                runOttScript("if(isEdit())return 'EDITABLE';"
                        + "if(document.fullscreenElement||document.webkitFullscreenElement){"
                        + "if(document.exitFullscreen)document.exitFullscreen();else if(document.webkitExitFullscreen)document.webkitExitFullscreen();"
                        + "return '⛶ 전체화면 종료';}"
                        + "var sels=['[data-uia=\"control-fullscreen-enter\"]','button[aria-label*=\"전체 화면\"]','button[aria-label*=\"전체화면\"]','button[aria-label*=\"Fullscreen\" i]','[class*=\"fullscreen\" i]'];"
                        + "for(var s=0;s<sels.length;s++){var nodes=document.querySelectorAll(sels[s]);"
                        + "for(var i=0;i<nodes.length;i++){if(visible(nodes[i])){nodes[i].click();return 'FSREQ';}}}"
                        + "var v=pickVideo();if(v){if(v.requestFullscreen)v.requestFullscreen();else if(v.webkitRequestFullscreen)v.webkitRequestFullscreen();return 'FSREQ';}"
                        + "return '전체화면으로 전환할 영상이 없어요';");
                return;
            case SKIP_INTRO_OR_NEXT:
                runOttScript("if(isEdit())return 'EDITABLE';"
                        + "var uia=document.querySelectorAll('[data-uia=\"player-skip-intro\"],[data-uia=\"player-skip-recap\"],[data-uia=\"player-skip-preplay\"],[data-uia=\"next-episode-seamless-button\"]');"
                        + "for(var i=0;i<uia.length;i++){if(visible(uia[i])){var t=(uia[i].innerText||'건너뛰기').trim();uia[i].click();return '⏭ '+t;}}"
                        + "var cands=document.querySelectorAll('button,[role=\"button\"],a');"
                        + "var kw=['오프닝 건너뛰기','인트로 건너뛰기','줄거리 건너뛰기','광고 건너뛰기','건너뛰기','다음 화','다음 에피소드','Skip Intro','Skip Recap','Next Episode'];"
                        + "for(var k=0;k<kw.length;k++){for(var j=0;j<cands.length;j++){var el=cands[j];if(!visible(el))continue;"
                        + "var txt=((el.innerText||'')+' '+(el.getAttribute('aria-label')||'')).trim();"
                        + "if(txt.length<=36&&txt.indexOf(kw[k])>=0){el.click();return '⏭ '+kw[k];}}}"
                        + "return '현재 건너뛸 구간이 없어요';");
                return;
            case TOGGLE_CAPTIONS:
                runOttScript("if(isEdit())return 'EDITABLE';"
                        + "var btns=document.querySelectorAll('[data-uia=\"control-audio-subtitle\"],button[aria-label*=\"자막\"],button[aria-label*=\"오디오\"],button[aria-label*=\"Subtitle\" i],[class*=\"subtitle\" i]');"
                        + "for(var i=0;i<btns.length;i++){if(visible(btns[i])&&btns[i].tagName==='BUTTON'){btns[i].click();return '💬 자막·오디오 설정';}}"
                        + "var v=pickVideo();if(v&&v.textTracks&&v.textTracks.length>0){"
                        + "var tr=v.textTracks[0];tr.mode=(tr.mode==='showing'?'disabled':'showing');"
                        + "return tr.mode==='showing'?'💬 자막 켜짐':'💬 자막 꺼짐';}"
                        + "return '자막 설정 버튼을 찾지 못했어요';");
                return;
            default:
                break;
        }
    }

    @Override protected void onPause() {
        navigationGeneration++;
        resumed = false;
        uiHandler.removeCallbacks(hideHudRunnable);
        hideHudRunnable.run();
        if (web != null) web.onPause();
        super.onPause();
    }
    private static void flushCookiesAsync() {
        COOKIE_FLUSH_EXECUTOR.execute(() -> {
            try {
                CookieManager.getInstance().flush();
            } catch (Throwable ignored) {
            }
        });
    }

    @Override protected void onStop() {
        // Flush cookies off the main thread so UI transitions never block on Chromium SQLite fsync
        flushCookiesAsync();
        super.onStop();
    }

    @Override public void onTrimMemory(int level) {
        super.onTrimMemory(level);
        if (level >= ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW
                || level >= ComponentCallbacks2.TRIM_MEMORY_UI_HIDDEN) {
            for (int i = 0; i < tabs.size(); i++) {
                if (i != selected) tabs.get(i).history = null;
            }
            if (web != null) {
                web.clearCache(false);
            }
        }
        if (!resumed && level >= ComponentCallbacks2.TRIM_MEMORY_BACKGROUND && web != null) {
            saveTab();
            disposeWeb();
            syncPointerOverlay();
        }
    }

    @Override protected void onResume() {
        super.onResume();
        resumed = true;
        if (web != null) {
            web.onResume();
        } else if (!deferredCreateNavigation && !isErrorOverlayVisible()
                && !tabs.isEmpty() && tabs.get(selected).url != null) {
            showTab(selected);
        }
    }
    @Override protected void onDestroy() {
        if (addressDialog != null && addressDialog.isShowing()) {
            addressDialog.dismiss();
            addressDialog = null;
        }
        if (Build.VERSION.SDK_INT >= 33 && backCallback != null) getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(backCallback);
        disposeWeb(); tabs.clear(); super.onDestroy();
    }
}
