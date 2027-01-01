package org.ct1105.homepanel.tv;

import android.app.ActivityOptions;
import android.content.BroadcastReceiver;
import android.content.ComponentCallbacks2;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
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
import android.graphics.drawable.ShapeDrawable;
import android.graphics.drawable.shapes.Shape;
import android.media.AudioManager;
import android.os.Bundle;
import android.os.SystemClock;
import android.provider.Settings;
import android.text.TextPaint;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextClock;
import android.widget.TextView;
import android.widget.Toast;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TimeZone;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

public final class HomeActivity extends PanelActivity {
    private static final long OPTIMISTIC_HOLD_MS = 12000L;
    private static final TimeZone SEOUL_TZ = TimeZone.getTimeZone("Asia/Seoul");

    // Tile icon loads and panel HTTP polls run at background priority so they do not compete with
    // the UI thread and RenderThread while the user navigates.
    private final ExecutorService ioPool = Executors.newFixedThreadPool(2, task -> new Thread(() -> {
        try {
            android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_BACKGROUND);
        } catch (RuntimeException ignored) {
            // Keep the default priority rather than losing the worker.
        }
        task.run();
    }, "HomePanelIO"));
    // User-triggered device actions run at normal priority for responsive actuation.
    private final ExecutorService actionPool = Executors.newFixedThreadPool(2, task -> new Thread(() -> {
        try {
            android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_DEFAULT);
        } catch (RuntimeException ignored) {
        }
        task.run();
    }, "HomePanelAction"));
    private PanelApiClient panelApi = new PanelApiClient();
    private PanelApiClient.Config displayedConfig;

    private TextView connectionBadgeView;
    private LinearLayout nowPlayingCapsule;
    private TextView nowPlayingPill;
    private TextView nowPlayingStatus;
    private GenieCommandPolicy.HeaderConnection renderedConnection;
    private TextView voiceOverlayPill;
    private boolean nowPlayingVisible;
    private boolean nowPlayingPlaying;
    private String nowPlayingLabel = "";
    private int appliedNowPlayingStyle;
    private ClimateRow livingPrimaryView;
    private LivingAirView livingAir;
    private ClimateRow bedroomPrimaryView;
    private TextView ventilationHint;
    private TextView bedroomSecondaryView;

    private TextView weatherTempView;
    private ImageView weatherNowIconView;
    private ImageView[] homeTileIcons;
    int[] mediaTiles;  // Snapshot shared with the editor for this home row only.
    private HomeLayoutEditor editor;
    private QuickSlots quickSlots;
    private String savedQuickApps, savedOrder;
    private Set<String> savedHidden;
    private View appListButton;
    private TextView washerTimer;
    private Button fanPowerBtn;
    private Button fanOscBtn;
    private Button fanSpeedStepperBtn;
    private FanSpeedStepper fanSpeed;

    private int livingTargetTemp = 24;
    private int bedroomTargetTemp = 24;

    private String optimisticFanState;
    private Integer optimisticFanPct;
    private Boolean optimisticFanOscillating;
    private long optimisticFanUntilMs;

    private volatile PanelApiClient.PanelSnapshot latestSnapshot;
    private volatile PanelApiClient.PanelSnapshot lastConnectedSnapshot;
    private final Set<String> inFlightTargets = new HashSet<>();
    private final Map<String, Runnable> coalescedTargetActions = new HashMap<>();
    private long lastUiLaunchMs;

    static final String ACTION_STANDBY = "org.ct1105.homepanel.tv.action.STANDBY";
    private boolean idle;

    private boolean panelVisible;
    private boolean pollInFlight;
    private int consecutivePollFailures;
    private int unchangedPollCount;
    private boolean availabilityChanged;
    private final BroadcastReceiver packageChangedReceiver = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            homeIconsStale = true;
            if (intent.getData() != null) {
                String pkg = intent.getData().getSchemeSpecificPart();
                if (!GenieCommandPolicy.NETFLIX_PACKAGE.equals(pkg)
                        && !QuickSlots.COUPANG_PACKAGE.equals(pkg)) return;
            }
            if (Intent.ACTION_PACKAGE_REMOVED.equals(intent.getAction())
                    && intent.getBooleanExtra(Intent.EXTRA_REPLACING, false)) return;
            availabilityChanged = true;
            if (hasWindowFocus()) refreshOptionalTile();
        }
    };

    private void refreshOptionalTile() {
        if (!availabilityChanged || idle || editor == null || homeMediaRow == null) return;
        availabilityChanged = false;
        // Installation can add a new binding even if the row previously held the same count.
        if (hiddenShortcuts().equals(savedHidden)
                && mediaTiles.length == quickSlots.visible(availableMediaTiles(), savedHidden).length
                && panelPrefs().getBoolean(QuickSlots.COUPANG_PLACED, false)) return;
        int oldPosition = homeMediaRow.indexOfChild(homeMediaRow.getFocusedChild());
        if (oldPosition < 0) oldPosition = lastMediaTile;
        int oldId = mediaTiles.length == 0 ? -1 : editor.appAt(oldPosition);
        showHome();
        int newPosition = editor.positionOf(oldId);
        if (newPosition >= 0) {
            lastMediaTile = newPosition;
            focusShortcut(homeMediaRow);
        }
    }
    // Non-null only while the home screen is on display.
    private LinearLayout homeMediaRow;
    private boolean homeIconsStale;
    // The last built home screen, kept while the clock or another app is in front so that
    // showHome() can attach it again instead of building every view anew.
    private View homeRoot;
    private LinearLayout homeRootMediaRow;
    private LinearLayout dashboardView;
    private Configuration homeRootConfig;
    // Puts each Up/Down stepper of homeRoot back into the state a fresh build gives it.
    private final List<Runnable> homeStepperResets = new ArrayList<>();
    // Semantic UI digest of the panel poll that the dashboard views show exactly, or null when they may differ.
    private String appliedUiDigest;
    private int lastMediaTile;
    private long idleWakeKeyDownTime = -1;
    private int nineCount;
    private long lastNineAtMs;

    private final Runnable verifyPollFastRunnable = () -> {
        if (panelVisible) triggerPanelRefresh(false, true);
    };

    private final Runnable verifyPollSlowRunnable = () -> {
        if (panelVisible) triggerPanelRefresh(false, true);
    };

    private final Runnable pollPanelRunnable = new Runnable() {
        @Override
        public void run() {
            if (!panelVisible) return;
            triggerPanelRefresh(false, false);
        }
    };

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setFormat(PixelFormat.RGBA_8888);
        getWindow().setNavigationBarColor(Color.BLACK);
        getWindow().setStatusBarColor(Color.BLACK);
        registerHomeBack(this::handleBack);
        IntentFilter packages = new IntentFilter();
        packages.addAction(Intent.ACTION_PACKAGE_ADDED);
        packages.addAction(Intent.ACTION_PACKAGE_REMOVED);
        packages.addAction(Intent.ACTION_PACKAGE_CHANGED);
        packages.addDataScheme("package");
        registerPackageEvents(packageChangedReceiver, packages);
        displayedConfig = activePanelConfig();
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
        dismissVoice();
        setIntent(intent);
        syncPanelConfig();
        if (!handleHomeIntent(intent)) {
            returnToHome();
        }
    }

    private boolean handleHomeIntent(Intent intent) {
        if (intent == null || !ACTION_STANDBY.equals(intent.getAction())) return false;
        // Consume one IR press. A second press wakes the clock just like a D-pad key.
        setIntent(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME));
        if (idle) returnFromIdle();
        else showIdle();
        return true;
    }

    private void returnFromIdle() {
        showHome();
    }

    private boolean cancelFanSpeedEdit() {
        if (idle || fanSpeed == null || !fanSpeed.adjusting()) return false;
        for (Runnable reset : homeStepperResets) reset.run();
        return true;
    }

    void prepareVoice() {
        if (idle) returnFromIdle();
        if (editor != null) editor.cancel();
        cancelFanSpeedEdit();
    }

    private void handleBack() {
        if (dismissVoice()) return;
        if (activePane() != null) { activePane().navigateBack(); return; }
        if (editor != null && editor.cancel()) return;
        // Android's Back callback can bypass the focused button's key listener.
        if (cancelFanSpeedEdit()) return;
        if (idle) {
            returnFromIdle();
        }
    }

    private void bindEnterClick(View view, Runnable action) {
        view.setOnClickListener(v -> action.run());
        view.setOnKeyListener((v, key, event) -> {
            if (key != KeyEvent.KEYCODE_DPAD_CENTER
                    && key != KeyEvent.KEYCODE_ENTER
                    && key != KeyEvent.KEYCODE_NUMPAD_ENTER) {
                return false;
            }
            if (event.getAction() == KeyEvent.ACTION_DOWN) {
                if (event.getRepeatCount() == 0) {
                    lastConsumedEnterDownTime = event.getDownTime();
                    v.performClick();
                }
                return true;
            }
            return true;
        });
    }

    /** Eight teeth around a clear centre, rendered at the current display density. */
    private static final class SettingsGear extends Drawable {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path gear = new Path();

        private final ColorStateList colors;

        SettingsGear(ColorStateList colors) {
            this.colors = colors;
            paint.setColor(colors.getDefaultColor());
            gear.setFillType(Path.FillType.EVEN_ODD);
            int[] offsets = {-14, -7, 7, 14};
            for (int tooth = 0; tooth < 8; tooth++) {
                for (int point = 0; point < offsets.length; point++) {
                    double angle = Math.toRadians(45 * tooth + offsets[point]);
                    float radius = point == 0 || point == 3 ? 8.4f : 11.4f;
                    float x = 12 + radius * (float) Math.cos(angle);
                    float y = 12 + radius * (float) Math.sin(angle);
                    if (tooth == 0 && point == 0) gear.moveTo(x, y);
                    else gear.lineTo(x, y);
                }
            }
            gear.close();
            gear.addCircle(12, 12, 4.1f, Path.Direction.CW);
        }

        @Override public boolean isStateful() { return true; }

        @Override protected boolean onStateChange(int[] state) {
            int color = colors.getColorForState(state, colors.getDefaultColor());
            if (paint.getColor() == color) return false;
            paint.setColor(color);
            invalidateSelf();
            return true;
        }

        @Override public void draw(Canvas canvas) {
            Rect b = getBounds();
            canvas.save();
            canvas.translate(b.left, b.top);
            canvas.scale(b.width() / 24f, b.height() / 24f);
            canvas.drawPath(gear, paint);
            canvas.restore();
        }

        @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); }
        @Override public void setColorFilter(ColorFilter cf) { paint.setColorFilter(cf); }
        @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
    }

    /** Crisp vector brand icon fallback when a service uses HomeBrowserTV (e.g. YouTube / Internet). */
    static final class BrandTileIcon extends Drawable {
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
                // YouTube's horizontal play mark stays centered in the square icon slot.
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFFFF0033);
                tmpRect.set(b.left, cy - h * 0.35f, b.right, cy + h * 0.35f);
                c.drawRoundRect(tmpRect, w * 0.18f, w * 0.18f, paint);
                paint.setColor(Color.WHITE);
                tmpPath.rewind();
                tmpPath.moveTo(cx - w * 0.13f, cy - h * 0.19f);
                tmpPath.lineTo(cx + w * 0.20f, cy);
                tmpPath.lineTo(cx - w * 0.13f, cy + h * 0.19f);
                tmpPath.close();
                c.drawPath(tmpPath, paint);
            } else if (tileIndex == 1) {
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
            } else if (tileIndex == 2) {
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
            } else if (tileIndex == 4) {
                // Red disc, fine white ring and play mark distinguish Music at title-bar size.
                float size = Math.min(w, h);
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFFFF0033);
                c.drawCircle(cx, cy, size * 0.5f, paint);
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(Math.max(1f, size * 0.035f));
                paint.setColor(Color.WHITE);
                c.drawCircle(cx, cy, size * 0.31f, paint);
                paint.setStyle(Paint.Style.FILL);
                tmpPath.rewind();
                tmpPath.moveTo(cx - w * 0.09f, cy - h * 0.16f);
                tmpPath.lineTo(cx + w * 0.17f, cy);
                tmpPath.lineTo(cx - w * 0.09f, cy + h * 0.16f);
                tmpPath.close();
                c.drawPath(tmpPath, paint);
            } else if (tileIndex == GenieCommandPolicy.NETFLIX) {
                // Use a small monogram only until the installed icon loads.
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(0xFF101010);
                tmpRect.set(b);
                c.drawRoundRect(tmpRect, w * 0.22f, w * 0.22f, paint);
                paint.setColor(0xFFE50914);
                paint.setTextAlign(Paint.Align.CENTER);
                paint.setTypeface(Typeface.DEFAULT_BOLD);
                paint.setTextSize(h * 0.75f);
                Paint.FontMetrics fm = paint.getFontMetrics();
                c.drawText("N", cx, cy - (fm.ascent + fm.descent) * 0.5f, paint);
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

    /** Current weather beside the date. */
    private static final class WeatherGlyphDrawable extends Drawable {
        private final String code;
        private final String condCompact;
        private final int sizePx;
        private final boolean night;
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF tmpRect = new RectF();
        private final Path outerPath = new Path();
        private final Path cutPath = new Path();

        WeatherGlyphDrawable(String code, String cond, int sizePx, boolean night) {
            this.code = code == null ? "" : code.trim().toLowerCase(Locale.ROOT);
            this.condCompact = cond == null ? "" : cond.replace(" ", "").trim();
            this.sizePx = sizePx;
            this.night = night || this.code.contains("night") || this.condCompact.contains("밤");
            paint.setStrokeCap(Paint.Cap.ROUND);
            paint.setStrokeJoin(Paint.Join.ROUND);
        }

        /** True when a glyph built from these arguments would draw exactly the same picture. */
        boolean shows(String otherCode, String otherCond, int otherSizePx, boolean otherNight) {
            String oc = otherCode == null ? "" : otherCode.trim().toLowerCase(Locale.ROOT);
            String oCond = otherCond == null ? "" : otherCond.replace(" ", "").trim();
            boolean oNight = otherNight || oc.contains("night") || oCond.contains("밤");
            return sizePx == otherSizePx
                    && night == oNight
                    && code.equals(oc)
                    && condCompact.equals(oCond);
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

            boolean isThunder = code.contains("lightning") || code.contains("thunder")
                    || condCompact.contains("천둥") || condCompact.contains("번개") || condCompact.contains("뇌우");
            boolean isSnow = code.contains("snow") || code.contains("hail") || code.contains("sleet")
                    || condCompact.contains("눈") || condCompact.contains("진눈깨비") || condCompact.contains("우박");
            boolean isRain = code.contains("rain") || code.contains("pour") || code.contains("shower")
                    || code.contains("drizzle") || condCompact.contains("비") || condCompact.contains("소나기");
            boolean isPartly = code.contains("partly")
                    || condCompact.contains("구름조금") || condCompact.contains("구름많음")
                    || condCompact.contains("대체로맑음");
            boolean isClearNight = !isPartly && (code.equals("clear-night") || code.equals("clear_night")
                    || code.contains("night") || condCompact.equals("맑은밤")
                    || (night && (code.equals("sunny") || code.equals("clear") || condCompact.equals("맑음"))));
            boolean isSunny = !isClearNight && (code.equals("sunny") || code.equals("clear")
                    || condCompact.equals("맑음") || condCompact.equals("쾌청"));
            boolean isFogOrWind = code.contains("fog") || code.contains("mist") || code.contains("wind")
                    || condCompact.contains("안개") || condCompact.contains("강풍") || condCompact.contains("바람");

            if (isThunder) {
                drawCloud(c, b.left, b.top - h * 0.10f, w, h, 0xFF94A3B8);
                paint.setColor(0xFFFBBF24);
                paint.setStyle(Paint.Style.FILL);
                outerPath.rewind();
                outerPath.moveTo(cx + w * 0.05f, cy + h * 0.08f);
                outerPath.lineTo(cx - w * 0.13f, cy + h * 0.28f);
                outerPath.lineTo(cx - w * 0.01f, cy + h * 0.28f);
                outerPath.lineTo(cx - w * 0.07f, b.bottom - h * 0.04f);
                outerPath.lineTo(cx + w * 0.14f, cy + h * 0.22f);
                outerPath.lineTo(cx + w * 0.02f, cy + h * 0.22f);
                outerPath.close();
                c.drawPath(outerPath, paint);
            } else if (isSnow && isRain) {
                drawCloud(c, b.left, b.top - h * 0.10f, w, h, 0xFFCBD5E1);
                paint.setColor(0xFF38BDF8);
                paint.setStyle(Paint.Style.STROKE);
                c.drawLine(cx - w * 0.15f, cy + h * 0.16f, cx - w * 0.21f, b.bottom - h * 0.08f, paint);
                c.drawLine(cx + w * 0.17f, cy + h * 0.16f, cx + w * 0.11f, b.bottom - h * 0.08f, paint);
                paint.setColor(0xFFE0F2FE);
                paint.setStyle(Paint.Style.FILL);
                c.drawCircle(cx, b.bottom - h * 0.13f, sw * 0.78f, paint);
            } else if (isSunny) {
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
                drawCrescentMoon(c, cx - w * 0.02f, cy, Math.min(w, h) * 0.34f, 0xFFFACC15);
            } else if (isSnow) {
                drawCloud(c, b.left, b.top - h * 0.08f, w, h, 0xFFCBD5E1);
                paint.setColor(0xFFBAE6FD);
                paint.setStyle(Paint.Style.FILL);
                c.drawCircle(cx - w * 0.16f, b.bottom - h * 0.15f, sw * 0.72f, paint);
                c.drawCircle(cx, b.bottom - h * 0.12f, sw * 0.72f, paint);
                c.drawCircle(cx + w * 0.16f, b.bottom - h * 0.15f, sw * 0.72f, paint);
            } else if (isRain) {
                drawCloud(c, b.left, b.top - h * 0.10f, w, h, 0xFF94A3B8);
                paint.setColor(0xFF38BDF8);
                paint.setStyle(Paint.Style.STROKE);
                c.drawLine(cx - w * 0.16f, cy + h * 0.16f, cx - w * 0.22f, b.bottom - h * 0.08f, paint);
                c.drawLine(cx + w * 0.02f, cy + h * 0.16f, cx - w * 0.04f, b.bottom - h * 0.08f, paint);
                c.drawLine(cx + w * 0.20f, cy + h * 0.16f, cx + w * 0.14f, b.bottom - h * 0.08f, paint);
            } else if (isPartly) {
                if (night) {
                    drawCrescentMoon(c, cx - w * 0.15f, cy - h * 0.13f, Math.min(w, h) * 0.23f, 0xFFFDE047);
                } else {
                    float sx = cx - w * 0.15f;
                    float sy = cy - h * 0.13f;
                    paint.setColor(0xFFFBBF24);
                    paint.setStyle(Paint.Style.FILL);
                    c.drawCircle(sx, sy, w * 0.18f, paint);
                    paint.setStyle(Paint.Style.STROKE);
                    for (int i = 3; i <= 7; i++) {
                        double a = i * Math.PI / 4.0;
                        c.drawLine(sx + (float) Math.cos(a) * w * 0.23f, sy + (float) Math.sin(a) * h * 0.23f,
                                sx + (float) Math.cos(a) * w * 0.31f, sy + (float) Math.sin(a) * h * 0.31f, paint);
                    }
                }
                drawCloud(c, b.left + w * 0.08f, b.top + h * 0.06f, w * 0.90f, h * 0.90f, 0xFFF1F5F9);
            } else if (isFogOrWind) {
                drawCloud(c, b.left, b.top - h * 0.08f, w, h * 0.92f, 0xFFCBD5E1);
                paint.setColor(0xFF94A3B8);
                paint.setStyle(Paint.Style.STROKE);
                c.drawLine(b.left + w * 0.18f, b.bottom - h * 0.16f, b.right - w * 0.18f, b.bottom - h * 0.16f, paint);
            } else {
                drawCloud(c, b.left, b.top, w, h, 0xFFCBD5E1);
            }
        }

        private void drawCrescentMoon(Canvas c, float mcx, float mcy, float mr, int color) {
            outerPath.rewind();
            outerPath.addCircle(mcx, mcy, mr, Path.Direction.CW);
            cutPath.rewind();
            cutPath.addCircle(mcx + mr * 0.42f, mcy - mr * 0.24f, mr * 0.84f, Path.Direction.CW);
            outerPath.op(cutPath, Path.Op.DIFFERENCE);
            paint.setColor(color);
            paint.setStyle(Paint.Style.FILL);
            c.drawPath(outerPath, paint);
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

    private ImageView headerButton(String label, Drawable icon, int insetDp) {
        ImageView button = new ImageView(this);
        button.setId(View.generateViewId());
        button.setFocusable(true);
        button.setClickable(true);
        button.setContentDescription(label);
        button.setScaleType(ImageView.ScaleType.FIT_XY);
        button.setImageDrawable(icon);
        styleButton(button, KEY, 17, 1.05f);
        int inset = dp(insetDp);
        button.setPadding(inset, inset, inset, inset);
        button.setNextFocusLeftId(button.getId());
        button.setNextFocusUpId(button.getId());
        return button;
    }

    private View settingsButton() {
        boolean quickPanel = supportsQuickPanel();
        ImageView gear = headerButton(quickPanel ? "빠른 설정" : GenieCommandPolicy.SETTINGS_LABEL,
                new SettingsGear(focusText(WHITE)), 7);
        gear.setNextFocusRightId(gear.getId());
        // Commit on key-up only, so a held OK never activates a control in the new panel.
        gear.setOnClickListener(v -> {
            if (quickPanel) quickPanelArea(panelWindowBounds(), true);
            else openIntent(new Intent(Settings.ACTION_SETTINGS));
        });
        hdmiShortcut(gear);
        return gear;
    }

    private void addAppListShortcut(LinearLayout header, View settings) {
        Intent appList = appListIntent();
        if (appList == null) return;
        ShapeDrawable grid = new ShapeDrawable(new Shape() {
            @Override public void draw(Canvas canvas, Paint paint) {
                float size = getWidth() * .43f;
                float gap = getWidth() - size;
                for (int i = 0; i < 4; i++) {
                    float x = (i % 2) * gap, y = (i / 2) * gap;
                    canvas.drawRoundRect(x, y, x + size, y + size, size / 4, size / 4, paint);
                }
            }
        });
        grid.setTintList(focusText(WHITE));
        grid.setIntrinsicWidth(dp(18));
        grid.setIntrinsicHeight(dp(18));
        ImageView button = headerButton("앱 목록", grid, 8);
        appListButton = button;
        button.setNextFocusRightId(settings.getId());
        settings.setNextFocusLeftId(button.getId());
        button.setOnFocusChangeListener((v, focused) -> {
            if (focused) v.setNextFocusDownId(settings.getNextFocusDownId());
        });
        button.setOnClickListener(v -> startActivity(appList));
        header.addView(button, new LinearLayout.LayoutParams(dp(34), dp(34)));
    }

    String quickLabel(int slot) {
        String key = quickSlots.get(slot);
        int tile = QuickSlots.tileId(key);
        return tile < 0 ? customLabel(key) : mediaLabel(tile);
    }

    private static final int SHORTCUT_ICON_DP = 32;
    private static final int NAMED_ICON_DP = 28;
    private static final int MAX_NAMED_SHORTCUTS = 7;

    // Keep a consistent text size. Wrap only at spaces, keeping "Google Play" together.
    private static String fitName(String name, Paint paint, int width, int height) {
        if (paint.getFontSpacing() > height || name.indexOf('\n') >= 0) return null;
        if (paint.measureText(name) <= width) return name;
        if (2 * paint.getFontSpacing() > height) return null;
        int firstBreak = name.startsWith("Google Play ") ? "Google Play".length() : 1;
        for (int cut = name.lastIndexOf(' '); cut >= firstBreak; cut = name.lastIndexOf(' ', cut - 1)) {
            if (paint.measureText(name, 0, cut) <= width
                    && paint.measureText(name, cut + 1, name.length()) <= width)
                return name.substring(0, cut) + "\n" + name.substring(cut + 1);
        }
        return null;
    }

    private final class ShortcutRow extends LinearLayout {
        private int lastWidth = -1;

        ShortcutRow() { super(HomeActivity.this); }

        @Override protected void onMeasure(int widthSpec, int heightSpec) {
            int width = MeasureSpec.getSize(widthSpec) - getPaddingLeft() - getPaddingRight();
            int count = getChildCount();
            if (count > 0 && count <= MAX_NAMED_SHORTCUTS && width != lastWidth) {
                lastWidth = width;
                // Use the narrowest weighted cell, including pixel rounding and both margins.
                LayoutParams lp = (LayoutParams) getChildAt(0).getLayoutParams();
                int space = width / count - lp.leftMargin - lp.rightMargin
                        - dp(NAMED_ICON_DP) - dp(7) - 2 * dp(3) - 1;
                String[] names = new String[count];
                boolean show = true;
                for (int i = 0; i < count; i++) {
                    LinearLayout card = (LinearLayout) getChildAt(i);
                    TextView label = (TextView) card.getChildAt(1);
                    names[i] = fitName(card.getContentDescription().toString(), label.getPaint(),
                            space, lp.height - dp(4));
                    if (names[i] == null) { show = false; break; }
                }
                for (int i = 0; i < count; i++) {
                    LinearLayout card = (LinearLayout) getChildAt(i);
                    TextView label = (TextView) card.getChildAt(1);
                    LayoutParams icon = (LayoutParams) card.getChildAt(0).getLayoutParams();
                    icon.width = icon.height = dp(show ? NAMED_ICON_DP : SHORTCUT_ICON_DP);
                    card.setPadding(show && count >= 6 ? dp(7) : 0, 0, 0, 0);
                    if (show) label.setText(names[i]);
                    label.setVisibility(show ? VISIBLE : GONE);
                }
            }
            super.onMeasure(widthSpec, heightSpec);
        }
    }

    private View mediaTileButton(int index, ImageView iconView) {
        LinearLayout card = new LinearLayout(this);
        card.setGravity(Gravity.CENTER);
        card.setId(View.generateViewId());
        card.setFocusable(true);
        card.setClickable(true);
        card.setContentDescription(quickLabel(index));
        styleButton(card, 0xE62A2B33, 18, 1.018f);

        int size = dp(SHORTCUT_ICON_DP);
        iconView.setScaleType(ImageView.ScaleType.FIT_CENTER);
        int tile = QuickSlots.tileId(quickSlots.get(index));
        if (tile >= 0) iconView.setImageDrawable(defaultTileIcon(tile, size));
        iconView.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        card.addView(iconView, size, size);
        if (mediaTiles.length <= MAX_NAMED_SHORTCUTS) {
            boolean tight = mediaTiles.length >= 6;
            TextView label = new TextView(this);
            label.setTextSize(14);
            label.setTypeface(Typeface.DEFAULT_BOLD);
            label.setIncludeFontPadding(false);
            label.setMaxLines(2);
            label.setGravity(Gravity.CENTER);
            label.setDuplicateParentStateEnabled(true);
            label.setTextColor(focusText(WHITE));
            label.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            label.setPadding(dp(tight ? 3 : 8), 0, dp(tight ? 3 : 0), 0);
            card.addView(label, new LinearLayout.LayoutParams(
                    tight ? 0 : ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT, tight ? 1 : 0));
        }

        // Each shortcut has an equal share of the row, independent of its name.
        int margin = dp(mediaTiles.length >= 8 ? 2 : 4);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(42), 1f);
        lp.setMargins(margin, dp(1), margin, dp(1));
        card.setLayoutParams(lp);
        return card;
    }

    // Scale without the theme's separate elevation and shadow animations.
    private static void removeButtonElevation(Button btn) {
        btn.setStateListAnimator(null);
        btn.setElevation(0f);
    }

    private interface StepperHandler {
        default void onStart(Button btn) {}
        void onStep(int delta, Button btn);
        void onConfirm(Button btn);
        default void onCancel(Button btn) {}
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
        btn.setEllipsize(TextUtils.TruncateAt.END);
        btn.setTextColor(focusText(WHITE));
        btn.setTextSize(12f);
        btn.setLetterSpacing(0f);
        btn.setTypeface(Typeface.DEFAULT_BOLD);
        btn.setMinWidth(0);
        btn.setMinimumWidth(0);
        btn.setMinHeight(0);
        btn.setMinimumHeight(0);
        btn.setPadding(dp(1), dp(2), dp(1), dp(2));
        styleButton(btn, KEY, 17, 1.045f);
        bindEnterClick(btn, action);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(dp(40), dp(34));
        lp.setMarginEnd(dp(4));
        btn.setLayoutParams(lp);
        return btn;
    }

    /**
     * Remote-friendly Up/Down stepper button:
     *   - A short OK press enters Up/Down adjustment mode (highlighted cyan border).
     *   - While active, DPAD_UP / DPAD_DOWN changes the draft without losing focus.
     *   - Press OK again to confirm, or Left/Right/Back to cancel back to normal grid navigation.
     */
    private Button upDownStepperButton(StepperHandler stepper) {
        Button btn = new Button(this);
        removeButtonElevation(btn);
        btn.setId(View.generateViewId());
        btn.setText(stepper.idleLabel());
        btn.setAllCaps(false);
        btn.setSingleLine(true);
        btn.setEllipsize(TextUtils.TruncateAt.END);
        btn.setTextColor(focusText(WHITE));
        btn.setTextSize(12f);
        btn.setLetterSpacing(0f);
        btn.setTypeface(Typeface.DEFAULT_BOLD);
        btn.setMinWidth(0);
        btn.setMinimumWidth(0);
        btn.setMinHeight(0);
        btn.setMinimumHeight(0);
        btn.setPadding(dp(2), dp(2), dp(2), dp(2));
        final boolean[] adjusting = new boolean[]{false};
        final long[] canceledBackDownTime = new long[]{-1L};

        Runnable updateVisual = () -> {
            // The label may now differ from what applySnapshotToViews would write: apply the next poll in full.
            appliedUiDigest = null;
            if (adjusting[0]) {
                GradientDrawable activeBg = new GradientDrawable();
                activeBg.setColor(0xFF234572);
                activeBg.setCornerRadius(dp(17));
                activeBg.setStroke(dp(2), ACCENT);
                btn.setBackground(activeBg);
                btn.setTextColor(WHITE);
                btn.setText(stepper.activeLabel());
            } else {
                styleButton(btn, KEY, 17, 1.045f);
                btn.setTextColor(focusText(WHITE));
                btn.setText(stepper.idleLabel());
            }
        };

        styleButton(btn, KEY, 17, 1.045f);
        homeStepperResets.add(() -> {
            if (adjusting[0]) {
                adjusting[0] = false;
                stepper.onCancel(btn);
            }
            updateVisual.run();
        });
        btn.setOnFocusChangeListener((v, hasFocus) -> {
            if (!hasFocus && adjusting[0]) {
                adjusting[0] = false;
                stepper.onCancel(btn);
                updateVisual.run();
            }
        });
        btn.setOnClickListener(v -> {
            if (!adjusting[0]) {
                stepper.onStart(btn);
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
                if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                    lastConsumedEnterDownTime = event.getDownTime();
                    v.performClick();
                }
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_BACK
                    && canceledBackDownTime[0] > 0
                    && event.getDownTime() == canceledBackDownTime[0]) {
                if (event.getAction() == KeyEvent.ACTION_UP) canceledBackDownTime[0] = -1L;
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
                if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                    canceledBackDownTime[0] = event.getDownTime();
                    adjusting[0] = false;
                    stepper.onCancel(btn);
                    updateVisual.run();
                }
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT || keyCode == KeyEvent.KEYCODE_DPAD_RIGHT) {
                if (event.getAction() == KeyEvent.ACTION_DOWN) {
                    adjusting[0] = false;
                    stepper.onCancel(btn);
                    updateVisual.run();
                }
                return false;
            }
            return false;
        });

        btn.setLayoutParams(new LinearLayout.LayoutParams(0, dp(34), 1f));
        return btn;
    }

    private void returnToHome() {
        if (editor != null) editor.cancel();
        removeSettingsPane();
        if (idle || homeMediaRow == null || homeIconsStale) {
            showHome();
            return;
        }
        focusShortcut(homeMediaRow);
    }

    private void focusShortcut(LinearLayout row) {
        if (row.getChildCount() == 0) {
            if (appListButton != null) appListButton.requestFocus();
        } else {
            row.getChildAt(lastMediaTile).requestFocus();
        }
    }

    private void loadTileIcons(LinearLayout row, ImageView[] views, int[] tiles) {
        int size = dp(SHORTCUT_ICON_DP);
        QuickSlots bindings = quickSlots;
        ioPool.execute(() -> {
            Drawable[] icons = new Drawable[views.length];
            for (int id : tiles) {
                String key = bindings.get(id);
                int tile = QuickSlots.tileId(key);
                icons[id] = tile >= 0 ? resolveTileIcon(tile, size) : customIcon(key, size);
            }
            handler.post(() -> {
                // The kept home screen gets its icons even when the clock or the panel is in front by now.
                if (isDestroyed() || homeRootMediaRow != row) return;
                for (int id : tiles) views[id].setImageDrawable(icons[id]);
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
        dismissVoice();
        if (editor != null) editor.cancel();
        removeSettingsPane();
        if (idle) hdmiPower(false);
        idle = false;
        applyIdlePowerProfile(false);
        getWindow().setFormat(PixelFormat.RGBA_8888);

        if (!reattachHomeRoot()) buildHomeRoot();
        updateNowPlayingPillUi();
        LinearLayout mediaRow = homeRootMediaRow;
        homeMediaRow = mediaRow;
        if (lastMediaTile < 0 || lastMediaTile >= mediaRow.getChildCount()) lastMediaTile = 0;
        focusShortcut(mediaRow);
        applySnapshotToViews(latestSnapshot);
        startPanelPolling();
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
        appliedUiDigest = null;
        // TextClock refreshes itself when it is attached again; showHome() re-applies the latest snapshot.
        setContentView(root);
        return true;
    }

    // Forces the next showHome() to build the home screen from scratch.
    private void discardHomeRoot() {
        if (editor != null) editor.cancel();
        editor = null;
        homeTileIcons = null;
        homeRoot = null;
        dashboardView = null;
        homeRootConfig = null;
        nowPlayingCapsule = null;
        nowPlayingPill = null;
        nowPlayingStatus = null;
        connectionBadgeView = null;
        renderedConnection = null;
        appliedNowPlayingStyle = 0;
    }

    private void buildHomeRoot() {
        homeStepperResets.clear();
        appliedUiDigest = null;
        appliedNowPlayingStyle = 0;

        LinearLayout outer = new LinearLayout(this);
        outer.setOrientation(LinearLayout.VERTICAL);
        outer.setClipChildren(false);
        outer.setClipToPadding(false);
        bindHomeBackground(outer);
        outer.setPadding(dp(16), dp(10), dp(16), dp(10));
        outer.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(
                    dp(16) + insets.getSystemWindowInsetLeft(),
                    dp(10) + insets.getSystemWindowInsetTop(),
                    dp(16) + insets.getSystemWindowInsetRight(),
                    dp(10) + insets.getSystemWindowInsetBottom());
            return insets;
        });

        // Keep the clock, HA status and header shortcuts outside the flexible track slot.
        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setClipChildren(false);
        header.setClipToPadding(false);
        header.setPadding(dp(4), 0, dp(4), dp(6));

        TextClock clock = new TextClock(this);
        clock.setFormat24Hour("HH:mm");
        clock.setFormat12Hour("HH:mm");
        clock.setIncludeFontPadding(false);
        clock.setTextColor(WHITE);
        clock.setTextSize(29f);
        clock.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        clock.setLetterSpacing(-.045f);
        header.addView(clock);
        TextClock date = new TextClock(this);
        date.setFormat24Hour("M월 d일 EEEE");
        date.setFormat12Hour("M월 d일 EEEE");
        date.setTextColor(WHITE);
        date.setTextSize(17);
        date.setIncludeFontPadding(false);
        date.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        date.setPadding(dp(14), 0, 0, 0);
        header.addView(date);

        weatherTempView = secondaryLine("");
        weatherTempView.setTextSize(17f);
        weatherTempView.setTextColor(ACCENT);
        weatherTempView.setVisibility(View.GONE);
        LinearLayout.LayoutParams tempParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        tempParams.setMarginStart(dp(11));
        header.addView(weatherTempView, tempParams);

        weatherNowIconView = new ImageView(this);
        weatherNowIconView.setVisibility(View.GONE);
        LinearLayout.LayoutParams iconParams = new LinearLayout.LayoutParams(dp(24), dp(24));
        iconParams.setMarginStart(dp(6));
        header.addView(weatherNowIconView, iconParams);

        renderedConnection = null;
        connectionBadgeView = new TextView(this);
        connectionBadgeView.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        connectionBadgeView.setTextSize(12f);
        connectionBadgeView.setTypeface(Typeface.DEFAULT_BOLD);
        connectionBadgeView.setSingleLine(true);
        connectionBadgeView.setPadding(dp(9), dp(3), dp(9), dp(3));
        connectionBadgeView.setVisibility(View.GONE);
        LinearLayout.LayoutParams cbLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        cbLp.setMarginStart(dp(10));
        header.addView(connectionBadgeView, cbLp);

        LinearLayout middleWrapper = new LinearLayout(this);
        middleWrapper.setOrientation(LinearLayout.HORIZONTAL);
        middleWrapper.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams midLp = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        midLp.setMarginStart(dp(14));
        midLp.setMarginEnd(dp(14));

        FrameLayout nowPlayingSlot = new FrameLayout(this);
        nowPlayingCapsule = new LinearLayout(this);
        nowPlayingCapsule.setOrientation(LinearLayout.HORIZONTAL);
        nowPlayingCapsule.setGravity(Gravity.CENTER_VERTICAL);
        nowPlayingCapsule.setFocusable(false);
        nowPlayingCapsule.setVisibility(View.GONE);

        // Keep the status fixed while only an overlong title scrolls.
        nowPlayingStatus = new TextView(this);
        nowPlayingStatus.setTypeface(Typeface.DEFAULT_BOLD);
        nowPlayingStatus.setGravity(Gravity.CENTER);
        nowPlayingStatus.setSingleLine(true);
        nowPlayingStatus.setFocusable(false);
        nowPlayingStatus.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        nowPlayingCapsule.addView(nowPlayingStatus, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        nowPlayingPill = new TextView(this) {
            private final TextPaint probe = new TextPaint();

            @Override protected void onMeasure(int widthSpec, int heightSpec) {
                boolean compact = renderedConnection != null && renderedConnection.compactMusic;
                int available = MeasureSpec.getMode(widthSpec) == MeasureSpec.UNSPECIFIED
                        ? Integer.MAX_VALUE : MeasureSpec.getSize(widthSpec);
                if (compact) {
                    available = Math.min(available, dp(204));
                    widthSpec = MeasureSpec.makeMeasureSpec(available, MeasureSpec.AT_MOST);
                }
                // Measure from the preferred size each time so the full size returns after reconnecting.
                int size = compact ? 13 : 16;
                int minimum = compact ? 12 : 13;
                probe.set(getPaint());
                while (size > minimum) {
                    probe.setTextSize(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP,
                            size, getResources().getDisplayMetrics()));
                    if (android.text.Layout.getDesiredWidth(getText(), probe) <= available) break;
                    size--;
                }
                setTextSize(size);
                super.onMeasure(widthSpec, heightSpec);
            }
        };
        nowPlayingPill.setTypeface(Typeface.DEFAULT_BOLD);
        nowPlayingPill.setSingleLine(true);
        nowPlayingPill.setEllipsize(TextUtils.TruncateAt.MARQUEE);
        nowPlayingPill.setMarqueeRepeatLimit(-1);
        nowPlayingPill.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        nowPlayingPill.setFocusable(false);
        nowPlayingPill.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        titleLp.setMarginStart(dp(6));
        nowPlayingCapsule.addView(nowPlayingPill, titleLp);

        nowPlayingSlot.addView(nowPlayingCapsule, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.START | Gravity.CENTER_VERTICAL));
        middleWrapper.addView(nowPlayingSlot, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        voiceOverlayPill = new TextView(this);
        voiceOverlayPill.setTextColor(0xFF38BDF8);
        voiceOverlayPill.setTextSize(13f);
        voiceOverlayPill.setTypeface(Typeface.DEFAULT_BOLD);
        voiceOverlayPill.setSingleLine(true);
        voiceOverlayPill.setEllipsize(TextUtils.TruncateAt.END);
        voiceOverlayPill.setMaxWidth(dp(220));
        voiceOverlayPill.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        voiceOverlayPill.setVisibility(View.GONE);
        LinearLayout.LayoutParams vpLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        vpLp.setMarginStart(dp(10));
        middleWrapper.addView(voiceOverlayPill, vpLp);

        header.addView(middleWrapper, midLp);

        View settings = settingsButton();
        addAppListShortcut(header, settings);
        LinearLayout.LayoutParams gearParams = new LinearLayout.LayoutParams(dp(34), dp(34));
        gearParams.setMarginStart(dp(6));
        header.addView(settings, gearParams);
        outer.addView(header, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        // 2. Quick apps
        LinearLayout mediaRow = new ShortcutRow();
        mediaRow.setOrientation(LinearLayout.HORIZONTAL);
        mediaRow.setClipChildren(false);
        mediaRow.setClipToPadding(false);
        mediaRow.setPadding(0, 0, 0, dp(6));
        // Keep images indexed by app ID even if the user moves a tile while icons load.
        ImageView[] icons = new ImageView[QuickSlots.MAX];
        SharedPreferences shortcuts = panelPrefs();
        savedQuickApps = shortcuts.getString(QuickSlots.PREF, null);
        savedOrder = shortcuts.getString(HomeLayoutEditor.APPS, null);
        quickSlots = new QuickSlots(savedQuickApps);
        savedHidden = hiddenShortcuts();
        if (!savedHidden.contains(QuickSlots.COUPANG)
                && !shortcuts.getBoolean(QuickSlots.COUPANG_PLACED, false)) {
            String inserted = quickSlots.placeCoupang(savedOrder);
            if (inserted != null) {
                savedOrder = inserted;
                savedQuickApps = quickSlots.encode();
                shortcuts.edit().putString(QuickSlots.PREF, savedQuickApps)
                        .putString(HomeLayoutEditor.APPS, savedOrder)
                        .putBoolean(QuickSlots.COUPANG_PLACED, true).apply();
            }
        }
        mediaTiles = quickSlots.visible(availableMediaTiles(), savedHidden);
        availabilityChanged = false;
        if (mediaTiles.length == 0) mediaRow.setVisibility(View.GONE);
        for (int id : mediaTiles) {
            icons[id] = new ImageView(this);
            mediaRow.addView(mediaTileButton(id, icons[id]));
        }
        outer.addView(mediaRow, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        dashboardView = buildDashboard(mediaRow, settings);
        dashboardView.addOnLayoutChangeListener((view, l, t, r, b, oldL, oldT, oldR, oldB) -> {
            if (view == dashboardView && !idle && (l != oldL || t != oldT || r != oldR || b != oldB)) {
                quickPanelArea(panelWindowBounds(), false);
            }
        });
        outer.addView(dashboardView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        homeRoot = outer;
        homeRootMediaRow = mediaRow;
        homeTileIcons = icons;
        homeRootConfig = new Configuration(getResources().getConfiguration());
        homeIconsStale = false;
        setContentView(outer);
        loadTileIcons(mediaRow, icons, mediaTiles);
    }

    private Button temperatureButton(boolean bedroom) {
        return upDownStepperButton(new StepperHandler() {
            private int draft;

            @Override public void onStart(Button btn) {
                draft = bedroom ? bedroomTargetTemp : livingTargetTemp;
            }
            @Override public void onStep(int delta, Button btn) {
                draft = clampTargetTemp(draft + delta);
            }
            @Override public void onConfirm(Button btn) {
                if (bedroom) bedroomTargetTemp = draft;
                else livingTargetTemp = draft;
                persistTargetTemps();
                applyAirconTemperature(bedroom, draft);
            }
            @Override public String idleLabel() { return "온도 ▲▼"; }
            @Override public String activeLabel() { return "▲▼ " + draft + "°"; }
        });
    }

    private LinearLayout buildDashboard(LinearLayout mediaRow, View settings) {
        // Two stacked 208dp cards with 4dp side margins leave the right side for the app.
        LinearLayout dashboard = new LinearLayout(this);
        dashboard.setClipChildren(false);
        dashboard.setClipToPadding(false);
        LinearLayout rooms = new LinearLayout(this);
        rooms.setOrientation(LinearLayout.VERTICAL);
        rooms.setClipChildren(false);
        rooms.setClipToPadding(false);
        dashboard.addView(rooms, new LinearLayout.LayoutParams(dp(216), ViewGroup.LayoutParams.MATCH_PARENT));

        Button livingOnBtn = inlineControlButton("켜기", () ->
                executeScene("living_ac", "scene.geosil_eeokeon_kyeogi", "거실 에어컨 켜기"));
        Button livingOffBtn = inlineControlButton("끄기", () ->
                executeScene("living_ac", "scene.geosil_eeokeon_ggeugi", "거실 에어컨 끄기"));
        Button livingTempStepperBtn = temperatureButton(false);
        livingAir = new LivingAirView(this);
        livingPrimaryView = new ClimateRow();
        LinearLayout livingCard = roomCard("거실", null, livingPrimaryView, livingAir);
        livingCard.addView(controlRow("에어컨", livingOnBtn, livingOffBtn, livingTempStepperBtn));
        rooms.addView(livingCard);

        Button bedOnBtn = inlineControlButton("켜기", () ->
                executeScene("bedroom_ac", "scene.anbang_eeokeon_kyeogi", "안방 에어컨 켜기"));
        Button bedOffBtn = inlineControlButton("끄기", () ->
                executeScene("bedroom_ac", "scene.anbang_eeokeon_ggeugi", "안방 에어컨 끄기"));
        Button bedroomTempStepperBtn = temperatureButton(true);
        bedroomSecondaryView = secondaryLine("실시간 센서 불러오는 중…");
        bedroomPrimaryView = new ClimateRow();
        bedroomSecondaryView.setTextSize(13.5f);
        bedroomSecondaryView.setSingleLine(false);
        bedroomSecondaryView.setMaxLines(2);
        bedroomSecondaryView.setIncludeFontPadding(false);
        bedroomSecondaryView.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout airQuality = new LinearLayout(this);
        airQuality.setGravity(Gravity.CENTER_VERTICAL);
        airQuality.setBaselineAligned(false);
        airQuality.addView(bedroomSecondaryView, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        ventilationHint = secondaryLine("");
        ventilationHint.setIncludeFontPadding(false);
        ventilationHint.setTextSize(13f);
        airQuality.addView(ventilationHint);
        washerTimer = buildWasherTimer();
        LinearLayout bedCard = roomCard("안방", washerTimer, bedroomPrimaryView, airQuality);
        bedCard.addView(controlRow("에어컨", bedOnBtn, bedOffBtn, bedroomTempStepperBtn));

        fanPowerBtn = inlineControlButton("전원", this::toggleFanPower);
        fanOscBtn = inlineControlButton("회전", this::toggleFanOscillation);
        fanSpeed = new FanSpeedStepper();
        fanSpeedStepperBtn = upDownStepperButton(fanSpeed);
        bedCard.addView(controlRow("선풍기", fanPowerBtn, fanOscBtn, fanSpeedStepperBtn));
        rooms.addView(bedCard);

        editor = new HomeLayoutEditor(this, mediaRow, rooms, settings, dashboard,
                new Button[] {livingOnBtn, livingOffBtn, livingTempStepperBtn},
                new Button[] {bedOnBtn, bedOffBtn, bedroomTempStepperBtn},
                new Button[] {fanPowerBtn, fanOscBtn, fanSpeedStepperBtn});
        return dashboard;
    }

    void rememberShortcut(int position) {
        lastMediaTile = position;
    }

    private TextView secondaryLine(String text) {
        TextView line = new TextView(this);
        line.setText(text);
        line.setTextColor(MUTED);
        line.setTextSize(16f);
        line.setTypeface(Typeface.DEFAULT_BOLD);
        line.setSingleLine(true);
        line.setEllipsize(TextUtils.TruncateAt.END);
        return line;
    }

    private final class ClimateRow extends LinearLayout {
        private final TextView temp = secondaryLine("--.-°C");
        private final TextView humidity = secondaryLine("습도 --%");

        ClimateRow() {
            super(HomeActivity.this);
            setGravity(Gravity.CENTER_VERTICAL);
            setPadding(0, dp(5), 0, dp(1));
            temp.setIncludeFontPadding(false);
            temp.setTextSize(25f);
            temp.setLetterSpacing(-.025f);
            temp.setTextColor(Color.WHITE);
            humidity.setIncludeFontPadding(false);
            humidity.setTextSize(14.5f);
            humidity.setTextColor(ACCENT);
            addView(temp, new LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f));
            addView(humidity, new LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT));
        }

        void bind(PanelApiClient.RoomSnapshot room) {
            setIfChanged(temp, room.temperature == null ? "--.-°C"
                    : String.format(Locale.US, "%.1f°C", PanelApiClient.normalizeZero(room.temperature)));
            setIfChanged(humidity, room.humidity == null ? "습도 --%"
                    : String.format(Locale.US, "습도 %d%%", Math.round(room.humidity)));
        }
    }

    /** Minimal rounded-square room badges matching BrandTileIcon (Internet) stroke geometry. */
    private static final class RoomIcon extends View {
        private final boolean bedroom;
        private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path glyph = new Path();

        RoomIcon(Context context, boolean bedroom) {
            super(context);
            this.bedroom = bedroom;
            ink.setStrokeCap(Paint.Cap.ROUND);
            ink.setStrokeJoin(Paint.Join.ROUND);
            if (bedroom) {
                // Front-facing double bed: headboard arch + twin pillow arches
                glyph.moveTo(13.5f, 32.0f);
                glyph.lineTo(13.5f, 20.0f);
                glyph.quadTo(13.5f, 15.2f, 18.3f, 15.2f);
                glyph.lineTo(45.7f, 15.2f);
                glyph.quadTo(50.5f, 15.2f, 50.5f, 20.0f);
                glyph.lineTo(50.5f, 32.0f);

                glyph.moveTo(19.2f, 32.0f);
                glyph.lineTo(19.2f, 26.8f);
                glyph.quadTo(19.2f, 23.8f, 22.2f, 23.8f);
                glyph.lineTo(26.3f, 23.8f);
                glyph.quadTo(29.3f, 23.8f, 29.3f, 26.8f);
                glyph.lineTo(29.3f, 32.0f);

                glyph.moveTo(34.7f, 32.0f);
                glyph.lineTo(34.7f, 26.8f);
                glyph.quadTo(34.7f, 23.8f, 37.7f, 23.8f);
                glyph.lineTo(41.8f, 23.8f);
                glyph.quadTo(44.8f, 23.8f, 44.8f, 26.8f);
                glyph.lineTo(44.8f, 32.0f);
            } else {
                // Front-facing lounge sofa: backrest arch + rolled armrests & seat frame
                glyph.moveTo(16.5f, 26.5f);
                glyph.lineTo(16.5f, 21.0f);
                glyph.quadTo(16.5f, 16.0f, 21.5f, 16.0f);
                glyph.lineTo(42.5f, 16.0f);
                glyph.quadTo(47.5f, 16.0f, 47.5f, 21.0f);
                glyph.lineTo(47.5f, 26.5f);

                glyph.moveTo(19.5f, 34.0f);
                glyph.lineTo(19.5f, 29.8f);
                glyph.quadTo(19.5f, 26.5f, 15.0f, 26.5f);
                glyph.quadTo(10.5f, 26.5f, 10.5f, 30.5f);
                glyph.lineTo(10.5f, 39.0f);
                glyph.quadTo(10.5f, 42.8f, 14.3f, 42.8f);
                glyph.lineTo(49.7f, 42.8f);
                glyph.quadTo(53.5f, 42.8f, 53.5f, 39.0f);
                glyph.lineTo(53.5f, 30.5f);
                glyph.quadTo(53.5f, 26.5f, 49.0f, 26.5f);
                glyph.quadTo(44.5f, 26.5f, 44.5f, 29.8f);
                glyph.lineTo(44.5f, 34.0f);
                glyph.close();
            }
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }

        @Override protected void onDraw(Canvas canvas) {
            int w = getWidth();
            int h = getHeight();
            if (w <= 0 || h <= 0) return;
            canvas.save();
            canvas.scale(w / 64f, h / 64f);

            float r = 64f * 0.22f;
            ink.setStyle(Paint.Style.FILL);
            ink.setColor(bedroom ? 0xFF6949E8 : 0xFF2563EB);
            canvas.drawRoundRect(0f, 0f, 64f, 64f, r, r, ink);

            ink.setStyle(Paint.Style.STROKE);
            ink.setStrokeWidth(bedroom ? 4.05f : 4.15f);
            ink.setColor(Color.WHITE);
            canvas.drawPath(glyph, ink);
            if (bedroom) {
                canvas.drawRoundRect(10.0f, 32.0f, 54.0f, 42.8f, 3.8f, 3.8f, ink);
            }
            canvas.drawLine(16.0f, 42.8f, 16.0f, 48.0f, ink);
            canvas.drawLine(48.0f, 42.8f, 48.0f, 48.0f, ink);
            canvas.restore();
        }
    }

    private LinearLayout roomCard(String title, TextView timer, View primary, View detail) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setClipChildren(false);
        card.setClipToPadding(false);
        card.setBackground(rounded(0xEF1E1F24, 25));
        card.setPadding(dp(12), dp(12), dp(12), dp(12));

        TextView heading = secondaryLine(title);
        heading.setTextColor(WHITE);
        heading.setTextSize(17f);
        heading.setIncludeFontPadding(false);
        LinearLayout top = new LinearLayout(this);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.setBaselineAligned(false);
        LinearLayout.LayoutParams badge = new LinearLayout.LayoutParams(dp(25), dp(25));
        badge.setMarginEnd(dp(7));
        top.addView(new RoomIcon(this, timer != null), badge);
        top.addView(heading, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        if (timer != null) top.addView(timer);
        card.addView(top);
        card.addView(primary, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        card.addView(detail, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        lp.setMargins(dp(4), dp(3), dp(4), dp(3));
        card.setLayoutParams(lp);
        return card;
    }

    private LinearLayout controlRow(String appliance, Button... buttons) {
        LinearLayout row = new LinearLayout(this);
        row.setBaselineAligned(false);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setClipChildren(false);
        row.setClipToPadding(false);
        TextView label = secondaryLine(appliance);
        label.setTextSize(12f);
        label.setTextColor(0xFFD5D5DC);
        row.setPadding(0, dp(6), 0, 0);
        row.addView(label, new LinearLayout.LayoutParams(dp(38), ViewGroup.LayoutParams.WRAP_CONTENT));
        for (int i = 0; i < buttons.length; i++) {
            Button button = buttons[i];
            button.setNextFocusLeftId(buttons[Math.max(0, i - 1)].getId());
            button.setNextFocusRightId(buttons[Math.min(buttons.length - 1, i + 1)].getId());
            row.addView(button);
        }
        return row;
    }

    private TextView buildWasherTimer() {
        TextView timer = secondaryLine("");
        timer.setTextSize(14f);
        timer.setTextColor(0xFF85D7FF);
        timer.setIncludeFontPadding(false);
        Drawable washer = new Drawable() {
            private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);
            {
                ink.setColor(0xFF85D7FF);
                ink.setStyle(Paint.Style.STROKE);
                ink.setStrokeWidth(1.6f);
                ink.setStrokeCap(Paint.Cap.ROUND);
            }
            @Override public void draw(Canvas canvas) {
                Rect bounds = getBounds();
                canvas.save();
                canvas.translate(bounds.left, bounds.top);
                canvas.scale(bounds.width() / 20f, bounds.height() / 20f);
                canvas.drawRoundRect(2.6f, 1.5f, 17.4f, 18.5f, 2.5f, 2.5f, ink);
                canvas.drawLine(5.5f, 4.6f, 8f, 4.6f, ink);
                canvas.drawPoint(14.1f, 4.6f, ink);
                canvas.drawCircle(10f, 11.7f, 4.1f, ink);
                canvas.restore();
            }
            @Override public void setAlpha(int alpha) { ink.setAlpha(alpha); }
            @Override public void setColorFilter(ColorFilter filter) { ink.setColorFilter(filter); }
            @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
        };
        washer.setBounds(0, 0, dp(18), dp(18));
        timer.setCompoundDrawablesRelative(washer, null, null, null);
        timer.setCompoundDrawablePadding(dp(5));
        timer.setVisibility(View.GONE);
        return timer;
    }

    private final Runnable washerTick = () -> bindWasher(latestSnapshot);

    private void bindWasher(PanelApiClient.PanelSnapshot snap) {
        handler.removeCallbacks(washerTick);
        if (washerTimer == null) return;
        PanelApiClient.WasherSnapshot washer = snap != null && snap.connected ? snap.washer : null;
        long now = System.currentTimeMillis();
        String left = PanelApiClient.washerTimeLeft(washer, now);
        if (left == null || idle || !panelVisible) {
            washerTimer.setVisibility(View.GONE);
            washerTimer.setContentDescription(null);
            setIfChanged(washerTimer, "");
            return;
        }
        setIfChanged(washerTimer, left);
        washerTimer.setContentDescription("세탁기 " + left + " 남음");
        washerTimer.setVisibility(View.VISIBLE);
        // A 304 response need not redraw the room. Update exactly when the rounded minute changes.
        handler.postDelayed(washerTick, (washer.remainingEndMs - now - 1L) % 60000L + 1L);
    }

    private void scheduleNextPanelPoll() {
        handler.removeCallbacks(pollPanelRunnable);
        if (!panelVisible || isFinishing() || isDestroyed()) return;
        if (idle) {
            handler.postDelayed(pollPanelRunnable, GenieCommandPolicy.PANEL_POLL_MAX_MS);
            return;
        }
        boolean configured = activePanelConfig() != null;
        boolean liveCountdown = washerTimer != null && washerTimer.getVisibility() == View.VISIBLE;
        long delay = GenieCommandPolicy.panelPollDelayMs(
                configured, consecutivePollFailures, unchangedPollCount, liveCountdown);
        handler.postDelayed(pollPanelRunnable, delay);
    }

    private void startPanelPolling() {
        handler.removeCallbacks(pollPanelRunnable);
        consecutivePollFailures = 0;
        unchangedPollCount = 0;
        if (!panelVisible) return;
        if (idle) {
            scheduleNextPanelPoll();
            return;
        }
        if (latestSnapshot != null || lastConnectedSnapshot != null) {
            handler.postDelayed(pollPanelRunnable, 350L);
        } else {
            triggerPanelRefresh(false, false);
        }
    }

    private void scheduleActionVerificationPolls() {
        handler.removeCallbacks(verifyPollFastRunnable);
        handler.removeCallbacks(verifyPollSlowRunnable);
        if (!panelVisible || isFinishing() || isDestroyed()) return;
        handler.postDelayed(verifyPollFastRunnable, 2500L);
        handler.postDelayed(verifyPollSlowRunnable, 8000L);
    }

    private void triggerPanelRefresh(boolean manualToast, boolean fresh) {
        if (manualToast) {
            consecutivePollFailures = 0;
            unchangedPollCount = 0;
        }
        if (pollInFlight) return;
        final PanelApiClient.Config cfg = activePanelConfig();
        if (cfg == null) {
            consecutivePollFailures = 0;
            unchangedPollCount = 0;
            if (!idle) {
                applySnapshotToViews(null);
            }
            if (manualToast) {
                showActionToast("설정 → 홈설정 → 패널 주소 설정에서 주소를 입력해 주세요.");
            }
            scheduleNextPanelPoll();
            return;
        }
        pollInFlight = true;
        final PanelApiClient client = panelApi;
        ioPool.execute(() -> {
            PanelApiClient.PanelSnapshot snap = client.fetchSnapshot(cfg, fresh);
            handler.post(() -> {
                if (client != panelApi || isDestroyed()) return;
                pollInFlight = false;
                latestSnapshot = snap;
                if (!snap.connected) {
                    consecutivePollFailures = Math.min(consecutivePollFailures + 1, 10);
                    unchangedPollCount = 0;
                    if (!idle) {
                        applySnapshotToViews(snap);
                    }
                } else {
                    consecutivePollFailures = 0;
                    if (idle) {
                        lastConnectedSnapshot = snap;
                        appliedUiDigest = null;
                    } else if (snap.uiDigest != null && snap.uiDigest.equals(appliedUiDigest)
                            && !hasOptimisticFan()) {
                        // Same rendered UI snapshot as on screen: nothing to redraw.
                        unchangedPollCount = Math.min(unchangedPollCount + 1, 100);
                        lastConnectedSnapshot = snap;
                    } else {
                        unchangedPollCount = 0;
                        applySnapshotToViews(snap);
                    }
                }
                if (manualToast) {
                    showActionToast(snap.connected
                            ? "실시간 상태를 새로고침했어요."
                            : ("연결 확인 필요: " + snap.errorMessage));
                }
                scheduleNextPanelPoll();
            });
        });
    }

    private void updateConnectionBadge(PanelApiClient.PanelSnapshot snap) {
        renderHeaderConnection(GenieCommandPolicy.headerConnection(
                activePanelConfig() != null, snap == null ? null : snap.connected));
    }

    private void renderHeaderConnection(GenieCommandPolicy.HeaderConnection connection) {
        if (connectionBadgeView == null || renderedConnection == connection) return;
        renderedConnection = connection;
        boolean compact = connection.compactMusic;
        FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) nowPlayingCapsule.getLayoutParams();
        lp.gravity = (compact ? Gravity.END : Gravity.START) | Gravity.CENTER_VERTICAL;
        nowPlayingCapsule.setLayoutParams(lp);
        nowPlayingCapsule.setPadding(dp(compact ? 8 : 12), dp(compact ? 2 : 4),
                dp(compact ? 8 : 12), dp(compact ? 2 : 4));
        nowPlayingStatus.setTextSize(compact ? 14f : 17f);
        nowPlayingPill.requestLayout();

        if (connection == GenieCommandPolicy.HeaderConnection.ONLINE) {
            connectionBadgeView.setVisibility(View.GONE);
            return;
        }
        boolean pending = connection == GenieCommandPolicy.HeaderConnection.CONNECTING;
        GradientDrawable pill = new GradientDrawable();
        pill.setCornerRadius(dp(999));
        pill.setColor(pending ? 0xFF162033 : 0xFF33240B);
        pill.setStroke(dp(1), pending ? 0xFF38BDF8 : 0xFFF59E0B);
        connectionBadgeView.setTextColor(pending ? 0xFF7DD3FC : 0xFFFCD34D);
        connectionBadgeView.setText(connection.label);
        connectionBadgeView.setBackground(pill);
        connectionBadgeView.setVisibility(View.VISIBLE);
    }

    // TextView.setText always invalidates (and may relayout) even for the same text; skip identical writes.
    private static void setIfChanged(TextView view, CharSequence text) {
        if (!TextUtils.equals(view.getText(), text)) view.setText(text);
    }

    private static boolean isCurrentSeoulNight() {
        int hour = Calendar.getInstance(SEOUL_TZ, Locale.US).get(Calendar.HOUR_OF_DAY);
        return hour >= 19 || hour <= 5;
    }

    private void setWeatherGlyphIfChanged(ImageView view, String code, String cond, int sizePx, boolean night) {
        Drawable current = view.getDrawable();
        if (current instanceof WeatherGlyphDrawable
                && ((WeatherGlyphDrawable) current).shows(code, cond, sizePx, night)) {
            return;
        }
        view.setImageDrawable(new WeatherGlyphDrawable(code, cond, sizePx, night));
    }

    private boolean hasOptimisticFan() {
        return SystemClock.elapsedRealtime() < optimisticFanUntilMs;
    }

    private void clearOptimisticForTarget(String targetKey) {
        if ("fan".equals(targetKey)) {
            optimisticFanUntilMs = 0L;
            optimisticFanState = null;
            optimisticFanPct = null;
            optimisticFanOscillating = null;
        }
    }

    private void applyDisconnectedPlaceholders(boolean unconfigured) {
        String sub = unconfigured ? "설정 → 홈설정에서 주소를 입력하세요" : "설정 → 홈설정에서 연결을 확인하세요";
        if (bedroomSecondaryView != null) setIfChanged(bedroomSecondaryView, sub);
        if (ventilationHint != null) setIfChanged(ventilationHint, "");
    }

    private void bindWeather(PanelApiClient.PanelSnapshot snap) {
        if (weatherTempView == null) return;
        boolean live = snap != null && snap.connected;
        boolean showTemp = live && snap.weatherTempC != null;
        boolean showIcon = live && !TextUtils.isEmpty(snap.weatherCondition);
        weatherTempView.setVisibility(showTemp ? View.VISIBLE : View.GONE);
        weatherNowIconView.setVisibility(showIcon ? View.VISIBLE : View.GONE);
        if (showTemp) {
            setIfChanged(weatherTempView, String.format(Locale.US, "%.1f°C",
                    PanelApiClient.normalizeZero(snap.weatherTempC)));
        }
        if (showIcon) {
            setWeatherGlyphIfChanged(weatherNowIconView, snap.weatherConditionCode,
                    snap.weatherCondition, dp(24), isCurrentSeoulNight());
            weatherNowIconView.setContentDescription(
                    (TextUtils.isEmpty(snap.weatherLocation) ? "" : snap.weatherLocation + " ")
                            + snap.weatherCondition);
        }
    }

    private void applySnapshotToViews(PanelApiClient.PanelSnapshot snap) {
        appliedUiDigest = null;
        updateConnectionBadge(snap);
        // The disconnected fallback below must never keep the purifier lit.
        if (livingAir != null) livingAir.bind(PanelApiClient.livingAir(snap));
        bindWeather(snap);
        bindWasher(snap);
        bindFan(snap);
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
            digest = snap.uiDigest;
        }

        if (livingPrimaryView != null && snap.livingRoom != null) {
            livingPrimaryView.bind(snap.livingRoom);
        }
        if (bedroomPrimaryView != null && snap.bedroom != null) {
            bedroomPrimaryView.bind(snap.bedroom);
            Integer co2 = snap.bedroom.co2;
            boolean high = co2 != null && co2 >= 1000;
            setIfChanged(bedroomSecondaryView, co2 == null ? "" : "CO₂ " + co2 + " ppm");
            setIfChanged(ventilationHint, co2 == null ? "" : high ? "환기 권장" : "쾌적");
            bedroomSecondaryView.setTextColor(0xFFC6CFDE);
            ventilationHint.setTextColor(high ? 0xFFFFC78B : 0xFF5DE2C8);
        }
        if (hasOptimisticFan() || (fanSpeed != null && fanSpeed.adjusting())) {
            digest = null;
        }
        appliedUiDigest = digest;
    }

    private interface PanelAction {
        PanelApiClient.ActionResult run(PanelApiClient client, PanelApiClient.Config cfg) throws Exception;
    }

    private void dispatchPanelAction(String targetKey, boolean coalesce, String label,
                                     PanelAction actionTask) {
        final PanelApiClient.Config cfg = activePanelConfig();
        if (cfg == null) {
            configurePanel();
            return;
        }
        if (inFlightTargets.contains(targetKey)) {
            if (coalesce) {
                coalescedTargetActions.put(targetKey, () ->
                        dispatchPanelAction(targetKey, true, label, actionTask));
            } else {
                showActionToast("해당 기기 명령을 전송하고 있어요.");
            }
            return;
        }
        inFlightTargets.add(targetKey);
        coalescedTargetActions.remove(targetKey);
        appliedUiDigest = null;
        setVoicePrompt("⏳ " + label + " 전송 중…");
        final PanelApiClient client = panelApi;
        actionPool.execute(() -> {
            PanelApiClient.ActionResult res;
            try {
                res = actionTask.run(client, cfg);
            } catch (Exception err) {
                res = new PanelApiClient.ActionResult(false,
                        err.getMessage() == null ? "명령 전송 중 오류가 발생했어요." : err.getMessage());
            }
            final PanelApiClient.ActionResult finalRes = res;
            handler.post(() -> {
                if (client != panelApi) return;
                inFlightTargets.remove(targetKey);
                Runnable queued = coalescedTargetActions.remove(targetKey);
                if (inFlightTargets.isEmpty() && queued == null) {
                    setVoicePrompt(null);
                }
                if (isFinishing() || isDestroyed()) return;
                if (!PanelApiClient.Config.sameConnection(cfg, activePanelConfig())) return;
                if (queued != null) {
                    queued.run();
                    return;
                }
                if (finalRes.ok) {
                    showActionToast(label + " · " + finalRes.message);
                    consecutivePollFailures = 0;
                    unchangedPollCount = 0;
                    scheduleActionVerificationPolls();
                } else {
                    clearOptimisticForTarget(targetKey);
                    if (!idle) {
                        applySnapshotToViews(latestSnapshot);
                    }
                    showActionToast(label + " 실패 · " + finalRes.message);
                }
            });
        });
    }

    private void executeScene(String targetKey, String entityId, String label) {
        dispatchPanelAction(targetKey, true, label, (client, cfg) -> {
            JSONObject body = new JSONObject().put("entityId", entityId);
            return client.postActionResult(cfg, "/api/scenes/run", body);
        });
    }

    private PanelApiClient.PanelSnapshot effectiveSnapshot() {
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        if (snap != null && snap.connected) return snap;
        return lastConnectedSnapshot != null ? lastConnectedSnapshot : snap;
    }

    private boolean fanOn(PanelApiClient.FanSnapshot fan) {
        if (hasOptimisticFan() && optimisticFanState != null) {
            return "on".equalsIgnoreCase(optimisticFanState);
        }
        return fan != null && "on".equalsIgnoreCase(fan.state);
    }

    private final class FanSpeedStepper implements StepperHandler {
        private int initial;
        private int draft = -1; // 0 is off. Only the power button can turn a running fan off.

        boolean adjusting() { return draft >= 0; }

        @Override public void onStart(Button btn) {
            initial = draft = currentFanLevel();
        }
        @Override public void onStep(int delta, Button btn) {
            draft = Math.max(initial == 0 ? 0 : 1, Math.min(4, draft + delta));
        }
        @Override public void onConfirm(Button btn) {
            int level = draft;
            draft = -1;
            if (level > 0 && level != initial) controlFan("speed:" + (level * 25), true);
        }
        @Override public void onCancel(Button btn) { draft = -1; }
        @Override public String idleLabel() {
            int level = currentFanLevel();
            return level == 0 ? "풍속 ▲▼" : level + "단 ▲▼";
        }
        @Override public String activeLabel() {
            return draft == 0 ? "▲▼ 꺼짐" : "▲▼ " + draft + "단";
        }
    }

    private void bindFan(PanelApiClient.PanelSnapshot snap) {
        if (fanPowerBtn == null) return;
        PanelApiClient.FanSnapshot fan = snap != null && snap.connected ? snap.fan : null;
        boolean optimistic = hasOptimisticFan();
        boolean known = optimistic || (fan != null && fan.available);
        boolean on = known && fanOn(fan);
        boolean rotating = on && (optimistic && optimisticFanOscillating != null
                ? optimisticFanOscillating : fan != null && Boolean.TRUE.equals(fan.oscillating));
        setIfChanged(fanPowerBtn, !known ? "전원" : on ? "끄기" : "켜기");
        fanPowerBtn.setTextColor(focusText(on ? 0xFF82DECE : WHITE));
        setIfChanged(fanOscBtn, rotating ? "회전 중" : "회전");
        fanOscBtn.setTextColor(focusText(rotating ? 0xFF82DECE : WHITE));
        if (!fanSpeed.adjusting()) setIfChanged(fanSpeedStepperBtn, fanSpeed.idleLabel());
    }

    private int currentFanLevel() {
        PanelApiClient.PanelSnapshot snap = latestSnapshot;
        PanelApiClient.FanSnapshot fan = snap != null && snap.connected ? snap.fan : null;
        if (!fanOn(fan)) return 0;
        Integer pct = hasOptimisticFan() && optimisticFanPct != null
                ? optimisticFanPct : fan == null ? null : fan.percentage;
        if (pct == null || pct <= 28) return 1;
        if (pct <= 55) return 2;
        if (pct <= 82) return 3;
        return 4;
    }

    private void toggleFanPower() {
        PanelApiClient.PanelSnapshot snap = effectiveSnapshot();
        boolean nextOn = !fanOn(snap == null ? null : snap.fan);
        optimisticFanState = nextOn ? "on" : "off";
        if (optimisticFanPct == null && snap != null && snap.fan != null) {
            optimisticFanPct = snap.fan.percentage;
        }
        optimisticFanUntilMs = SystemClock.elapsedRealtime() + OPTIMISTIC_HOLD_MS;
        appliedUiDigest = null;
        bindFan(latestSnapshot);
        controlFan(nextOn ? "turn_on" : "turn_off", true);
    }

    private void toggleFanOscillation() {
        controlFan("oscillate", false);
    }

    private void applyAirconTemperature(boolean bedroom, int degree) {
        PanelApiClient.PanelSnapshot snap = effectiveSnapshot();
        String roomLabel = bedroom ? "안방 에어컨 " : "거실 에어컨 ";
        String targetKey = bedroom ? "bedroom_ac" : "living_ac";
        String sceneId = snap != null ? snap.findAirconTempScene(bedroom, degree) : null;
        if (sceneId == null) {
            if (snap != null && snap.connected) {
                showActionToast("Tuya/Home Assistant에 '" + roomLabel + degree + "도' 장면을 추가하면 바로 연동됩니다.");
                return;
            }
            if (activePanelConfig() == null) {
                configurePanel();
                return;
            }
            sceneId = "scene." + (bedroom ? "anbang" : "geosil") + "_eeokeon_" + degree + "do";
        }
        executeScene(targetKey, sceneId, roomLabel + degree + "°C");
    }

    private void controlFan(String action, boolean coalesce) {
        PanelApiClient.PanelSnapshot snap = effectiveSnapshot();
        if (activePanelConfig() == null) { configurePanel(); return; }
        String fanEntityId = (snap != null && snap.fan != null && !snap.fan.entityId.isEmpty())
                ? snap.fan.entityId : "fan.seonpunggi";

        if ("oscillate".equals(action)) {
            boolean currentlyOsc;
            if (hasOptimisticFan() && optimisticFanOscillating != null) {
                currentlyOsc = optimisticFanOscillating;
            } else {
                currentlyOsc = snap != null && snap.fan != null && Boolean.TRUE.equals(snap.fan.oscillating);
            }
            boolean nextOsc = !currentlyOsc;
            String sceneId = snap != null ? snap.findFanOscillateScene(nextOsc) : null;
            if (sceneId != null) {
                optimisticFanOscillating = nextOsc;
                optimisticFanUntilMs = SystemClock.elapsedRealtime() + OPTIMISTIC_HOLD_MS;
                bindFan(latestSnapshot);
                executeScene("fan", sceneId, "선풍기 회전");
                return;
            }
            if (snap != null && snap.fan != null && snap.fan.supportsOscillate) {
                optimisticFanOscillating = nextOsc;
                optimisticFanUntilMs = SystemClock.elapsedRealtime() + OPTIMISTIC_HOLD_MS;
                bindFan(latestSnapshot);
                dispatchPanelAction("fan", true, "선풍기 회전", (client, cfg) -> {
                    JSONObject body = new JSONObject()
                            .put("entityId", fanEntityId)
                            .put("action", "oscillate")
                            .put("oscillating", nextOsc);
                    return client.postActionResult(cfg, "/api/control", body);
                });
                return;
            }
            if (snap != null && snap.fan != null && snap.fan.swingEntityId != null
                    && !snap.fan.swingOptions.isEmpty()) {
                List<String> opts = snap.fan.swingOptions;
                int idx = snap.fan.swingAngle != null ? opts.indexOf(snap.fan.swingAngle) : -1;
                String nextOpt = opts.get((idx + 1) % opts.size());
                String swingEntity = snap.fan.swingEntityId;
                dispatchPanelAction("fan", true, "선풍기 회전 각도 " + nextOpt + "°", (client, cfg) -> {
                    JSONObject body = new JSONObject()
                            .put("entityId", swingEntity)
                            .put("action", "select_option")
                            .put("option", nextOpt);
                    return client.postActionResult(cfg, "/api/control", body);
                });
                return;
            }
            showActionToast("선풍기 전원을 켠 뒤 회전하거나 Tuya에 '선풍기 회전' 장면을 추가해 주세요.");
            return;
        }

        if (action != null && action.startsWith("speed:")) {
            int pct = Integer.parseInt(action.substring("speed:".length()));
            optimisticFanState = "on";
            optimisticFanPct = pct;
            optimisticFanUntilMs = SystemClock.elapsedRealtime() + OPTIMISTIC_HOLD_MS;
            appliedUiDigest = null;
            bindFan(latestSnapshot);
            dispatchPanelAction("fan", true, "선풍기 풍속 " + pct + "%", (client, cfg) -> {
                JSONObject body = new JSONObject()
                        .put("entityId", fanEntityId)
                        .put("action", "set_percentage")
                        .put("percentage", pct);
                return client.postActionResult(cfg, "/api/control", body);
            });
            return;
        }

        String label = "turn_off".equals(action) ? "선풍기 끄기" : "선풍기 켜기";
        dispatchPanelAction("fan", coalesce, label, (client, cfg) -> {
            JSONObject body = new JSONObject()
                    .put("entityId", fanEntityId)
                    .put("action", action);
            return client.postActionResult(cfg, "/api/control", body);
        });
    }

    private void openHomeSettingsMenu() {
        SettingsPane page = new SettingsPane(this, "홈설정");
        page.action("패널 주소 설정", this::configurePanel);
        if (BRIGHTNESS_IN_HOME_MENU) page.action("화면 밝기 조절", this::openBrightnessPane);
        if (hasIrRemote()) page.action("가전 IR 리모컨", () -> openIrRemote(this));
        page.action("연결 상태 확인", () -> showConnectionStatus(
                latestSnapshot != null && latestSnapshot.connected ? "연결됨" : "확인 필요"));
        page.action("실시간 데이터 새로고침", () -> {
            page.dismiss();
            triggerPanelRefresh(true, true);
        });
        page.show();
    }

    private int[] panelWindowBounds() {
        if (dashboardView == null || !dashboardView.isLaidOut()) return null;
        int[] origin = new int[2];
        dashboardView.getLocationOnScreen(origin);
        int left = origin[0] + dashboardView.getChildAt(0).getWidth() + dp(4);
        // Leave 28dp above the picture for the title and actions, not over the video.
        return GenieCommandPolicy.fitAppWindow(left, origin[1] + dp(3 + 28),
                origin[0] + dashboardView.getWidth() - dp(4),
                origin[1] + dashboardView.getHeight() - dp(3));
    }

    String shortcutOrder(int[] order) {
        return shortcutOrder(quickSlots, order);
    }

    private void launchDedicatedKey(int tile) {
        int slot = quickSlots.position(mediaTiles, QuickSlots.tile(tile));
        if (slot >= 0) launchTile(mediaTiles[slot]);
        else if (!throttleUiLaunch()) launchServiceTile(tile, null);
    }

    private void launchTile(int index) {
        launchTile(index, supportsPanelWindow());
    }

    void launchTile(int index, boolean windowed) {
        if (throttleUiLaunch()) return;
        if (index < 0 || index >= QuickSlots.MAX) return;
        int position = editor == null ? -1 : editor.positionOf(index);
        if (position < 0) {
            Toast.makeText(this, "이 TV에서 제공하지 않는 앱입니다.", Toast.LENGTH_SHORT).show();
            return;
        }
        lastMediaTile = position;
        String key = quickSlots.get(index);
        int tile = QuickSlots.tileId(key);
        if (tile < 0) {
            Intent target = customIntent(key);
            if (target == null) {
                message("앱을 열 수 없습니다. 앱 목록에서 다른 앱을 길게 눌러 이 자리에 지정하세요.");
            } else if (key.startsWith("pkg:")) {
                if (!tryOpenIntent(target, true, windowed ? panelWindowBounds() : null))
                    message("앱을 열 수 없습니다.");
            } else {
                startActivity(target);
            }
            return;
        }
        launchServiceTile(tile, windowed ? panelWindowBounds() : null);
    }

    private void launchServiceTile(int index, int[] bounds) {
        // Give installed music players the first chance to resume their queue on both builds.
        boolean music = index == 4;
        if (!music && openStockBrowserTile(index)) return;
        for (Intent target : nativeAppLaunchIntents(index)) {
            if (tryOpenIntent(target, true, bounds)) return;
        }
        if (music && openStockBrowserTile(index)) return;
        if (GenieCommandPolicy.TILE_FALLBACK_URLS[index] == null) {
            message("모바일 넷플릭스를 열 수 없습니다.");
            return;
        }
        Intent intent = tileWebsite(index);
        if (tryOpenIntent(intent, true, bounds)) return;
        intent.setPackage(null);
        if (!tryOpenIntent(intent, true, bounds)) message("이 기능을 실행할 앱을 찾지 못했어요.");
    }

    @Override
    void openIntent(Intent intent) {
        if (!tryOpenIntent(intent, false, null)) message("이 기능을 실행할 앱을 찾지 못했어요.");
    }

    private boolean tryOpenIntent(Intent intent, boolean media, int[] bounds) {
        try {
            setVoicePrompt(null);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            // Reopen an existing music task in place. HOME leaves playback with its
            // own foreground service, including tracks paused by the listener.
            if (intent.getComponent() == null
                    || !GenieCommandPolicy.isMusicPackage(intent.getComponent().getPackageName())) {
                intent.addFlags(Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
            }
            ActivityOptions options = ActivityOptions.makeCustomAnimation(this, 0, 0);
            if (media && supportsPanelWindow()) {
                try {
                    String pkg = intent.getComponent() == null ? intent.getPackage()
                            : intent.getComponent().getPackageName();
                    startActivity(intent, mediaOptions(options, bounds, pkg));
                    if (bounds != null) {
                        int app = editor.appAt(lastMediaTile);
                        announcePanelWindow(intent, bounds, quickLabel(app), homeTileIcons[app]);
                    }
                    return true;
                } catch (IllegalArgumentException | SecurityException unsupported) {
                    // A target can reject multi-window. Preserve the standard launch path.
                    options = ActivityOptions.makeCustomAnimation(this, 0, 0);
                }
            }
            startActivity(intent, options.toBundle());
            return true;
        } catch (android.content.ActivityNotFoundException | SecurityException error) {
            return false;
        }
    }

    private void setVoicePrompt(String promptText) {
        if (voiceOverlayPill == null) return;
        if (promptText == null || promptText.isEmpty()) {
            voiceOverlayPill.setText("");
            voiceOverlayPill.setVisibility(View.GONE);
        } else {
            voiceOverlayPill.setText(promptText);
            voiceOverlayPill.setVisibility(View.VISIBLE);
        }
    }

    private GradientDrawable nowPlayingCapsuleSurface(boolean playing) {
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(playing ? 0xFF193155 : CARD);
        bg.setCornerRadius(dp(16));
        bg.setStroke(0, CARD);
        return bg;
    }

    private void onMediaSessionUpdate(boolean visible, boolean playing, String displayLabel, String packageName) {
        String safeLabel = displayLabel == null ? "" : displayLabel;
        boolean effectiveVisible = visible && !safeLabel.isEmpty();
        if (nowPlayingVisible == effectiveVisible
                && nowPlayingPlaying == playing
                && TextUtils.equals(nowPlayingLabel, safeLabel)) {
            if (nowPlayingCapsule != null && (appliedNowPlayingStyle != 0 || !effectiveVisible)) {
                int expectedVis = effectiveVisible ? View.VISIBLE : View.GONE;
                if (nowPlayingCapsule.getVisibility() == expectedVis) {
                    return;
                }
            }
        }
        nowPlayingVisible = effectiveVisible;
        nowPlayingPlaying = playing;
        nowPlayingLabel = safeLabel;
        updateNowPlayingPillUi();
    }

    private void updateNowPlayingPillUi() {
        if (nowPlayingCapsule == null) return;
        if (!nowPlayingVisible || nowPlayingLabel.isEmpty()) {
            nowPlayingPill.setSelected(false);
            nowPlayingCapsule.setVisibility(View.GONE);
            nowPlayingCapsule.setContentDescription(null);
            setIfChanged(nowPlayingPill, "");
            appliedNowPlayingStyle = 0;
            return;
        }

        int targetStyle = nowPlayingPlaying ? 1 : 2;
        if (appliedNowPlayingStyle != targetStyle) {
            nowPlayingCapsule.setBackground(nowPlayingCapsuleSurface(nowPlayingPlaying));
            nowPlayingStatus.setText(GenieCommandPolicy.playbackSymbol(nowPlayingPlaying));
            nowPlayingStatus.setTextColor(nowPlayingPlaying ? 0xFF7DD3FC : 0xFFCBD5E1);
            nowPlayingPill.setTextColor(nowPlayingPlaying ? 0xFFE0F2FE : 0xFFCBD5E1);
            appliedNowPlayingStyle = targetStyle;
        }
        setIfChanged(nowPlayingPill, nowPlayingLabel);
        nowPlayingCapsule.setContentDescription((nowPlayingPlaying ? "재생 중 " : "일시정지 ") + nowPlayingLabel);
        nowPlayingCapsule.setVisibility(View.VISIBLE);
        // Marquee requires selection, not D-pad focus. TextView scrolls only when the text overflows.
        nowPlayingPill.setSelected(true);
    }

    private void syncPanelConfig() {
        if (!PanelApiClient.Config.sameConnection(displayedConfig, activePanelConfig())) {
            onPanelConfigChanged();
        }
    }

    @Override
    void onPanelConfigChanged() {
        super.onPanelConfigChanged();
        displayedConfig = activePanelConfig();
        // An old in-flight fetch must not repopulate the new panel's session or UI.
        panelApi = new PanelApiClient();
        pollInFlight = false;
        inFlightTargets.clear();
        coalescedTargetActions.clear();
        latestSnapshot = null;
        lastConnectedSnapshot = null;
        clearOptimisticForTarget("fan");
        discardHomeRoot();
        showHome();
    }

    private void showIdle() {
        dismissVoice();
        if (editor != null) editor.cancel();
        removeSettingsPane();
        if (!idle) hdmiPower(true);
        idle = true;
        handler.removeCallbacks(washerTick);
        homeMediaRow = null;
        applyIdlePowerProfile(true);
        getWindow().setFormat(PixelFormat.RGBA_8888);

        StandbyClockView clock = new StandbyClockView(this, "전원 버튼이나 방향키를 누르면 홈으로 돌아갑니다");
        // Manual standby already owns the dim clock until the user wakes it.
        clock.setKeepScreenOn(true);
        clock.setFocusable(true);
        clock.setOnClickListener(v -> returnFromIdle());
        setContentView(clock);
        clock.requestFocus();
        scheduleNextPanelPoll();
    }

    private void adjustStreamVolumeWithFeedback(int direction) {
        AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        if (am == null) return;
        am.adjustStreamVolume(AudioManager.STREAM_MUSIC, direction, AudioManager.FLAG_SHOW_UI);
        int cur = am.getStreamVolume(AudioManager.STREAM_MUSIC);
        int max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
        persistMediaVolume();
        showVolumeToast("음량 " + cur + " / " + max);
    }

    private void persistMediaVolume() {
        if (getApplication() instanceof VolumePersistence) {
            ((VolumePersistence) getApplication()).persistCurrentIfNonZero();
        }
    }

    private void message(String text) {
        showNotice("안내", text);
    }

    @Override
    void onRemoteShortcut(HomeRemotePolicy shortcut) {
        returnToHome();
        if (shortcut == HomeRemotePolicy.ANDROID_SETTINGS) {
            openIntent(new Intent(Settings.ACTION_SETTINGS));
        }
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (voiceKey(event)) return true;
        if (activePane() != null) return super.dispatchKeyEvent(event);
        if (handleRemoteShortcut(event)) return true;
        if (event.getAction() == KeyEvent.ACTION_DOWN && idle) {
            idleWakeKeyDownTime = event.getDownTime();
            returnFromIdle();
            return true;
        }
        if (event.getDownTime() == idleWakeKeyDownTime) {
            if (event.getAction() == KeyEvent.ACTION_UP) idleWakeKeyDownTime = -1;
            return true;
        }
        if (lastConsumedEnterDownTime > 0 && event.getDownTime() == lastConsumedEnterDownTime) {
            int kc = event.getKeyCode();
            if (kc == KeyEvent.KEYCODE_DPAD_CENTER
                    || kc == KeyEvent.KEYCODE_ENTER
                    || kc == KeyEvent.KEYCODE_NUMPAD_ENTER) {
                if (event.getAction() == KeyEvent.ACTION_UP) {
                    lastConsumedEnterDownTime = -1L;
                    return true;
                }
                if (event.getRepeatCount() > 0) {
                    return true;
                }
            }
        }
        if (!idle && editor != null && editor.dispatch(event)) return true;
        return super.dispatchKeyEvent(event);
    }

    @Override
    public boolean onKeyDown(int code, KeyEvent event) {
        if (activePane() != null) return super.onKeyDown(code, event);
        if (code == KeyEvent.KEYCODE_9 || code == KeyEvent.KEYCODE_NUMPAD_9) {
            long now = SystemClock.elapsedRealtime();
            nineCount = (now - lastNineAtMs <= 3000L) ? (nineCount + 1) : 1;
            lastNineAtMs = now;
            if (nineCount >= 4) {
                nineCount = 0;
                showHome();
                showActionToast("홈으로 복귀했어요.");
                return true;
            }
        } else {
            nineCount = 0;
        }

        if (code == KeyEvent.KEYCODE_TV || code == KeyEvent.KEYCODE_F3) {
            if (event.getRepeatCount() == 0) returnToHome();
            return true;
        }

        // Resolve the ordered row before the secondary actions of 0, 8 and #.
        int digit = code >= KeyEvent.KEYCODE_0 && code <= KeyEvent.KEYCODE_9
                ? code - KeyEvent.KEYCODE_0
                : code >= KeyEvent.KEYCODE_NUMPAD_0 && code <= KeyEvent.KEYCODE_NUMPAD_9
                ? code - KeyEvent.KEYCODE_NUMPAD_0 : -1;
        int number = digit == 0 ? 10 : digit;
        if (code == KeyEvent.KEYCODE_STAR || code == KeyEvent.KEYCODE_NUMPAD_MULTIPLY) number = 11;
        if (code == KeyEvent.KEYCODE_POUND) number = 12;
        if (number > 0 && number <= mediaTiles.length) {
            if (event.getRepeatCount() == 0 && !event.isCanceled()) launchTile(editor.appAt(number - 1));
            return true;
        }

        // Remote menu / settings / guide keys
        if (code == KeyEvent.KEYCODE_MENU
                || code == KeyEvent.KEYCODE_F6
                || code == KeyEvent.KEYCODE_POUND) {
            if (event.getRepeatCount() == 0) openHomeSettingsMenu();
            return true;
        }
        if (code == KeyEvent.KEYCODE_GUIDE) {
            if (event.getRepeatCount() == 0) triggerPanelRefresh(true, true);
            return true;
        }
        if (code == KeyEvent.KEYCODE_F8 || code == KeyEvent.KEYCODE_0) {
            if (event.getRepeatCount() == 0) showIdle();
            return true;
        }

        if (event.getRepeatCount() == 0) {
            if (code == KeyEvent.KEYCODE_8 || code == KeyEvent.KEYCODE_NUMPAD_8) {
                Intent appList = appListIntent();
                if (appList != null) {
                    startActivity(appList);
                    return true;
                }
            }
            if (code == KeyEvent.KEYCODE_PROG_YELLOW || code == KeyEvent.KEYCODE_F11) {
                launchDedicatedKey(1);
                return true;
            }
            if (code == KeyEvent.KEYCODE_MUSIC) {
                launchDedicatedKey(4);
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
        if (code == KeyEvent.KEYCODE_MEDIA_PREVIOUS) {
            if (event.getRepeatCount() == 0) skipTrackedMediaPrevious();
            return true;
        }
        if (code == KeyEvent.KEYCODE_MEDIA_NEXT) {
            if (event.getRepeatCount() == 0) skipTrackedMediaNext();
            return true;
        }
        if (code == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE) {
            if (event.getRepeatCount() == 0) toggleTrackedMediaPlayPause();
            return true;
        }

        return super.onKeyDown(code, event);
    }

    @Override
    protected void onStart() {
        super.onStart();
        // A focused app window can pause the still-visible dashboard.
        syncPanelConfig();
        if (!idle && homeRoot == null) showHome();
        panelVisible = true;
        bindWasher(latestSnapshot);
        startMediaSessionTracking(this::onMediaSessionUpdate);
        startPanelPolling();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (!hiddenShortcuts().equals(savedHidden)
                || !TextUtils.equals(savedQuickApps, panelPrefs().getString(QuickSlots.PREF, null))
                || !TextUtils.equals(savedOrder, panelPrefs().getString(HomeLayoutEditor.APPS, null))) {
            homeIconsStale = true;
            if (!idle && homeMediaRow != null) {
                boolean returnToList = appListButton != null && appListButton.hasFocus();
                showHome();
                if (returnToList && appListButton != null) appListButton.requestFocus();
            }
        }
        hdmiListen(() -> { if (!idle && hasWindowFocus()) showIdle(); },
                () -> { if (idle && hasWindowFocus()) returnFromIdle(); });
        syncPanelConfig();
        applyIdlePowerProfile(idle);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) refreshOptionalTile();
        if (!hasFocus) {
            if (editor != null) editor.cancel();
            // A system dialog can take window focus while the button retains view focus.
            dismissVoice();
            cancelFanSpeedEdit();
        }
    }

    @Override
    protected void onPause() {
        hdmiStop();
        if (editor != null) editor.cancel();
        recordIdlePowerState(false);
        setVoicePrompt(null);
        persistMediaVolume();
        super.onPause();
    }

    @Override
    protected void onStop() {
        panelVisible = false;
        handler.removeCallbacks(washerTick);
        stopMediaSessionTracking();
        handler.removeCallbacks(pollPanelRunnable);
        handler.removeCallbacks(verifyPollFastRunnable);
        handler.removeCallbacks(verifyPollSlowRunnable);
        super.onStop();
    }

    @Override
    public void onTrimMemory(int level) {
        super.onTrimMemory(level);
        if (!panelVisible && level >= ComponentCallbacks2.TRIM_MEMORY_BACKGROUND) {
            discardHomeRoot();
            homeMediaRow = null;
            homeRootMediaRow = null;
            homeStepperResets.clear();
        }
    }

    @Override
    protected void onDestroy() {
        if (editor != null) editor.cancel();
        panelVisible = false;
        handler.removeCallbacks(washerTick);
        stopMediaSessionTracking();
        handler.removeCallbacks(pollPanelRunnable);
        handler.removeCallbacks(verifyPollFastRunnable);
        handler.removeCallbacks(verifyPollSlowRunnable);
        cancelVolumeToast();
        unregisterReceiver(packageChangedReceiver);
        ioPool.shutdownNow();
        actionPool.shutdownNow();
        unregisterHomeBack();
        super.onDestroy();
    }
}
