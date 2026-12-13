package org.ct1105.homepanel.tv;

import android.app.ActivityOptions;
import android.app.AlertDialog;
import android.content.BroadcastReceiver;
import android.content.ComponentCallbacks2;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.content.res.Configuration;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ColorFilter;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.media.AudioManager;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.webkit.CookieManager;
import android.webkit.SslErrorHandler;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextClock;
import android.widget.TextView;
import android.widget.Toast;
import java.io.ByteArrayInputStream;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

public final class HomeActivity extends HomePlatform {
    private static final int ICON_IDLE = 1;
    private static final int ICON_HOME_SETTINGS = 2;
    private static final int ICON_ANDROID_SETTINGS = 3;
    private static final int ICON_APP_DRAWER = 4;
    private static final long PANEL_POLL_INTERVAL_MS = 15000L;

    private final Handler handler = new Handler(Looper.getMainLooper());
    // Drawer queries, icon loads and panel HTTP polls run at background priority so they do not compete with
    // the UI thread and RenderThread while the user navigates.
    private final ExecutorService ioPool = Executors.newFixedThreadPool(2, task -> new Thread(() -> {
        try {
            android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_BACKGROUND);
        } catch (RuntimeException ignored) {
            // Keep the default priority rather than losing the worker.
        }
        task.run();
    }, "HomePanelIO"));
    private final PanelApiClient panelApi = new PanelApiClient();

    private TextView connectionBadgeView;
    private TextView voiceOverlayPill;
    private TextView livingPrimaryView;
    private TextView livingSecondaryView;
    private TextView bedroomPrimaryView;
    private TextView bedroomSecondaryView;

    private TextView weatherLocationView;
    private TextView weatherTempView;
    private ImageView weatherNowIconView;
    private TextView weatherCondView;
    private final TextView[] fcHourViews = new TextView[6];
    private final TextView[] fcTempViews = new TextView[6];
    private final ImageView[] fcIconViews = new ImageView[6];
    private final TextView[] fcCondViews = new TextView[6];

    private TextView purifierPrimaryView;
    private TextView purifierSecondaryView;
    private Button purifierSpeedStepperBtn;
    private TextView washerPrimaryView;
    private TextView washerSecondaryView;
    private TextView fanPrimaryView;
    private TextView fanSecondaryView;
    private Button fanSpeedStepperBtn;
    private Button livingTempStepperBtn;
    private Button bedroomTempStepperBtn;

    private int livingTargetTemp = 24;
    private int bedroomTargetTemp = 24;

    private volatile PanelApiClient.PanelSnapshot latestSnapshot;
    private volatile PanelApiClient.PanelSnapshot lastConnectedSnapshot;
    private volatile boolean actionInFlight;
    private long lastUiLaunchMs;
    private String lastNotifiedWasherCompletion;

    private WebView web;
    private LinearLayout fullScreenLoadingOverlay;
    private LinearLayout fullScreenErrorOverlay;
    private boolean fullScreenLoadFailed;
    private static HomeActivity foreground;
    private boolean idle;

    static void leaveClockScreen() {
        if (foreground != null && foreground.idle) foreground.returnFromIdle();
    }
    private boolean fullScreenPanel;
    private boolean resumed;
    private boolean pollInFlight;
    private int consecutivePollFailures;
    private int unchangedPollCount;
    private AlertDialog homeDialog;
    private AlertDialog drawerDialog;
    private ScrollView drawerContent;
    private List<AppEntry> cachedDrawerApps;
    private boolean drawerLoadPending;
    private boolean drawerPrefetchQueued;
    private int drawerRevision;
    private final BroadcastReceiver drawerPackagesChanged = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            invalidateDrawerApps();
            homeIconsStale = true;
        }
    };
    // Non-null only while the home screen is on display.
    private LinearLayout homeMediaRow;
    private boolean homeIconsStale;
    // The last built home screen, kept while the clock, the fullscreen panel or another app is in front so that
    // showHome() can attach it again instead of building every view anew. The view fields above keep pointing at it.
    private View homeRoot;
    private LinearLayout homeRootMediaRow;
    private Configuration homeRootConfig;
    // Puts each Up/Down stepper of homeRoot back into the state a fresh build gives it.
    private final List<Runnable> homeStepperResets = new ArrayList<>();
    // Body digest of the panel poll that the dashboard views show exactly, or null when they may differ from it
    // (new or reused views, text written outside applySnapshotToViews, a stepper label left alone while focused,
    // or a washer countdown that has to move on).
    private String appliedBodyDigest;
    private int lastMediaTile;
    private long idleWakeKeyDownTime = -1;
    private int nineCount;
    private long lastNineAtMs;

    private final Runnable prefetchDrawerRunnable = new Runnable() {
        @Override
        public void run() {
            if (!resumed || idle || fullScreenPanel || cachedDrawerApps != null || drawerLoadPending
                    || isFinishing() || isDestroyed()) {
                return;
            }
            // Right after boot HOME runs before user 0 is unlocked: look again later rather than load a short list.
            if (!userUnlocked()) {
                handler.postDelayed(this, 15000L);
                return;
            }
            loadDrawerApps();
        }
    };

    private final Runnable pollPanelRunnable = new Runnable() {
        @Override
        public void run() {
            if (!resumed || idle || fullScreenPanel) return;
            triggerPanelRefresh(false);
        }
    };

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setFormat(PixelFormat.RGB_565);
        getWindow().setNavigationBarColor(Color.BLACK);
        getWindow().setStatusBarColor(Color.BLACK);
        registerHomeBack(this::handleBack);
        IntentFilter packages = new IntentFilter();
        packages.addAction(Intent.ACTION_PACKAGE_ADDED);
        packages.addAction(Intent.ACTION_PACKAGE_REMOVED);
        packages.addAction(Intent.ACTION_PACKAGE_CHANGED);
        packages.addDataScheme("package");
        registerPackageEvents(drawerPackagesChanged, packages);
        SharedPreferences initPrefs = panelPrefs();
        livingTargetTemp = clampTargetTemp(initPrefs.getInt("living_target_temp", 24));
        bedroomTargetTemp = clampTargetTemp(initPrefs.getInt("bedroom_target_temp", 24));
        if (state != null) lastMediaTile = state.getInt("last_media_tile", 0);
        showHome();
        handleHomeIntent(getIntent());
    }

    private static int clampTargetTemp(int deg) {
        return Math.max(18, Math.min(30, deg));
    }

    private void persistTargetTemps() {
        panelPrefs().edit()
                .putInt("living_target_temp", livingTargetTemp)
                .putInt("bedroom_target_temp", bedroomTargetTemp)
                .apply();
    }

    private boolean throttleUiLaunch() {
        long now = SystemClock.elapsedRealtime();
        if (now - lastUiLaunchMs < 350L) return true;
        lastUiLaunchMs = now;
        return false;
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        state.putInt("last_media_tile", lastMediaTile);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (!handleHomeIntent(intent)) {
            returnToHome();
        }
    }

    private boolean handleHomeIntent(Intent intent) {
        if (intent == null || intent.getAction() == null) return false;
        String act = intent.getAction();
        if ("org.ct1105.homepanel.tv.action.STANDBY".equals(act)) {
            showIdle();
            return true;
        }
        return false;
    }

    private SharedPreferences panelPrefs() {
        return panelStoragePreferences();
    }

    private PanelApiClient.Config activePanelConfig() {
        SharedPreferences prefs = panelPrefs();
        String savedUrl = PanelUrlPolicy.normalize(prefs.getString("panel_url", ""));
        String savedTok = prefs.getString("panel_token", "").trim();
        PanelApiClient.Config provisioned = PanelApiClient.loadProvisionedConfig();
        if (savedUrl != null) {
            String base = PanelApiClient.stripTrailingSlash(savedUrl);
            if (savedTok.isEmpty() && provisioned != null && base.equals(provisioned.origin)) {
                savedTok = provisioned.deviceToken;
            }
            return new PanelApiClient.Config(base, savedTok);
        }
        return provisioned;
    }

    private void returnFromIdle() {
        idle = false;
        showHome();
    }

    private void handleBack() {
        if (idle) {
            returnFromIdle();
        } else if (fullScreenPanel) {
            showHome();
        } else if (web != null && web.canGoBack()) {
            web.goBack();
        }
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void bindEnterClick(View view, Runnable action) {
        view.setOnClickListener(v -> action.run());
        view.setOnKeyListener((v, key, event) -> {
            if (key != KeyEvent.KEYCODE_DPAD_CENTER
                    && key != KeyEvent.KEYCODE_ENTER
                    && key != KeyEvent.KEYCODE_NUMPAD_ENTER) {
                return false;
            }
            if (event.getAction() == KeyEvent.ACTION_UP) {
                v.performClick();
            }
            return true;
        });
    }

    private StateListDrawable focusableSurface(int normalBg, int focusedBg, int normalBorder, int radiusDp) {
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

    private static final class SmallVectorIcon extends Drawable {
        private final int kind;
        private final int sizePx;
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint fillPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF tmpRect = new RectF();

        SmallVectorIcon(int kind, int sizePx, float strokeWidth) {
            this.kind = kind;
            this.sizePx = sizePx;
            paint.setColor(0xFFE6ECF5);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(strokeWidth);
            paint.setStrokeCap(Paint.Cap.ROUND);
            paint.setStrokeJoin(Paint.Join.ROUND);
            fillPaint.setColor(0xFFE6ECF5);
            fillPaint.setStyle(Paint.Style.FILL);
        }

        @Override public int getIntrinsicWidth() { return sizePx; }
        @Override public int getIntrinsicHeight() { return sizePx; }

        @Override
        public void draw(Canvas c) {
            Rect b = getBounds();
            float w = b.width();
            float h = b.height();
            float cx = b.left + w * 0.5f;
            float cy = b.top + h * 0.5f;
            if (kind == ICON_APP_DRAWER) {
                float pad = w * 0.16f;
                float gap = w * 0.10f;
                float sq = (w - 2 * pad - gap) * 0.5f;
                float r = sq * 0.25f;
                tmpRect.set(b.left + pad, b.top + pad, b.left + pad + sq, b.top + pad + sq);
                c.drawRoundRect(tmpRect, r, r, fillPaint);
                tmpRect.set(b.left + pad + sq + gap, b.top + pad, b.right - pad, b.top + pad + sq);
                c.drawRoundRect(tmpRect, r, r, fillPaint);
                tmpRect.set(b.left + pad, b.top + pad + sq + gap, b.left + pad + sq, b.bottom - pad);
                c.drawRoundRect(tmpRect, r, r, fillPaint);
                tmpRect.set(b.left + pad + sq + gap, b.top + pad + sq + gap, b.right - pad, b.bottom - pad);
                c.drawRoundRect(tmpRect, r, r, fillPaint);
            } else if (kind == ICON_IDLE) {
                float r = Math.min(w, h) * 0.36f;
                c.drawCircle(cx, cy, r, paint);
                c.drawLine(cx, cy - r * 0.55f, cx, cy, paint);
                c.drawLine(cx, cy, cx + r * 0.42f, cy + r * 0.25f, paint);
            } else if (kind == ICON_HOME_SETTINGS) {
                float x1 = b.left + w * 0.16f;
                float x2 = b.right - w * 0.16f;
                float y1 = b.top + h * 0.26f;
                float y2 = cy;
                float y3 = b.bottom - h * 0.26f;
                c.drawLine(x1, y1, x2, y1, paint);
                c.drawLine(x1, y2, x2, y2, paint);
                c.drawLine(x1, y3, x2, y3, paint);
                c.drawCircle(b.left + w * 0.36f, y1, w * 0.08f, fillPaint);
                c.drawCircle(b.left + w * 0.66f, y2, w * 0.08f, fillPaint);
                c.drawCircle(b.left + w * 0.44f, y3, w * 0.08f, fillPaint);
            } else {
                float rOuter = Math.min(w, h) * 0.26f;
                float rInner = Math.min(w, h) * 0.11f;
                c.drawCircle(cx, cy, rInner, paint);
                c.drawCircle(cx, cy, rOuter, paint);
                for (int i = 0; i < 8; i++) {
                    double a = i * Math.PI / 4.0;
                    float sx = cx + (float) Math.cos(a) * rOuter;
                    float sy = cy + (float) Math.sin(a) * rOuter;
                    float ex = cx + (float) Math.cos(a) * (rOuter + Math.min(w, h) * 0.11f);
                    float ey = cy + (float) Math.sin(a) * (rOuter + Math.min(w, h) * 0.11f);
                    c.drawLine(sx, sy, ex, ey, paint);
                }
            }
        }

        @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); fillPaint.setAlpha(alpha); }
        @Override public void setColorFilter(ColorFilter cf) { paint.setColorFilter(cf); fillPaint.setColorFilter(cf); }
        @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
    }

    /** Crisp vector brand icon fallback when a service uses HomeBrowserTV (e.g. YouTube / Internet). */
    private static final class BrandTileIcon extends Drawable {
        private final int tileIndex;
        private final int sizePx;
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF tmpRect = new RectF();
        private final Path tmpPath = new Path();

        BrandTileIcon(int tileIndex, int sizePx) {
            this.tileIndex = tileIndex;
            this.sizePx = sizePx;
        }

        @Override public int getIntrinsicWidth() { return sizePx; }
        @Override public int getIntrinsicHeight() { return sizePx; }

        @Override
        public void draw(Canvas c) {
            Rect b = getBounds();
            float w = b.width();
            float h = b.height();
            float cx = b.left + w * 0.5f;
            float cy = b.top + h * 0.5f;

            if (tileIndex == 0) {
                // YouTube uniform rounded-square red badge + white play triangle
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFFFF0033);
                tmpRect.set(b);
                c.drawRoundRect(tmpRect, w * 0.22f, w * 0.22f, paint);
                paint.setColor(Color.WHITE);
                tmpPath.rewind();
                tmpPath.moveTo(cx - w * 0.13f, cy - h * 0.19f);
                tmpPath.lineTo(cx + w * 0.20f, cy);
                tmpPath.lineTo(cx - w * 0.13f, cy + h * 0.19f);
                tmpPath.close();
                c.drawPath(tmpPath, paint);
            } else if (tileIndex == 1) {
                // Netflix dark badge + red N
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFF141414);
                tmpRect.set(b);
                c.drawRoundRect(tmpRect, w * 0.22f, w * 0.22f, paint);
                paint.setColor(0xFFE50914);
                paint.setTextAlign(Paint.Align.CENTER);
                paint.setTypeface(Typeface.DEFAULT_BOLD);
                paint.setTextSize(h * 0.68f);
                Paint.FontMetrics fm = paint.getFontMetrics();
                c.drawText("N", cx, cy - (fm.ascent + fm.descent) * 0.5f, paint);
            } else if (tileIndex == 2) {
                // Laftel violet badge + white L
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFF816BFF);
                tmpRect.set(b);
                c.drawRoundRect(tmpRect, w * 0.22f, w * 0.22f, paint);
                paint.setColor(Color.WHITE);
                paint.setTextAlign(Paint.Align.CENTER);
                paint.setTypeface(Typeface.DEFAULT_BOLD);
                paint.setTextSize(h * 0.64f);
                Paint.FontMetrics fm = paint.getFontMetrics();
                c.drawText("L", cx, cy - (fm.ascent + fm.descent) * 0.5f, paint);
            } else if (tileIndex == 3) {
                // Coupang Play cyan-blue play badge
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFF00A8E8);
                tmpRect.set(b);
                c.drawRoundRect(tmpRect, w * 0.22f, w * 0.22f, paint);
                paint.setColor(Color.WHITE);
                tmpPath.rewind();
                tmpPath.moveTo(cx - w * 0.14f, cy - h * 0.20f);
                tmpPath.lineTo(cx + w * 0.20f, cy);
                tmpPath.lineTo(cx - w * 0.14f, cy + h * 0.20f);
                tmpPath.close();
                c.drawPath(tmpPath, paint);
            } else if (tileIndex == 4) {
                // YouTube Music uniform rounded-square red badge + white ring + play triangle
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFFFF0033);
                tmpRect.set(b);
                c.drawRoundRect(tmpRect, w * 0.22f, w * 0.22f, paint);
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(Math.max(1.5f, w * 0.065f));
                paint.setColor(Color.WHITE);
                c.drawCircle(cx, cy, Math.min(w, h) * 0.29f, paint);
                paint.setStyle(Paint.Style.FILL);
                tmpPath.rewind();
                tmpPath.moveTo(cx - w * 0.07f, cy - h * 0.11f);
                tmpPath.lineTo(cx + w * 0.11f, cy);
                tmpPath.lineTo(cx - w * 0.07f, cy + h * 0.11f);
                tmpPath.close();
                c.drawPath(tmpPath, paint);
            } else if (tileIndex == 6) {
                // CHZZK dark badge + electric neon-green lightning bolt
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFF14181F);
                tmpRect.set(b);
                c.drawRoundRect(tmpRect, w * 0.22f, w * 0.22f, paint);
                paint.setColor(0xFF00FFA3);
                tmpPath.rewind();
                tmpPath.moveTo(cx + w * 0.06f, b.top + h * 0.14f);
                tmpPath.lineTo(cx - w * 0.22f, cy + h * 0.04f);
                tmpPath.lineTo(cx - w * 0.02f, cy + h * 0.04f);
                tmpPath.lineTo(cx - w * 0.08f, b.bottom - h * 0.14f);
                tmpPath.lineTo(cx + w * 0.22f, cy - h * 0.04f);
                tmpPath.lineTo(cx + w * 0.02f, cy - h * 0.04f);
                tmpPath.close();
                c.drawPath(tmpPath, paint);
            } else if (tileIndex == 7) {
                // SOOP dark navy badge + cyan-blue 'S' emblem
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFF0D1B2A);
                tmpRect.set(b);
                c.drawRoundRect(tmpRect, w * 0.22f, w * 0.22f, paint);
                paint.setColor(0xFF00D2FF);
                paint.setTextAlign(Paint.Align.CENTER);
                paint.setTypeface(Typeface.DEFAULT_BOLD);
                paint.setTextSize(h * 0.64f);
                Paint.FontMetrics fm = paint.getFontMetrics();
                c.drawText("S", cx, cy - (fm.ascent + fm.descent) * 0.5f, paint);
            } else {
                // Internet uniform rounded-square sky-blue badge + white globe icon
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFF0284C7);
                tmpRect.set(b);
                c.drawRoundRect(tmpRect, w * 0.22f, w * 0.22f, paint);
                float r = Math.min(w, h) * 0.31f;
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(Math.max(1.5f, w * 0.065f));
                paint.setColor(Color.WHITE);
                c.drawCircle(cx, cy, r, paint);
                tmpRect.set(cx - r * 0.48f, cy - r, cx + r * 0.48f, cy + r);
                c.drawOval(tmpRect, paint);
                c.drawLine(cx - r, cy, cx + r, cy, paint);
            }
        }

        @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); }
        @Override public void setColorFilter(ColorFilter cf) { paint.setColorFilter(cf); }
        @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
    }

    /** Crisp vector weather icon drawn inline between temperature and condition text. */
    private static final class WeatherGlyphDrawable extends Drawable {
        private final String code;
        private final String cond;
        private final int sizePx;
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF tmpRect = new RectF();

        WeatherGlyphDrawable(String code, String cond, int sizePx) {
            this.code = code == null ? "" : code.toLowerCase(Locale.ROOT);
            this.cond = cond == null ? "" : cond;
            this.sizePx = sizePx;
            paint.setStrokeCap(Paint.Cap.ROUND);
            paint.setStrokeJoin(Paint.Join.ROUND);
        }

        /** True when a glyph built from these arguments would draw exactly the same picture. */
        boolean shows(String otherCode, String otherCond, int otherSizePx) {
            return sizePx == otherSizePx
                    && code.equals(otherCode == null ? "" : otherCode.toLowerCase(Locale.ROOT))
                    && cond.equals(otherCond == null ? "" : otherCond);
        }

        @Override public int getIntrinsicWidth() { return sizePx; }
        @Override public int getIntrinsicHeight() { return sizePx; }

        @Override
        public void draw(Canvas c) {
            Rect b = getBounds();
            float w = b.width();
            float h = b.height();
            float cx = b.left + w * 0.5f;
            float cy = b.top + h * 0.5f;
            float sw = Math.max(1.8f, w * 0.09f);
            paint.setStrokeWidth(sw);

            boolean isRain = code.contains("rain") || code.contains("pour") || cond.contains("비") || cond.contains("소나기");
            boolean isSnow = code.contains("snow") || code.contains("hail") || cond.contains("눈");
            boolean isSunny = code.equals("sunny") || cond.equals("맑음");
            boolean isClearNight = code.contains("night");
            boolean isPartly = code.contains("partly") || cond.contains("구름조금") || cond.contains("구름많음");

            if (isSunny) {
                paint.setColor(0xFFFBBF24);
                paint.setStyle(Paint.Style.FILL);
                c.drawCircle(cx, cy, w * 0.22f, paint);
                paint.setStyle(Paint.Style.STROKE);
                for (int i = 0; i < 8; i++) {
                    double a = i * Math.PI / 4.0;
                    c.drawLine(cx + (float) Math.cos(a) * w * 0.30f, cy + (float) Math.sin(a) * h * 0.30f,
                            cx + (float) Math.cos(a) * w * 0.42f, cy + (float) Math.sin(a) * h * 0.42f, paint);
                }
            } else if (isClearNight) {
                paint.setColor(0xFFFDE68A);
                paint.setStyle(Paint.Style.STROKE);
                c.drawCircle(cx, cy, w * 0.28f, paint);
            } else if (isSnow) {
                drawCloud(c, b.left, b.top - h * 0.08f, w, h, 0xFFCBD5E1);
                paint.setColor(0xFF93C5FD);
                paint.setStyle(Paint.Style.FILL);
                c.drawCircle(cx - w * 0.16f, b.bottom - h * 0.15f, sw * 0.7f, paint);
                c.drawCircle(cx, b.bottom - h * 0.12f, sw * 0.7f, paint);
                c.drawCircle(cx + w * 0.16f, b.bottom - h * 0.15f, sw * 0.7f, paint);
            } else if (isRain) {
                drawCloud(c, b.left, b.top - h * 0.10f, w, h, 0xFF94A3B8);
                paint.setColor(0xFF38BDF8);
                paint.setStyle(Paint.Style.STROKE);
                c.drawLine(cx - w * 0.16f, cy + h * 0.16f, cx - w * 0.22f, b.bottom - h * 0.08f, paint);
                c.drawLine(cx + w * 0.02f, cy + h * 0.16f, cx - w * 0.04f, b.bottom - h * 0.08f, paint);
                c.drawLine(cx + w * 0.20f, cy + h * 0.16f, cx + w * 0.14f, b.bottom - h * 0.08f, paint);
            } else if (isPartly) {
                paint.setColor(0xFFFBBF24);
                paint.setStyle(Paint.Style.FILL);
                c.drawCircle(cx - w * 0.14f, cy - h * 0.12f, w * 0.18f, paint);
                drawCloud(c, b.left + w * 0.06f, b.top + h * 0.04f, w * 0.92f, h * 0.92f, 0xFFE2E8F0);
            } else {
                drawCloud(c, b.left, b.top, w, h, 0xFFCBD5E1);
            }
        }

        private void drawCloud(Canvas c, float left, float top, float w, float h, int color) {
            paint.setColor(color);
            paint.setStyle(Paint.Style.FILL);
            tmpRect.set(left + w * 0.14f, top + h * 0.42f, left + w * 0.86f, top + h * 0.74f);
            c.drawRoundRect(tmpRect, h * 0.16f, h * 0.16f, paint);
            c.drawCircle(left + w * 0.36f, top + h * 0.44f, w * 0.17f, paint);
            c.drawCircle(left + w * 0.58f, top + h * 0.38f, w * 0.21f, paint);
        }

        @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); }
        @Override public void setColorFilter(ColorFilter cf) { paint.setColorFilter(cf); }
        @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
    }

    private Drawable resolveTileIcon(int index, int sizePx) {
        if (index == 2 || index == 6 || index == 7) {
            PackageManager pm = getPackageManager();
            for (String pkg : GenieCommandPolicy.TILE_PACKAGES[index]) {
                try {
                    Drawable appIcon = pm.getApplicationIcon(pkg);
                    if (appIcon != null) return normalizeAppIconToRoundedSquare(appIcon, sizePx);
                } catch (PackageManager.NameNotFoundException ignored) {
                }
            }
        }
        return new BrandTileIcon(index, sizePx);
    }

    private View headerIconButton(int iconKind, String label, Runnable action) {
        LinearLayout box = new LinearLayout(this);
        box.setId(View.generateViewId());
        box.setOrientation(LinearLayout.HORIZONTAL);
        box.setGravity(Gravity.CENTER_VERTICAL);
        box.setFocusable(true);
        box.setClickable(true);
        box.setContentDescription(label);
        box.setPadding(dp(9), dp(4), dp(9), dp(4));
        box.setBackground(focusableSurface(0xFF141821, 0xFF2B3344, 0xFF2B3344, 16));

        ImageView icon = new ImageView(this);
        int sz = dp(14);
        icon.setImageDrawable(new SmallVectorIcon(iconKind, sz, Math.max(2f, dp(1) * 1.4f)));
        LinearLayout.LayoutParams iconLp = new LinearLayout.LayoutParams(sz, sz);
        iconLp.setMarginEnd(dp(5));
        box.addView(icon, iconLp);

        TextView text = new TextView(this);
        text.setText(label);
        text.setTextColor(0xFFEAF0F8);
        text.setTextSize(12f);
        text.setSingleLine(true);
        box.addView(text);

        bindEnterClick(box, action);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(31));
        lp.setMarginStart(dp(6));
        box.setLayoutParams(lp);
        return box;
    }

    private View mediaTileButton(int index, ImageView iconView) {
        String title = mediaLabel(index);

        LinearLayout card = new LinearLayout(this);
        card.setId(View.generateViewId());
        card.setOrientation(LinearLayout.HORIZONTAL);
        card.setGravity(Gravity.CENTER_VERTICAL);
        card.setFocusable(true);
        card.setClickable(true);
        card.setPadding(dp(11), dp(5), dp(11), dp(5));
        card.setBackground(focusableSurface(0xFF12161F, 0xFF252E40, 0xFF262F40, 10));

        int iconSz = dp(24);
        iconView.setScaleType(ImageView.ScaleType.FIT_CENTER);
        iconView.setImageDrawable(new BrandTileIcon(index, iconSz));
        LinearLayout.LayoutParams iconLp = new LinearLayout.LayoutParams(iconSz, iconSz);
        iconLp.setMarginEnd(dp(9));
        card.addView(iconView, iconLp);

        TextView label = new TextView(this);
        label.setText(title);
        label.setTextColor(Color.WHITE);
        label.setTextSize(14.5f);
        label.setTypeface(Typeface.DEFAULT_BOLD);
        label.setSingleLine(true);
        label.setEllipsize(TextUtils.TruncateAt.END);
        card.addView(label, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        bindEnterClick(card, () -> launchTile(index));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(42), 1f);
        lp.setMargins(dp(4), dp(1), dp(4), dp(1));
        card.setLayoutParams(lp);
        return card;
    }

    // Focus and press are drawn by the focusableSurface background alone. Drop the theme's Material button
    // elevation animator (2dp shadow, 4dp while pressed), which only adds shadow rendering.
    private static void removeButtonElevation(Button btn) {
        btn.setStateListAnimator(null);
        btn.setElevation(0f);
    }

    private Button compactActionButton(String label, Runnable action) {
        Button btn = new Button(this);
        removeButtonElevation(btn);
        btn.setId(View.generateViewId());
        btn.setText(label);
        btn.setAllCaps(false);
        btn.setSingleLine(true);
        btn.setTextColor(0xFFEAF0F8);
        btn.setTextSize(12f);
        btn.setMinWidth(0);
        btn.setMinimumWidth(0);
        btn.setMinHeight(0);
        btn.setMinimumHeight(0);
        btn.setPadding(dp(10), dp(3), dp(10), dp(3));
        btn.setBackground(focusableSurface(0xFF1A2130, 0xFF2E3952, 0xFF36425B, 8));
        bindEnterClick(btn, action);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(28));
        lp.setMarginStart(dp(6));
        btn.setLayoutParams(lp);
        return btn;
    }

    private interface StepperHandler {
        void onStep(int delta, Button btn);
        void onConfirm(Button btn);
        String idleLabel();
        String activeLabel();
    }

    private Button inlineControlButton(String label, Runnable action) {
        Button btn = new Button(this);
        removeButtonElevation(btn);
        btn.setId(View.generateViewId());
        btn.setText(label);
        btn.setAllCaps(false);
        btn.setSingleLine(true);
        btn.setTextColor(0xFFEAF0F8);
        btn.setTextSize(12.5f);
        btn.setTypeface(Typeface.DEFAULT_BOLD);
        btn.setMinWidth(0);
        btn.setMinimumWidth(0);
        btn.setMinHeight(0);
        btn.setMinimumHeight(0);
        btn.setPadding(dp(4), dp(2), dp(4), dp(2));
        btn.setBackground(focusableSurface(0xFF1D2638, 0xFF334466, 0xFF32405C, 8));
        bindEnterClick(btn, action);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(34), 1f);
        lp.setMargins(dp(3), dp(6), dp(3), 0);
        btn.setLayoutParams(lp);
        return btn;
    }

    /**
     * Remote-friendly Up/Down stepper button:
     *   - Press OK once to enter Up/Down adjustment mode (highlighted cyan border).
     *   - While active, DPAD_UP / DPAD_DOWN steps up/down immediately without losing focus.
     *   - Press OK again (or Left/Right/Back) to confirm/exit back to normal grid navigation.
     */
    private Button upDownStepperButton(StepperHandler stepper) {
        Button btn = new Button(this);
        removeButtonElevation(btn);
        btn.setId(View.generateViewId());
        btn.setText(stepper.idleLabel());
        btn.setAllCaps(false);
        btn.setSingleLine(true);
        btn.setTextColor(0xFFEAF0F8);
        btn.setTextSize(12.5f);
        btn.setTypeface(Typeface.DEFAULT_BOLD);
        btn.setMinWidth(0);
        btn.setMinimumWidth(0);
        btn.setMinHeight(0);
        btn.setMinimumHeight(0);
        btn.setPadding(dp(4), dp(2), dp(4), dp(2));
        final boolean[] adjusting = new boolean[]{false};

        Runnable updateVisual = () -> {
            // The label may now differ from what applySnapshotToViews would write: apply the next poll in full.
            appliedBodyDigest = null;
            if (adjusting[0]) {
                GradientDrawable activeBg = new GradientDrawable();
                activeBg.setColor(0xFF153858);
                activeBg.setCornerRadius(dp(8));
                activeBg.setStroke(dp(2), 0xFF38BDF8);
                btn.setBackground(activeBg);
                btn.setTextColor(0xFF7DD3FC);
                btn.setText(stepper.activeLabel());
            } else {
                btn.setBackground(focusableSurface(0xFF1D2638, 0xFF334466, 0xFF32405C, 8));
                btn.setTextColor(0xFFEAF0F8);
                btn.setText(stepper.idleLabel());
            }
        };

        btn.setBackground(focusableSurface(0xFF1D2638, 0xFF334466, 0xFF32405C, 8));
        homeStepperResets.add(() -> {
            adjusting[0] = false;
            updateVisual.run();
        });
        btn.setOnFocusChangeListener((v, hasFocus) -> {
            if (!hasFocus && adjusting[0]) {
                adjusting[0] = false;
                updateVisual.run();
            }
        });
        btn.setOnClickListener(v -> {
            if (!adjusting[0]) {
                adjusting[0] = true;
                updateVisual.run();
            } else {
                adjusting[0] = false;
                stepper.onConfirm(btn);
                updateVisual.run();
            }
        });
        btn.setOnKeyListener((v, keyCode, event) -> {
            if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER
                    || keyCode == KeyEvent.KEYCODE_ENTER
                    || keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER) {
                if (event.getAction() == KeyEvent.ACTION_UP) v.performClick();
                return true;
            }
            if (!adjusting[0]) return false;
            if (keyCode == KeyEvent.KEYCODE_DPAD_UP) {
                if (event.getAction() == KeyEvent.ACTION_DOWN) {
                    stepper.onStep(+1, btn);
                    btn.setText(stepper.activeLabel());
                }
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
                if (event.getAction() == KeyEvent.ACTION_DOWN) {
                    stepper.onStep(-1, btn);
                    btn.setText(stepper.activeLabel());
                }
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_BACK) {
                if (event.getAction() == KeyEvent.ACTION_UP) {
                    adjusting[0] = false;
                    updateVisual.run();
                }
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT || keyCode == KeyEvent.KEYCODE_DPAD_RIGHT) {
                adjusting[0] = false;
                updateVisual.run();
                return false;
            }
            return false;
        });

        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(34), 1.72f);
        lp.setMargins(dp(3), dp(6), dp(3), 0);
        btn.setLayoutParams(lp);
        return btn;
    }

    private void showHomeDialog(AlertDialog dialog) {
        dismissHomeDialog();
        homeDialog = dialog;
        dialog.setOnDismissListener(ignored -> {
            if (homeDialog == dialog) homeDialog = null;
            if (drawerDialog == dialog) {
                drawerDialog = null;
                drawerContent = null;
            }
        });
        dialog.show();
    }

    private void dismissHomeDialog() {
        if (homeDialog != null) {
            homeDialog.dismiss();
            homeDialog = null;
        }
    }

    private void returnToHome() {
        dismissHomeDialog();
        if (idle || fullScreenPanel || homeMediaRow == null || homeIconsStale) {
            showHome();
            return;
        }
        homeMediaRow.getChildAt(lastMediaTile).requestFocus();
    }

    private void loadTileIcons(LinearLayout row, ImageView[] views) {
        int size = dp(24);
        ioPool.execute(() -> {
            Drawable[] icons = new Drawable[views.length];
            for (int i = 0; i < icons.length; ++i) icons[i] = resolveTileIcon(MEDIA_TILES[i], size);
            handler.post(() -> {
                // The kept home screen gets its icons even when the clock or the panel is in front by now.
                if (isDestroyed() || homeRootMediaRow != row) return;
                for (int i = 0; i < icons.length; ++i) views[i].setImageDrawable(icons[i]);
            });
        });
    }

    private void applyIdlePowerProfile(boolean idleActive) {
        recordIdlePowerState(idleActive);
        android.view.WindowManager.LayoutParams lp = getWindow().getAttributes();
        float target = idleActive
                ? GenieCommandPolicy.IDLE_SCREEN_BRIGHTNESS
                : android.view.WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE;
        if (lp.screenBrightness != target) {
            lp.screenBrightness = target;
            getWindow().setAttributes(lp);
        }
    }

    private void showHome() {
        dismissHomeDialog();
        destroyWeb();
        idle = false;
        fullScreenPanel = false;
        applyIdlePowerProfile(false);
        getWindow().setFormat(PixelFormat.RGB_565);

        if (!reattachHomeRoot()) buildHomeRoot();
        LinearLayout mediaRow = homeRootMediaRow;
        homeMediaRow = mediaRow;
        if (lastMediaTile < 0 || lastMediaTile >= mediaRow.getChildCount()) lastMediaTile = 0;
        mediaRow.getChildAt(lastMediaTile).requestFocus();
        applySnapshotToViews(latestSnapshot);
        startPanelPolling();
        scheduleDrawerPrefetch();
    }

    // Builds anew whenever the kept screen could look different from a fresh build: no screen kept yet, a
    // package change (tile icons) or a configuration difference (density, font scale, locale, size, ...).
    private boolean reattachHomeRoot() {
        View root = homeRoot;
        if (root == null || homeIconsStale || homeRootConfig == null
                || homeRootConfig.diff(getResources().getConfiguration()) != 0) {
            return false;
        }
        if (root.getParent() instanceof ViewGroup) ((ViewGroup) root.getParent()).removeView(root);
        // A fresh build starts with no voice prompt and every stepper idle; give the kept screen the same start.
        setVoicePrompt(null);
        for (Runnable reset : homeStepperResets) reset.run();
        appliedBodyDigest = null;
        // TextClock refreshes itself when it is attached again; showHome() re-applies the latest snapshot.
        setContentView(root);
        return true;
    }

    // Forces the next showHome() to build the home screen from scratch.
    private void discardHomeRoot() {
        homeRoot = null;
        homeRootConfig = null;
    }

    private void buildHomeRoot() {
        homeStepperResets.clear();
        appliedBodyDigest = null;

        LinearLayout outer = new LinearLayout(this);
        outer.setOrientation(LinearLayout.VERTICAL);
        outer.setBackgroundColor(0xFF07090E);
        outer.setPadding(dp(16), dp(10), dp(16), dp(10));
        outer.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(
                    dp(16) + insets.getSystemWindowInsetLeft(),
                    dp(10) + insets.getSystemWindowInsetTop(),
                    dp(16) + insets.getSystemWindowInsetRight(),
                    dp(10) + insets.getSystemWindowInsetBottom());
            return insets;
        });

        // 1. Clean Top Bar: Clock/Date on left, transient voice prompt left of App Drawer, 5 buttons flush right
        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPadding(dp(4), 0, dp(4), dp(6));

        TextClock clock = new TextClock(this);
        clock.setFormat24Hour("HH:mm   M월 d일 EEEE");
        clock.setFormat12Hour("HH:mm   M월 d일 EEEE");
        clock.setTextColor(Color.WHITE);
        clock.setTextSize(22f);
        clock.setTypeface(Typeface.DEFAULT_BOLD);
        clock.setFocusable(false);
        header.addView(clock);

        connectionBadgeView = new TextView(this);
        connectionBadgeView.setTextSize(12f);
        connectionBadgeView.setTypeface(Typeface.DEFAULT_BOLD);
        connectionBadgeView.setSingleLine(true);
        connectionBadgeView.setPadding(dp(9), dp(3), dp(9), dp(3));
        connectionBadgeView.setVisibility(View.GONE);
        LinearLayout.LayoutParams cbLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        cbLp.setMarginStart(dp(10));
        header.addView(connectionBadgeView, cbLp);

        voiceOverlayPill = new TextView(this);
        voiceOverlayPill.setTextColor(0xFF38BDF8);
        voiceOverlayPill.setTextSize(13f);
        voiceOverlayPill.setTypeface(Typeface.DEFAULT_BOLD);
        voiceOverlayPill.setSingleLine(true);
        voiceOverlayPill.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        voiceOverlayPill.setPadding(dp(14), 0, dp(14), 0);
        voiceOverlayPill.setVisibility(View.INVISIBLE);
        header.addView(voiceOverlayPill, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        LinearLayout rightIcons = new LinearLayout(this);
        rightIcons.setOrientation(LinearLayout.HORIZONTAL);
        rightIcons.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        rightIcons.addView(headerIconButton(ICON_IDLE, GenieCommandPolicy.HEADER_LABELS[0],
                this::showIdle));
        if (SHOW_LAUNCHER_TOOLS) {
            rightIcons.addView(headerIconButton(ICON_HOME_SETTINGS, GenieCommandPolicy.HEADER_LABELS[1],
                    this::openHomeSettingsMenu));
        }
        rightIcons.addView(headerIconButton(ICON_ANDROID_SETTINGS, GenieCommandPolicy.HEADER_LABELS[2],
                () -> openIntent(new Intent(Settings.ACTION_SETTINGS))));
        for (int i = 0; i < rightIcons.getChildCount(); i++) {
            View cur = rightIcons.getChildAt(i);
            if (i > 0) {
                View prev = rightIcons.getChildAt(i - 1);
                prev.setNextFocusRightId(cur.getId());
                cur.setNextFocusLeftId(prev.getId());
            }
        }
        if (rightIcons.getChildCount() > 0) {
            View firstHdr = rightIcons.getChildAt(0);
            View lastHdr = rightIcons.getChildAt(rightIcons.getChildCount() - 1);
            firstHdr.setNextFocusLeftId(firstHdr.getId());
            lastHdr.setNextFocusRightId(lastHdr.getId());
        }
        header.addView(rightIcons, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        outer.addView(header, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        // 2. Slim 6-Tile Media Row (Left: Real App/Brand Icon, Right: Title)
        LinearLayout mediaRow = new LinearLayout(this);
        mediaRow.setOrientation(LinearLayout.HORIZONTAL);
        mediaRow.setPadding(0, 0, 0, dp(6));
        int hdrCount = rightIcons.getChildCount();
        ImageView[] icons = new ImageView[MEDIA_TILES.length];
        for (int i = 0; i < icons.length; i++) {
            icons[i] = new ImageView(this);
            View tile = mediaTileButton(MEDIA_TILES[i], icons[i]);
            if (hdrCount > 0) {
                int hdrIdx = (i <= 3) ? 0 : Math.min(hdrCount - 1, i - 3);
                tile.setNextFocusUpId(rightIcons.getChildAt(hdrIdx).getId());
            }
            if (i > 0) {
                View previous = mediaRow.getChildAt(i - 1);
                previous.setNextFocusRightId(tile.getId());
                tile.setNextFocusLeftId(previous.getId());
            }
            mediaRow.addView(tile);
        }
        outer.addView(mediaRow, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        // 3. Ultra-Clean 3-per-row Dashboard Grid (Row 1: 거실 / 안방 / 날씨+2x3 예보, Row 2: 공기청정기 / 세탁기 / 선풍기)
        outer.addView(buildCleanDashboardGrid(), new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        homeRoot = outer;
        homeRootMediaRow = mediaRow;
        homeRootConfig = new Configuration(getResources().getConfiguration());
        homeIconsStale = false;
        setContentView(outer);
        loadTileIcons(mediaRow, icons);
    }

    private View buildCleanDashboardGrid() {
        LinearLayout wrapper = new LinearLayout(this);
        wrapper.setOrientation(LinearLayout.VERTICAL);

        // Row 1 (3 equal cards): 거실 | 안방 | 날씨 (현재 + 2열×3행 6시간 예보)
        LinearLayout row1 = new LinearLayout(this);
        row1.setOrientation(LinearLayout.HORIZONTAL);

        livingTempStepperBtn = upDownStepperButton(new StepperHandler() {
            @Override public void onStep(int delta, Button btn) {
                livingTargetTemp = clampTargetTemp(livingTargetTemp + delta);
                persistTargetTemps();
            }
            @Override public void onConfirm(Button btn) {
                applyAirconTemperature(false, livingTargetTemp);
            }
            @Override public String idleLabel() { return "온도 " + livingTargetTemp + "° ▲▼"; }
            @Override public String activeLabel() { return "▲▼ " + livingTargetTemp + "° 확인"; }
        });
        TextView[] livingViews = new TextView[2];
        LinearLayout livingCard = cleanItemCard("거실", "--.-°C  ·  습도 --%", "실시간 센서 불러오는 중…", livingViews,
                inlineControlButton("켜기", () -> executeScene("scene.geosil_eeokeon_kyeogi", "거실 에어컨 켜기")),
                inlineControlButton("끄기", () -> executeScene("scene.geosil_eeokeon_ggeugi", "거실 에어컨 끄기")),
                livingTempStepperBtn,
                inlineControlButton("외출", () -> executeRoutine("away", "외출 모드")));
        livingPrimaryView = livingViews[0];
        livingSecondaryView = livingViews[1];

        bedroomTempStepperBtn = upDownStepperButton(new StepperHandler() {
            @Override public void onStep(int delta, Button btn) {
                bedroomTargetTemp = clampTargetTemp(bedroomTargetTemp + delta);
                persistTargetTemps();
            }
            @Override public void onConfirm(Button btn) {
                applyAirconTemperature(true, bedroomTargetTemp);
            }
            @Override public String idleLabel() { return "온도 " + bedroomTargetTemp + "° ▲▼"; }
            @Override public String activeLabel() { return "▲▼ " + bedroomTargetTemp + "° 확인"; }
        });
        TextView[] bedViews = new TextView[2];
        LinearLayout bedCard = cleanItemCard("안방", "--.-°C  ·  습도 --%", "실시간 센서 불러오는 중…", bedViews,
                inlineControlButton("켜기", () -> executeScene("scene.anbang_eeokeon_kyeogi", "안방 에어컨 켜기")),
                inlineControlButton("끄기", () -> executeScene("scene.anbang_eeokeon_ggeugi", "안방 에어컨 끄기")),
                bedroomTempStepperBtn,
                inlineControlButton("취침", () -> executeRoutine("sleep", "취침 모드")));
        bedroomPrimaryView = bedViews[0];
        bedroomSecondaryView = bedViews[1];

        LinearLayout weatherCard = buildWeatherForecastCard();

        row1.addView(livingCard);
        row1.addView(bedCard);
        row1.addView(weatherCard);

        // Row 2 (3 equal cards): 공기청정기 | 세탁기 | 선풍기
        LinearLayout row2 = new LinearLayout(this);
        row2.setOrientation(LinearLayout.HORIZONTAL);

        purifierSpeedStepperBtn = upDownStepperButton(new StepperHandler() {
            @Override public void onStep(int delta, Button btn) {
                stepPurifierMode(delta);
            }
            @Override public void onConfirm(Button btn) {}
            @Override public String idleLabel() { return "풍속 ▲▼: " + currentPurifierModeLabel(); }
            @Override public String activeLabel() { return "▲▼ 조절: " + currentPurifierModeLabel(); }
        });
        TextView[] purifierViews = new TextView[2];
        LinearLayout purifierCard = cleanItemCard("공기청정기", "상태 확인 중…", "홈패널 연결 대기", purifierViews,
                inlineControlButton("켜기 / 끄기", this::togglePurifierPower),
                purifierSpeedStepperBtn);
        purifierPrimaryView = purifierViews[0];
        purifierSecondaryView = purifierViews[1];

        TextView[] washerViews = new TextView[2];
        LinearLayout washerCard = cleanItemCard("세탁기", "상태 확인 중…", "남은 시간 확인 중", washerViews,
                inlineControlButton("상태 새로고침", () -> triggerPanelRefresh(true)));
        washerPrimaryView = washerViews[0];
        washerSecondaryView = washerViews[1];

        fanSpeedStepperBtn = upDownStepperButton(new StepperHandler() {
            @Override public void onStep(int delta, Button btn) {
                stepFanSpeed(delta);
            }
            @Override public void onConfirm(Button btn) {}
            @Override public String idleLabel() { return "풍속 ▲▼: " + currentFanSpeedShort(); }
            @Override public String activeLabel() { return "▲▼ 풍속: " + currentFanSpeedShort(); }
        });
        TextView[] fanViews = new TextView[2];
        LinearLayout fanCard = cleanItemCard("선풍기", "상태 확인 중…", "홈패널 연결 대기", fanViews,
                inlineControlButton("켜기/끄기", this::toggleFanPower),
                inlineControlButton("회전", this::toggleFanOscillation),
                fanSpeedStepperBtn);
        fanPrimaryView = fanViews[0];
        fanSecondaryView = fanViews[1];

        row2.addView(purifierCard);
        row2.addView(washerCard);
        row2.addView(fanCard);

        wrapper.addView(row1, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1.14f));
        wrapper.addView(row2, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 0.86f));
        return wrapper;
    }

    private LinearLayout cleanItemCard(String title, String primaryLine, String secondaryLine,
                                       TextView[] outViews, Button... buttons) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xFF111621);
        bg.setCornerRadius(dp(12));
        bg.setStroke(dp(1), 0xFF232C3F);
        card.setBackground(bg);
        card.setPadding(dp(13), dp(10), dp(13), dp(10));

        TextView t = new TextView(this);
        t.setText(title);
        t.setTextColor(0xFFAEBDD1);
        t.setTextSize(15.5f);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setSingleLine(true);
        card.addView(t);

        TextView p = new TextView(this);
        p.setText(primaryLine);
        p.setTextColor(Color.WHITE);
        p.setTextSize(25f);
        p.setTypeface(Typeface.DEFAULT_BOLD);
        p.setSingleLine(true);
        p.setEllipsize(TextUtils.TruncateAt.END);
        p.setPadding(0, dp(5), 0, dp(3));
        card.addView(p);

        TextView s = new TextView(this);
        s.setText(secondaryLine);
        s.setTextColor(0xFFB5C4D8);
        s.setTextSize(16f);
        s.setTypeface(Typeface.DEFAULT_BOLD);
        s.setSingleLine(true);
        s.setEllipsize(TextUtils.TruncateAt.END);
        card.addView(s, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        if (buttons != null && buttons.length > 0) {
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            for (Button b : buttons) {
                row.addView(b);
            }
            card.addView(row, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        }

        if (outViews != null && outViews.length >= 2) {
            outViews[0] = p;
            outViews[1] = s;
        }
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1f);
        lp.setMargins(dp(4), dp(3), dp(4), dp(3));
        card.setLayoutParams(lp);
        return card;
    }

    /** Weather card with large readable text and 2-column × 3-row 6-hour forecast grid. */
    private LinearLayout buildWeatherForecastCard() {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xFF111621);
        bg.setCornerRadius(dp(12));
        bg.setStroke(dp(1), 0xFF232C3F);
        card.setBackground(bg);
        card.setPadding(dp(10), dp(9), dp(10), dp(9));

        // Top row: Location + Large Temp + Weather Icon + Condition
        LinearLayout nowRow = new LinearLayout(this);
        nowRow.setOrientation(LinearLayout.HORIZONTAL);
        nowRow.setGravity(Gravity.CENTER_VERTICAL);
        nowRow.setPadding(0, 0, 0, dp(5));

        weatherLocationView = new TextView(this);
        weatherLocationView.setText("날씨");
        weatherLocationView.setTextColor(0xFFAEBDD1);
        weatherLocationView.setTextSize(15.5f);
        weatherLocationView.setTypeface(Typeface.DEFAULT_BOLD);
        weatherLocationView.setSingleLine(true);
        nowRow.addView(weatherLocationView);

        View spacer = new View(this);
        nowRow.addView(spacer, new LinearLayout.LayoutParams(0, 1, 1f));

        weatherTempView = new TextView(this);
        weatherTempView.setText("--°C");
        weatherTempView.setTextColor(Color.WHITE);
        weatherTempView.setTextSize(24.5f);
        weatherTempView.setTypeface(Typeface.DEFAULT_BOLD);
        weatherTempView.setSingleLine(true);
        nowRow.addView(weatherTempView);

        int nowIconSz = dp(28);
        weatherNowIconView = new ImageView(this);
        weatherNowIconView.setImageDrawable(new WeatherGlyphDrawable("cloudy", "흐림", nowIconSz));
        LinearLayout.LayoutParams niLp = new LinearLayout.LayoutParams(nowIconSz, nowIconSz);
        niLp.setMargins(dp(7), 0, dp(5), 0);
        nowRow.addView(weatherNowIconView, niLp);

        weatherCondView = new TextView(this);
        weatherCondView.setText("");
        weatherCondView.setTextColor(0xFFF0F4FA);
        weatherCondView.setTextSize(18f);
        weatherCondView.setTypeface(Typeface.DEFAULT_BOLD);
        weatherCondView.setSingleLine(true);
        nowRow.addView(weatherCondView);

        card.addView(nowRow, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        // 2 columns × 3 rows Hourly Forecast Grid (+1h..+6h, large bold text: "22시  15°  [아이콘]  흐림")
        LinearLayout gridRows = new LinearLayout(this);
        gridRows.setOrientation(LinearLayout.VERTICAL);

        for (int r = 0; r < 3; r++) {
            LinearLayout fRow = new LinearLayout(this);
            fRow.setOrientation(LinearLayout.HORIZONTAL);
            for (int c = 0; c < 2; c++) {
                int idx = r * 2 + c;
                LinearLayout cell = new LinearLayout(this);
                cell.setOrientation(LinearLayout.HORIZONTAL);
                cell.setGravity(Gravity.CENTER_VERTICAL);
                GradientDrawable cellBg = new GradientDrawable();
                cellBg.setColor(0xFF171E2D);
                cellBg.setCornerRadius(dp(8));
                cellBg.setStroke(dp(1), 0xFF27344D);
                cell.setBackground(cellBg);
                cell.setPadding(dp(7), dp(2), dp(5), dp(2));

                TextView hTv = new TextView(this);
                hTv.setText("--시");
                hTv.setTextColor(0xFFBFD0E6);
                hTv.setTextSize(15f);
                hTv.setTypeface(Typeface.DEFAULT_BOLD);
                hTv.setSingleLine(true);
                cell.addView(hTv);

                TextView tTv = new TextView(this);
                tTv.setText("--°");
                tTv.setTextColor(Color.WHITE);
                tTv.setTextSize(18f);
                tTv.setTypeface(Typeface.DEFAULT_BOLD);
                tTv.setSingleLine(true);
                tTv.setPadding(dp(4), 0, dp(4), 0);
                cell.addView(tTv);

                int fIconSz = dp(23);
                ImageView iIv = new ImageView(this);
                iIv.setImageDrawable(new WeatherGlyphDrawable("cloudy", "", fIconSz));
                LinearLayout.LayoutParams iLp = new LinearLayout.LayoutParams(fIconSz, fIconSz);
                iLp.setMarginEnd(dp(4));
                cell.addView(iIv, iLp);

                TextView cTv = new TextView(this);
                cTv.setText("");
                cTv.setTextColor(0xFFEAF0FA);
                cTv.setTextSize(15.5f);
                cTv.setTypeface(Typeface.DEFAULT_BOLD);
                cTv.setSingleLine(true);
                cTv.setEllipsize(TextUtils.TruncateAt.END);
                cTv.setGravity(Gravity.CENTER_VERTICAL);
                cell.addView(cTv, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

                fcHourViews[idx] = hTv;
                fcTempViews[idx] = tTv;
                fcIconViews[idx] = iIv;
                fcCondViews[idx] = cTv;

                LinearLayout.LayoutParams cellLp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1f);
                cellLp.setMargins(dp(2), dp(2), dp(2), dp(2));
                cell.setLayoutParams(cellLp);
                fRow.addView(cell);
            }
            gridRows.addView(fRow, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        }

        card.addView(gridRows, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1f);
        lp.setMargins(dp(4), dp(3), dp(4), dp(3));
        card.setLayoutParams(lp);
        return card;
    }

    private static boolean hasLiveWasherCountdown(PanelApiClient.PanelSnapshot snap) {
        return snap != null && snap.washer != null
                && snap.washer.remainingEndAt != null && !snap.washer.remainingEndAt.isEmpty();
    }

    private void scheduleNextPanelPoll() {
        handler.removeCallbacks(pollPanelRunnable);
        if (!resumed || idle || fullScreenPanel || isFinishing() || isDestroyed()) return;
        boolean configured = activePanelConfig() != null;
        boolean liveCountdown = hasLiveWasherCountdown(latestSnapshot)
                || hasLiveWasherCountdown(lastConnectedSnapshot);
        long delay = GenieCommandPolicy.panelPollDelayMs(
                configured, consecutivePollFailures, unchangedPollCount, liveCountdown);
        handler.postDelayed(pollPanelRunnable, delay);
    }

    private void startPanelPolling() {
        handler.removeCallbacks(pollPanelRunnable);
        consecutivePollFailures = 0;
        unchangedPollCount = 0;
        if (!resumed || idle || fullScreenPanel) return;
        if (latestSnapshot != null || lastConnectedSnapshot != null) {
            handler.postDelayed(pollPanelRunnable, 350L);
        } else {
            triggerPanelRefresh(false);
        }
    }

    private void triggerPanelRefresh(boolean manualToast) {
        if (manualToast) {
            consecutivePollFailures = 0;
            unchangedPollCount = 0;
        }
        if (pollInFlight) return;
        final PanelApiClient.Config cfg = activePanelConfig();
        if (cfg == null) {
            consecutivePollFailures = 0;
            unchangedPollCount = 0;
            applySnapshotToViews(null);
            if (manualToast) {
                Toast.makeText(this, "홈설정 → 패널 주소 설정에서 주소를 입력해 주세요.", Toast.LENGTH_SHORT).show();
            }
            scheduleNextPanelPoll();
            return;
        }
        pollInFlight = true;
        ioPool.execute(() -> {
            PanelApiClient.PanelSnapshot snap = panelApi.fetchSnapshot(cfg);
            handler.post(() -> {
                pollInFlight = false;
                latestSnapshot = snap;
                if (!snap.connected) {
                    consecutivePollFailures = Math.min(consecutivePollFailures + 1, 10);
                    unchangedPollCount = 0;
                    if (!idle && !fullScreenPanel) {
                        applySnapshotToViews(snap);
                    }
                } else {
                    consecutivePollFailures = 0;
                    if (!idle && !fullScreenPanel) {
                        if (snap.bodyDigest != null && snap.bodyDigest.equals(appliedBodyDigest)) {
                            // Same response body as the one on screen, connected both times: nothing to redraw.
                            unchangedPollCount = Math.min(unchangedPollCount + 1, 100);
                            lastConnectedSnapshot = snap;
                        } else {
                            unchangedPollCount = 0;
                            applySnapshotToViews(snap);
                        }
                    }
                }
                if (manualToast) {
                    Toast.makeText(this,
                            snap.connected ? "실시간 상태를 새로고침했어요." : ("연결 확인 필요: " + snap.errorMessage),
                            Toast.LENGTH_SHORT).show();
                }
                scheduleNextPanelPoll();
            });
        });
    }

    private void updateConnectionBadge(PanelApiClient.PanelSnapshot snap) {
        if (connectionBadgeView == null) return;
        PanelApiClient.Config cfg = activePanelConfig();
        if (snap != null && snap.connected) {
            connectionBadgeView.setVisibility(View.GONE);
            return;
        }
        GradientDrawable pill = new GradientDrawable();
        pill.setCornerRadius(dp(999));
        if (cfg == null) {
            pill.setColor(0xFF33240B);
            pill.setStroke(dp(1), 0xFFF59E0B);
            connectionBadgeView.setTextColor(0xFFFCD34D);
            connectionBadgeView.setText("● 패널 미설정 · 홈설정");
        } else if (snap == null) {
            pill.setColor(0xFF162033);
            pill.setStroke(dp(1), 0xFF38BDF8);
            connectionBadgeView.setTextColor(0xFF7DD3FC);
            connectionBadgeView.setText("● 홈패널 연결 중…");
        } else {
            pill.setColor(0xFF33240B);
            pill.setStroke(dp(1), 0xFFF59E0B);
            connectionBadgeView.setTextColor(0xFFFCD34D);
            connectionBadgeView.setText("● 연결 확인 필요 · 홈설정");
        }
        connectionBadgeView.setBackground(pill);
        connectionBadgeView.setVisibility(View.VISIBLE);
    }

    // TextView.setText always invalidates (and may relayout) even for the same text; skip identical writes.
    private static void setIfChanged(TextView view, CharSequence text) {
        if (!TextUtils.equals(view.getText(), text)) view.setText(text);
    }

    private void setWeatherGlyphIfChanged(ImageView view, String code, String cond, int sizePx) {
        Drawable current = view.getDrawable();
        if (current instanceof WeatherGlyphDrawable && ((WeatherGlyphDrawable) current).shows(code, cond, sizePx)) {
            return;
        }
        view.setImageDrawable(new WeatherGlyphDrawable(code, cond, sizePx));
    }

    private void applyDisconnectedPlaceholders(boolean unconfigured) {
        String sub = unconfigured ? "홈설정 → 패널 주소 설정 필요" : "홈설정에서 연결 상태를 확인해 주세요";
        if (livingSecondaryView != null) setIfChanged(livingSecondaryView, sub);
        if (bedroomSecondaryView != null) setIfChanged(bedroomSecondaryView, sub);
        if (weatherCondView != null) setIfChanged(weatherCondView, unconfigured ? "미설정" : "연결 확인");
        if (purifierPrimaryView != null) setIfChanged(purifierPrimaryView, "연결 확인 필요");
        if (purifierSecondaryView != null) setIfChanged(purifierSecondaryView, sub);
        if (washerPrimaryView != null) setIfChanged(washerPrimaryView, "연결 확인 필요");
        if (washerSecondaryView != null) setIfChanged(washerSecondaryView, sub);
        if (fanPrimaryView != null) setIfChanged(fanPrimaryView, "연결 확인 필요");
        if (fanSecondaryView != null) setIfChanged(fanSecondaryView, sub);
    }

    private void applySnapshotToViews(PanelApiClient.PanelSnapshot snap) {
        appliedBodyDigest = null;
        updateConnectionBadge(snap);
        if (snap == null) {
            if (activePanelConfig() == null && lastConnectedSnapshot == null) {
                applyDisconnectedPlaceholders(true);
            }
            return;
        }
        // Only a live response that ends up fully on screen may let the next identical poll skip this method.
        String digest = null;
        if (!snap.connected) {
            if (lastConnectedSnapshot == null) {
                applyDisconnectedPlaceholders(false);
                return;
            }
            snap = lastConnectedSnapshot;
        } else {
            lastConnectedSnapshot = snap;
            digest = snap.bodyDigest;
        }

        if (livingPrimaryView != null && snap.livingRoom != null) {
            PanelApiClient.RoomSnapshot r = snap.livingRoom;
            String tStr = r.temperature != null ? String.format(Locale.US, "%.1f°C", r.temperature) : "--.-°C";
            String hStr = r.humidity != null ? String.format(Locale.US, "습도 %d%%", Math.round(r.humidity)) : "습도 --%";
            setIfChanged(livingPrimaryView, tStr + "  ·  " + hStr);
            if (r.pm25 != null || r.pm10 != null) {
                String grade = PanelApiClient.dustConcernKorean(r.dustConcern);
                setIfChanged(livingSecondaryView, "미세먼지 " + (grade.isEmpty() ? "" : (grade + "  ·  "))
                        + "PM2.5 " + (r.pm25 != null ? r.pm25 : "-") + " / PM10 "
                        + (r.pm10 != null ? r.pm10 : "-"));
            } else {
                setIfChanged(livingSecondaryView, "");
            }
        }

        if (bedroomPrimaryView != null && snap.bedroom != null) {
            PanelApiClient.RoomSnapshot r = snap.bedroom;
            String tStr = r.temperature != null ? String.format(Locale.US, "%.1f°C", r.temperature) : "--.-°C";
            String hStr = r.humidity != null ? String.format(Locale.US, "습도 %d%%", Math.round(r.humidity)) : "습도 --%";
            setIfChanged(bedroomPrimaryView, tStr + "  ·  " + hStr);
            if (r.co2 != null) {
                boolean high = r.co2 >= 1000;
                setIfChanged(bedroomSecondaryView, "CO₂ " + r.co2 + " ppm" + (high ? "  ·  환기 권장" : "  ·  쾌적"));
                bedroomSecondaryView.setTextColor(high ? 0xFFFBBF24 : 0xFF9AA8BC);
            } else {
                setIfChanged(bedroomSecondaryView, "");
            }
        }

        if (weatherLocationView != null) {
            if (snap.weatherLocation != null) setIfChanged(weatherLocationView, snap.weatherLocation);
            if (snap.weatherTempC != null) {
                setIfChanged(weatherTempView, String.format(Locale.US, "%.1f°C", snap.weatherTempC));
            }
            setIfChanged(weatherCondView, snap.weatherCondition != null ? snap.weatherCondition : "");
            setWeatherGlyphIfChanged(weatherNowIconView, snap.weatherConditionCode, snap.weatherCondition, dp(28));

            for (int i = 0; i < 6; i++) {
                if (fcHourViews[i] == null) continue;
                if (i < snap.forecastHours.size()) {
                    PanelApiClient.ForecastHour fh = snap.forecastHours.get(i);
                    setIfChanged(fcHourViews[i], fh.hourLabel);
                    setIfChanged(fcTempViews[i], fh.tempRounded != null ? (fh.tempRounded + "°") : "--°");
                    setWeatherGlyphIfChanged(fcIconViews[i], fh.conditionCode, fh.condition, dp(23));
                    setIfChanged(fcCondViews[i], fh.condition);
                } else {
                    setIfChanged(fcHourViews[i], "");
                    setIfChanged(fcTempViews[i], "");
                    setIfChanged(fcCondViews[i], "");
                }
            }
        }

        if (purifierPrimaryView != null && snap.purifier != null) {
            PanelApiClient.PurifierSnapshot p = snap.purifier;
            boolean isOn = "on".equalsIgnoreCase(p.state);
            String stateKo = !p.available ? "연결 확인" : (isOn ? "켜짐" : "꺼짐");
            String modeKo = PanelApiClient.presetModeKorean(p.presetMode);
            if (modeKo.isEmpty()) modeKo = "자동";
            setIfChanged(purifierPrimaryView, isOn ? (stateKo + "  ·  운전모드: " + modeKo) : stateKo);
            if (purifierSpeedStepperBtn != null && !purifierSpeedStepperBtn.hasFocus()) {
                setIfChanged(purifierSpeedStepperBtn, "풍속 ▲▼: " + modeKo);
            } else if (purifierSpeedStepperBtn != null) {
                digest = null;
            }
            if (p.pm25 != null || p.pm10 != null) {
                String grade = PanelApiClient.dustConcernKorean(p.dustConcern);
                setIfChanged(purifierSecondaryView, "PM2.5 " + (p.pm25 != null ? p.pm25 : "-")
                        + "  ·  PM10 " + (p.pm10 != null ? p.pm10 : "-")
                        + (grade.isEmpty() ? "" : ("  (" + grade + ")")));
            } else {
                setIfChanged(purifierSecondaryView, "");
            }
        }

        if (washerPrimaryView != null && snap.washer != null) {
            PanelApiClient.WasherSnapshot w = snap.washer;
            setIfChanged(washerPrimaryView, PanelApiClient.formatWasherPowerLine(w));
            setIfChanged(washerSecondaryView, PanelApiClient.formatWasherRemainingLine(w));
            boolean running = w.remainingEndAt != null && !w.remainingEndAt.isEmpty();
            // The remaining time is counted against the clock, so an unchanged body must still refresh it.
            if (running) digest = null;
            washerSecondaryView.setTextColor(running ? 0xFF38BDF8 : 0xFFB5C4D8);
            if (w.completionAt != null && !w.completionAt.equals(lastNotifiedWasherCompletion)) {
                if (lastNotifiedWasherCompletion != null) {
                    Toast.makeText(this, "세탁이 완료되었어요!", Toast.LENGTH_LONG).show();
                }
                lastNotifiedWasherCompletion = w.completionAt;
            }
        }

        if (fanPrimaryView != null) {
            if (snap.fan != null) {
                PanelApiClient.FanSnapshot f = snap.fan;
                boolean isOn = "on".equalsIgnoreCase(f.state);
                String spd = PanelApiClient.fanSpeedLevelLabel(f.percentage);
                setIfChanged(fanPrimaryView, !f.available ? "연결 확인"
                        : (isOn ? ("켜짐  ·  " + spd) : "꺼짐"));
                if (Boolean.TRUE.equals(f.oscillating)) {
                    setIfChanged(fanSecondaryView, "회전: 켜짐");
                    fanSecondaryView.setTextColor(0xFF38BDF8);
                } else if (f.swingAngle != null && !f.swingAngle.isEmpty()) {
                    setIfChanged(fanSecondaryView, "회전 각도: " + f.swingAngle + "°");
                    fanSecondaryView.setTextColor(0xFFB5C4D8);
                } else {
                    setIfChanged(fanSecondaryView, isOn ? "회전: 정지" : "대기 중");
                    fanSecondaryView.setTextColor(0xFFB5C4D8);
                }
                if (fanSpeedStepperBtn != null && !fanSpeedStepperBtn.hasFocus()) {
                    setIfChanged(fanSpeedStepperBtn, "풍속 ▲▼: " + currentFanSpeedShort());
                } else if (fanSpeedStepperBtn != null) {
                    digest = null;
                }
            } else {
                setIfChanged(fanPrimaryView, "꺼짐");
                setIfChanged(fanSecondaryView, "대기 중");
            }
        }
        appliedBodyDigest = digest;
    }

    private void dispatchPanelAction(String label, boolean allowStandbyOnSuccess,
                                     Callable<PanelApiClient.ActionResult> actionTask) {
        final PanelApiClient.Config cfg = activePanelConfig();
        if (cfg == null) {
            configurePanel();
            return;
        }
        if (actionInFlight) {
            Toast.makeText(this, "이전 명령을 처리하고 있어요. 잠시만 기다려 주세요.", Toast.LENGTH_SHORT).show();
            return;
        }
        actionInFlight = true;
        // Callers may have written an optimistic state into the dashboard: apply the next poll in full.
        appliedBodyDigest = null;
        setVoicePrompt("⏳ " + label + " 전송 중…");
        ioPool.execute(() -> {
            PanelApiClient.ActionResult res;
            try {
                res = actionTask.call();
            } catch (Exception err) {
                res = new PanelApiClient.ActionResult(false, false,
                        err.getMessage() == null ? "명령 전송 중 오류가 발생했어요." : err.getMessage());
            }
            final PanelApiClient.ActionResult finalRes = res;
            handler.post(() -> {
                actionInFlight = false;
                setVoicePrompt(null);
                if (isFinishing() || isDestroyed()) return;
                if (finalRes.ok) {
                    Toast.makeText(this, label + " · " + finalRes.message, Toast.LENGTH_SHORT).show();
                    if (allowStandbyOnSuccess && finalRes.standby) {
                        showIdle();
                    } else {
                        consecutivePollFailures = 0;
                        unchangedPollCount = 0;
                        triggerPanelRefresh(false);
                    }
                } else {
                    if (!idle && !fullScreenPanel) {
                        applySnapshotToViews(latestSnapshot);
                    }
                    Toast.makeText(this, label + " 실패 · " + finalRes.message, Toast.LENGTH_SHORT).show();
                }
            });
        });
    }

    private void executeScene(String entityId, String label) {
        final PanelApiClient.Config cfg = activePanelConfig();
        if (cfg == null) { configurePanel(); return; }
        dispatchPanelAction(label, false, () -> {
            JSONObject body = new JSONObject().put("entityId", entityId);
            return panelApi.postActionResult(cfg, "/api/scenes/run", body);
        });
    }

    private void executeRoutine(String routineId, String label) {
        final PanelApiClient.Config cfg = activePanelConfig();
        if (cfg == null) { configurePanel(); return; }
        dispatchPanelAction(label, "sleep".equals(routineId), () -> {
            JSONObject body = new JSONObject().put("id", routineId);
            return panelApi.postActionResult(cfg, "/api/routines/run", body);
        });
    }

    private String currentPurifierModeLabel() {
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        if (snap != null && snap.purifier != null && snap.purifier.presetMode != null) {
            return PanelApiClient.presetModeKorean(snap.purifier.presetMode);
        }
        return "자동";
    }

    private void stepPurifierMode(int delta) {
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        List<String> order = (snap != null && snap.purifier != null && !snap.purifier.presetModes.isEmpty())
                ? snap.purifier.presetModes
                : Arrays.asList("quiet", "low", "medium", "high", "auto");
        String cur = (snap != null && snap.purifier != null && snap.purifier.presetMode != null)
                ? snap.purifier.presetMode : "auto";
        int idx = order.indexOf(cur);
        if (idx < 0) idx = 0;
        int nextIdx = (idx + delta + order.size()) % order.size();
        String nextMode = order.get(nextIdx);
        String nextKo = PanelApiClient.presetModeKorean(nextMode);
        if (purifierPrimaryView != null && !actionInFlight) {
            purifierPrimaryView.setText("켜짐  ·  운전모드: " + nextKo);
            appliedBodyDigest = null;
        }
        controlPurifier("set_preset_mode", nextMode);
    }

    private String currentFanSpeedShort() {
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        Integer pct = (snap != null && snap.fan != null) ? snap.fan.percentage : null;
        if (pct == null || pct <= 28) return "1단";
        if (pct <= 55) return "2단";
        if (pct <= 82) return "3단";
        return "4단";
    }

    private void toggleFanPower() {
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        boolean on = snap != null && snap.fan != null && "on".equalsIgnoreCase(snap.fan.state);
        controlFan(on ? "turn_off" : "turn_on");
    }

    private void stepFanSpeed(int delta) {
        final int[] steps = new int[]{25, 50, 75, 100};
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        int curPct = (snap != null && snap.fan != null && snap.fan.percentage != null) ? snap.fan.percentage : 25;
        int curStep = curPct <= 28 ? 0 : (curPct <= 55 ? 1 : (curPct <= 82 ? 2 : 3));
        int nextStep = Math.max(0, Math.min(steps.length - 1, curStep + delta));
        controlFan("speed:" + steps[nextStep]);
    }

    private void toggleFanOscillation() {
        controlFan("oscillate");
    }

    private void applyAirconTemperature(boolean bedroom, int degree) {
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        String roomLabel = bedroom ? "안방 에어컨 " : "거실 에어컨 ";
        String sceneId = snap != null ? snap.findAirconTempScene(bedroom, degree) : null;
        if (sceneId == null) {
            String fallbackId = "scene." + (bedroom ? "anbang" : "geosil") + "_eeokeon_" + degree + "do";
            if (snap != null && snap.connected) {
                Toast.makeText(this,
                        "Tuya/Home Assistant에 '" + roomLabel + degree + "도' 장면을 추가하면 바로 연동됩니다.",
                        Toast.LENGTH_LONG).show();
                return;
            }
            sceneId = fallbackId;
        }
        executeScene(sceneId, roomLabel + degree + "°C");
    }

    private void controlPurifier(String action, String presetMode) {
        if (action != null && action.startsWith("preset:")) {
            presetMode = action.substring("preset:".length());
            action = "set_preset_mode";
        }
        final String finalAction = action;
        final String finalPreset = presetMode;
        final PanelApiClient.Config cfg = activePanelConfig();
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        if (cfg == null) { configurePanel(); return; }
        String entityId = (snap != null && snap.purifier != null && !snap.purifier.entityId.isEmpty())
                ? snap.purifier.entityId : "fan.geosil_gonggiceongjeonggi";
        String label = "set_preset_mode".equals(finalAction)
                ? ("공기청정기 " + PanelApiClient.presetModeKorean(finalPreset))
                : ("turn_off".equals(finalAction) ? "공기청정기 끄기" : "공기청정기 켜기");
        dispatchPanelAction(label, false, () -> {
            JSONObject body = new JSONObject()
                    .put("entityId", entityId)
                    .put("action", finalAction);
            if (finalPreset != null) body.put("presetMode", finalPreset);
            return panelApi.postActionResult(cfg, "/api/control", body);
        });
    }

    private void controlFan(String action) {
        final PanelApiClient.Config cfg = activePanelConfig();
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        if (cfg == null) { configurePanel(); return; }
        String fanEntityId = (snap != null && snap.fan != null && !snap.fan.entityId.isEmpty())
                ? snap.fan.entityId : "fan.seonpunggi";

        if ("oscillate".equals(action)) {
            boolean currentlyOsc = snap != null && snap.fan != null && Boolean.TRUE.equals(snap.fan.oscillating);
            String sceneId = snap != null ? snap.findFanOscillateScene(!currentlyOsc) : null;
            if (sceneId != null) {
                executeScene(sceneId, "선풍기 회전");
                return;
            }
            if (snap != null && snap.fan != null && snap.fan.supportsOscillate) {
                dispatchPanelAction("선풍기 회전", false, () -> {
                    JSONObject body = new JSONObject()
                            .put("entityId", fanEntityId)
                            .put("action", "oscillate")
                            .put("oscillating", !currentlyOsc);
                    return panelApi.postActionResult(cfg, "/api/control", body);
                });
                return;
            }
            if (snap != null && snap.fan != null && snap.fan.swingEntityId != null
                    && !snap.fan.swingOptions.isEmpty()) {
                List<String> opts = snap.fan.swingOptions;
                int idx = snap.fan.swingAngle != null ? opts.indexOf(snap.fan.swingAngle) : -1;
                String nextOpt = opts.get((idx + 1) % opts.size());
                String swingEntity = snap.fan.swingEntityId;
                dispatchPanelAction("선풍기 회전 각도 " + nextOpt + "°", false, () -> {
                    JSONObject body = new JSONObject()
                            .put("entityId", swingEntity)
                            .put("action", "select_option")
                            .put("option", nextOpt);
                    return panelApi.postActionResult(cfg, "/api/control", body);
                });
                return;
            }
            Toast.makeText(this, "선풍기 전원을 켠 뒤 회전하거나 Tuya에 '선풍기 회전' 장면을 추가해 주세요.", Toast.LENGTH_SHORT).show();
            return;
        }

        if (action != null && action.startsWith("speed:")) {
            int pct = Integer.parseInt(action.substring("speed:".length()));
            if (fanPrimaryView != null && !actionInFlight) {
                fanPrimaryView.setText("켜짐  ·  " + PanelApiClient.fanSpeedLevelLabel(pct));
                appliedBodyDigest = null;
            }
            dispatchPanelAction("선풍기 풍속 " + pct + "%", false, () -> {
                JSONObject body = new JSONObject()
                        .put("entityId", fanEntityId)
                        .put("action", "set_percentage")
                        .put("percentage", pct);
                return panelApi.postActionResult(cfg, "/api/control", body);
            });
            return;
        }

        String label = "turn_off".equals(action) ? "선풍기 끄기" : "선풍기 켜기";
        dispatchPanelAction(label, false, () -> {
            JSONObject body = new JSONObject()
                    .put("entityId", fanEntityId)
                    .put("action", action);
            return panelApi.postActionResult(cfg, "/api/control", body);
        });
    }

    private void togglePurifierPower() {
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        boolean currentlyOn = snap != null && snap.purifier != null && "on".equalsIgnoreCase(snap.purifier.state);
        controlPurifier(currentlyOn ? "turn_off" : "turn_on", null);
    }

    private void choosePurifierMode() {
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        List<String> modes = (snap != null && snap.purifier != null && !snap.purifier.presetModes.isEmpty())
                ? snap.purifier.presetModes : Arrays.asList("auto", "low", "medium", "high", "quiet");
        String[] labels = new String[modes.size()];
        for (int i = 0; i < modes.size(); i++) {
            labels[i] = PanelApiClient.presetModeKorean(modes.get(i));
        }
        showHomeDialog(new AlertDialog.Builder(this)
                .setTitle("공기청정기 운전 모드")
                .setItems(labels, (d, which) -> controlPurifier("set_preset_mode", modes.get(which)))
                .setNegativeButton("취소", null)
                .create());
    }

    private void showFullScreenErrorOverlay(String baseOrigin) {
        fullScreenLoadFailed = true;
        if (fullScreenLoadingOverlay != null) fullScreenLoadingOverlay.setVisibility(View.GONE);
        if (web != null) web.setVisibility(View.INVISIBLE);
        if (fullScreenErrorOverlay != null) {
            fullScreenErrorOverlay.setVisibility(View.VISIBLE);
            View retry = fullScreenErrorOverlay.findViewWithTag("retry_btn");
            if (retry != null) retry.requestFocus();
        }
    }

    private void retryFullScreenPanel() {
        fullScreenLoadFailed = false;
        if (fullScreenErrorOverlay != null) fullScreenErrorOverlay.setVisibility(View.GONE);
        if (fullScreenLoadingOverlay != null) fullScreenLoadingOverlay.setVisibility(View.VISIBLE);
        if (web != null) {
            web.setVisibility(View.VISIBLE);
            web.reload();
        } else {
            openFullScreenPanel();
        }
    }

    private WebView createPanelWebView(String baseOrigin) {
        WebView view = new WebView(this);
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setMediaPlaybackRequiresUserGesture(true);
        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        cm.setAcceptThirdPartyCookies(view, false);
        view.setBackgroundColor(0xFF0C0F16);
        view.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, String url) {
                return PanelUrlPolicy.normalize(url) == null;
            }

            @Override
            public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest request) {
                if (PanelUrlPolicy.normalize(request.getUrl().toString()) != null) {
                    return null;
                }
                return new WebResourceResponse("text/plain", "UTF-8", 403, "Blocked", null,
                        new ByteArrayInputStream(new byte[0]));
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (v != web) return;
                if (fullScreenLoadingOverlay != null) fullScreenLoadingOverlay.setVisibility(View.GONE);
                if (!fullScreenLoadFailed) v.setVisibility(View.VISIBLE);
            }

            @Override
            public void onReceivedSslError(WebView v, SslErrorHandler handler, SslError error) {
                handler.cancel();
                if (v == web) showFullScreenErrorOverlay(baseOrigin);
            }

            @Override
            public void onReceivedError(WebView v, int code, String description, String failingUrl) {
                if (v == web && (failingUrl == null || failingUrl.startsWith(baseOrigin))) {
                    showFullScreenErrorOverlay(baseOrigin);
                }
            }
        });
        return view;
    }

    private void refreshPanel() {
        if (fullScreenPanel && web != null) {
            retryFullScreenPanel();
            Toast.makeText(this, "웹 대시보드를 새로고침했어요.", Toast.LENGTH_SHORT).show();
        } else {
            triggerPanelRefresh(true);
        }
    }

    private void openFullScreenPanel() {
        final PanelApiClient.Config cfg = activePanelConfig();
        if (cfg == null) {
            configurePanel();
            return;
        }
        handler.removeCallbacks(pollPanelRunnable);
        destroyWeb();
        idle = false;
        fullScreenPanel = true;
        fullScreenLoadFailed = false;
        homeMediaRow = null;
        getWindow().setFormat(PixelFormat.RGBA_8888);

        LinearLayout full = new LinearLayout(this);
        full.setOrientation(LinearLayout.VERTICAL);
        full.setBackgroundColor(Color.BLACK);
        full.setPadding(dp(10), dp(6), dp(10), dp(6));

        LinearLayout top = new LinearLayout(this);
        top.setOrientation(LinearLayout.HORIZONTAL);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.setPadding(0, 0, 0, dp(4));
        Button backHome = compactActionButton("← 홈으로", this::showHome);
        top.addView(backHome);
        top.addView(compactActionButton("새로고침", this::retryFullScreenPanel));
        full.addView(top);

        FrameLayout holder = new FrameLayout(this);
        try {
            web = createPanelWebView(cfg.origin);
        } catch (RuntimeException error) {
            showHome();
            message("WebView가 준비되지 않았어요.");
            return;
        }
        holder.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        LinearLayout loadingBox = new LinearLayout(this);
        loadingBox.setOrientation(LinearLayout.VERTICAL);
        loadingBox.setGravity(Gravity.CENTER);
        loadingBox.setBackgroundColor(0xE607090E);
        ProgressBar spinner = new ProgressBar(this);
        spinner.setIndeterminate(true);
        loadingBox.addView(spinner, new LinearLayout.LayoutParams(dp(36), dp(36)));
        TextView loadingLabel = new TextView(this);
        loadingLabel.setText("웹 대시보드 불러오는 중…");
        loadingLabel.setTextColor(0xFFE2E8F0);
        loadingLabel.setTextSize(15f);
        loadingLabel.setTypeface(Typeface.DEFAULT_BOLD);
        loadingLabel.setPadding(0, dp(10), 0, 0);
        loadingBox.addView(loadingLabel);
        fullScreenLoadingOverlay = loadingBox;
        holder.addView(loadingBox, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        LinearLayout errorBox = new LinearLayout(this);
        errorBox.setOrientation(LinearLayout.VERTICAL);
        errorBox.setGravity(Gravity.CENTER);
        errorBox.setBackgroundColor(0xFF07090E);
        errorBox.setVisibility(View.GONE);
        TextView errTitle = new TextView(this);
        errTitle.setText("웹 대시보드에 연결하지 못했어요");
        errTitle.setTextColor(Color.WHITE);
        errTitle.setTextSize(20f);
        errTitle.setTypeface(Typeface.DEFAULT_BOLD);
        errorBox.addView(errTitle);
        TextView errSub = new TextView(this);
        errSub.setText("홈패널 서버(" + cfg.origin + ") 동작 여부를 확인한 뒤 다시 시도해 주세요.");
        errSub.setTextColor(0xFF94A3B8);
        errSub.setTextSize(14f);
        errSub.setPadding(0, dp(8), 0, dp(16));
        errorBox.addView(errSub);
        LinearLayout errBtns = new LinearLayout(this);
        errBtns.setOrientation(LinearLayout.HORIZONTAL);
        Button retryBtn = compactActionButton("다시 시도", this::retryFullScreenPanel);
        retryBtn.setTag("retry_btn");
        errBtns.addView(retryBtn);
        errBtns.addView(compactActionButton("패널 주소 설정", this::configurePanel));
        errBtns.addView(compactActionButton("← 홈으로", this::showHome));
        errorBox.addView(errBtns);
        fullScreenErrorOverlay = errorBox;
        holder.addView(errorBox, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        full.addView(holder, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        setContentView(full);
        backHome.requestFocus();

        ioPool.execute(() -> {
            String setCookie = panelApi.ensureWebViewSetCookie(cfg);
            handler.post(() -> {
                if (!fullScreenPanel || web == null || isDestroyed()) return;
                if (setCookie != null) {
                    CookieManager cm = CookieManager.getInstance();
                    cm.setCookie(cfg.origin, setCookie, accepted -> {
                        cm.flush();
                        if (web != null && fullScreenPanel) web.loadUrl(cfg.origin + "/");
                    });
                } else {
                    web.loadUrl(cfg.origin + "/");
                }
            });
        });
    }

    private void openHomeSettingsMenu() {
        final String[] items = new String[]{
                "패널 주소 설정",
                "연결 상태 확인",
                "실시간 데이터 새로고침",
                "웹 대시보드 전체화면"
        };
        showHomeDialog(new AlertDialog.Builder(this)
                .setTitle("홈설정")
                .setItems(items, (dialog, which) -> {
                    if (which == 0) configurePanel();
                    else if (which == 1) showConnectionStatusDialog();
                    else if (which == 2) refreshPanel();
                    else if (which == 3) openFullScreenPanel();
                })
                .setNegativeButton("닫기", null)
                .create());
    }

    private List<Intent> nativeAppLaunchIntents(int index) {
        List<Intent> result = new ArrayList<>();
        if (index == GenieCommandPolicy.COUPANG_TILE && !hasOfficialCoupangPackage()) return result;
        PackageManager pm = getPackageManager();
        for (String pkg : GenieCommandPolicy.TILE_PACKAGES[index]) {
            Intent tv = pm.getLeanbackLaunchIntentForPackage(pkg);
            if (tv != null) result.add(tv);
            Intent standard = pm.getLaunchIntentForPackage(pkg);
            if (standard != null && (tv == null || !standard.filterEquals(tv))) result.add(standard);
        }
        return result;
    }

    private void launchTile(int index) {
        if (throttleUiLaunch()) return;
        if (index < 0 || index >= GenieCommandPolicy.TILE_LABELS.length) return;
        int position = 0;
        while (position < MEDIA_TILES.length && MEDIA_TILES[position] != index) position++;
        if (position == MEDIA_TILES.length) {
            Toast.makeText(this, "이 TV에서 제공하지 않는 앱입니다.", Toast.LENGTH_SHORT).show();
            return;
        }
        lastMediaTile = position;
        if (openStockBrowserTile(index)) return;
        if (index == GenieCommandPolicy.COUPANG_TILE) {
            openCoupangPlay();
            return;
        }
        for (Intent target : nativeAppLaunchIntents(index)) {
            if (tryOpenIntent(target)) return;
        }
        openTileWebsite(index);
    }

    private boolean hasOfficialCoupangPackage() {
        // SHA-256 published by play.coupang.com in Android Digital Asset Links.
        byte[] fingerprint = android.util.Base64.decode(
                "aMPBL28XOTy3ZCTGL0gFD25k8Myu+ZJ9RYudOyPmz34=", android.util.Base64.DEFAULT);
        return matchesSigningCertificate(GenieCommandPolicy.COUPANG_PACKAGE, fingerprint);
    }

    private void openCoupangPlay() {
        Intent mobile = null;
        PackageManager pm = getPackageManager();
        if (hasOfficialCoupangPackage()) {
            Intent tv = pm.getLeanbackLaunchIntentForPackage(GenieCommandPolicy.COUPANG_PACKAGE);
            if (tv != null && tryOpenIntent(tv)) return;
            Intent standard = pm.getLaunchIntentForPackage(GenieCommandPolicy.COUPANG_PACKAGE);
            if (standard != null && (tv == null || !tv.filterEquals(standard))) mobile = standard;
        }
        if (mobile == null && pm.getLaunchIntentForPackage("com.android.vending") == null
                && pm.getLeanbackLaunchIntentForPackage("com.android.vending") == null) {
            openTileWebsite(GenieCommandPolicy.COUPANG_TILE);
            return;
        }
        final Intent mobileLauncher = mobile;
        GenieCommandPolicy.CoupangRoute[] routes = GenieCommandPolicy.coupangFallbackRoutes(mobile != null);
        String[] labels = new String[routes.length];
        for (int i = 0; i < routes.length; i++) labels[i] = routes[i].label;
        AlertDialog choices = new AlertDialog.Builder(this)
                .setTitle("쿠팡플레이 열기")
                .setItems(labels, (dialog, which) -> {
                    if (routes[which] == GenieCommandPolicy.CoupangRoute.PLAY_STORE) {
                        String url = GenieCommandPolicy.COUPANG_PLAY_STORE_URL;
                        Intent store = new Intent(Intent.ACTION_VIEW, Uri.parse(url)).setPackage("com.android.vending");
                        if (!tryOpenIntent(store)) openWebFallback(url, false, false);
                        return;
                    }
                    if (routes[which] == GenieCommandPolicy.CoupangRoute.MOBILE && hasOfficialCoupangPackage()
                            && tryOpenIntent(mobileLauncher)) return;
                    openTileWebsite(GenieCommandPolicy.COUPANG_TILE);
                })
                .setNegativeButton("취소", null)
                .create();
        choices.setOnShowListener(dialog -> {
            choices.getListView().requestFocus();
            choices.getListView().setSelection(0);
        });
        showHomeDialog(choices);
    }

    private void openTileWebsite(int index) {
        openWebFallback(
                GenieCommandPolicy.TILE_FALLBACK_URLS[index],
                GenieCommandPolicy.TILE_DESKTOP_MODE[index],
                GenieCommandPolicy.TILE_IMMERSIVE_WEB[index]);
    }

    private void openWebFallback(String url, boolean desktopMode, boolean immersiveApp) {
        Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
        intent.addCategory(Intent.CATEGORY_BROWSABLE);
        intent.putExtra("desktop_mode", desktopMode);
        intent.putExtra("immersive_app", immersiveApp);
        intent.putExtra("cursor_mode", true);
        intent.setPackage("org.ct1105.homebrowser.tv");
        if (tryOpenIntent(intent)) return;
        intent.setPackage(null);
        openIntent(intent);
    }

    private void openWebSearch(String query) {
        String encoded = Uri.encode(query);
        openWebFallback("https://www.google.com/search?q=" + encoded, false, false);
    }

    private static final class AppEntry implements Comparable<AppEntry> {
        final String label;
        final String packageName;
        final ComponentName component;
        final Drawable icon;

        AppEntry(String label, String packageName, ComponentName component, Drawable icon) {
            this.label = label;
            this.packageName = packageName;
            this.component = component;
            this.icon = icon;
        }

        @Override
        public int compareTo(AppEntry o) {
            return this.label.compareToIgnoreCase(o.label);
        }
    }

    private List<AppEntry> queryDrawerApps() {
        PackageManager pm = getPackageManager();
        Map<String, AppEntry> found = new LinkedHashMap<>();
        String selfPkg = getPackageName();
        for (String category : new String[]{Intent.CATEGORY_LEANBACK_LAUNCHER, Intent.CATEGORY_LAUNCHER}) {
            Intent q = new Intent(Intent.ACTION_MAIN);
            q.addCategory(category);
            List<ResolveInfo> list = pm.queryIntentActivities(q, 0);
            if (list == null) continue;
            for (ResolveInfo ri : list) {
                if (ri == null || ri.activityInfo == null) continue;
                String pkg = ri.activityInfo.packageName;
                if (selfPkg.equals(pkg) || found.containsKey(pkg)) continue;
                if ("org.lineageos.setupwizard".equals(pkg) || "org.lineageos.catapult".equals(pkg)) continue;
                String label = pkg;
                Drawable icon = null;
                try {
                    CharSequence rawLabel = ri.loadLabel(pm);
                    if (!TextUtils.isEmpty(rawLabel)) label = rawLabel.toString().trim();
                    icon = ri.loadIcon(pm);
                } catch (android.content.res.Resources.NotFoundException | SecurityException ignored) {
                    // A package can be removed or replaced between the query and the resource load.
                }
                ComponentName comp = new ComponentName(pkg, ri.activityInfo.name);
                found.put(pkg, new AppEntry(label, pkg, comp, icon));
            }
        }
        List<AppEntry> apps = new ArrayList<>(found.values());
        Collections.sort(apps);
        return apps;
    }

    private void openAppDrawer() {
        // App Drawer removed per user preference: all curated apps live directly on the Home media row.
    }

    private void drawerNotice(ScrollView scroll, String message) {
        TextView notice = new TextView(this);
        notice.setText(message);
        notice.setTextColor(Color.WHITE);
        notice.setPadding(dp(20), dp(12), dp(20), dp(12));
        notice.setFocusable(true);
        scroll.removeAllViews();
        scroll.addView(notice);
    }

    private void invalidateDrawerApps() {
        ++drawerRevision;
        cachedDrawerApps = null;
        if (resumed && drawerDialog != null && drawerDialog.isShowing()) loadDrawerApps();
    }

    private void scheduleDrawerPrefetch() {
        // App Drawer removed: do not scan or cache launcher icons in the background.
    }

    private void loadDrawerApps() {
        if (drawerLoadPending) return;
        drawerLoadPending = true;
        final int revision = drawerRevision;
        // Before user 0 is unlocked the package manager lists only direct-boot-aware apps, and unlocking sends
        // no package broadcast: show such a list but do not keep it.
        final boolean keep = userUnlocked();
        ioPool.execute(() -> {
            List<AppEntry> result = null;
            try {
                result = queryDrawerApps();
            } catch (RuntimeException ex) {
                android.util.Log.w("HomePanelTV", "Cannot query launcher activities", ex);
            }
            final List<AppEntry> apps = result;
            handler.post(() -> {
                drawerLoadPending = false;
                if (isFinishing() || isDestroyed()) return;
                boolean showing = drawerDialog != null && drawerDialog.isShowing();
                if (revision != drawerRevision) {
                    if (resumed && showing) loadDrawerApps();
                    return;
                }
                cachedDrawerApps = keep ? apps : null;
                // Fill an open drawer even while paused: onResume reloads it only when nothing was kept.
                if (showing) showDrawerApps(apps);
            });
        });
    }

    private void showDrawerApps(List<AppEntry> apps) {
        AlertDialog dialog = drawerDialog;
        ScrollView scroll = drawerContent;
        View previous = scroll.findFocus();
        String selected = previous != null && previous.getTag() instanceof String ? (String) previous.getTag() : null;
        boolean keepCloseFocus = dialog.getButton(AlertDialog.BUTTON_NEGATIVE).hasFocus() && scroll.getChildCount() != 0;
        if (apps == null || apps.isEmpty()) {
            drawerNotice(scroll, apps == null ? "앱 목록을 불러오지 못했습니다. 닫고 다시 시도해 주세요." : "표시할 앱이 없습니다.");
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).requestFocus();
            return;
        }
        dialog.setTitle("설치된 앱 (" + apps.size() + ")");
        LinearLayout grid = new LinearLayout(this);
        grid.setOrientation(LinearLayout.VERTICAL);
        grid.setPadding(dp(12), dp(8), dp(12), dp(8));

        View selectedBtn = null;
        int cols = 4;
        View firstBtn = null;
        for (int i = 0; i < apps.size(); i += cols) {
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            for (int c = 0; c < cols; c++) {
                int idx = i + c;
                if (idx < apps.size()) {
                    AppEntry entry = apps.get(idx);
                    LinearLayout item = new LinearLayout(this);
                    item.setId(View.generateViewId());
                    item.setOrientation(LinearLayout.HORIZONTAL);
                    item.setGravity(Gravity.CENTER_VERTICAL);
                    item.setFocusable(true);
                    item.setClickable(true);
                    item.setPadding(dp(10), dp(8), dp(10), dp(8));
                    item.setBackground(focusableSurface(0xFF161C29, 0xFF2D3C59, 0xFF2A354B, 10));

                    ImageView iv = new ImageView(this);
                    int sz = dp(32);
                    iv.setScaleType(ImageView.ScaleType.FIT_CENTER);
                    if (entry.icon != null) {
                        Drawable.ConstantState iconState = entry.icon.getConstantState();
                        iv.setImageDrawable(iconState == null ? entry.icon : iconState.newDrawable(getResources()));
                    } else {
                        iv.setImageResource(android.R.drawable.sym_def_app_icon);
                    }
                    LinearLayout.LayoutParams ivLp = new LinearLayout.LayoutParams(sz, sz);
                    ivLp.setMarginEnd(dp(9));
                    item.addView(iv, ivLp);

                    TextView tv = new TextView(this);
                    tv.setText(entry.label);
                    tv.setTextColor(Color.WHITE);
                    tv.setTextSize(14f);
                    tv.setTypeface(Typeface.DEFAULT_BOLD);
                    tv.setSingleLine(true);
                    tv.setEllipsize(TextUtils.TruncateAt.END);
                    item.addView(tv, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

                    bindEnterClick(item, () -> {
                        dialog.dismiss();
                        Intent launch = new Intent(Intent.ACTION_MAIN);
                        launch.setComponent(entry.component);
                        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
                        openIntent(launch);
                    });

                    LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(52), 1f);
                    lp.setMargins(dp(4), dp(4), dp(4), dp(4));
                    item.setLayoutParams(lp);
                    row.addView(item);
                    item.setTag(entry.packageName);
                    if (entry.packageName.equals(selected)) selectedBtn = item;
                    if (firstBtn == null) firstBtn = item;
                } else {
                    View empty = new View(this);
                    LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(52), 1f);
                    lp.setMargins(dp(4), dp(4), dp(4), dp(4));
                    empty.setLayoutParams(lp);
                    row.addView(empty);
                }
            }
            grid.addView(row, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        }
        scroll.removeAllViews();
        scroll.addView(grid);
        if (!keepCloseFocus) (selectedBtn == null ? firstBtn : selectedBtn).requestFocus();
    }

    private void openIntent(Intent intent) {
        if (!tryOpenIntent(intent)) message("이 기능을 실행할 앱을 찾지 못했어요.");
    }

    private boolean tryOpenIntent(Intent intent) {
        try {
            setVoicePrompt(null);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
            Bundle noAnim = ActivityOptions.makeCustomAnimation(this, 0, 0).toBundle();
            startActivity(intent, noAnim);
            return true;
        } catch (android.content.ActivityNotFoundException | SecurityException error) {
            return false;
        }
    }

    private void setVoicePrompt(String promptText) {
        if (voiceOverlayPill == null) return;
        if (promptText == null || promptText.isEmpty()) {
            voiceOverlayPill.setText("");
            voiceOverlayPill.setVisibility(View.INVISIBLE);
        } else {
            voiceOverlayPill.setText(promptText);
            voiceOverlayPill.setVisibility(View.VISIBLE);
        }
    }

    private void showConnectionStatusDialog() {
        int nativeCount = 0;
        StringBuilder names = new StringBuilder();
        for (int i = 0; i < MEDIA_TILES.length; i++) {
            int tile = MEDIA_TILES[i];
            if (!nativeAppLaunchIntents(tile).isEmpty()) nativeCount++;
            if (i > 0) names.append(" · ");
            names.append(mediaLabel(tile));
        }
        PanelApiClient.Config cfg = activePanelConfig();
        PanelApiClient.PanelSnapshot snap = latestSnapshot;

        String report = "• 설치된 미디어 앱: " + nativeCount + "/" + MEDIA_TILES.length
                + " (" + names + ")\n"
                + "• 홈패널 주소: " + (cfg != null ? cfg.origin : "미설정")
                + (snap != null && snap.connected ? " (연결됨)" : " (확인 필요)");
        showHomeDialog(new AlertDialog.Builder(this)
                .setTitle("연결 상태 확인")
                .setMessage(report)
                .setPositiveButton("확인", null)
                .setNeutralButton("패널 주소 설정", (d, w) -> configurePanel())
                .create());
    }

    private void configurePanel() {
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(20), dp(12), dp(20), dp(6));

        PanelApiClient.Config active = activePanelConfig();

        TextView addrLabel = new TextView(this);
        addrLabel.setText("홈패널 서버 주소 (비우고 저장 시 기기 기본값 사용)");
        addrLabel.setTextColor(0xFFCBD5E1);
        addrLabel.setTextSize(13f);
        addrLabel.setTypeface(Typeface.DEFAULT_BOLD);
        addrLabel.setPadding(0, 0, 0, dp(4));
        form.addView(addrLabel);

        EditText address = new EditText(this);
        address.setSingleLine(true);
        address.setTextColor(Color.WHITE);
        address.setHintTextColor(0xFF64748B);
        address.setFilters(new InputFilter[]{new InputFilter.LengthFilter(256)});
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        address.setImeOptions(EditorInfo.IME_ACTION_NEXT);
        address.setPadding(dp(12), dp(9), dp(12), dp(9));
        address.setBackground(focusableSurface(0xFF0B0F17, 0xFF162033, 0xFF2D3B55, 8));
        address.setHint("예: http://192.168.x.x:4181 또는 https://패널주소");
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
        tokenInput.setSingleLine(true);
        tokenInput.setTextColor(Color.WHITE);
        tokenInput.setHintTextColor(0xFF64748B);
        tokenInput.setFilters(new InputFilter[]{new InputFilter.LengthFilter(256)});
        tokenInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        tokenInput.setTypeface(Typeface.SANS_SERIF);
        tokenInput.setImeOptions(EditorInfo.IME_ACTION_DONE);
        tokenInput.setPadding(dp(12), dp(9), dp(12), dp(9));
        tokenInput.setBackground(focusableSurface(0xFF0B0F17, 0xFF162033, 0xFF2D3B55, 8));
        tokenInput.setHint("16~256자 토큰 (일반 사용 시 비워 둠)");
        tokenInput.setText(panelPrefs().getString("panel_token", ""));
        form.addView(tokenInput);

        TextView errorHint = new TextView(this);
        errorHint.setTextColor(0xFFFCA5A5);
        errorHint.setTextSize(13.5f);
        errorHint.setTypeface(Typeface.DEFAULT_BOLD);
        errorHint.setPadding(0, dp(8), 0, 0);
        errorHint.setVisibility(View.GONE);
        form.addView(errorHint);

        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle("패널 주소 설정")
                .setView(form)
                .setNegativeButton("취소", null)
                .setNeutralButton("기본 설정 복원", (d, w) -> {
                    panelPrefs().edit()
                            .remove("panel_url")
                            .remove("panel_token")
                            .apply();
                    latestSnapshot = null;
                    lastConnectedSnapshot = null;
                    // Values of the previous panel must not survive on a kept home screen.
                    discardHomeRoot();
                    Toast.makeText(this, "기본 홈패널 설정으로 복원했어요.", Toast.LENGTH_SHORT).show();
                    showHome();
                })
                .setPositiveButton("저장", null)
                .create();
        dialog.setOnShowListener(v -> {
            Runnable saveAction = () -> {
                String raw = address.getText().toString().trim();
                String tok = tokenInput.getText().toString().trim();
                if (raw.isEmpty()) {
                    panelPrefs().edit()
                            .remove("panel_url")
                            .remove("panel_token")
                            .apply();
                    latestSnapshot = null;
                    lastConnectedSnapshot = null;
                    discardHomeRoot();
                    dialog.dismiss();
                    Toast.makeText(this, "기본 홈패널 설정을 적용했어요.", Toast.LENGTH_SHORT).show();
                    showHome();
                    return;
                }
                String normalized = PanelUrlPolicy.normalizeUserInput(raw);
                if (normalized == null) {
                    errorHint.setText("사설 IPv4 주소(예: 192.168.x.x:4181) 또는 HTTPS 도메인을 입력해 주세요.");
                    errorHint.setVisibility(View.VISIBLE);
                    return;
                }
                if (!PanelUrlPolicy.isValidOptionalDeviceToken(tok)) {
                    errorHint.setText("기기 토큰은 비워 두거나 공백 없는 16~256자 영문·숫자 형식이어야 합니다.");
                    errorHint.setVisibility(View.VISIBLE);
                    return;
                }
                SharedPreferences.Editor ed = panelPrefs().edit()
                        .putString("panel_url", PanelApiClient.stripTrailingSlash(normalized));
                if (tok.isEmpty()) ed.remove("panel_token");
                else ed.putString("panel_token", tok);
                ed.apply();
                latestSnapshot = null;
                lastConnectedSnapshot = null;
                discardHomeRoot();
                dialog.dismiss();
                Toast.makeText(this, "패널 주소를 저장했어요.", Toast.LENGTH_SHORT).show();
                showHome();
            };
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(w -> saveAction.run());
            tokenInput.setOnEditorActionListener((tv, actionId, ev) -> {
                if (actionId == EditorInfo.IME_ACTION_DONE) {
                    saveAction.run();
                    return true;
                }
                return false;
            });
        });
        showHomeDialog(dialog);
    }

    private void showIdle() {
        dismissHomeDialog();
        handler.removeCallbacks(pollPanelRunnable);
        destroyWeb();
        idle = true;
        fullScreenPanel = false;
        homeMediaRow = null;
        applyIdlePowerProfile(true);
        getWindow().setFormat(PixelFormat.RGB_565);

        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(Color.BLACK);
        box.setFocusable(true);
        box.setClickable(true);
        box.setOnClickListener(v -> returnFromIdle());

        TextClock clock = new TextClock(this);
        clock.setFormat24Hour("HH:mm");
        clock.setFormat12Hour("HH:mm");
        clock.setTextSize(78f);
        clock.setTypeface(Typeface.DEFAULT_BOLD);
        clock.setTextColor(0xFFE2E8F0);
        clock.setGravity(Gravity.CENTER);
        clock.setFocusable(false);
        box.addView(clock);

        TextClock dateLine = new TextClock(this);
        dateLine.setFormat24Hour("M월 d일 EEEE");
        dateLine.setFormat12Hour("M월 d일 EEEE");
        dateLine.setTextSize(20f);
        dateLine.setTextColor(0xFF94A3B8);
        dateLine.setGravity(Gravity.CENTER);
        dateLine.setPadding(0, dp(4), 0, dp(18));
        dateLine.setFocusable(false);
        box.addView(dateLine);

        TextView wakeHint = new TextView(this);
        wakeHint.setText("리모컨의 아무 버튼이나 누르면 홈 화면으로 돌아갑니다");
        wakeHint.setTextSize(13.5f);
        wakeHint.setTextColor(0xFF475569);
        wakeHint.setGravity(Gravity.CENTER);
        box.addView(wakeHint);

        setContentView(box);
        box.requestFocus();
    }

    private void adjustStreamVolumeWithFeedback(int direction) {
        AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        if (am == null) return;
        am.adjustStreamVolume(AudioManager.STREAM_MUSIC, direction, AudioManager.FLAG_SHOW_UI);
        int cur = am.getStreamVolume(AudioManager.STREAM_MUSIC);
        int max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
        persistMediaVolume();
        Toast.makeText(this, "음량 " + cur + " / " + max, Toast.LENGTH_SHORT).show();
    }

    private void persistMediaVolume() {
        if (getApplication() instanceof VolumePersistence) {
            ((VolumePersistence) getApplication()).persistCurrentIfNonZero();
        }
    }

    private void message(String text) {
        showHomeDialog(new AlertDialog.Builder(this).setMessage(text).setPositiveButton("확인", null).create());
    }

    private void destroyWeb() {
        fullScreenLoadingOverlay = null;
        fullScreenErrorOverlay = null;
        fullScreenLoadFailed = false;
        if (web != null) {
            if (web.getParent() instanceof ViewGroup) {
                ((ViewGroup) web.getParent()).removeView(web);
            }
            web.stopLoading();
            web.destroy();
            web = null;
        }
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (event.getAction() == KeyEvent.ACTION_DOWN && idle) {
            idleWakeKeyDownTime = event.getDownTime();
            returnFromIdle();
            return true;
        }
        if (event.getDownTime() == idleWakeKeyDownTime) {
            if (event.getAction() == KeyEvent.ACTION_UP) idleWakeKeyDownTime = -1;
            return true;
        }
        return super.dispatchKeyEvent(event);
    }

    @Override
    public boolean onKeyDown(int code, KeyEvent event) {
        if (code == KeyEvent.KEYCODE_9 || code == KeyEvent.KEYCODE_NUMPAD_9) {
            long now = SystemClock.elapsedRealtime();
            nineCount = (now - lastNineAtMs <= 3000L) ? (nineCount + 1) : 1;
            lastNineAtMs = now;
            if (nineCount >= 4) {
                nineCount = 0;
                showHome();
                Toast.makeText(this, "홈으로 복귀했어요.", Toast.LENGTH_SHORT).show();
                return true;
            }
        } else {
            nineCount = 0;
        }

        if (code == KeyEvent.KEYCODE_TV) {
            if (event.getRepeatCount() == 0) returnToHome();
            return true;
        }

        if (code == KeyEvent.KEYCODE_BACK) {
            if (fullScreenPanel) {
                showHome();
                return true;
            }
            if (web != null && web.hasFocus() && web.canGoBack()) {
                web.goBack();
                return true;
            }
        }

        // Remote menu / settings / guide keys
        if (code == KeyEvent.KEYCODE_MENU
                || code == KeyEvent.KEYCODE_F6
                || code == KeyEvent.KEYCODE_POUND) {
            if (event.getRepeatCount() == 0) openHomeSettingsMenu();
            return true;
        }
        if (code == KeyEvent.KEYCODE_GUIDE) {
            if (event.getRepeatCount() == 0) triggerPanelRefresh(true);
            return true;
        }
        if (code == KeyEvent.KEYCODE_F8 || code == KeyEvent.KEYCODE_0) {
            if (event.getRepeatCount() == 0 && !fullScreenPanel) showIdle();
            return true;
        }

        // Remote numeric shortcuts 1..3 -> media tiles (유튜브, 라프텔, 유튜브 뮤직) on home screen
        if (!fullScreenPanel && event.getRepeatCount() == 0) {
            if (code >= KeyEvent.KEYCODE_1 && code < KeyEvent.KEYCODE_1 + MEDIA_TILES.length) {
                launchTile(MEDIA_TILES[code - KeyEvent.KEYCODE_1]);
                return true;
            }
            if (code == KeyEvent.KEYCODE_PROG_RED || code == KeyEvent.KEYCODE_F3) {
                launchTile(0);
                return true;
            }
            if (code == KeyEvent.KEYCODE_PROG_YELLOW || code == KeyEvent.KEYCODE_F11) {
                launchTile(2);
                return true;
            }
            if (code == KeyEvent.KEYCODE_MUSIC) {
                launchTile(4);
                return true;
            }
        }

        // Explicit volume feedback for KT remote volume/mute keys
        if (code == KeyEvent.KEYCODE_VOLUME_UP) {
            adjustStreamVolumeWithFeedback(AudioManager.ADJUST_RAISE);
            return true;
        }
        if (code == KeyEvent.KEYCODE_VOLUME_DOWN) {
            adjustStreamVolumeWithFeedback(AudioManager.ADJUST_LOWER);
            return true;
        }
        if (code == KeyEvent.KEYCODE_VOLUME_MUTE) {
            return handleMuteKey(event.getRepeatCount()) || super.onKeyDown(code, event);
        }

        return super.onKeyDown(code, event);
    }

    @Override
    protected void onResume() {
        super.onResume();
        foreground = this;
        resumed = true;
        applyIdlePowerProfile(idle);
        if (cachedDrawerApps == null && drawerDialog != null && drawerDialog.isShowing()) loadDrawerApps();
        if (web != null) web.onResume();
        startPanelPolling();
        if (!idle && !fullScreenPanel) scheduleDrawerPrefetch();
    }

    @Override
    protected void onPause() {
        if (foreground == this) foreground = null;
        resumed = false;
        recordIdlePowerState(false);
        handler.removeCallbacks(pollPanelRunnable);
        handler.removeCallbacks(prefetchDrawerRunnable);
        setVoicePrompt(null);
        persistMediaVolume();
        if (web != null) web.onPause();
        super.onPause();
    }

    @Override
    protected void onStop() {
        handler.removeCallbacks(pollPanelRunnable);
        handler.removeCallbacks(prefetchDrawerRunnable);
        if (drawerDialog == null || !drawerDialog.isShowing()) {
            cachedDrawerApps = null;
        }
        if (!fullScreenPanel) {
            destroyWeb();
        }
        super.onStop();
    }

    @Override
    public void onTrimMemory(int level) {
        super.onTrimMemory(level);
        if (level >= ComponentCallbacks2.TRIM_MEMORY_UI_HIDDEN) {
            if (drawerDialog == null || !drawerDialog.isShowing()) {
                cachedDrawerApps = null;
            }
            if (!fullScreenPanel) {
                destroyWeb();
            }
        }
        if (!resumed && !fullScreenPanel && level >= ComponentCallbacks2.TRIM_MEMORY_BACKGROUND) {
            discardHomeRoot();
            homeMediaRow = null;
            homeRootMediaRow = null;
            homeStepperResets.clear();
        }
    }

    @Override
    protected void onDestroy() {
        resumed = false;
        handler.removeCallbacks(pollPanelRunnable);
        handler.removeCallbacks(prefetchDrawerRunnable);
        destroyWeb();
        unregisterReceiver(drawerPackagesChanged);
        dismissHomeDialog();
        ioPool.shutdownNow();
        unregisterHomeBack();
        super.onDestroy();
    }
}
