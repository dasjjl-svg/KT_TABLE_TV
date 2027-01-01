package org.ct1105.remotekeys.tv;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSession;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.KeyEvent;

import java.util.HashMap;
import java.util.Map;
import java.util.Objects;
import java.util.function.IntPredicate;
import java.util.function.Supplier;

import static android.view.KeyEvent.*;

/** Route the transport row to the visible video, ahead of background music shortcuts. */
final class MiniPlayback {
    interface LocalPlayer {
        boolean handle(String owner, int command, KeyEvent original);
    }
    private final LocalPlayer local;
    private static final String HOME = "org.ct1105.homepanel.tv";
    private final Context context;
    private final Supplier<String> owner;
    private final IntPredicate netflix;
    private final Map<Long, Long> held = new HashMap<>();
    private MediaSession.Token lastToken;
    private String lastMedia;
    private long lastItem, lastDuration, lastTime, lastFrom, lastGoal;
    private boolean lastPlaying;

    MiniPlayback(Context context, Supplier<String> owner, IntPredicate netflix) {
        this(context, owner, netflix, (pkg, command, event) -> false);
    }

    MiniPlayback(Context context, Supplier<String> owner, IntPredicate netflix, LocalPlayer local) {
        this.context = context;
        this.owner = owner;
        this.netflix = netflix;
        this.local = local;
    }

    void clear() {
        held.clear();
        lastToken = null;
        lastMedia = null;
    }

    private static int command(KeyEvent event) {
        int scan = event.getScanCode();
        if (RemotePolicy.isTrackKey(scan)) {
            InputDevice device = event.getDevice();
            if (device != null && RemotePolicy.handles(device.getName(), scan)) {
                return scan == RemotePolicy.PREVIOUS ? KEYCODE_MEDIA_REWIND : KEYCODE_MEDIA_FAST_FORWARD;
            }
        }
        switch (event.getKeyCode()) {
            case KEYCODE_MEDIA_PREVIOUS: case KEYCODE_MEDIA_REWIND: return KEYCODE_MEDIA_REWIND;
            case KEYCODE_MEDIA_NEXT: case KEYCODE_MEDIA_FAST_FORWARD: return KEYCODE_MEDIA_FAST_FORWARD;
            case KEYCODE_MEDIA_PLAY_PAUSE: return KEYCODE_MEDIA_PLAY_PAUSE;
            default: return 0;
        }
    }

    boolean key(KeyEvent event) {
        // Only the initial DOWN may choose a destination. A repeat or UP can arrive
        // after a task switch, a media session replacement or an overlay opening.
        long id = ((long) event.getDeviceId() << 32) | (event.getKeyCode() & 0xffffffffL);
        Long down = held.get(id);
        if (down != null && down == event.getDownTime()) {
            if (event.getAction() == ACTION_UP || event.isCanceled()) held.remove(id);
            return true;
        }
        if (event.getAction() != ACTION_DOWN || event.getRepeatCount() != 0 || event.isCanceled()) return false;
        int key = command(event);
        if (key == 0) return false;
        held.remove(id);
        try {
            String pkg = owner.get();
            if (pkg == null || RemotePolicy.isMusicApp(pkg)) return false;
            boolean handled = MobileNavigationPolicy.NETFLIX.equals(pkg)
                    ? netflix.test(key) : dispatch(pkg, key);
            if (!handled && !local.handle(pkg, key, event)) return false;
            held.put(id, event.getDownTime());
            return true;
        } catch (RuntimeException gone) {
            lastToken = null;
            return false;
        }
    }

    private static boolean video(String pkg, MediaController.PlaybackInfo route) {
        switch (pkg) {
            case "org.smarttube.stable": case "com.teamsmart.videomanager.tv":
            case "com.google.android.youtube.tv": case "com.google.android.youtube":
            case "net.laftel.tvapp.gts": case "laftel.net.laftel":
            case "com.navercorp.game.android.community":
            case "kr.co.afreecatv.atv": case "kr.co.nowcom.mobile.afreeca":
                return true;
            default:
                AudioAttributes attrs = route.getAudioAttributes();
                return attrs != null && attrs.getContentType() == AudioAttributes.CONTENT_TYPE_MOVIE;
        }
    }

    private boolean dispatch(String pkg, int key) {
        boolean usb = HOME.equals(pkg);
        MediaSessionManager sessions = context.getSystemService(MediaSessionManager.class);
        for (MediaController player : sessions.getActiveSessions(null)) {
            if (!pkg.equals(player.getPackageName())) continue;
            MediaController.PlaybackInfo route = player.getPlaybackInfo();
            if (route == null || route.getPlaybackType() != MediaController.PlaybackInfo.PLAYBACK_TYPE_LOCAL)
                continue;
            if (usb ? !"CtUsbVideo".equals(player.getTag()) : !video(pkg, route)) continue;
            PlaybackState state = player.getPlaybackState();
            if (state == null) continue;
            boolean playing = state.getState() == PlaybackState.STATE_PLAYING;
            if (!playing && state.getState() != PlaybackState.STATE_PAUSED) continue;
            if (key == KEYCODE_MEDIA_PLAY_PAUSE) {
                lastToken = null;
                return NetflixPlayback.send(player, state, NetflixTransport.TOGGLE.resolve(playing));
            }
            boolean back = key == KEYCODE_MEDIA_REWIND;
            if (usb) {
                // This session implements relative seeks against the actual decoder
                // position. Its last published timeline can lag behind playback.
                if (back) player.getTransportControls().rewind();
                else player.getTransportControls().fastForward();
            } else if ((state.getActions() & PlaybackState.ACTION_SEEK_TO) != 0) {
                seek(player, state, playing, back);
            }
            // An unseekable live stream must not advance a playlist or background song.
            return true;
        }
        return false;
    }

    private void seek(MediaController player, PlaybackState state, boolean playing, boolean back) {
        MediaMetadata info = player.getMetadata();
        long duration = info == null ? 0 : info.getLong(MediaMetadata.METADATA_KEY_DURATION);
        String media = info == null ? null : info.getString(MediaMetadata.METADATA_KEY_MEDIA_ID);
        long now = SystemClock.elapsedRealtime();
        float speed = state.getPlaybackSpeed();
        long from = NetflixTransport.positionAt(state.getPosition(), duration, playing, speed,
                state.getLastPositionUpdateTime(), now);
        if (from < 0) return;
        // A second click can arrive before the player acknowledges the first.
        // Reuse our target only for the same item and a still stale position.
        if (lastToken != null && lastToken.equals(player.getSessionToken())
                && lastItem == state.getActiveQueueItemId() && Objects.equals(lastMedia, media)
                && lastPlaying == playing && lastDuration == duration && now - lastTime <= 900
                && Math.abs(from - lastFrom) <= 1500) {
            from = NetflixTransport.positionAt(lastGoal, duration, playing, speed, lastTime, now);
        } else {
            lastFrom = from;
        }
        NetflixTransport step = back ? NetflixTransport.BACKWARD : NetflixTransport.FORWARD;
        long target = step.stepFrom(from, duration);
        if (target < 0) return;
        player.getTransportControls().seekTo(target);
        lastGoal = target;
        lastTime = now;
        lastToken = player.getSessionToken();
        lastMedia = media;
        lastItem = state.getActiveQueueItemId();
        lastPlaying = playing;
        lastDuration = duration;
    }
}
