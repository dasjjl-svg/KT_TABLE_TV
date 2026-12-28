package org.ct1105.homepanel.tv;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.MediaPlayer;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.util.Log;

import java.io.File;
import java.io.FileDescriptor;
import java.io.IOException;
import java.util.ArrayList;
import java.util.BitSet;
import java.util.List;
import java.util.function.Consumer;

/** Shared by the USB watcher and in-app music library. No paths in intents. */
public final class UsbMusicService extends Service {
    private static final String TAG = "CtUsbMusic";
    private static final String CHANNEL = "usb_music";
    private static final AudioAttributes MUSIC = new AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build();
    private static final long ACTIONS = PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE
            | PlaybackState.ACTION_PLAY_PAUSE | PlaybackState.ACTION_STOP | PlaybackState.ACTION_SEEK_TO
            | PlaybackState.ACTION_SKIP_TO_NEXT | PlaybackState.ACTION_SKIP_TO_PREVIOUS;

    // Main thread only. A manual selection must not signal a drive replacement.
    static int mountGeneration;
    private static final String SELECT = "org.ct1105.homepanel.tv.action.PLAY_USB_TRACK";
    private static UsbMusicService current;
    private static File pending;
    private static int request;
    private static final List<Runnable> observers = new ArrayList<>();
    private static State latest = State.idle(null);

    static final class State {
        final File file;
        final String title, error;
        final int index, count, positionMs, durationMs;
        final boolean playing, buffering;
        private final long updated;

        private State(File file, int index, int count, int position, int duration,
                      int state, String error) {
            this.file = file;
            this.index = index;
            this.count = count;
            this.error = error;
            String name = file == null ? "" : file.getName();
            title = name.lastIndexOf('.') > 0 ? name.substring(0, name.lastIndexOf('.')) : name;
            playing = state == PlaybackState.STATE_PLAYING;
            buffering = state == PlaybackState.STATE_BUFFERING;
            positionMs = Math.max(0, position);
            durationMs = Math.max(0, duration);
            updated = playing ? SystemClock.elapsedRealtime() : 0;
        }

        private static State idle(String error) {
            return new State(null, -1, 0, 0, 0, PlaybackState.STATE_STOPPED, error);
        }
    }

    static State state() {
        State s = latest;
        if (!s.playing || s.durationMs == 0) return s;
        long elapsed = SystemClock.elapsedRealtime() - s.updated;
        return new State(s.file, s.index, s.count, (int) Math.min(s.durationMs, s.positionMs + elapsed),
                s.durationMs, PlaybackState.STATE_PLAYING, s.error);
    }

    static void observe(Runnable listener) {
        if (!observers.contains(listener)) observers.add(listener);
        listener.run();
    }

    static void unobserve(Runnable listener) { observers.remove(listener); }

    private static void report(State state) {
        latest = state;
        for (Runnable listener : new ArrayList<>(observers)) listener.run();
    }

    static boolean play(Context context, File file) {
        if (file == null || !file.getPath().startsWith(UsbPlaylist.ROOT.getPath() + "/")) return false;
        // Match only the latest in-process request, then resolve it against a
        // filtered scan on the worker. Never open the caller's File directly.
        pending = file;
        Intent intent = new Intent(context, UsbMusicService.class).setAction(SELECT)
                .putExtra("request", ++request);
        try {
            if (context.startForegroundService(intent) != null) return true;
        } catch (IllegalStateException | SecurityException denied) {
            Log.w(TAG, "Cannot start USB music");
        }
        pending = null;
        return false;
    }

    private static void control(Consumer<UsbMusicService> action) {
        UsbMusicService service = current;
        if (service != null) service.worker.post(() -> {
            if (!service.closed && service.session != null) action.accept(service);
        });
    }

    static void toggle() { control(s -> { if (s.wantPlay && !s.transientLoss) s.pause(); else s.resume(); }); }
    static void pauseMusic() { control(UsbMusicService::pause); }
    static void next() { control(UsbMusicService::forward); }
    static void previous() { control(UsbMusicService::backward); }
    static void seekTo(int millis) { control(s -> s.seek(millis)); }
    static void stopMusic() {
        pending = null;
        if (current != null) current.stopSelf();
        else report(State.idle(null));
    }

    // Scan, focus changes, transport commands and MediaPlayer callbacks share one looper.
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile int latestStart;
    private int command;
    private long device;
    private final HandlerThread thread = new HandlerThread(TAG);
    private Handler worker;
    private volatile boolean closed;
    private AudioManager audio;
    private AudioFocusRequest focus;
    private MediaSession session;
    private MediaPlayer player;
    private List<File> queue;
    private final BitSet unreadable = new BitSet();
    private int index;
    private boolean ready, requestedFocus, transientLoss, wantPlay = true;
    private final Runnable timeout = this::skipBroken;

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public void onCreate() {
        super.onCreate();
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel(CHANNEL, "USB 음악", NotificationManager.IMPORTANCE_LOW));
        startForeground(41, new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.ic_media_play).setContentTitle("USB 음악")
                .setOnlyAlertOnce(true).setOngoing(true).build());
        thread.start();
        worker = new Handler(thread.getLooper());
        current = this;
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        final File selected;
        if (intent != null && SELECT.equals(intent.getAction())) {
            if (pending == null || intent.getIntExtra("request", -1) != request) {
                if (latestStart == 0 && pending == null) stopSelfResult(startId);
                return START_NOT_STICKY;
            }
            selected = pending;
        } else {
            mountGeneration++;
            selected = null;
            report(State.idle(null));
        }
        pending = null;
        latestStart = startId;
        worker.post(() -> open(startId, selected));
        return START_NOT_STICKY;
    }

    private void open(int startId, File selected) {
        if (closed) return;
        command = startId;
        if (selected == null) {
            releaseSession();
            unreadable.clear();
            queue = null;
        }
        if (queue == null) {
            try {
                device = Os.stat(UsbPlaylist.ROOT.getPath()).st_dev;
                queue = UsbPlaylist.scan(UsbPlaylist.ROOT);
            } catch (ErrnoException | IOException | RuntimeException unavailable) {
                Log.w(TAG, "USB scan unavailable");
                finish(selected == null ? null : "USB를 읽을 수 없습니다");
                return;
            }
            Log.i(TAG, "USB tracks=" + queue.size());
        }
        if (closed || startId != latestStart) return;
        int first = selected == null ? 0 : queue.indexOf(selected);
        if (first < 0 || queue.isEmpty()) {
            finish(selected == null ? null : "선택한 곡을 찾을 수 없습니다");
            return;
        }
        if (session == null) {
            audio = getSystemService(AudioManager.class);
            focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN).setAudioAttributes(MUSIC)
                    .setWillPauseWhenDucked(true).setOnAudioFocusChangeListener(this::focusChanged, worker).build();
            session = new MediaSession(this, TAG);
            session.setCallback(new MediaSession.Callback() {
                @Override public void onPlay() { resume(); }
                @Override public void onPause() { pause(); }
                @Override public void onStop() { finish(null); }
                @Override public void onSkipToNext() { forward(); }
                @Override public void onSkipToPrevious() { backward(); }
                @Override public void onSeekTo(long millis) { seek(millis); }
            }, worker);
            session.setActive(true);
        }
        if (transientLoss) abandonFocus();
        wantPlay = true;
        unreadable.clear(first);
        load(first);
    }

    private void forward() { load(unreadable.nextClearBit(index + 1)); }

    private void backward() {
        int previous = unreadable.previousClearBit(index - 1);
        load(previous < 0 ? index : previous);
    }

    private void load(int next) {
        releasePlayer();
        if (closed || session == null) return;
        if (next >= queue.size()) {
            finish(null);
            return;
        }
        index = next;
        File track = queue.get(index);
        String name = track.getName();
        session.setMetadata(new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, name.substring(0, name.lastIndexOf('.')))
                .putString(MediaMetadata.METADATA_KEY_ARTIST, "USB")
                .putLong(MediaMetadata.METADATA_KEY_TRACK_NUMBER, index + 1)
                .putLong(MediaMetadata.METADATA_KEY_NUM_TRACKS, queue.size()).build());
        publish(PlaybackState.STATE_BUFFERING, null);
        try {
            player = new MediaPlayer();
            player.setAudioAttributes(MUSIC);
            FileDescriptor fd = UsbMediaFile.open(track, device);
            try {
                player.setDataSource(fd);
            } finally {
                Os.close(fd);
            }
            player.setOnPreparedListener(p -> {
                if (closed || p != player) return;
                worker.removeCallbacks(timeout);
                ready = true;
                update();
            });
            player.setOnSeekCompleteListener(p -> { if (p == player) update(); });
            player.setOnCompletionListener(p -> { if (p == player) forward(); });
            player.setOnErrorListener((p, what, extra) -> {
                if (p == player) skipBroken();
                return true;
            });
            player.prepareAsync();
            worker.postDelayed(timeout, 15000);
        } catch (ErrnoException | IOException | RuntimeException invalid) {
            skipBroken();
        }
    }

    private void skipBroken() {
        if (closed || session == null) return;
        Log.w(TAG, "Skipping unreadable USB track " + (index + 1));
        releasePlayer();
        // Keep indices aligned with the library. Yield even on synchronous
        // errors so a corrupt volume cannot trap the worker in a tight loop.
        final int failed = index;
        unreadable.set(failed);
        worker.post(() -> {
            if (closed || session == null || player != null || index != failed) return;
            if (unreadable.nextClearBit(failed + 1) < queue.size()) forward();
            else finish("이 곡을 재생할 수 없습니다");
        });
    }

    private void seek(long millis) {
        if (!ready || closed) return;
        try {
            int duration = player.getDuration();
            if (duration > 0) player.seekTo(Math.max(0, Math.min(duration, millis)), MediaPlayer.SEEK_CLOSEST);
        } catch (IllegalStateException invalid) {
            skipBroken();
        }
    }

    private void update() {
        if (closed || !ready) return;
        String error = null;
        if (wantPlay && !requestedFocus) {
            try {
                requestedFocus = audio.requestAudioFocus(focus) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED;
            } catch (IllegalStateException | SecurityException denied) {
                Log.w(TAG, "Audio focus unavailable");
            }
            if (!requestedFocus) {
                wantPlay = false;
                error = "다른 앱에서 오디오를 사용 중입니다";
            }
        }
        try {
            boolean play = wantPlay && !transientLoss;
            if (play && !player.isPlaying()) player.start();
            if (!play && player.isPlaying()) player.pause();
            publish(play ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED, error);
        } catch (IllegalStateException failed) {
            skipBroken();
        }
    }

    private void publish(int state, String error) {
        int pos = ready ? player.getCurrentPosition() : 0;
        int duration = ready ? player.getDuration() : 0;
        session.setPlaybackState(new PlaybackState.Builder().setActions(ACTIONS)
                .setState(state, pos, state == PlaybackState.STATE_PLAYING ? 1f : 0f).build());
        State snapshot = new State(queue.get(index), index, queue.size(), pos, duration, state, error);
        int id = command;
        main.post(() -> { if (current == this && id == latestStart) report(snapshot); });
    }

    private void focusChanged(int change) {
        if (!requestedFocus || closed) return;
        if (change == AudioManager.AUDIOFOCUS_LOSS) {
            pause();
        } else {
            transientLoss = change != AudioManager.AUDIOFOCUS_GAIN;
            update();
        }
    }

    private void resume() {
        if (transientLoss) abandonFocus();
        wantPlay = true;
        update();
    }

    private void pause() {
        wantPlay = false;
        update();
        abandonFocus();
    }

    private void abandonFocus() {
        if (requestedFocus) audio.abandonAudioFocusRequest(focus);
        requestedFocus = transientLoss = false;
    }

    private void releasePlayer() {
        worker.removeCallbacks(timeout);
        ready = false;
        if (player != null) player.release();
        player = null;
    }

    private void releaseSession() {
        releasePlayer();
        abandonFocus();
        if (session != null) session.release();
        session = null;
    }

    private void finish(String error) {
        releaseSession();
        int id = command;
        main.post(() -> {
            if (current != this || id != latestStart) return;
            report(State.idle(error));
            stopSelfResult(id);
        });
    }

    @Override public void onDestroy() {
        closed = true;
        if (current == this) {
            current = null;
            if (latest.file != null) report(State.idle(null));
        }
        thread.interrupt();
        worker.postAtFrontOfQueue(() -> {
            releaseSession();
            thread.quit();
        });
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }
}
