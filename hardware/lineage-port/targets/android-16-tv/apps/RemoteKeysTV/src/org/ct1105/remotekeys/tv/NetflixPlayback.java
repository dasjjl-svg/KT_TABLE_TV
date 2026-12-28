package org.ct1105.remotekeys.tv;

import android.content.Context;
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSession;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.os.Handler;
import android.os.SystemClock;
import android.view.KeyEvent;

import java.util.function.BooleanSupplier;

/** Called only after the navigator verifies the foreground player and key ownership. */
final class NetflixPlayback {
    private static final String PACKAGE = "com.netflix.mediaclient";
    private static final long BURST_MS = 900;
    private static final long WATCH_MS = 4000;
    private final MediaSessionManager sessions;
    private final Handler main;
    private final BooleanSupplier active;
    private Seek pending;
    private Anchor anchor;

    // Some players publish the original keyframe even after paired output has
    // reached the target. Never carry that bias into the next button press.
    private static final class Anchor {
        final MediaSession.Token token;
        final long item, duration, audioMs, runningFrom;
        final PlaybackState callback;
        final String mediaId;

        Anchor(Seek seek, PlaybackState sample) {
            token = seek.player.getSessionToken();
            item = seek.item;
            duration = seek.duration;
            mediaId = seek.mediaId;
            callback = sample;
            audioMs = seek.proof.audioMs;
            runningFrom = Math.max(seek.firstLandingAt, seek.proof.doneMs);
        }

        long adjustment(MediaController player, PlaybackState current, MediaMetadata metadata,
                        long length, long now) {
            long age = now - callback.getLastPositionUpdateTime();
            if (age < 0 || age > 90000 || length != duration || duration <= 0
                    || current.getState() != callback.getState()
                    || item != current.getActiveQueueItemId()
                    || !token.equals(player.getSessionToken())
                    || metadata == null || !java.util.Objects.equals(mediaId,
                            metadata.getString(MediaMetadata.METADATA_KEY_MEDIA_ID))) return 0;
            long observed = position(current, length, now);
            if (observed < 0 || current.getPlaybackSpeed() != callback.getPlaybackSpeed()) return 0;
            long delta = observed - position(callback, length, now);
            boolean playing = current.getState() == PlaybackState.STATE_PLAYING;
            if (Math.abs(delta) > (playing ? 60 : 0)) return 0;
            // An aligned controller may be very close to the original position.
            // Use only the residual, excluding time waiting for output.
            return NetflixTransport.positionAt(audioMs, length, playing,
                    callback.getPlaybackSpeed(), runningFrom, now) - observed;
        }
    }
    private PausedHistory history;

    // Only keep a small set of paused observations for this foreground item.
    // A manual move, resume, player exit or queue change invalidates them.
    private static final class PausedHistory {
        final MediaSession.Token token;
        final long item, duration;
        final String mediaId;
        final NetflixTransport.Landings positions = new NetflixTransport.Landings();
        long lastFrame = -1, lastTime;

        PausedHistory(MediaSession.Token token, long item, long duration, String mediaId) {
            this.token = token;
            this.item = item;
            this.duration = duration;
            this.mediaId = mediaId;
        }

        boolean continues(MediaController player, PlaybackState state, long length,
                          String id, long now) {
            return now - lastTime < 90000 && lastFrame >= 0 && duration > 0 && length == duration
                    && state.getState() == PlaybackState.STATE_PAUSED && state.getPosition() == lastFrame
                    && item == state.getActiveQueueItemId() && token.equals(player.getSessionToken())
                    && java.util.Objects.equals(mediaId, id);
        }
    }

    NetflixPlayback(Context context, Handler main, BooleanSupplier active) {
        this.main = main;
        this.active = active;
        sessions = context.getSystemService(MediaSessionManager.class);
    }

    private static NetflixTransport request(int key) {
        switch (key) {
            case KeyEvent.KEYCODE_DPAD_CENTER:
            case KeyEvent.KEYCODE_ENTER:
            case KeyEvent.KEYCODE_NUMPAD_ENTER:
            case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
                return NetflixTransport.TOGGLE;
            case KeyEvent.KEYCODE_MEDIA_PLAY: return NetflixTransport.PLAY;
            case KeyEvent.KEYCODE_MEDIA_PAUSE: return NetflixTransport.PAUSE;
            case KeyEvent.KEYCODE_DPAD_LEFT:
            case KeyEvent.KEYCODE_MEDIA_REWIND:
                return NetflixTransport.BACKWARD;
            case KeyEvent.KEYCODE_DPAD_RIGHT:
            case KeyEvent.KEYCODE_MEDIA_FAST_FORWARD:
                return NetflixTransport.FORWARD;
            default: return null;
        }
    }

    private MediaController localPlayer() {
        for (MediaController player : sessions.getActiveSessions(null)) {
            if (!PACKAGE.equals(player.getPackageName())) continue;
            MediaController.PlaybackInfo info = player.getPlaybackInfo();
            if (info != null && info.getPlaybackType() == MediaController.PlaybackInfo.PLAYBACK_TYPE_LOCAL) {
                return player;
            }
        }
        return null;
    }

    void cancel() {
        anchor = null;
        history = null;
        releaseSeek();
    }

    private void releaseSeek() {
        Seek old = pending;
        pending = null;
        if (old == null) return;
        CodecSeek.cancel(old.codecTicket);
        main.removeCallbacks(old);
        try {
            old.player.unregisterCallback(old);
        } catch (RuntimeException gone) { /* Session already closed. */ }
    }

    private static boolean ready(PlaybackState state) {
        return state.getState() == PlaybackState.STATE_PLAYING || state.getState() == PlaybackState.STATE_PAUSED;
    }

    private static boolean buffering(PlaybackState state) {
        return state.getState() == PlaybackState.STATE_BUFFERING
                || state.getState() == PlaybackState.STATE_CONNECTING;
    }

    private static long position(PlaybackState state, long duration, long now) {
        return NetflixTransport.positionAt(state.getPosition(), duration,
                state.getState() == PlaybackState.STATE_PLAYING, state.getPlaybackSpeed(),
                state.getLastPositionUpdateTime(), now);
    }

    boolean handle(int keyCode) {
        NetflixTransport request = request(keyCode);
        if (request == null || sessions == null) return false;
        boolean dispatched = false;
        try {
            MediaController player = localPlayer();
            PlaybackState state = player == null ? null : player.getPlaybackState();
            if (state == null) { cancel(); return false; }
            long now = SystemClock.elapsedRealtime();
            if (pending != null && !pending.matches(player, state, now)) cancel();
            if (!ready(state) && (pending == null || !buffering(state))) {
                cancel();
                return false;
            }
            boolean playing = state.getState() == PlaybackState.STATE_PLAYING;
            if (request != NetflixTransport.FORWARD && request != NetflixTransport.BACKWARD) {
                // OK during an automatic resume must mean "play", not a second pause.
                boolean intendedPlaying = pending == null ? playing : !pending.keepPaused;
                cancel();
                NetflixTransport command = request == NetflixTransport.TOGGLE
                        ? request.resolve(intendedPlaying) : request;
                if (ready(state) && command.resolve(playing) == null) return true;
                return send(player, state, command);
            }
            boolean chain = pending != null && (pending.keepPaused
                    || now - pending.started <= BURST_MS || !ready(state));
            boolean pause = chain ? pending.keepPaused : !playing;
            boolean seekable = (state.getActions() & PlaybackState.ACTION_SEEK_TO) != 0;
            if (!seekable && !chain) return false;

            MediaMetadata metadata = player.getMetadata();
            long duration = metadata == null ? 0 : metadata.getLong(MediaMetadata.METADATA_KEY_DURATION);
            float speed = chain ? pending.speed : state.getPlaybackSpeed();
            // Even if the previous seek is buffering, stack quick presses on
            // its intended target rather than a position from before the seek.
            long from = chain ? pending.chainPosition(state, now) : position(state, duration, now);
            if (from < 0) return false;
            if (!chain && anchor != null) {
                from += anchor.adjustment(player, state, metadata, duration, now);
            }
            long target = request.stepFrom(from, duration);
            if (target < 0) return true; // Do not navigate the UI at either boundary.
            anchor = null;
            releaseSeek();
            Seek next = new Seek(player, state, metadata, duration, from, target, pause, speed, now);
            pending = next;
            player.registerCallback(next, main);
            dispatched = true;
            if (ready(state) && seekable) next.issue(target, now);
            next.schedule(90);
            return true;
        } catch (RuntimeException unavailable) {
            cancel();
            return dispatched;
        }
    }

    static boolean send(MediaController player, PlaybackState state, NetflixTransport command) {
        long actions = state.getActions();
        MediaController.TransportControls controls = player.getTransportControls();
        if (command == NetflixTransport.PLAY && (actions & PlaybackState.ACTION_PLAY) != 0) {
            controls.play();
        } else if (command == NetflixTransport.PAUSE && (actions & PlaybackState.ACTION_PAUSE) != 0) {
            controls.pause();
        } else if (ready(state) && (actions & PlaybackState.ACTION_PLAY_PAUSE) != 0) {
            KeyEvent down = new KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE);
            if (!player.dispatchMediaButtonEvent(down)) return false;
            player.dispatchMediaButtonEvent(KeyEvent.changeAction(down, KeyEvent.ACTION_UP));
        } else return false;
        return true;
    }

    /** One short-lived transaction. All keys, callbacks and timers run on main. */
    private final class Seek extends MediaController.Callback implements Runnable {
        final MediaController player;
        final long duration, origin, goal, started, item;
        final String mediaId;
        final boolean keepPaused;
        final float speed;
        final NetflixTransport.Refinement refinement;
        long issuedAt, lastPause, requested, bufferedAt, firstLandingAt;
        PlaybackState landing;
        boolean issued, repeatedOutlier;
        int pauseRetries;
        long codecTicket;
        boolean committed, refreshSent, published;
        Ct1105SeekReceipt proof;

        Seek(MediaController player, PlaybackState state, MediaMetadata metadata,
             long duration, long origin, long goal, boolean paused, float speed, long now) {
            this.player = player;
            this.duration = duration;
            this.origin = origin;
            this.goal = goal;
            this.started = now;
            this.keepPaused = paused;
            this.speed = speed;
            item = state.getActiveQueueItemId();
            mediaId = metadata == null ? null : metadata.getString(MediaMetadata.METADATA_KEY_MEDIA_ID);
            if (!paused) history = null;
            else if (history == null || !history.continues(player, state, duration, mediaId, now))
                history = new PausedHistory(player.getSessionToken(), item, duration, mediaId);
            refinement = history == null ? new NetflixTransport.Refinement()
                    : new NetflixTransport.Refinement(history.positions);
        }

        boolean matches(MediaController current, PlaybackState state, long now) {
            if (now - started >= WATCH_MS || current == null || state == null
                    || !current.getSessionToken().equals(player.getSessionToken())
                    || state.getActiveQueueItemId() != item) return false;
            MediaMetadata meta = current.getMetadata();
            if (mediaId != null && (meta == null
                    || !mediaId.equals(meta.getString(MediaMetadata.METADATA_KEY_MEDIA_ID)))) return false;
            return duration <= 0 || (meta != null && duration == meta.getLong(MediaMetadata.METADATA_KEY_DURATION));
        }

        long expected(long base, long now) {
            return NetflixTransport.positionAt(base, duration, !keepPaused, speed, started, now);
        }

        long chainPosition(PlaybackState state, long now) {
            if (keepPaused || !issued || buffering(state)) return goal;
            if (bufferedAt == 0) return expected(goal, now);
            if (landing == null || landing.getState() != PlaybackState.STATE_PLAYING
                    || landing.getLastPositionUpdateTime() < bufferedAt) return goal;
            // Only time actually running after buffering advances this command.
            long runningFrom = firstLandingAt;
            if (proof != null && proof.staleKeyframe(landing.getPosition()))
                runningFrom = Math.max(runningFrom, proof.doneMs);
            return NetflixTransport.positionAt(goal, duration, true, landing.getPlaybackSpeed(),
                    runningFrom, now);
        }

        void issue(long target, long now) {
            // Publish before seekTo can flush either Codec2 component. A retry
            // is a fallback request, never a new physical 10-second step.
            if (!issued && target == goal && (duration <= 0 || target < duration))
                codecTicket = CodecSeek.arm(origin, goal, keepPaused);
            else {
                CodecSeek.cancel(codecTicket);
                codecTicket = 0;
            }
            issued = true;
            issuedAt = now;
            requested = target;
            bufferedAt = 0;
            landing = null;
            MediaController.TransportControls controls = player.getTransportControls();
            controls.seekTo(target);
            // Some versions start playback unconditionally on seek. Never
            // toggle here: a late toggle could start an already paused title.
            if (keepPaused) controls.pause();
        }

        void schedule(long delay) {
            if (pending != this) return;
            main.removeCallbacks(this);
            main.postDelayed(this, delay);
        }

        @Override public void onSessionDestroyed() {
            if (pending == this) cancel();
        }

        @Override public void onPlaybackStateChanged(PlaybackState state) {
            if (pending != this) return;
            if (issued && state != null && buffering(state)
                    && state.getPosition() == requested && state.getLastPositionUpdateTime() >= issuedAt) {
                bufferedAt = state.getLastPositionUpdateTime();
            }
            if (issued && state != null && state.getLastPositionUpdateTime() >= issuedAt) {
                if (landing == null || state.getPosition() != landing.getPosition()
                        || state.getState() != landing.getState())
                    firstLandingAt = state.getLastPositionUpdateTime();
                landing = ready(state) ? state : null;
                if (anchor != null && (landing == null || proof == null
                        || !proof.staleKeyframe(landing.getPosition())
                        || landing.getState() != anchor.callback.getState())) anchor = null;
                // A final restoration ends the search before its callback.
                // Carry the observed frame forward only on the next exact match.
                if (history != null && keepPaused && refinement.finished()
                        && state.getState() == PlaybackState.STATE_PAUSED && bufferedAt > 0
                        && state.getLastPositionUpdateTime() > bufferedAt
                        && state.getPosition() >= 0 && state.getPosition() <= requested) {
                    history.lastFrame = state.getPosition();
                    history.lastTime = state.getLastPositionUpdateTime();
                }
            }
            // A queued callback can be stale. Re-read the current controller.
            if (keepPaused && state != null && state.getState() == PlaybackState.STATE_PLAYING) run();
        }

        @Override public void run() {
            if (pending != this) return;
            try {
                long now = SystemClock.elapsedRealtime();
                if (now - started >= WATCH_MS) { releaseSeek(); return; }
                MediaController current = localPlayer();
                PlaybackState state = current == null ? null : current.getPlaybackState();
                if (!matches(current, state, now) || !active.getAsBoolean()) { cancel(); return; }
                if (!ready(state)) {
                    if (buffering(state)) schedule(150);
                    else cancel();
                    return;
                }
                boolean playing = state.getState() == PlaybackState.STATE_PLAYING;
                if (codecTicket != 0 && proof == null) {
                    proof = CodecSeek.completion(codecTicket, goal, keepPaused, false);
                    if (proof != null) committed = true;
                }
                if (proof != null && landing != null && landing.getState() == state.getState()
                        && playing != keepPaused && landing.getLastPositionUpdateTime() >= issuedAt
                        && proof.staleKeyframe(landing.getPosition())
                        && Math.abs(position(landing, duration, now) - position(state, duration, now))
                                <= (keepPaused ? 0 : 60)) {
                    // Public controller reads may already be aligned by the ROM.
                    // Cache only the raw-keyframe case and never add the bias twice.
                    anchor = new Anchor(this, landing);
                    boolean afterBuffer = bufferedAt > 0 && firstLandingAt >= bufferedAt;
                    boolean canRefresh = keepPaused && afterBuffer
                            && (state.getActions() & PlaybackState.ACTION_PAUSE) != 0;
                    if (canRefresh && !refreshSent
                            && now >= Math.max(proof.doneMs, firstLandingAt) + 80) {
                        // An explicit pause is idempotent. The owner can republish its
                        // position. An app that ignores this is never toggled or re-seeked.
                        refreshSent = true;
                        player.getTransportControls().pause();
                    }
                    // Give the owner a chance to refresh before the controller
                    // fallback can hide the original stale callback.
                    if (!published && afterBuffer && (!canRefresh || refreshSent)) {
                        CodecSeek.completion(codecTicket, goal, keepPaused, true);
                        published = true;
                    }
                }
                boolean seekable = (state.getActions() & PlaybackState.ACTION_SEEK_TO) != 0;
                if (!issued && seekable) {
                    issue(goal, now);
                } else if (keepPaused && playing) {
                    if (pauseRetries < 3 && (pauseRetries == 0 || now - lastPause >= 220)) {
                        pauseRetries++;
                        lastPause = now;
                        current.getTransportControls().pause();
                    }
                } else if (!keepPaused && !playing) {
                    cancel(); // Respect a new pause during a playing seek.
                    return;
                } else if (issued && !committed && !refinement.finished() && seekable
                        && now - issuedAt >= 200 && now - started < WATCH_MS - 700) {
                    int status = CodecSeek.state(codecTicket);
                    if (status != 0) {
                        // Keep enforcing pause. A second seek would flush the
                        // very samples that the paired decoders are retaining.
                        committed = status == 2;
                        schedule(60);
                        return;
                    }
                    // Controller reads can advance the playing timestamp to
                    // "now". Time the settle interval from the original event,
                    // and only trust it while the live state still agrees.
                    PlaybackState sample = state;
                    if (landing != null && landing.getState() == state.getState()
                            && Math.abs(position(landing, duration, now)
                                    - position(state, duration, now)) <= 100) {
                        sample = landing;
                    }
                    long updated = sample.getLastPositionUpdateTime();
                    // Netflix echoes the request immediately, then buffers and
                    // publishes a new position, sometimes twice within 30 ms.
                    if (updated > issuedAt && now - updated >= 60
                            && (updated - issuedAt >= 45 || sample.getPosition() != requested)) {
                        long latency = keepPaused ? 0 : Math.min(650L, updated - issuedAt);
                        boolean confirmed = bufferedAt > 0 && updated > bufferedAt;
                        // A discontinuity is not a measure of seek bias.
                        // Repeat the original target at most
                        // once, only on this freshly acknowledged paused item.
                        if (keepPaused && confirmed && !repeatedOutlier && requested == goal
                                && now - started <= 1400 && duration > 0 && goal > 0 && goal < duration
                                && sample.getPosition() > 0 && sample.getPosition() < duration
                                && Math.abs(goal - sample.getPosition()) >= 3 * NetflixTransport.STEP_MS
                                && Math.abs(goal - origin) == NetflixTransport.STEP_MS) {
                            repeatedOutlier = true;
                            issue(goal, now);
                            schedule(110);
                            return;
                        }
                        if (keepPaused && confirmed && history != null) {
                            history.lastFrame = sample.getPosition();
                            history.lastTime = now;
                        }
                        long retry = refinement.next(expected(origin, now), expected(goal, now),
                                position(sample, duration, now), duration, requested, sample.getPosition(),
                                expected(goal, now + latency), keepPaused, confirmed);
                        if (retry >= 0) issue(retry, now);
                    }
                }
                if (!keepPaused && refinement.finished() && now - started >= BURST_MS) cancel();
                else schedule(refinement.finished() ? 300 : 110);
            } catch (RuntimeException unavailable) {
                cancel();
            }
        }
    }
}
