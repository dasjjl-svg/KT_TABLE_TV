package org.ct1105.homepanel.tv;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.util.LruCache;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;

import java.io.File;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** A single horizontal USB strip above the scrollable, newest-first local library. */
final class PhotoGrid extends ListView {
    interface Listener { void open(boolean usb, int index); }
    private static final int COLUMNS = 5;
    private final Listener listener;
    private final ThreadPoolExecutor decoder = new ThreadPoolExecutor(1, 1, 0, TimeUnit.MILLISECONDS,
            new LinkedBlockingQueue<>());
    private final LruCache<Object, Bitmap> cache = new LruCache<Object, Bitmap>(8 * 1024 * 1024) {
        @Override protected int sizeOf(Object key, Bitmap bitmap) {
            return Math.max(4096, bitmap.getAllocationByteCount());
        }
    };
    private final Rows rows = new Rows();
    private List<File> usb = Collections.emptyList();
    private List<Uri> local = Collections.emptyList();
    private long device;
    private int column, usbStart, generation;

    PhotoGrid(Context context, Listener listener) {
        super(context);
        this.listener = listener;
        setDivider(null);
        setSelector(new ColorDrawable(0));
        setDefaultFocusHighlightEnabled(false);
        setVerticalScrollBarEnabled(false);
        setAdapter(rows);
        setOnFocusChangeListener((v, focused) -> refreshFocus());
        setOnItemSelectedListener(new OnItemSelectedListener() {
            @Override public void onItemSelected(android.widget.AdapterView<?> parent, View v, int i, long id) {
                column = Math.max(0, Math.min(column, size(i) - 1));
                refreshFocus();
            }
            @Override public void onNothingSelected(android.widget.AdapterView<?> parent) { refreshFocus(); }
        });
        setOnItemClickListener((p, v, row, id) -> open(row, column));
    }

    void submit(List<File> files, long volume, List<Uri> photos) {
        boolean newUsb = !files.isEmpty() && (usb.isEmpty() || volume != device);
        int old = Math.max(0, getSelectedItemPosition());
        if (!usb.isEmpty() && files.isEmpty()) old = Math.max(0, old - 1);
        clearImages();
        usb = files;
        device = volume;
        local = photos;
        if (newUsb || files.isEmpty()) usbStart = 0;
        if (newUsb) column = 0;
        rows.notifyDataSetChanged();
        if (rows.getCount() > 0) setSelection(newUsb ? 0 : Math.min(old, rows.getCount() - 1));
    }

    private int offset() { return usb.isEmpty() ? 0 : 1; }
    private boolean isUsb(int row) { return row == 0 && !usb.isEmpty(); }
    private int start(int row) { return isUsb(row) ? usbStart : COLUMNS * (row - offset()); }
    private int size(int row) {
        int total = isUsb(row) ? usb.size() : local.size();
        return Math.max(0, Math.min(COLUMNS, total - start(row)));
    }

    void select(boolean external, int index) {
        int row = external ? 0 : offset() + index / COLUMNS;
        if (external) usbStart = index / COLUMNS * COLUMNS;
        column = index % COLUMNS;
        setSelection(row);
        requestFocus();
        rows.notifyDataSetChanged();
        post(this::refreshFocus);
    }

    private void open(int row, int col) {
        if (row < 0 || row >= rows.getCount() || col < 0 || col >= size(row)) return;
        listener.open(isUsb(row), start(row) + col);
    }

    @Override public boolean onKeyDown(int key, KeyEvent event) {
        int row = getSelectedItemPosition();
        if (row >= 0 && (key == KeyEvent.KEYCODE_DPAD_RIGHT || key == KeyEvent.KEYCODE_DPAD_LEFT)) {
            int step = key == KeyEvent.KEYCODE_DPAD_RIGHT ? 1 : -1;
            int col = column + step;
            if (col >= 0 && col < size(row)) {
                column = col;
                refreshFocus();
            } else if (isUsb(row)) {
                int index = usbStart + col;
                if (index >= 0 && index < usb.size()) select(true, index);
            }
            return true;
        }
        return super.onKeyDown(key, event);
    }

    private void refreshFocus() {
        for (int i = 0; i < getChildCount(); i++) {
            View child = getChildAt(i);
            if (child instanceof Row) ((Row) child).highlight();
        }
    }

    void clearImages() {
        ++generation;
        decoder.getQueue().clear();
        cache.evictAll();
    }

    void close() {
        clearImages();
        decoder.shutdownNow();
    }

    private void load(ImageView view, Object key) {
        view.setTag(key);
        Bitmap saved = cache.get(key);
        view.setImageBitmap(saved);
        if (saved != null || decoder.isShutdown()) return;
        int ticket = generation;
        long volume = device;
        Context app = getContext().getApplicationContext();
        decoder.execute(() -> {
            Bitmap bitmap = key instanceof File
                    ? UsbPhotoViewer.decode((File) key, volume, 384, 288)
                    : UsbPhotoViewer.decode(app, (Uri) key, 384, 288);
            post(() -> {
                if (ticket != generation) return;
                if (bitmap != null) cache.put(key, bitmap);
                if (view.getTag() != key) return;
                if (bitmap != null) view.setImageBitmap(bitmap);
                else view.setImageResource(android.R.drawable.ic_menu_report_image);
            });
        });
    }

    private int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }

    private GradientDrawable card(int color, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private final class Row extends LinearLayout {
        private final TextView title;
        private final ImageView[] tiles = new ImageView[COLUMNS];
        private final FrameLayout[] borders = new FrameLayout[COLUMNS];
        private int position;

        Row() {
            super(PhotoGrid.this.getContext());
            setOrientation(VERTICAL);
            title = new TextView(getContext());
            title.setTextSize(17);
            title.setTypeface(Typeface.DEFAULT_BOLD);
            title.setTextColor(0xffd7e6ff);
            title.setPadding(dp(9), 0, 0, 0);
            title.setGravity(Gravity.CENTER_VERTICAL);
            addView(title, -1, dp(36));
            LinearLayout strip = new LinearLayout(getContext());
            addView(strip, -1, dp(112));
            for (int i = 0; i < COLUMNS; i++) {
                int col = i;
                FrameLayout frame = borders[i] = new FrameLayout(getContext());
                frame.setPadding(dp(3), dp(3), dp(3), dp(3));
                frame.setOnClickListener(v -> open(position, col));
                frame.setFocusable(false);
                LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, -1, 1);
                params.setMargins(dp(4), dp(4), dp(4), dp(4));
                strip.addView(frame, params);
                ImageView image = tiles[i] = new ImageView(getContext());
                image.setScaleType(ImageView.ScaleType.CENTER_CROP);
                image.setBackground(card(0xff252c3a, 11));
                image.setClipToOutline(true);
                frame.addView(image, -1, -1);
            }
        }

        void bind(int row) {
            position = row;
            boolean external = isUsb(row);
            title.setVisibility(external || row == offset() ? VISIBLE : GONE);
            if (external) {
                title.setText("USB 사진   " + usb.size() + "장" + (usb.size() > COLUMNS
                        ? "       ‹  " + (usbStart / COLUMNS + 1) + " / "
                                + ((usb.size() + COLUMNS - 1) / COLUMNS) + "  ›" : ""));
                title.setOnClickListener(v -> {
                    if (usb.size() > COLUMNS)
                        select(true, usbStart + COLUMNS < usb.size() ? usbStart + COLUMNS : 0);
                });
            } else {
                title.setOnClickListener(null);
                title.setText("기기 사진   " + local.size() + "장");
            }
            title.setFocusable(false);
            int count = size(row);
            for (int col = 0; col < COLUMNS; col++) {
                borders[col].setVisibility(col < count ? VISIBLE : INVISIBLE);
                if (col >= count) {
                    tiles[col].setTag(null);
                    tiles[col].setImageDrawable(null);
                    continue;
                }
                int index = start(row) + col;
                borders[col].setContentDescription((external ? "USB 사진 " : "기기 사진 ") + (index + 1));
                load(tiles[col], external ? usb.get(index) : local.get(index));
            }
            highlight();
        }

        void highlight() {
            boolean selected = PhotoGrid.this.isFocused() && getSelectedItemPosition() == position;
            for (int i = 0; i < COLUMNS; i++)
                borders[i].setBackground(selected && i == column ? card(0xfff8fbff, 14) : null);
        }
    }

    private final class Rows extends BaseAdapter {
        @Override public int getCount() { return offset() + (local.size() + COLUMNS - 1) / COLUMNS; }
        @Override public Integer getItem(int i) { return i; }
        @Override public long getItemId(int i) { return i; }
        @Override public View getView(int i, View recycled, ViewGroup parent) {
            Row row = recycled instanceof Row ? (Row) recycled : new Row();
            row.bind(i);
            return row;
        }
    }
}
