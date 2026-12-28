package org.ct1105.homepanel.tv;

import android.content.Context;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import android.text.TextUtils;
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
import java.io.IOException;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import static org.ct1105.homepanel.tv.PanelActivity.*;

/** One category per launch. Only the mount watcher supplies media, never the intent. */
public final class UsbMediaActivity extends HomePlatform {
    private static final long UNKNOWN = -2, ABSENT = -1;
    private static final int[] SELECTED = {android.R.attr.state_selected};
    private static final int[] PRESSED = {android.R.attr.state_pressed};
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService reader = Executors.newSingleThreadExecutor();
    private final FileAdapter adapter = new FileAdapter();
    private Future<?> scan;
    private int revision, mountGeneration, selection;
    private long device = UNKNOWN;
    private boolean started;
    private String mode, unit, emptyText, formats;
    private List<File> files = Collections.emptyList();
    private File currentTrack;
    private boolean playing;

    private FrameLayout root;
    private LinearLayout browser, message;
    private TextView back, count, headline, detail;
    private ListView list;
    private UsbMediaPreview previews;
    private UsbVideoPlayer video;
    private UsbPhotoViewer photo;
    private UsbMusicControls music;

    static Intent intent(Context context, String mode) {
        return new Intent(context, UsbMediaActivity.class).putExtra("mode", mode);
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        mode = getIntent().getStringExtra("mode");
        if ("video".equals(mode)) {
            setTitle("동영상");
            unit = "개";
            emptyText = "재생할 동영상이 없습니다";
            formats = "MP4   ·   MKV   ·   AVI   ·   MOV   ·   WebM 등";
        } else if ("music".equals(mode)) {
            setTitle("음악");
            unit = "곡";
            emptyText = "재생할 음악이 없습니다";
            formats = "MP3   ·   M4A   ·   FLAC   ·   WAV   ·   OGG 등";
        } else if ("photo".equals(mode)) {
            setTitle("사진");
            unit = "장";
            emptyText = "표시할 사진이 없습니다";
            formats = "JPG   ·   PNG   ·   WebP   ·   HEIC   ·   GIF 등";
        } else {
            finish();
            return;
        }
        if (!"photo".equals(mode)) previews = new UsbMediaPreview("video".equals(mode));
        buildBrowser();
        registerHomeBack(this::goBack);
    }

    private void buildBrowser() {
        root = new FrameLayout(this);
        root.setBackgroundColor(CANVAS);
        browser = column();
        browser.setPadding(dp(24), dp(10), dp(24), dp(8));
        browser.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(dp(24) + insets.getSystemWindowInsetLeft(), dp(10) + insets.getSystemWindowInsetTop(),
                    dp(24) + insets.getSystemWindowInsetRight(), dp(8) + insets.getSystemWindowInsetBottom());
            return insets;
        });
        root.addView(browser);

        LinearLayout header = new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPadding(dp(5), 0, dp(5), 0);
        back = text(31, WHITE);
        back.setText("‹");
        back.setContentDescription("뒤로");
        back.setGravity(Gravity.CENTER);
        back.setFocusable(true);
        back.setOnClickListener(v -> goBack());
        back.setBackground(surface(new int[]{android.R.attr.state_focused}, KEY, 18));
        header.addView(back, dp(36), dp(36));
        TextView title = text(28, WHITE);
        title.setText(getTitle());
        title.setLetterSpacing(-.025f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER_VERTICAL);
        title.setPadding(dp(14), 0, 0, 0);
        header.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        count = text(16, MUTED);
        header.addView(count);
        if ("photo".equals(mode)) {
            TextView restore = text(15, ACCENT);
            restore.setText("기본 배경 복원");
            restore.setGravity(Gravity.CENTER);
            restore.setFocusable(true);
            int[] focused = {android.R.attr.state_focused};
            restore.setBackground(surface(focused, KEY, 18));
            restore.setTextColor(new ColorStateList(new int[][] {focused, PRESSED, {}},
                    new int[] {WHITE, WHITE, ACCENT}));
            restore.setOnClickListener(v -> HomeWallpaper.choose(this, null));
            LinearLayout.LayoutParams rp = new LinearLayout.LayoutParams(dp(130), dp(36));
            rp.setMarginStart(dp(16));
            header.addView(restore, rp);
            HomeWallpaper.bindRestore(restore);
        }
        browser.addView(header, -1, dp(68));

        message = column();
        message.setGravity(Gravity.CENTER);
        headline = text(23, WHITE);
        headline.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        detail = text(16, MUTED);
        detail.setPadding(0, dp(12), 0, dp(48));
        message.addView(headline);
        message.addView(detail);
        browser.addView(message, new LinearLayout.LayoutParams(-1, 0, 1));

        list = new ListView(this);
        list.setVisibility(View.GONE);
        list.setPadding(0, dp(6), 0, dp(6));
        list.setDivider(new ColorDrawable(CANVAS));
        list.setDividerHeight(dp(6));
        list.setDefaultFocusHighlightEnabled(false);
        // The row paints its own focus surface behind the labels.
        list.setSelector(new ColorDrawable(Color.TRANSPARENT));
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent, row, position, id) -> open(position));
        browser.addView(list, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);
    }

    private void status(String title, String hint) {
        list.setVisibility(View.GONE);
        message.setVisibility(View.VISIBLE);
        headline.setText(title);
        detail.setText(hint);
        back.requestFocus();
    }

    private static long mountedDevice() {
        try {
            StructStat stat = Os.stat(UsbPlaylist.ROOT.getPath());
            if (stat.st_uid == android.os.Process.myUid() && OsConstants.S_ISDIR(stat.st_mode))
                return stat.st_dev;
        } catch (ErrnoException | SecurityException unavailable) {
            // The directory is absent or owned by root between mounts.
        }
        return ABSENT;
    }

    private final Runnable poll = new Runnable() {
        @Override public void run() {
            if (!started) return;
            checkMount();
            if ("music".equals(mode)) {
                UsbMusicService.State state = UsbMusicService.state();
                if (!Objects.equals(currentTrack, state.file) || playing != state.playing) {
                    currentTrack = state.file;
                    playing = state.playing;
                    adapter.notifyDataSetChanged();
                }
                if (list.isShown() && state.file != null) {
                    for (int i = 0; i < list.getChildCount(); i++) {
                        View item = list.getChildAt(i);
                        if (item instanceof Row) ((Row) item).remaining(state);
                    }
                }
            }
            ui.postDelayed(this, 1000);
        }
    };

    // The same device number can be reused immediately after unplugging a drive.
    private boolean checkMount() {
        long found = mountedDevice();
        int generation = UsbMusicService.mountGeneration;
        if (device == found && mountGeneration == generation) return device != ABSENT;
        cancelScan();
        releasePlayer();
        if (previews != null) previews.clear();
        device = found;
        mountGeneration = generation;
        files = Collections.emptyList();
        selection = 0;
        adapter.notifyDataSetChanged();
        count.setText("");
        if (device == ABSENT) {
            status("USB 저장 장치를 연결해 주세요", "FAT32   ·   exFAT   ·   NTFS");
            return false;
        }
        status("USB에서 파일을 찾고 있습니다…", "");
        int ticket = revision;
        scan = reader.submit(() -> {
            List<File> result = readFiles();
            if (Thread.currentThread().isInterrupted()) return;
            ui.post(() -> {
                if (!started || ticket != revision || !checkMount()) return;
                scan = null;
                if (result == null) {
                    status("파일 목록을 읽을 수 없습니다", "USB 저장 장치를 다시 연결해 주세요.");
                    return;
                }
                files = result;
                count.setText(files.size() + unit);
                adapter.notifyDataSetChanged();
                if (files.isEmpty()) status(emptyText, formats);
                else showList();
            });
        });
        return false;
    }

    private List<File> readFiles() {
        try {
            android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_BACKGROUND);
            if ("video".equals(mode)) return UsbPlaylist.videos(UsbPlaylist.ROOT);
            if ("photo".equals(mode)) return UsbPlaylist.photos(UsbPlaylist.ROOT);
            return UsbPlaylist.scan(UsbPlaylist.ROOT);
        } catch (IOException | RuntimeException unavailable) {
            return null;
        }
    }

    private void cancelScan() {
        ++revision;
        if (scan != null) {
            scan.cancel(true);
            scan = null;
            device = UNKNOWN;
        }
    }

    private void showList() {
        message.setVisibility(View.GONE);
        list.setVisibility(View.VISIBLE);
        list.requestFocus();
        list.setSelection(selection);
    }

    private void open(int position) {
        if (!started || !checkMount() || position < 0 || position >= files.size()) return;
        selection = position;
        if (browser.getVisibility() == View.VISIBLE) {
            browser.setVisibility(View.GONE);
            if ("video".equals(mode)) {
                stopService(new Intent(this, UsbMusicService.class));
                video = new UsbVideoPlayer(this, () -> step(-1), () -> step(1), this::returnToList);
                root.addView(video);
            } else if ("photo".equals(mode)) {
                photo = new UsbPhotoViewer(this, () -> step(-1), () -> step(1), this::returnToList);
                root.addView(photo);
            } else {
                music = new UsbMusicControls(this, this::returnToList);
                root.addView(music);
            }
        }
        File file = files.get(selection);
        if (video != null) video.show(file, device, selection, files.size());
        else if (photo != null) photo.show(file, device, selection, files.size());
        else music.show(file, device);
    }

    private void step(int delta) {
        if (files.size() > 1 && (video != null || photo != null))
            open((selection + delta + files.size()) % files.size());
    }

    private void releasePlayer() {
        if (video != null) { video.close(); root.removeView(video); video = null; }
        if (photo != null) { photo.close(); root.removeView(photo); photo = null; }
        if (music != null) { music.close(); root.removeView(music); music = null; }
        browser.setVisibility(View.VISIBLE);
    }

    private void returnToList() {
        releasePlayer();
        if (!files.isEmpty()) showList();
    }

    private void goBack() {
        if (video != null || photo != null || music != null) returnToList();
        else finish();
    }

    @Override public void onBackPressed() { goBack(); }

    @Override public boolean onKeyUp(int code, KeyEvent event) {
        if (code == KeyEvent.KEYCODE_ESCAPE && !event.isCanceled()) {
            goBack();
            return true;
        }
        return super.onKeyUp(code, event);
    }

    @Override protected void onStart() {
        super.onStart();
        if (isFinishing()) return;
        started = true;
        poll.run();
    }

    @Override protected void onPause() {
        if (video != null) video.pause();
        super.onPause();
    }

    @Override protected void onStop() {
        started = false;
        ui.removeCallbacksAndMessages(null);
        cancelScan();
        if (video != null || music != null || photo != null) returnToList();
        super.onStop();
    }

    @Override protected void onDestroy() {
        unregisterHomeBack();
        if (previews != null) previews.close();
        reader.shutdownNow();
        super.onDestroy();
    }

    private final class FileAdapter extends BaseAdapter {
        @Override public int getCount() { return files.size(); }
        @Override public File getItem(int position) { return files.get(position); }
        @Override public long getItemId(int position) { return position; }
        @Override public View getView(int position, View recycled, ViewGroup parent) {
            Row row = recycled == null ? new Row() : (Row) recycled;
            File file = getItem(position);
            String name = file.getName();
            String folder = UsbPlaylist.ROOT.toPath().relativize(file.getParentFile().toPath()).toString();
            row.number.setText(Integer.toString(position + 1));
            row.name.setText(name);
            row.file = file;
            row.folder = folder.isEmpty() ? "USB" : "USB / " + folder;
            if (previews == null) row.path.setText(row.folder);
            else previews.bind(row.thumbnail, row.path, file, device, row.folder);
            if ("music".equals(mode)) row.remaining(UsbMusicService.state());
            row.format.setText(file.equals(currentTrack) ? (playing ? "재생 중" : "일시정지")
                    : name.substring(name.lastIndexOf('.') + 1).toUpperCase(Locale.ROOT));
            return row;
        }
    }

    private final class Row extends LinearLayout {
        final TextView number = text(15, MUTED), name = text(19, WHITE);
        final TextView path = text(14, MUTED), format = text(15, ACCENT);

        ImageView thumbnail;
        File file;
        String folder;

        void remaining(UsbMusicService.State state) {
            if (file == null || !file.equals(state.file) || state.durationMs <= 0) return;
            long left = Math.max(0L, (long) state.durationMs - state.positionMs);
            String time = UsbMediaPreview.duration(((left + 999) / 1000) * 1000);
            path.setText("USB  ·  " + time + " 남음" + folder.substring(3));
        }

        Row() {
            super(UsbMediaActivity.this);
            setBackground(surface(SELECTED, CARD, 20));
            setGravity(Gravity.CENTER_VERTICAL);
            setPadding(dp(22), dp(13), dp(22), dp(13));
            number.setTextColor(rowColors(MUTED));
            addView(number, dp(44), -2);
            if (previews != null) {
                thumbnail = new ImageView(UsbMediaActivity.this);
                thumbnail.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
                thumbnail.setBackground(rounded(CANVAS, 10));
                thumbnail.setClipToOutline(true);
                boolean movie = "video".equals(mode);
                LinearLayout.LayoutParams size = new LinearLayout.LayoutParams(
                        dp(movie ? 96 : 54), dp(54));
                size.setMarginEnd(dp(16));
                addView(thumbnail, size);
            }
            LinearLayout labels = column();
            name.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
            labels.addView(name);
            path.setPadding(0, dp(3), 0, 0);
            path.setTextColor(rowColors(MUTED));
            labels.addView(path);
            addView(labels, new LinearLayout.LayoutParams(0, -2, 1));
            format.setPadding(dp(16), 0, 0, 0);
            format.setTextColor(rowColors(ACCENT));
            addView(format);
        }

        private ColorStateList rowColors(int normal) {
            return new ColorStateList(new int[][] {SELECTED, PRESSED, {}}, new int[] {WHITE, WHITE, normal});
        }
    }

    private TextView text(int size, int color) {
        TextView label = new TextView(this);
        label.setSingleLine(true);
        label.setIncludeFontPadding(false);
        label.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        label.setTextSize(size);
        label.setTextColor(color);
        return label;
    }

    private LinearLayout column() {
        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        return column;
    }

    private StateListDrawable surface(int[] active, int normal, int radius) {
        StateListDrawable states = new StateListDrawable();
        states.addState(active, rounded(BLUE, radius));
        states.addState(PRESSED, rounded(BLUE, radius));
        states.addState(new int[0], rounded(normal, radius));
        return states;
    }

    private GradientDrawable rounded(int color, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
}
