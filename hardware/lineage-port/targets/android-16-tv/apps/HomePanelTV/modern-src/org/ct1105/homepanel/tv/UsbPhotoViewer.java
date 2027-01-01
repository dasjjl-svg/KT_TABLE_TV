package org.ct1105.homepanel.tv;

import android.app.Dialog;
import android.content.Context;
import android.content.res.AssetFileDescriptor;
import android.graphics.Bitmap;
import android.graphics.ImageDecoder;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.system.ErrnoException;
import android.system.Os;
import android.text.TextUtils;
import android.util.DisplayMetrics;
import android.util.Size;
import android.view.Gravity;
import android.view.KeyEvent;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.File;
import java.io.FileDescriptor;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import static org.ct1105.homepanel.tv.PanelActivity.*;

/** One fullscreen photo. The host owns the list, mount lifetime and current index. */
final class UsbPhotoViewer extends FrameLayout {
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final ImageView image;
    private final TextView title, position, status, wallpaper;
    private final LinearLayout info;
    private final Runnable hide;
    private final Runnable onWallpaperSaved;
    private Dialog confirmation;
    private Bitmap currentPhoto;
    private Future<?> pending;
    private int generation;

    UsbPhotoViewer(Context context, Runnable previous, Runnable next, Runnable back,
                   Runnable onWallpaperSaved) {
        super(context);
        this.onWallpaperSaved = onWallpaperSaved;
        setBackgroundColor(CANVAS);
        setFocusableInTouchMode(true);
        image = new ImageView(context);
        image.setScaleType(ImageView.ScaleType.FIT_CENTER);
        addView(image, new LayoutParams(-1, -1));
        status = label(19, WHITE);
        addView(status, new LayoutParams(-2, -2, Gravity.CENTER));

        info = new LinearLayout(context);
        info.setGravity(Gravity.CENTER_VERTICAL);
        info.setPadding(dp(28), dp(36), dp(16), dp(14));
        info.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                new int[] {0x00000000, 0xb3000000, 0xe6000000}));
        // Keep the name readable when the window is too narrow for a single row.
        boolean compact = getResources().getConfiguration().screenWidthDp < 820;
        if (compact) info.setOrientation(LinearLayout.VERTICAL);
        LinearLayout caption = new LinearLayout(context);
        caption.setGravity(Gravity.CENTER_VERTICAL);
        info.addView(caption, compact ? new LinearLayout.LayoutParams(-1, -2)
                : new LinearLayout.LayoutParams(0, -2, 1));
        position = label(16, ACCENT);
        position.setPadding(0, 0, dp(18), 0);
        caption.addView(position);
        title = label(19, WHITE);
        title.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        caption.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        wallpaper = label(15, WHITE);
        wallpaper.setText("↑  홈 배경화면 설정");
        wallpaper.setContentDescription("홈 배경화면 설정, 리모컨 위쪽 방향키");
        wallpaper.setGravity(Gravity.CENTER);
        wallpaper.setPadding(dp(18), 0, dp(18), 0);
        wallpaper.setBackground(pill(BLUE, KEY));
        wallpaper.setOnClickListener(v -> chooseWallpaper());
        wallpaper.setFocusable(false);
        wallpaper.setVisibility(GONE);
        LinearLayout.LayoutParams action = new LinearLayout.LayoutParams(-2, dp(44));
        action.setMargins(dp(16), 0, dp(6), 0);
        caption.addView(wallpaper, action);
        LinearLayout controls = new LinearLayout(context);
        controls.setGravity(Gravity.END);
        info.addView(controls, compact ? -1 : -2, -2);
        if (previous != null) addControl(controls, "← 이전", previous);
        if (next != null) addControl(controls, "다음 →", next);
        addControl(controls, "확인  정보", this::performClick);
        addControl(controls, "뒤로  목록", back);
        addView(info, new LayoutParams(-1, -2, Gravity.BOTTOM));
        hide = () -> info.setVisibility(GONE);
        setOnClickListener(v -> reveal(info.getVisibility() != VISIBLE));
        setOnKeyListener((v, key, event) -> {
            boolean pressed = event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0;
            switch (key) {
                case KeyEvent.KEYCODE_DPAD_LEFT: case KeyEvent.KEYCODE_MEDIA_PREVIOUS:
                    if (pressed && previous != null) previous.run();
                    return true;
                case KeyEvent.KEYCODE_DPAD_RIGHT: case KeyEvent.KEYCODE_MEDIA_NEXT:
                    if (pressed && next != null) next.run();
                    return true;
                case KeyEvent.KEYCODE_DPAD_UP:
                    if (pressed) chooseWallpaper();
                    return true;
                case KeyEvent.KEYCODE_DPAD_CENTER: case KeyEvent.KEYCODE_ENTER:
                case KeyEvent.KEYCODE_NUMPAD_ENTER: case KeyEvent.KEYCODE_INFO:
                    if (pressed) performClick();
                    return true;
                case KeyEvent.KEYCODE_BACK: case KeyEvent.KEYCODE_ESCAPE:
                    if (event.getAction() == KeyEvent.ACTION_UP && !event.isCanceled()) back.run();
                    return true;
                default: return false;
            }
        });
    }

    private void chooseWallpaper() {
        Bitmap photo = currentPhoto;
        if (confirmation != null && confirmation.isShowing()) return;
        if (photo != null && !photo.isRecycled() && isAttachedToWindow() && !worker.isShutdown())
            confirmation = HomeWallpaper.choose(getContext(), photo, onWallpaperSaved);
    }

    private void clearPhoto() {
        if (confirmation != null) {
            confirmation.dismiss();
            confirmation = null;
        }
        // The wallpaper dialog may still be saving a previously displayed bitmap.
        currentPhoto = null;
        wallpaper.cancelPendingInputEvents();
        wallpaper.setVisibility(GONE);
        image.setImageDrawable(null);
    }

    private StateListDrawable pill(int normal, int pressed) {
        StateListDrawable states = new StateListDrawable();
        states.addState(new int[]{android.R.attr.state_pressed}, fill(pressed));
        states.addState(new int[0], fill(normal));
        return states;
    }

    private GradientDrawable fill(int color) {
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(22));
        shape.setColor(color);
        return shape;
    }

    private void addControl(LinearLayout controls, String title, Runnable action) {
        TextView button = label(15, WHITE);
        button.setText(title);
        button.setGravity(Gravity.CENTER);
        button.setPadding(dp(13), 0, dp(13), 0);
        button.setBackground(pill(0, BLUE));
        button.setOnClickListener(v -> action.run());
        button.setFocusable(false);
        controls.addView(button, -2, dp(44));
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }

    private TextView label(int size, int color) {
        TextView label = new TextView(getContext());
        label.setSingleLine(true);
        label.setIncludeFontPadding(false);
        label.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        label.setTextSize(size);
        label.setTextColor(color);
        return label;
    }

    private void reveal(boolean visible) {
        ui.removeCallbacks(hide);
        info.setVisibility(visible ? VISIBLE : GONE);
        if (visible) ui.postDelayed(hide, 4000);
    }

    void show(File file, long device, int index, int total) {
        show(file.getName(), index, total, (width, height) -> decode(file, device, width, height));
    }

    void show(Uri uri, int index, int total) {
        show("기기 사진", index, total, (width, height) ->
                decode(getContext(), uri, width, height));
    }

    static Bitmap decode(Context context, Uri uri, int width, int height) {
        try {
            return decode(ImageDecoder.createSource(context.getContentResolver(), uri), width, height);
        } catch (IOException | RuntimeException | OutOfMemoryError unavailable) {
            return null;
        }
    }

    private interface PhotoLoader { Bitmap load(int width, int height); }

    private void show(String name, int index, int total, PhotoLoader loader) {
        if (worker.isShutdown()) return;
        requestFocus();
        if (pending != null) pending.cancel(true);
        int ticket = ++generation;
        position.setText((index + 1) + " / " + total);
        title.setText(name);
        reveal(true);
        clearPhoto();
        status.setText("사진을 불러오는 중…");
        status.setVisibility(VISIBLE);
        DisplayMetrics display = getResources().getDisplayMetrics();
        int width = Math.min(1920, getWidth() > 0 ? getWidth() : display.widthPixels);
        int height = Math.min(1080, getHeight() > 0 ? getHeight() : display.heightPixels);
        pending = worker.submit(() -> {
            Bitmap photo = loader.load(width, height);
            if (Thread.currentThread().isInterrupted() || worker.isShutdown()) {
                if (photo != null) photo.recycle();
                return;
            }
            ui.post(() -> {
                if (ticket != generation) {
                    if (photo != null) photo.recycle();
                    return;
                }
                if (photo == null || photo.isRecycled()) {
                    status.setText("이 사진을 열 수 없습니다.");
                } else {
                    status.setVisibility(GONE);
                    image.setImageBitmap(photo);
                    currentPhoto = photo;
                    wallpaper.setVisibility(VISIBLE);
                    reveal(true);
                    if (onWallpaperSaved != null) chooseWallpaper();
                }
            });
        });
    }

    static Bitmap decode(File file, long device, int width, int height) {
        try {
            FileDescriptor fd = UsbMediaFile.open(file, device);
            try {
                ImageDecoder.Source source;
                if (Build.VERSION.SDK_INT >= 29) {
                    source = ImageDecoder.createSource(() ->
                            new AssetFileDescriptor(ParcelFileDescriptor.dup(fd), 0, AssetFileDescriptor.UNKNOWN_LENGTH));
                } else {
                    // API 28 has no descriptor source. Never reopen a path after checking its device.
                    long length = Os.fstat(fd).st_size;
                    if (length > 24L * 1024 * 1024) return null;
                    ByteBuffer data = ByteBuffer.allocate((int) length);
                    while (data.hasRemaining()) {
                        if (Thread.currentThread().isInterrupted() || Os.read(fd, data) <= 0) return null;
                    }
                    data.flip();
                    source = ImageDecoder.createSource(data);
                }
                return decode(source, width, height);
            } finally {
                Os.close(fd);
            }
        } catch (IOException | ErrnoException | RuntimeException | OutOfMemoryError unavailable) {
            return null;
        }
    }

    // ImageDecoder applies EXIF orientation and decodes only the first animation frame.
    private static Bitmap decode(ImageDecoder.Source source, int width, int height) throws IOException {
        return ImageDecoder.decodeBitmap(source, (decoder, header, ignored) -> {
            Size size = header.getSize();
            int w = size.getWidth(), h = size.getHeight();
            if (w <= 0 || h <= 0 || (long) w * h > 200_000_000L || Thread.currentThread().isInterrupted())
                throw new IllegalArgumentException("Invalid or cancelled image");
            decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
            double scale = Math.min((double) width / w, (double) height / h);
            if (scale < 1) decoder.setTargetSize(Math.max(1, (int) Math.round(w * scale)),
                    Math.max(1, (int) Math.round(h * scale)));
        });
    }

    void close() {
        ++generation;
        if (pending != null) pending.cancel(true);
        worker.shutdownNow();
        ui.removeCallbacksAndMessages(null);
        clearPhoto();
    }
}
