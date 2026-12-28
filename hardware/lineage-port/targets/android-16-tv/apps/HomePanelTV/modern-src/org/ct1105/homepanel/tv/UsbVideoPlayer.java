package org.ct1105.homepanel.tv;

import android.content.Context;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.MediaPlayer;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.system.ErrnoException;
import android.system.Os;
import android.text.TextUtils;
import android.util.Log;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileDescriptor;
import java.io.IOException;
import java.util.Locale;
import java.util.function.Consumer;

/** One video at a time. The host owns the volume snapshot and navigation. */
final class UsbVideoPlayer extends FrameLayout implements SurfaceHolder.Callback {
    private static final String TAG = "CtUsbVideo";
    private static final int WHITE = 0xfffafafa, MUTED = 0xffb0b0b7;
    private static final int BLUE = 0xff3067ed, ACCENT = 0xff88b4ff;
    private static final AudioAttributes MOVIE = new AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MOVIE).build();
    private static final long ACTIONS = PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE
            | PlaybackState.ACTION_PLAY_PAUSE | PlaybackState.ACTION_STOP | PlaybackState.ACTION_SEEK_TO
            | PlaybackState.ACTION_REWIND | PlaybackState.ACTION_FAST_FORWARD
            | PlaybackState.ACTION_SKIP_TO_PREVIOUS | PlaybackState.ACTION_SKIP_TO_NEXT;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final HandlerThread thread = new HandlerThread(TAG);
    private final Handler worker;
    private final AudioManager audio;
    private final Runnable previous, next, back, hide;
    private final SurfaceView surface;
    private final LinearLayout controls;
    private final TextView count, title, time, toggle, status;
    private final SeekBar progress;
    private volatile Playback current;
    private boolean surfaceReady, closed, playing, dragging;
    private int videoWidth, videoHeight, duration;

    UsbVideoPlayer(Context context, Runnable previous, Runnable next, Runnable back) {
        super(context);
        this.previous = previous;
        this.next = next;
        this.back = back;
        audio = context.getSystemService(AudioManager.class);
        thread.start();
        worker = new Handler(thread.getLooper());
        setBackgroundColor(Color.BLACK);
        setFocusableInTouchMode(true);
        setDescendantFocusability(FOCUS_BLOCK_DESCENDANTS);
        surface = new SurfaceView(context);
        surface.getHolder().addCallback(this);
        addView(surface, new LayoutParams(-1, -1, Gravity.CENTER));
        status = label(18, WHITE);
        addView(status, new LayoutParams(-2, -2, Gravity.CENTER));
        controls = new LinearLayout(context);
        controls.setOrientation(LinearLayout.VERTICAL);
        controls.setPadding(dp(32), dp(64), dp(32), dp(20));
        controls.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                new int[]{Color.TRANSPARENT, 0xb0000000, 0xe6000000, Color.BLACK}));
        addView(controls, new LayoutParams(-1, -2, Gravity.BOTTOM));
        hide = () -> controls.setVisibility(GONE);
        LinearLayout heading = row();
        count = label(15, MUTED);
        count.setPadding(0, 0, dp(16), 0);
        heading.addView(count);
        title = label(21, WHITE);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        title.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        heading.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        heading.addView(button("뒤로  목록", back, false), new LinearLayout.LayoutParams(dp(100), dp(48)));

        LinearLayout timeline = row();
        progress = new SeekBar(context);
        progress.setContentDescription("동영상 재생 위치");
        progress.setSplitTrack(false);
        progress.setProgressBackgroundTintList(ColorStateList.valueOf(0x66ffffff));
        progress.setProgressTintList(ColorStateList.valueOf(BLUE));
        progress.setThumbTintList(ColorStateList.valueOf(ACCENT));
        progress.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onStartTrackingTouch(SeekBar bar) { dragging = true; reveal(); }
            @Override public void onProgressChanged(SeekBar bar, int value, boolean user) {
                if (user) showTime(value);
            }
            @Override public void onStopTrackingTouch(SeekBar bar) {
                dragging = false;
                int value = bar.getProgress();
                command(p -> p.onSeekTo(value));
            }
        });
        timeline.addView(progress, new LinearLayout.LayoutParams(0, dp(48), 1));
        time = label(15, WHITE);
        time.setFontFeatureSettings("tnum");
        time.setPadding(dp(8), 0, 0, 0);
        timeline.addView(time);

        LinearLayout buttons = row();
        sideButton(buttons, "↑ 이전", previous);
        sideButton(buttons, "← 10초", () -> command(Playback::onRewind));
        toggle = button("", () -> command(Playback::toggle), true);
        buttons.addView(toggle, new LinearLayout.LayoutParams(dp(164), dp(48)));
        sideButton(buttons, "10초 →", () -> command(Playback::onFastForward));
        sideButton(buttons, "다음 ↓", next);
        setOnClickListener(v -> command(Playback::toggle));
        setOnKeyListener((v, key, event) -> handleKey(key, event));
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }

    private TextView label(int size, int color) {
        TextView text = new TextView(getContext());
        text.setSingleLine(true);
        text.setTextSize(size);
        text.setTextColor(color);
        return text;
    }

    private LinearLayout row() {
        LinearLayout row = new LinearLayout(getContext());
        row.setGravity(Gravity.CENTER_VERTICAL);
        controls.addView(row, new LinearLayout.LayoutParams(-1, -2));
        return row;
    }

    private TextView button(String name, Runnable action, boolean primary) {
        TextView button = label(16, WHITE);
        GradientDrawable pill = new GradientDrawable();
        pill.setCornerRadius(dp(24));
        pill.setColor(primary ? BLUE : Color.WHITE);
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(0x33ffffff),
                primary ? pill : null, primary ? null : pill));
        if (primary) button.setTypeface(Typeface.DEFAULT_BOLD);
        button.setText(name);
        button.setGravity(Gravity.CENTER);
        button.setOnClickListener(v -> action.run());
        return button;
    }

    private void sideButton(LinearLayout row, String name, Runnable action) {
        row.addView(button(name, action, false), new LinearLayout.LayoutParams(0, dp(48), 1));
    }

    // KT remotes can report the same transport controls as color or track keys.
    // Only the movie player treats them as seeks. Up/down still change files.
    private static int videoKey(int key, KeyEvent event) {
        switch (event.getScanCode()) {
            case 168: case 398: return KeyEvent.KEYCODE_MEDIA_REWIND;
            case 164: return KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE;
            case 208: case 401: return KeyEvent.KEYCODE_MEDIA_FAST_FORWARD;
        }
        switch (key) {
            case KeyEvent.KEYCODE_PROG_RED: case KeyEvent.KEYCODE_MEDIA_PREVIOUS:
                return KeyEvent.KEYCODE_MEDIA_REWIND;
            case KeyEvent.KEYCODE_PROG_BLUE: case KeyEvent.KEYCODE_MEDIA_NEXT:
                return KeyEvent.KEYCODE_MEDIA_FAST_FORWARD;
            default: return key;
        }
    }

    private boolean handleKey(int key, KeyEvent event) {
        boolean first = event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0;
        switch (videoKey(key, event)) {
            case KeyEvent.KEYCODE_DPAD_LEFT: case KeyEvent.KEYCODE_MEDIA_REWIND:
                if (first) command(Playback::onRewind);
                break;
            case KeyEvent.KEYCODE_DPAD_RIGHT: case KeyEvent.KEYCODE_MEDIA_FAST_FORWARD:
                if (first) command(Playback::onFastForward);
                break;
            case KeyEvent.KEYCODE_DPAD_CENTER: case KeyEvent.KEYCODE_ENTER: case KeyEvent.KEYCODE_NUMPAD_ENTER:
            case KeyEvent.KEYCODE_SPACE: case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
                if (first) performClick();
                break;
            case KeyEvent.KEYCODE_DPAD_UP:
                if (first) previous.run();
                break;
            case KeyEvent.KEYCODE_DPAD_DOWN:
                if (first) next.run();
                break;
            case KeyEvent.KEYCODE_MEDIA_PLAY: if (first) command(Playback::onPlay); break;
            case KeyEvent.KEYCODE_MEDIA_PAUSE: if (first) pause(); break;
            case KeyEvent.KEYCODE_INFO: if (first) reveal(); break;
            case KeyEvent.KEYCODE_ESCAPE: case KeyEvent.KEYCODE_MEDIA_STOP:
                if (event.getAction() == KeyEvent.ACTION_UP && !event.isCanceled()) back.run();
                break;
            default: return false;
        }
        return true;
    }

    private void command(Consumer<Playback> action) {
        Playback p = current;
        if (p == null) return;
        reveal();
        worker.post(() -> { if (p == current) action.accept(p); });
    }

    void pause() { command(Playback::onPause); }

    private void reveal() {
        ui.removeCallbacks(hide);
        controls.setVisibility(VISIBLE);
        if (playing && !dragging) ui.postDelayed(hide, 4000);
    }

    private static String stamp(int millis) {
        int s = Math.max(0, millis) / 1000;
        return s < 3600 ? String.format(Locale.ROOT, "%d:%02d", s / 60, s % 60)
                : String.format(Locale.ROOT, "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60);
    }

    private void showTime(int position) { time.setText(stamp(position) + " / " + stamp(duration)); }

    void show(File file, long device, int index, int total) {
        if (closed) return;
        reset();
        requestFocus();
        count.setText((index + 1) + " / " + total);
        title.setText(file.getName());
        time.setText("");
        toggle.setText("확인  일시정지");
        status.setText("동영상을 불러오는 중…");
        status.setVisibility(VISIBLE);
        reveal();
        Playback p = new Playback(file, device);
        current = p;
        ui.postDelayed(p.timeout, 15000);
        if (surfaceReady) worker.post(p::open);
    }

    @Override public void surfaceCreated(SurfaceHolder holder) {
        surfaceReady = true;
        Playback p = current;
        if (p != null) worker.post(p::open);
    }

    @Override public void surfaceChanged(SurfaceHolder holder, int format, int w, int h) {}

    @Override public void surfaceDestroyed(SurfaceHolder holder) {
        surfaceReady = false;
        if (current != null) {
            reset();
            ui.post(() -> { if (!closed && current == null && isAttachedToWindow()) back.run(); });
        }
    }

    @Override protected void onSizeChanged(int w, int h, int oldW, int oldH) {
        super.onSizeChanged(w, h, oldW, oldH);
        fit();
    }

    private void fit() {
        if (videoWidth <= 0 || videoHeight <= 0 || getWidth() <= 0 || getHeight() <= 0) return;
        double scale = Math.min((double) getWidth() / videoWidth, (double) getHeight() / videoHeight);
        int w = Math.max(1, (int) Math.round(videoWidth * scale));
        int h = Math.max(1, (int) Math.round(videoHeight * scale));
        Log.i(TAG, "size=" + videoWidth + "x" + videoHeight + " display=" + w + "x" + h);
        surface.setLayoutParams(new LayoutParams(w, h, Gravity.CENTER));
    }

    private void reset() {
        Playback old = current;
        current = null;
        ui.removeCallbacksAndMessages(null);
        if (old != null) worker.post(old::release);
        setKeepScreenOn(false);
        playing = dragging = false;
        duration = videoWidth = videoHeight = 0;
        progress.setEnabled(false);
        progress.setProgress(0);
    }

    void close() {
        if (closed) return;
        closed = true;
        reset();
        surface.getHolder().removeCallback(this);
        thread.quitSafely();
    }

    // All MediaPlayer operations including opening the removable file share one looper.
    // Identity checks invalidate callbacks from a previous selection or detached volume.
    private final class Playback extends MediaSession.Callback {
        final File file;
        final long device;
        final Runnable timeout = () -> fail("timeout");
        final Runnable tick = this::tick;
        MediaPlayer player;
        MediaSession session;
        AudioFocusRequest focus;
        boolean ready, rendered, wantPlay = true, hasFocus, interrupted, started;
        int length;

        Playback(File file, long device) {
            this.file = file;
            this.device = device;
        }

        void display(Runnable action) {
            ui.post(() -> { if (this == current) action.run(); });
        }

        void fail(String reason) {
            display(() -> {
                Log.w(TAG, "Playback failed: " + reason);
                reset();
                Toast.makeText(getContext(), "이 동영상을 재생할 수 없습니다.", Toast.LENGTH_SHORT).show();
                back.run();
            });
        }

        void open() {
            if (current != this || player != null) return;
            try {
                player = new MediaPlayer();
                player.setAudioAttributes(MOVIE);
                player.setDisplay(surface.getHolder());
                FileDescriptor fd = UsbMediaFile.open(file, device);
                try {
                    player.setDataSource(fd);
                } finally {
                    Os.close(fd);
                }
                if (this != current) return;
                player.setOnPreparedListener(p -> prepared());
                player.setOnVideoSizeChangedListener((p, w, h) -> size(w, h));
                player.setOnCompletionListener(p -> onStop());
                player.setOnSeekCompleteListener(p -> publish());
                player.setOnErrorListener((p, what, extra) -> {
                    fail("media " + what + "/" + extra);
                    return true;
                });
                player.setOnInfoListener((p, what, extra) -> {
                    if (this != current) return true;
                    if (what == MediaPlayer.MEDIA_INFO_VIDEO_NOT_PLAYING) fail("video unavailable");
                    if (what == MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START) {
                        rendered = true;
                        ui.removeCallbacks(timeout);
                        Log.i(TAG, "rendering start");
                        display(() -> status.setVisibility(GONE));
                        p.setVolume(1f, 1f);
                    }
                    return true;
                });
                player.prepareAsync();
            } catch (IOException | ErrnoException | RuntimeException e) {
                fail("open");
            }
        }

        void size(int w, int h) {
            if (w <= 0 || h <= 0) return;
            display(() -> {
                if (videoWidth == w && videoHeight == h) return;
                videoWidth = w;
                videoHeight = h;
                fit();
            });
        }

        void prepared() {
            if (current != this) return;
            try {
                boolean video = false;
                for (MediaPlayer.TrackInfo track : player.getTrackInfo())
                    if (track.getTrackType() == MediaPlayer.TrackInfo.MEDIA_TRACK_TYPE_VIDEO) video = true;
                if (!video) { fail("no video track"); return; }
                // A decoder can reject the video after preparation. Stay silent until the first frame.
                player.setVolume(0f, 0f);
                size(player.getVideoWidth(), player.getVideoHeight());
                length = Math.max(0, player.getDuration());
                ready = true;
                focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN).setAudioAttributes(MOVIE)
                        .setWillPauseWhenDucked(true).setOnAudioFocusChangeListener(this::focusChanged, worker).build();
                session = new MediaSession(getContext(), TAG);
                session.setCallback(this, worker);
                session.setMetadata(new MediaMetadata.Builder()
                        .putString(MediaMetadata.METADATA_KEY_TITLE, file.getName())
                        .putString(MediaMetadata.METADATA_KEY_ARTIST, "USB")
                        .putLong(MediaMetadata.METADATA_KEY_DURATION, length).build());
                session.setActive(true);
                display(() -> {
                    duration = length;
                    progress.setMax(length);
                    progress.setEnabled(length > 0);
                });
                update();
            } catch (RuntimeException e) {
                fail("prepare");
            }
        }

        private void focusChanged(int change) {
            if (this != current || !hasFocus) return;
            if (change == AudioManager.AUDIOFOCUS_LOSS) onPause();
            else {
                interrupted = change != AudioManager.AUDIOFOCUS_GAIN;
                update();
            }
        }

        void update() {
            if (this != current || !ready) return;
            try {
                if (wantPlay && !hasFocus) {
                    hasFocus = audio.requestAudioFocus(focus) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED;
                    if (!hasFocus) wantPlay = false;
                }
                boolean play = wantPlay && !interrupted;
                if (play && !started) player.start();
                if (!play && started) player.pause();
                started = play;
                if (!wantPlay && hasFocus) {
                    audio.abandonAudioFocusRequest(focus);
                    hasFocus = false;
                }
                ui.removeCallbacks(timeout);
                if (play && !rendered) ui.postDelayed(timeout, 15000);
                boolean loading = !rendered;
                display(() -> {
                    playing = play;
                    setKeepScreenOn(play);
                    toggle.setText(play ? "확인  일시정지" : "확인  재생");
                    if (loading) status.setText(play ? "동영상을 불러오는 중…" : "확인을 눌러 재생하세요");
                    reveal();
                });
                publish();
                worker.removeCallbacks(tick);
                if (play) worker.postDelayed(tick, 500);
            } catch (RuntimeException e) {
                fail("play");
            }
        }

        void publish() {
            if (current != this || !ready) return;
            try {
                int pos = player.getCurrentPosition();
                session.setPlaybackState(new PlaybackState.Builder().setActions(ACTIONS)
                        .setState(started ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED,
                                pos, started ? 1f : 0f).build());
                position(pos);
            } catch (IllegalStateException e) { fail("position"); }
        }

        void position(int pos) {
            display(() -> {
                if (!dragging && controls.getVisibility() == VISIBLE) {
                    progress.setProgress(pos);
                    showTime(pos);
                }
            });
        }

        void tick() {
            if (!started || this != current) return;
            try {
                position(player.getCurrentPosition());
                worker.postDelayed(tick, 500);
            } catch (IllegalStateException e) { fail("position"); }
        }

        void toggle() { if (wantPlay) onPause(); else onPlay(); }
        @Override public boolean onMediaButtonEvent(Intent intent) {
            KeyEvent event = intent.getParcelableExtra(Intent.EXTRA_KEY_EVENT);
            if (event == null || this != current) return false;
            boolean first = event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0;
            switch (videoKey(event.getKeyCode(), event)) {
                case KeyEvent.KEYCODE_MEDIA_REWIND: if (first) onRewind(); return true;
                case KeyEvent.KEYCODE_MEDIA_FAST_FORWARD: if (first) onFastForward(); return true;
                case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE: if (first) toggle(); return true;
                default: return super.onMediaButtonEvent(intent);
            }
        }
        @Override public void onPlay() { wantPlay = true; update(); }
        @Override public void onPause() { wantPlay = interrupted = false; update(); }
        @Override public void onStop() { display(back); }
        @Override public void onSkipToPrevious() { onRewind(); }
        @Override public void onSkipToNext() { onFastForward(); }
        @Override public void onRewind() { seek(-10000, true); }
        @Override public void onFastForward() { seek(10000, true); }
        @Override public void onSeekTo(long pos) { seek(pos, false); }

        void seek(long pos, boolean relative) {
            if (this != current || !ready || length == 0) return;
            try {
                if (relative) pos += player.getCurrentPosition();
                player.seekTo(Math.max(0L, Math.min(length - 1L, pos)), MediaPlayer.SEEK_CLOSEST);
                display(UsbVideoPlayer.this::reveal);
            } catch (IllegalStateException e) { fail("seek"); }
        }

        void release() {
            worker.removeCallbacks(tick);
            if (hasFocus) audio.abandonAudioFocusRequest(focus);
            if (session != null) session.release();
            if (player != null) player.release();
        }
    }
}
