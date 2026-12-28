package org.ct1105.homepanel.tv;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;

import java.io.File;
import java.util.Locale;

import static org.ct1105.homepanel.tv.PanelActivity.*;

/** The activity owns this player surface. Music can continue back in the library. */
final class UsbMusicControls extends FrameLayout {
    private final Runnable back;
    private final Runnable changed = this::refresh;
    private final Runnable progress = this::updateTime;
    private final UsbMediaPreview preview = new UsbMediaPreview(false);
    private final ImageView cover;
    private final TextView title, status, info, elapsed, remaining, duration, play, previous, next;
    private final SeekBar seek;
    private boolean closed = true, dragging;
    private File track;
    private long device;

    UsbMusicControls(Context context, Runnable back) {
        super(context);
        this.back = back;
        setClickable(true);
        setBackgroundColor(CANVAS);
        int width = getResources().getDisplayMetrics().widthPixels;
        int height = getResources().getDisplayMetrics().heightPixels;
        int inset = Math.min(dp(54), width / 20);
        LinearLayout header = new LinearLayout(context);
        header.setGravity(Gravity.CENTER_VERTICAL);
        TextView up = button("‹", false, back);
        up.setContentDescription("음악 목록으로 돌아가기");
        up.setAutoSizeTextTypeWithDefaults(TextView.AUTO_SIZE_TEXT_TYPE_NONE);
        up.setTextSize(32);
        header.addView(up, dp(46), dp(46));
        TextView section = text(26, WHITE);
        section.setText("음악");
        section.setTypeface(Typeface.DEFAULT_BOLD);
        section.setPadding(dp(16), 0, 0, 0);
        header.addView(section);
        LayoutParams top = new LayoutParams(-2, -2, Gravity.TOP | Gravity.START);
        top.setMargins(inset, Math.min(dp(28), height / 20), 0, 0);
        addView(header, top);

        LinearLayout row = new LinearLayout(context);
        row.setGravity(Gravity.CENTER_VERTICAL);
        LayoutParams center = new LayoutParams(Math.min(dp(1080), width - 2 * inset), -2, Gravity.CENTER);
        center.topMargin = dp(24);
        addView(row, center);
        boolean wide = width >= dp(700) && height >= dp(370);
        cover = new ImageView(context);
        cover.setVisibility(GONE);
        cover.setContentDescription("앨범 표지");
        cover.setScaleType(ImageView.ScaleType.CENTER_CROP);
        cover.setBackground(rounded(CARD, wide ? 34 : 12));
        cover.setClipToOutline(true);
        if (wide) {
            int size = Math.min(dp(360), Math.min(width / 3, height / 2));
            FrameLayout art = new FrameLayout(context);
            art.setBackground(rounded(CARD, 34));
            art.setClipToOutline(true);
            art.addView(new Record(context));
            art.addView(cover);
            row.addView(art, new LinearLayout.LayoutParams(size, size));
        } else {
            LinearLayout.LayoutParams small = new LinearLayout.LayoutParams(dp(44), dp(44));
            small.leftMargin = dp(16);
            header.addView(cover, small);
        }
        LinearLayout column = new LinearLayout(context);
        column.setOrientation(LinearLayout.VERTICAL);
        if (row.getChildCount() > 0) column.setPadding(inset, 0, 0, 0);
        row.addView(column, new LinearLayout.LayoutParams(0, -2, 1));
        status = text(16, ACCENT);
        status.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        status.setAccessibilityLiveRegion(ACCESSIBILITY_LIVE_REGION_POLITE);
        column.addView(status);
        title = text(34, WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setPadding(0, dp(10), 0, dp(6));
        title.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        column.addView(title);
        info = text(17, MUTED);
        info.setPadding(0, 0, 0, dp(22));
        column.addView(info);

        seek = new SeekBar(context);
        seek.setContentDescription("재생 위치");
        seek.setProgressTintList(ColorStateList.valueOf(ACCENT));
        seek.setProgressBackgroundTintList(ColorStateList.valueOf(KEY));
        seek.setThumbTintList(ColorStateList.valueOf(WHITE));
        seek.setDefaultFocusHighlightEnabled(false);
        GradientDrawable seekFocus = rounded(CARD, 24);
        seekFocus.setStroke(dp(2), WHITE);
        seek.setOnFocusChangeListener((v, focused) -> seek.setBackground(focused ? seekFocus : null));
        seek.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onStartTrackingTouch(SeekBar bar) { dragging = true; }
            @Override public void onProgressChanged(SeekBar bar, int value, boolean user) {
                if (!user) return;
                showTime(value, bar.getMax());
                if (!dragging) UsbMusicService.seekTo(value);
            }
            @Override public void onStopTrackingTouch(SeekBar bar) {
                dragging = false;
                UsbMusicService.seekTo(bar.getProgress());
            }
        });
        column.addView(seek, new LinearLayout.LayoutParams(-1, dp(42)));
        LinearLayout times = new LinearLayout(context);
        elapsed = text(15, WHITE);
        remaining = text(15, ACCENT);
        duration = text(15, MUTED);
        duration.setGravity(Gravity.END);
        elapsed.setFontFeatureSettings("tnum");
        remaining.setFontFeatureSettings("tnum");
        duration.setFontFeatureSettings("tnum");
        times.addView(elapsed, new LinearLayout.LayoutParams(0, -2, 1));
        times.addView(remaining);
        times.addView(duration, new LinearLayout.LayoutParams(0, -2, 1));
        times.setPadding(dp(12), 0, dp(12), dp(28));
        column.addView(times);

        LinearLayout controls = new LinearLayout(context);
        play = button("재생", true, this::toggle);
        previous = button("이전 곡", false, UsbMusicService::previous);
        next = button("다음 곡", false, UsbMusicService::next);
        for (TextView key : new TextView[] {previous, play, next, button("정지", false, this::stop)}) {
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, dp(58), key == play ? 1.35f : 1f);
            if (controls.getChildCount() > 0) p.leftMargin = dp(12);
            controls.addView(key, p);
        }
        column.addView(controls);
    }

    private int dp(int n) { return Math.round(getResources().getDisplayMetrics().density * n); }

    private GradientDrawable rounded(int color, int radius) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(radius));
        return d;
    }

    private TextView text(int size, int color) {
        TextView v = new TextView(getContext());
        v.setSingleLine(true);
        v.setTextSize(size);
        v.setTextColor(color);
        return v;
    }

    private TextView button(String name, boolean primary, Runnable action) {
        TextView v = text(17, WHITE);
        v.setText(name);
        v.setGravity(Gravity.CENTER);
        v.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        v.setAutoSizeTextTypeUniformWithConfiguration(13, 17, 1, TypedValue.COMPLEX_UNIT_SP);
        v.setFocusable(true);
        v.setDefaultFocusHighlightEnabled(false);
        v.setOnClickListener(view -> action.run());
        StateListDrawable surface = new StateListDrawable();
        GradientDrawable focused = rounded(primary ? BLUE : WHITE, 32);
        focused.setStroke(dp(3), WHITE);
        surface.addState(new int[]{android.R.attr.state_pressed}, rounded(ACCENT, 32));
        surface.addState(new int[]{android.R.attr.state_focused}, focused);
        surface.addState(new int[0], rounded(primary ? BLUE : KEY, 32));
        v.setBackground(surface);
        v.setTextColor(new ColorStateList(new int[][]{{android.R.attr.state_pressed},
                {android.R.attr.state_focused}, {}}, new int[]{INK, primary ? WHITE : INK, WHITE}));
        return v;
    }

    void show(File file, long device) {
        this.device = device;
        track = file;
        closed = false;
        play.requestFocus();
        UsbMusicService.observe(changed);
        UsbMusicService.State s = UsbMusicService.state();
        if (file.equals(s.file)) {
            if (!s.playing && !s.buffering) UsbMusicService.toggle();
        } else {
            track = file;
            start();
        }
    }

    private void start() {
        removeCallbacks(progress);
        dragging = false;
        preview.album(cover, track, device);
        showTime(0, 0);
        duration.setText("");
        seek.setEnabled(false);
        seek.setMax(0);
        title.setText(track.getName());
        info.setText("");
        status.setText(UsbMusicService.play(getContext(), track)
                ? "불러오는 중…" : "음악을 재생할 수 없습니다");
    }

    private void toggle() {
        if (UsbMusicService.state().file == null) start();
        else UsbMusicService.toggle();
    }

    private void stop() {
        UsbMusicService.stopMusic();
        back.run();
    }

    private void refresh() {
        if (closed) return;
        UsbMusicService.State s = UsbMusicService.state();
        if (s.durationMs <= 0 || s.file == null || !s.file.equals(track)) dragging = false;
        if (s.file != null) {
            track = s.file;
            // The preview keeps its current binding on pause, resume and seek.
            preview.album(cover, track, device);
            title.setText(s.title);
            String format = track.getName().substring(track.getName().lastIndexOf('.') + 1);
            info.setText("USB 음악    ·    " + (s.index + 1) + " / " + s.count
                    + "    ·    " + format.toUpperCase(Locale.ROOT));
        } else preview.clear();
        status.setText(s.error != null ? s.error : s.buffering ? "불러오는 중…"
                : s.playing ? "재생 중" : s.file == null ? "재생 종료" : "일시정지");
        play.setText(s.playing ? "일시정지" : s.file == null ? "다시 재생" : "재생");
        if (s.file == null && (next.isFocused() || previous.isFocused() || seek.isFocused()))
            play.requestFocus();
        previous.setEnabled(s.file != null);
        next.setEnabled(s.file != null);
        previous.setAlpha(s.file == null ? .45f : 1f);
        next.setAlpha(previous.getAlpha());
        duration.setText(s.durationMs > 0 ? time(s.durationMs) : "");
        seek.setEnabled(s.durationMs > 0);
        seek.setMax(s.durationMs);
        seek.setKeyProgressIncrement(10000);
        updateTime();
    }

    private void updateTime() {
        removeCallbacks(progress);
        if (closed) return;
        UsbMusicService.State s = UsbMusicService.state();
        if (!dragging) {
            showTime(s.positionMs, s.durationMs);
            seek.setProgress(s.positionMs);
        }
        if (s.playing) postDelayed(progress, 500);
    }

    private void showTime(int positionMs, int durationMs) {
        elapsed.setText(time(positionMs));
        // Round up so sub-second progress doesn't show zero before the track ends.
        long left = Math.max(0L, (long) durationMs - positionMs);
        remaining.setText(durationMs > 0 ? UsbMediaPreview.duration((left + 999) / 1000 * 1000) + " 남음" : "");
    }

    private static String time(int millis) {
        int seconds = millis / 1000;
        if (seconds >= 3600)
            return String.format(Locale.ROOT, "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60);
        return String.format(Locale.ROOT, "%d:%02d", seconds / 60, seconds % 60);
    }

    @Override public boolean dispatchKeyEvent(KeyEvent event) {
        boolean first = event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0;
        int key = event.getKeyCode();
        switch (key) {
            case KeyEvent.KEYCODE_ESCAPE: case KeyEvent.KEYCODE_BACK:
                if (event.getAction() == KeyEvent.ACTION_UP && !event.isCanceled()) back.run();
                return true;
            case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE: case KeyEvent.KEYCODE_SPACE:
                if (first) toggle();
                return true;
            case KeyEvent.KEYCODE_MEDIA_PLAY:
                if (first && !UsbMusicService.state().playing) toggle();
                return true;
            case KeyEvent.KEYCODE_MEDIA_PAUSE:
                if (first) UsbMusicService.pauseMusic();
                return true;
            case KeyEvent.KEYCODE_MEDIA_PREVIOUS: case KeyEvent.KEYCODE_PROG_RED:
                if (first) UsbMusicService.previous();
                return true;
            case KeyEvent.KEYCODE_MEDIA_NEXT: case KeyEvent.KEYCODE_PROG_BLUE:
                if (first) UsbMusicService.next();
                return true;
            case KeyEvent.KEYCODE_MEDIA_STOP:
                if (first) stop();
                return true;
            case KeyEvent.KEYCODE_MEDIA_REWIND: case KeyEvent.KEYCODE_MEDIA_FAST_FORWARD:
                if (event.getAction() == KeyEvent.ACTION_DOWN)
                    UsbMusicService.seekTo(UsbMusicService.state().positionMs
                            + (key == KeyEvent.KEYCODE_MEDIA_REWIND ? -10000 : 10000));
                return true;
            default: return super.dispatchKeyEvent(event);
        }
    }

    void close() {
        if (closed) return;
        closed = true;
        UsbMusicService.unobserve(changed);
        removeCallbacks(progress);
        preview.clear();
    }

    @Override protected void onDetachedFromWindow() {
        close();
        preview.close();
        super.onDetachedFromWindow();
    }

    /** Vector artwork for local tracks with no metadata dependency. */
    private static final class Record extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Shader cover = new LinearGradient(-94, -94, 80, 100,
                new int[] {0xffa1c5ff, 0xff4266e9, 0xff7533be}, null, Shader.TileMode.CLAMP);
        private final Shader fold = new LinearGradient(-68, -40, 68, 100,
                new int[] {0xff141743, 0xff4637b9, 0xffbe9dff}, null, Shader.TileMode.CLAMP);
        private final Shader vinyl = new LinearGradient(-72, -45, 78, 54,
                new int[] {0xff30303e, CANVAS, 0xff222235, CANVAS}, null, Shader.TileMode.CLAMP);
        Record(Context context) { super(context); }
        @Override protected void onDraw(Canvas canvas) {
            float c = getWidth() / 2f;
            canvas.translate(c, c);
            canvas.scale(c / 100f, c / 100f);
            paint.setStyle(Paint.Style.FILL);
            paint.setShader(cover);
            canvas.drawRect(-100, -100, 100, 100, paint);
            paint.setShader(fold);
            canvas.drawCircle(104, 112, 186, paint);
            paint.setShader(cover);
            canvas.drawCircle(146, -138, 168, paint);
            paint.setShader(vinyl);
            canvas.drawCircle(0, 0, 78, paint);
            paint.setShader(null);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(1.1f);
            paint.setColor(0x24d8d8ff);
            for (int r = 32; r < 77; r += 4) canvas.drawCircle(0, 0, r, paint);
            paint.setColor(0x55d8d8ff);
            for (int r = 36; r < 77; r += 4) {
                canvas.drawArc(-r, -r, r, r, 203, 35, false, paint);
                canvas.drawArc(-r, -r, r, r, 23, 35, false, paint);
            }
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(WHITE);
            canvas.drawCircle(0, 0, 27, paint);
            paint.setColor(ACCENT);
            canvas.drawCircle(0, 0, 24, paint);
            paint.setColor(INK);
            canvas.drawCircle(0, 0, 5, paint);
        }
    }
}
