package org.ct1105.homepanel.tv;

import android.app.Dialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Handler;
import android.os.Looper;
import android.util.AtomicFile;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.WeakHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

import static org.ct1105.homepanel.tv.PanelActivity.*;

/** A device-protected, home-only snapshot. Never persist a USB path or gallery URI. */
final class HomeWallpaper {
    private static final ExecutorService DISK = Executors.newSingleThreadExecutor();
    private static final Handler UI = new Handler(Looper.getMainLooper());
    private static final WeakHashMap<View, Boolean> homes = new WeakHashMap<>();
    private static final WeakHashMap<View, Boolean> restoreButtons = new WeakHashMap<>();

    enum Style {
        DEFAULT("기본 배경"), FOREST("숲빛"), SUNSET("노을"), NIGHT("밤하늘"), PHOTO("저장한 사진");

        final String label;
        Style(String label) { this.label = label; }

        Drawable drawable(Bitmap photo) {
            if (this == PHOTO && photo != null) return new PhotoBackground(photo);
            if (this == DEFAULT || this == PHOTO) return new PanelBackdrop(false);
            return new LandscapeWallpaper(this);
        }
    }

    private static SharedPreferences preferences(Context context) {
        return context.createDeviceProtectedStorageContext()
                .getSharedPreferences("home_wallpaper", Context.MODE_PRIVATE);
    }

    static boolean hasPhoto(Context context) {
        return file(context).getBaseFile().isFile();
    }

    static Style selected(Context context) {
        // Prior releases only stored the JPEG. Keep it active after upgrading.
        String value = preferences(context).getString("style", null);
        if (value != null) {
            for (Style style : Style.values()) {
                if (style.name().equals(value) && style != Style.PHOTO) return style;
            }
        }
        return hasPhoto(context) ? Style.PHOTO : Style.DEFAULT;
    }

    private static AtomicFile file(Context context) {
        File dir = context.createDeviceProtectedStorageContext().getNoBackupFilesDir();
        return new AtomicFile(new File(dir, "panel-wallpaper.jpg"));
    }

    static void bind(View home) {
        homes.put(home, true);
        home.setBackground(new PanelBackdrop(false));
        Context context = home.getContext().getApplicationContext();
        DISK.execute(() -> {
            Style style = selected(context);
            if (style == Style.DEFAULT) return;
            Bitmap photo = style == Style.PHOTO ? readPhoto(context) : null;
            UI.post(() -> home.setBackground(style.drawable(photo)));
        });
    }

    private static Bitmap readPhoto(Context context) {
        try (FileInputStream in = file(context).openRead()) {
            return BitmapFactory.decodeStream(in);
        } catch (IOException | RuntimeException | OutOfMemoryError unavailable) {
            return null;
        }
    }

    static void loadPhoto(Context context, Consumer<Bitmap> done) {
        DISK.execute(() -> {
            Bitmap photo = readPhoto(context);
            UI.post(() -> done.accept(photo));
        });
    }

    static void bindRestore(View button) {
        restoreButtons.put(button, true);
        button.setVisibility(View.GONE);
        Context context = button.getContext().getApplicationContext();
        DISK.execute(() -> {
            boolean saved = hasPhoto(context) || selected(context) != Style.DEFAULT;
            UI.post(() -> button.setVisibility(saved ? View.VISIBLE : View.GONE));
        });
    }

    // Only the explicit restore command in Photos deletes the saved snapshot.
    static void apply(Context context, Style style, Bitmap photo, Consumer<Boolean> done) {
        update(context.getApplicationContext(), style, photo, false, done);
    }

    private static void update(Context context, Style style, Bitmap photo, boolean replacePhoto,
                               Consumer<Boolean> done) {
        DISK.execute(() -> {
            try {
                AtomicFile target = file(context);
                if (style == Style.PHOTO && (photo == null || photo.isRecycled()))
                    throw new IOException("Photo unavailable");
                if (replacePhoto && photo == null) {
                    target.delete();
                    if (target.getBaseFile().exists()) throw new IOException("Reset failed");
                } else if (replacePhoto) {
                    // The viewer has already applied EXIF orientation and limited image size.
                    FileOutputStream out = target.startWrite();
                    try {
                        if (!photo.compress(Bitmap.CompressFormat.JPEG, 94, out))
                            throw new IOException("Could not encode photo");
                        target.finishWrite(out);
                    } catch (IOException | RuntimeException | OutOfMemoryError failed) {
                        target.failWrite(out);
                        throw failed;
                    }
                }
                if (!preferences(context).edit().putString("style", style.name()).commit())
                    throw new IOException("Could not save wallpaper selection");
                boolean canRestore = style != Style.DEFAULT || hasPhoto(context);
                UI.post(() -> {
                    for (View home : new ArrayList<>(homes.keySet()))
                        home.setBackground(style.drawable(photo));
                    for (View view : new ArrayList<>(restoreButtons.keySet()))
                        view.setVisibility(canRestore ? View.VISIBLE : View.GONE);
                    done.accept(true);
                    Toast.makeText(context, style == Style.DEFAULT ? "기본 배경을 복원했습니다" :
                            "홈 배경화면을 설정했습니다", Toast.LENGTH_SHORT).show();
                });
            } catch (IOException | RuntimeException | OutOfMemoryError failed) {
                UI.post(() -> {
                    done.accept(false);
                    Toast.makeText(context, "홈 배경화면을 변경할 수 없습니다", Toast.LENGTH_SHORT).show();
                });
            }
        });
    }

    static void choose(Context context, Bitmap photo) {
        choose(context, photo, null);
    }

    static Dialog choose(Context context, Bitmap photo, Runnable onSaved) {
        if (photo != null && photo.isRecycled()) return null;
        boolean reset = photo == null;
        int unit = Math.max(1, Math.round(4 * context.getResources().getDisplayMetrics().density));
        Dialog dialog = new Dialog(context);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);
        LinearLayout body = new LinearLayout(context);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setGravity(Gravity.CENTER_HORIZONTAL);
        body.setBackground(round(CARD, 7 * unit));
        body.setPadding(5 * unit, 5 * unit, 5 * unit, 4 * unit);
        TextView title = new TextView(context);
        title.setText(reset ? "기본 배경화면으로 복원할까요?" : "홈 배경화면 설정");
        title.setTextColor(WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextSize(20);
        body.addView(title);
        View preview = new View(context);
        preview.setBackground(reset ? new PanelBackdrop(false) : new PhotoBackground(photo));
        LinearLayout.LayoutParams frame = new LinearLayout.LayoutParams(80 * unit, 45 * unit);
        frame.topMargin = 4 * unit;
        frame.bottomMargin = 4 * unit;
        body.addView(preview, frame);
        LinearLayout actions = new LinearLayout(context);
        TextView cancel = action(context, "취소", unit);
        cancel.setOnClickListener(v -> dialog.dismiss());
        actions.addView(cancel, 39 * unit, 10 * unit);
        TextView save = action(context, reset ? "복원" : "설정", unit);
        save.setOnClickListener(v -> {
            dialog.dismiss();
            update(context.getApplicationContext(), reset ? Style.DEFAULT : Style.PHOTO,
                    photo, true, success -> {
                        if (success && onSaved != null) onSaved.run();
                    });
        });
        LinearLayout.LayoutParams right = new LinearLayout.LayoutParams(39 * unit, 10 * unit);
        right.leftMargin = 2 * unit;
        actions.addView(save, right);
        body.addView(actions);
        dialog.setContentView(body);
        dialog.getWindow().setBackgroundDrawable(new ColorDrawable(0));
        dialog.getWindow().setDimAmount(.70f);
        dialog.show();
        save.requestFocus();
        return dialog;
    }

    private static GradientDrawable round(int color, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(radius);
        return shape;
    }

    private static TextView action(Context context, String label, int unit) {
        TextView v = new TextView(context);
        v.setText(label);
        v.setTextSize(16);
        v.setGravity(Gravity.CENTER);
        v.setFocusable(true);
        int[] focused = {android.R.attr.state_focused}, pressed = {android.R.attr.state_pressed};
        StateListDrawable bg = new StateListDrawable();
        bg.addState(pressed, round(ACCENT, 5 * unit));
        bg.addState(focused, round(BLUE, 5 * unit));
        bg.addState(new int[0], round(KEY, 5 * unit));
        v.setBackground(bg);
        v.setTextColor(new ColorStateList(new int[][] {pressed, {}}, new int[] {INK, WHITE}));
        return v;
    }

    /** Center crop to the actual panel, with a dark edge under the clock and controls. */
    private static final class PhotoBackground extends Drawable {
        private final Bitmap bitmap;
        private final Rect source = new Rect();
        private final Paint paint = new Paint(Paint.FILTER_BITMAP_FLAG);
        private final Paint shade = new Paint();

        PhotoBackground(Bitmap bitmap) { this.bitmap = bitmap; }

        @Override protected void onBoundsChange(Rect b) {
            if (b.isEmpty()) return;
            int w = bitmap.getWidth(), h = bitmap.getHeight();
            float ratio = Math.min((float) w / b.width(), (float) h / b.height());
            int cropX = Math.max(0, (w - Math.round(ratio * b.width())) / 2);
            int cropY = Math.max(0, (h - Math.round(ratio * b.height())) / 2);
            source.set(cropX, cropY, w - cropX, h - cropY);
            shade.setShader(new LinearGradient(0, b.top, 0, b.bottom,
                    new int[]{0xBC000000, 0x36000000, 0x14000000},
                    new float[]{0, .22f, 1}, Shader.TileMode.CLAMP));
        }

        @Override public void draw(Canvas canvas) {
            canvas.drawBitmap(bitmap, source, getBounds(), paint);
            canvas.drawRect(getBounds(), shade);
        }
        @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); invalidateSelf(); }
        @Override public void setColorFilter(ColorFilter f) { paint.setColorFilter(f); invalidateSelf(); }
        @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
    }

    private HomeWallpaper() {}
}
