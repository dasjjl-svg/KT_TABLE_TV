package org.ct1105.homepanel.tv;

import android.Manifest;
import android.content.ContentUris;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.ContentObserver;
import android.database.Cursor;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.provider.Settings;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import static org.ct1105.homepanel.tv.PanelActivity.*;

/** Photos and wallpaper selection share the same TV gallery. */
public final class PhotoGalleryActivity extends HomePlatform {
    private static final int ACCESS = 12;
    private static final String READ = Build.VERSION.SDK_INT >= 33
            ? Manifest.permission.READ_MEDIA_IMAGES : Manifest.permission.READ_EXTERNAL_STORAGE;
    private static final String LIMITED = Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED;
    private static final Uri IMAGES = Build.VERSION.SDK_INT >= 29
            ? MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
            : MediaStore.Images.Media.EXTERNAL_CONTENT_URI;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newFixedThreadPool(2);
    private final Runnable refresh = this::refreshLocal;
    private final ContentObserver observer = new ContentObserver(ui) {
        @Override public void onChange(boolean selfChange) {
            ui.removeCallbacks(refresh);
            ui.postDelayed(refresh, 300);
        }
    };
    private final Runnable poll = new Runnable() {
        @Override public void run() {
            if (!started) return;
            checkMount();
            ui.postDelayed(this, 1000);
        }
    };
    private FrameLayout root;
    private LinearLayout browser;
    private TextView back, access, message, usbStatus;
    private PhotoGrid grid;
    private UsbPhotoViewer viewer;
    private Future<?> usbScan, localScan;
    private List<Uri> photos = Collections.emptyList();
    private List<File> usb = Collections.emptyList();
    private boolean started, picking, observing, viewingUsb, requesting, readError;
    private long device = -2;
    private int generation, usbTicket, localTicket, position;

    static Intent intent(Context context, boolean wallpaper) {
        return new Intent(context, PhotoGalleryActivity.class).putExtra("wallpaper", wallpaper);
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        picking = getIntent().getBooleanExtra("wallpaper", false);
        root = new FrameLayout(this);
        root.setBackgroundColor(0xff10141d);
        browser = new LinearLayout(this);
        browser.setOrientation(LinearLayout.VERTICAL);
        browser.setPadding(dp(26), dp(9), dp(26), dp(10));
        browser.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(dp(26) + insets.getSystemWindowInsetLeft(), dp(9) + insets.getSystemWindowInsetTop(),
                    dp(26) + insets.getSystemWindowInsetRight(), dp(10) + insets.getSystemWindowInsetBottom());
            return insets;
        });
        root.addView(browser);
        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(6), 0, dp(6), 0);
        back = action("‹", this::back);
        back.setTextSize(30);
        back.setPadding(0, 0, 0, 0);
        back.setContentDescription("뒤로");
        bar.addView(back, dp(38), dp(38));
        TextView title = text(picking ? "사진  ·  배경화면 선택" : "사진", 27);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setPadding(dp(16), 0, 0, 0);
        bar.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        usbStatus = text("", 15);
        usbStatus.setTextColor(ACCENT);
        usbStatus.setPadding(0, 0, dp(12), 0);
        bar.addView(usbStatus);
        access = action("사진 접근 허용", this::requestImages);
        access.setVisibility(View.GONE);
        bar.addView(access, -2, dp(38));
        if (!picking) {
            TextView restore = action("기본 배경 복원", () -> HomeWallpaper.choose(this, null));
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-2, dp(38));
            params.setMarginStart(dp(10));
            bar.addView(restore, params);
            HomeWallpaper.bindRestore(restore);
        }
        browser.addView(bar, -1, dp(62));
        message = text("", 20);
        message.setGravity(Gravity.CENTER);
        message.setPadding(0, 0, 0, dp(62));
        browser.addView(message, new LinearLayout.LayoutParams(-1, 0, 1));
        grid = new PhotoGrid(this, this::open);
        grid.setVisibility(View.GONE);
        browser.addView(grid, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);
        registerHomeBack(this::back);
        if (state == null && !canRead() && !getPreferences(0).getBoolean("asked", false)) requestImages();
    }

    private int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }

    private TextView text(String label, int size) {
        TextView v = new TextView(this);
        v.setText(label);
        v.setTextSize(size);
        v.setTextColor(WHITE);
        v.setIncludeFontPadding(false);
        return v;
    }

    private TextView action(String label, Runnable click) {
        TextView v = text(label, 15);
        v.setPadding(dp(18), 0, dp(18), 0);
        v.setGravity(Gravity.CENTER);
        v.setFocusable(true);
        v.setOnClickListener(button -> click.run());
        StateListDrawable bg = new StateListDrawable();
        for (int color : new int[] {BLUE, KEY}) {
            GradientDrawable shape = new GradientDrawable();
            shape.setCornerRadius(dp(19));
            shape.setColor(color);
            bg.addState(color == BLUE ? new int[] {android.R.attr.state_focused} : new int[0], shape);
        }
        v.setBackground(bg);
        return v;
    }

    private boolean allowed(String permission) {
        return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    private boolean canRead() {
        return allowed(READ) || Build.VERSION.SDK_INT >= 34 && allowed(LIMITED);
    }

    private void requestImages() {
        if (requesting) return;
        if (!canRead() && getPreferences(0).getBoolean("asked", false)
                && !shouldShowRequestPermissionRationale(READ)) {
            startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:" + getPackageName())));
            return;
        }
        requesting = true;
        getPreferences(0).edit().putBoolean("asked", true).apply();
        requestPermissions(Build.VERSION.SDK_INT >= 34 ? new String[] {READ, LIMITED}
                : new String[] {READ}, ACCESS);
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request != ACCESS) return;
        requesting = false;
        refreshLocal();
    }

    private void refreshLocal() {
        if (!started) return;
        int ticket = ++localTicket;
        if (localScan != null) localScan.cancel(true);
        localScan = null;
        access.setVisibility(allowed(READ) ? View.GONE : View.VISIBLE);
        access.setText(canRead() ? "사진 추가 허용" : "사진 접근 허용");
        if (!canRead()) {
            photos = Collections.emptyList();
            display();
            return;
        }
        if (!observing) {
            getContentResolver().registerContentObserver(MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                    true, observer);
            observing = true;
        }
        localScan = worker.submit(() -> {
            List<Uri> images = new ArrayList<>();
            String id = MediaStore.Images.Media._ID;
            boolean error = false;
            try (Cursor c = getContentResolver().query(IMAGES, new String[] {id}, null, null,
                    MediaStore.Images.Media.DATE_ADDED + " DESC, " + id + " DESC")) {
                if (c == null) error = true;
                else while (c.moveToNext()) {
                    if (Thread.currentThread().isInterrupted()) return;
                    images.add(ContentUris.withAppendedId(IMAGES, c.getLong(0)));
                }
            } catch (RuntimeException unavailable) { error = true; }
            boolean failed = error;
            ui.post(() -> {
                if (!started || ticket != localTicket) return;
                localScan = null;
                photos = images;
                readError = failed;
                display();
            });
        });
        display();
    }

    private void checkMount() {
        long found = UsbMediaActivity.mountedDevice();
        int mount = UsbMusicService.mountGeneration;
        if (found == device && mount == generation) return;
        device = found;
        generation = mount;
        int ticket = ++usbTicket;
        if (usbScan != null) usbScan.cancel(true);
        usbScan = null;
        usb = Collections.emptyList();
        usbStatus.setText(found >= 0 ? "USB 사진을 찾고 있습니다…" : "");
        if (viewer != null && viewingUsb) closeViewer();
        display();
        if (found < 0) return;
        usbScan = worker.submit(() -> {
            List<File> result;
            try { result = UsbPlaylist.photos(UsbPlaylist.ROOT); }
            catch (IOException | RuntimeException failure) { result = null; }
            List<File> files = result;
            ui.post(() -> {
                if (!started || ticket != usbTicket) return;
                checkMount();
                if (ticket != usbTicket) return;
                usbScan = null;
                if (files != null) usb = files;
                usbStatus.setText(files == null ? "USB를 읽을 수 없습니다" :
                        files.isEmpty() ? "USB에 사진이 없습니다" : "");
                display();
            });
        });
    }

    private void display() {
        if (viewer != null) return;
        boolean empty = photos.isEmpty() && usb.isEmpty();
        boolean focus = !grid.isShown() || grid.isFocused();
        grid.submit(usb, device, photos);
        grid.setVisibility(empty ? View.GONE : View.VISIBLE);
        message.setVisibility(empty ? View.VISIBLE : View.GONE);
        if (!empty) {
            if (focus) grid.requestFocus();
        } else {
            message.setText(requesting || localScan != null ? "사진을 불러오는 중…" :
                    !canRead() ? "기기에 저장된 사진을 보려면 사진 접근을 허용하세요." :
                    readError ? "기기 사진을 읽을 수 없습니다." : "표시할 사진이 없습니다.");
            (access.getVisibility() == View.VISIBLE ? access : back).requestFocus();
        }
    }

    private List<?> viewing;
    private void open(boolean external, int index) {
        if (external) checkMount();
        List<?> source = external ? usb : photos;
        if (viewer != null || index < 0 || index >= source.size()) return;
        viewing = source;
        viewingUsb = external;
        browser.setVisibility(View.GONE);
        viewer = new UsbPhotoViewer(this, () -> move(-1), () -> move(1), this::back,
                picking ? () -> {
                    if (!isFinishing() && !isDestroyed()) {
                        setResult(RESULT_OK);
                        finish();
                    }
                } : null);
        root.addView(viewer);
        show(index);
    }

    private void move(int delta) {
        if (viewing.size() > 1) show((position + delta + viewing.size()) % viewing.size());
    }

    private void show(int index) {
        position = index;
        if (viewingUsb) viewer.show((File) viewing.get(index), device, index, viewing.size());
        else viewer.show((Uri) viewing.get(index), index, viewing.size());
    }

    private void closeViewer() {
        Object last = viewing.get(position);
        viewer.close();
        root.removeView(viewer);
        viewer = null;
        viewing = null;
        browser.setVisibility(View.VISIBLE);
        if (!started) return;
        display();
        int current = (viewingUsb ? usb : photos).indexOf(last);
        if (current >= 0) grid.select(viewingUsb, current);
    }

    private void back() {
        if (viewer != null) closeViewer();
        else finish();
    }

    @Override public void onBackPressed() { back(); }
    @Override public boolean onKeyUp(int code, KeyEvent event) {
        if (code != KeyEvent.KEYCODE_ESCAPE) return super.onKeyUp(code, event);
        if (!event.isCanceled()) back();
        return true;
    }

    @Override protected void onStart() {
        super.onStart();
        started = true;
        refreshLocal();
        poll.run();
    }

    @Override protected void onStop() {
        started = false;
        if (observing) getContentResolver().unregisterContentObserver(observer);
        observing = false;
        ++usbTicket;
        ++localTicket;
        if (usbScan != null) usbScan.cancel(true);
        if (localScan != null) localScan.cancel(true);
        device = -2;
        ui.removeCallbacksAndMessages(null);
        if (viewer != null) closeViewer();
        grid.clearImages();
        super.onStop();
    }

    @Override protected void onDestroy() {
        unregisterHomeBack();
        worker.shutdownNow();
        grid.close();
        super.onDestroy();
    }
}
