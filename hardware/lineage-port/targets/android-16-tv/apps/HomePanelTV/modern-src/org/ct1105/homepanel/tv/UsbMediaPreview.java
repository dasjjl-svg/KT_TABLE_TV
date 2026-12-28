package org.ct1105.homepanel.tv;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.drawable.Drawable;
import android.media.MediaMetadataRetriever;
import android.os.Handler;
import android.os.Looper;
import android.system.ErrnoException;
import android.system.Os;
import android.util.LruCache;
import android.view.View;
import android.widget.ImageView;
import android.widget.TextView;

import java.io.File;
import java.io.FileDescriptor;
import java.io.IOException;
import java.util.Collections;
import java.util.Locale;
import java.util.Set;
import java.util.WeakHashMap;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** Lazily read one visible USB item at a time. All bindings and the bitmap cache live on the UI thread. */
final class UsbMediaPreview {
    private static final class Result {
        final Bitmap image;
        final long millis;

        Result(Bitmap image, long millis) {
            this.image = image;
            this.millis = millis;
        }
    }

    private final boolean video;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ThreadPoolExecutor worker = new ThreadPoolExecutor(1, 1, 0, TimeUnit.MILLISECONDS,
            new LinkedBlockingQueue<>());
    private final Set<ImageView> rows = Collections.newSetFromMap(new WeakHashMap<>());
    private final LruCache<String, Result> cache = new LruCache<String, Result>(5 * 1024 * 1024) {
        @Override protected int sizeOf(String key, Result value) {
            // Bound entries for missing artwork and corrupt files too.
            return Math.max(4096, value.image == null ? 0 : value.image.getAllocationByteCount());
        }
    };
    private Drawable.ConstantState placeholder;

    UsbMediaPreview(boolean video) { this.video = video; }

    static String duration(long millis) {
        long s = Math.max(0, millis) / 1000;
        return s < 3600 ? String.format(Locale.ROOT, "%d분 %02d초", s / 60, s % 60)
                : String.format(Locale.ROOT, "%d시간 %02d분 %02d초", s / 3600, s / 60 % 60, s % 60);
    }

    void album(ImageView cover, File file, long device) {
        bind(cover, null, file, device, null);
    }

    void bind(ImageView thumbnail, TextView path, File file, long device, String folder) {
        if (worker.isShutdown()) return;
        String key = file == null ? null : device + ":" + file.getPath();
        Object tag = thumbnail.getTag();
        if (tag instanceof Request) {
            Request old = (Request) tag;
            if (key != null && old.owner == this && old.key.equals(key) && old.path == path) {
                // ListView may bind the same row repeatedly while updating music playback time.
                if (path != null) path.setText(old.description);
                return;
            }
            old.cancel();
        }
        thumbnail.setTag(null);
        if (path == null) {
            thumbnail.setImageDrawable(null);
            thumbnail.setVisibility(View.GONE);
        } else {
            path.setText(folder);
            thumbnail.setVisibility(View.VISIBLE);
            thumbnail.setScaleType(ImageView.ScaleType.CENTER);
            if (placeholder == null && thumbnail.getContext() instanceof HomePlatform) {
                HomePlatform home = (HomePlatform) thumbnail.getContext();
                int size = Math.round(30 * thumbnail.getResources().getDisplayMetrics().density);
                placeholder = AppCatalog.icon(home, video ? "video" : "music", size).getConstantState();
            }
            if (placeholder != null) thumbnail.setImageDrawable(placeholder.newDrawable(thumbnail.getResources()));
            else thumbnail.setImageResource(android.R.drawable.ic_media_play);
        }
        if (key == null) return;
        rows.add(thumbnail);
        Request request = new Request(thumbnail, path, folder, file, device, key);
        thumbnail.setTag(request);
        Result cached = cache.get(key);
        if (cached != null) request.apply(cached);
        else worker.execute(request);
    }

    private final class Request implements Runnable {
        final UsbMediaPreview owner = UsbMediaPreview.this;
        final ImageView thumbnail;
        final TextView path;
        final File file;
        final long device;
        final String key;
        String description;
        volatile boolean cancelled;

        Request(ImageView thumbnail, TextView path, String folder, File file, long device, String key) {
            this.thumbnail = thumbnail;
            this.path = path;
            this.description = folder;
            this.file = file;
            this.device = device;
            this.key = key;
        }

        void cancel() {
            cancelled = true;
            worker.remove(this);
        }

        @Override public void run() {
            if (cancelled) return;
            Result result = read(file, device);
            if (cancelled) return;
            ui.post(() -> {
                if (cancelled || thumbnail.getTag() != this) return;
                cache.put(key, result);
                apply(result);
            });
        }

        void apply(Result result) {
            if (path != null && result.millis > 0) {
                String folder = description;
                String suffix = folder.startsWith("USB / ") ? folder.substring(3) : "";
                description = "USB  ·  " + duration(result.millis) + suffix;
                // The playing row may already show live remaining time.
                if (folder.contentEquals(path.getText())) path.setText(description);
            }
            if (result.image != null) {
                thumbnail.setScaleType(ImageView.ScaleType.CENTER_CROP);
                thumbnail.setImageBitmap(result.image);
                thumbnail.setVisibility(View.VISIBLE);
            }
        }
    }

    private Result read(File file, long device) {
        long millis = 0;
        Bitmap image = null;
        try {
            MediaMetadataRetriever media = new MediaMetadataRetriever();
            try {
                FileDescriptor fd = UsbMediaFile.open(file, device);
                try {
                    media.setDataSource(fd);
                } finally {
                    Os.close(fd);
                }
                String raw = media.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
                if (raw != null) {
                    try { millis = Math.max(0, Long.parseLong(raw)); }
                    catch (NumberFormatException invalid) { /* Artwork can still be valid. */ }
                }
                if (video) {
                    // Prefer a sync frame just beyond opening titles; never request a full-size bitmap.
                    long atUs = millis > 0 ? Math.min(5000, millis / 10) * 1000 : -1;
                    image = media.getScaledFrameAtTime(atUs, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 256, 144);
                } else {
                    image = artwork(media.getEmbeddedPicture());
                }
            } finally {
                media.release();
            }
        } catch (IOException | ErrnoException | RuntimeException | OutOfMemoryError unavailable) {
            // Missing artwork and unsupported or detached files keep their placeholder.
        }
        return new Result(image, millis);
    }

    private static Bitmap artwork(byte[] data) {
        if (data == null || data.length == 0 || data.length > 16 * 1024 * 1024) return null;
        BitmapFactory.Options opts = new BitmapFactory.Options();
        opts.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(data, 0, data.length, opts);
        int w = opts.outWidth, h = opts.outHeight;
        if (w <= 0 || h <= 0 || w > 16384 || h > 16384 || (long) w * h > 80_000_000L) return null;
        opts.inJustDecodeBounds = false;
        opts.inSampleSize = 1;
        while (Math.max(w, h) > 512 * opts.inSampleSize) opts.inSampleSize *= 2;
        return BitmapFactory.decodeByteArray(data, 0, data.length, opts);
    }

    void clear() {
        for (ImageView image : rows) {
            Object tag = image.getTag();
            if (!(tag instanceof Request)) continue;
            Request request = (Request) tag;
            if (request.owner != this) continue;
            request.cancel();
            image.setTag(null);
            image.setImageDrawable(null);
            if (request.path == null) image.setVisibility(View.GONE);
            else request.path.setText("");
        }
        rows.clear();
        ui.removeCallbacksAndMessages(null);
        cache.evictAll();
    }

    void close() {
        clear();
        worker.shutdownNow();
    }
}
