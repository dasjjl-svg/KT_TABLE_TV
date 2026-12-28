"""Run production media controls against a deterministic, offline Android session."""
from pathlib import Path
import subprocess
import tempfile

JDK = Path('/opt/homebrew/opt/openjdk/bin')
SOURCE = Path(__file__).resolve().parents[1] / 'src/org/ct1105/remotekeys/tv'
PACKAGE = 'org.ct1105.remotekeys.tv'

# Commands only record requests. The test explicitly feeds back session reports,
# including rejected seeks, buffering and playback that resumes by itself.
STUBS = {
    PACKAGE + '.Ct1105SeekReceipt': '''
        final long audioMs, doneMs;
        Ct1105SeekReceipt(long n) { audioMs=n; doneMs=android.os.SystemClock.now; }
        boolean staleKeyframe(long pos) {return audioMs==60000 && (pos==58000 || pos==59980);}
    ''',
    PACKAGE + '.CodecSeek': '''
        public static int gate;
        public static long start, goal;
        public static int reports;
        public static long arm(long a, long b, boolean pause) {
            start=a; goal=b; return gate==0 ? 0 : 44;
        }
        public static int state(long id) {return id==44 ? gate : 0;}
        public static boolean delivered=true;
        public static Ct1105SeekReceipt completion(long id, long goal, boolean paused, boolean publish) {
            if (publish) reports++;
            return id==44 && gate==2 && delivered ? new Ct1105SeekReceipt(goal) : null;
        }
        public static void cancel(long id) {}
    ''',
    'android.os.SystemClock': '''
        public static long now = 100000;
        public static long elapsedRealtime() { return now; }
        public static long uptimeMillis() { return now; }
    ''',
    'android.os.Handler': '''
        static class Task {
            final long when;
            final Runnable job;
            Task(long when, Runnable job) { this.when = when; this.job = job; }
        }
        final List<Task> tasks = new ArrayList<>();
        public boolean postDelayed(Runnable job, long delay) {
            tasks.add(new Task(SystemClock.now + delay, job));
            return true;
        }
        public boolean post(Runnable job) { return postDelayed(job, 0); }
        public void removeCallbacks(Runnable job) { tasks.removeIf(t -> t.job == job); }
        public void advance(long delta) {
            long end = SystemClock.now + delta;
            int n = 0;
            while (!tasks.isEmpty()) {
                Task task = Collections.min(tasks, Comparator.comparingLong(t -> t.when));
                if (task.when > end) break;
                assert ++n < 500 : "unbounded callback loop";
                tasks.remove(task);
                SystemClock.now = task.when;
                task.job.run();
            }
            SystemClock.now = end;
        }
        public boolean idle() { return tasks.isEmpty(); }
    ''',
    'android.view.InputDevice': '''
        public String getName() { return "hix5hd2-ir"; }
    ''',
    'android.view.KeyEvent': '''
        public static final int ACTION_DOWN=0, ACTION_UP=1, KEYCODE_DPAD_LEFT=21,
            KEYCODE_DPAD_RIGHT=22, KEYCODE_DPAD_CENTER=23, KEYCODE_ENTER=66,
            KEYCODE_NUMPAD_ENTER=160, KEYCODE_MEDIA_PLAY_PAUSE=85, KEYCODE_MEDIA_REWIND=89,
            KEYCODE_MEDIA_FAST_FORWARD=90, KEYCODE_MEDIA_PLAY=126, KEYCODE_MEDIA_PAUSE=127,
            KEYCODE_MEDIA_NEXT=87, KEYCODE_MEDIA_PREVIOUS=88, KEYCODE_PROG_RED=183, KEYCODE_PROG_BLUE=186;
        final int code;
        public int action, scan, device=1, repeat;
        public boolean canceled;
        public long down=android.os.SystemClock.uptimeMillis();
        public KeyEvent(int action, int code) { this.action=action; this.code=code; }
        public int getAction() { return action; }
        public int getKeyCode() { return code; }
        public int getScanCode() { return scan; }
        public int getDeviceId() { return device; }
        public InputDevice getDevice() { return device==1 ? new InputDevice() : null; }
        public int getRepeatCount() { return repeat; }
        public boolean isCanceled() { return canceled; }
        public long getDownTime() { return down; }
        public static KeyEvent changeAction(KeyEvent event, int action) {
            KeyEvent copy=new KeyEvent(action, event.code);
            copy.down=event.down; copy.device=event.device; copy.scan=event.scan;
            return copy;
        }
    ''',
    'android.content.Context': '''
        public final android.media.session.MediaSessionManager manager =
            new android.media.session.MediaSessionManager();
        public <T> T getSystemService(Class<T> cls) { return cls.cast(manager); }
    ''',
    'android.media.AudioAttributes': '''
        public static final int CONTENT_TYPE_MOVIE=3;
        public int content;
        public int getContentType() { return content; }
    ''',
    'android.media.MediaMetadata': '''
        public static final String METADATA_KEY_DURATION="duration", METADATA_KEY_MEDIA_ID="mediaId";
        public String id="episode";
        public long duration=600000;
        public long getLong(String key) { return METADATA_KEY_DURATION.equals(key) ? duration : 0; }
        public String getString(String key) { return METADATA_KEY_MEDIA_ID.equals(key) ? id : null; }
    ''',
    'android.media.session.MediaSession': '''
        public static final class Token {}
        public static final class QueueItem { public static final long UNKNOWN_ID=-1; }
    ''',
    'android.media.session.MediaSessionManager': '''
        public final List<MediaController> active = new ArrayList<>();
        public List<MediaController> getActiveSessions(Object listener) { return active; }
    ''',
    'android.media.session.PlaybackState': '''
        public static final int STATE_NONE=0, STATE_STOPPED=1, STATE_PAUSED=2, STATE_PLAYING=3,
            STATE_BUFFERING=6, STATE_ERROR=7, STATE_CONNECTING=8;
        public static final long ACTION_PAUSE=2, ACTION_PLAY=4, ACTION_SEEK_TO=256,
            ACTION_REWIND=8, ACTION_FAST_FORWARD=64, ACTION_SKIP_TO_NEXT=32,
            ACTION_PLAY_PAUSE=512, PLAYBACK_POSITION_UNKNOWN=-1;
        public long actions=ACTION_PLAY|ACTION_PAUSE|ACTION_SEEK_TO|ACTION_PLAY_PAUSE;
        private final int state;
        private final long position, updated;
        public PlaybackState(int state, long position) {
            this.state=state; this.position=position; updated=android.os.SystemClock.elapsedRealtime();
        }
        public int getState() { return state; }
        public long getActions() { return actions; }
        public long getPosition() { return position; }
        public long getLastPositionUpdateTime() { return updated; }
        public long getActiveQueueItemId() { return 1L; }
        public float getPlaybackSpeed() { return 1f; } // Observed even while paused.
    ''',
    'android.media.session.MediaController': '''
        public static class PlaybackInfo {
            public static final int PLAYBACK_TYPE_LOCAL=1, PLAYBACK_TYPE_REMOTE=2;
            public int type=PLAYBACK_TYPE_LOCAL;
            public int getPlaybackType() { return type; }
            final android.media.AudioAttributes audio = new android.media.AudioAttributes();
            public android.media.AudioAttributes getAudioAttributes() { return audio; }
        }
        public static class Callback {
            public void onPlaybackStateChanged(PlaybackState state) {}
            public void onSessionDestroyed() {}
            public void onMetadataChanged(android.media.MediaMetadata item) {}
        }
        public static class TransportControls {
            public final List<Long> seeks = new ArrayList<>();
            public int pauses, plays, rewinds, forwards;
            public void rewind() { rewinds++; }
            public void fastForward() { forwards++; }
            public void seekTo(long target) { seeks.add(target); }
            public void pause() { pauses++; }
            public void play() { plays++; }
        }
        public final TransportControls commands = new TransportControls();
        public final Map<Callback, android.os.Handler> listeners = new HashMap<>();
        public final android.media.MediaMetadata item = new android.media.MediaMetadata();
        public final PlaybackInfo route = new PlaybackInfo();
        private final MediaSession.Token token = new MediaSession.Token();
        private PlaybackState state;
        public String pkg="com.netflix.mediaclient", tag="player";
        public String getTag() { return tag; }
        public int buttons;
        public MediaSession.Token getSessionToken() { return token; }
        public String getPackageName() { return pkg; }
        public PlaybackInfo getPlaybackInfo() { return route; }
        boolean project;
        public void projectClock() { project = true; }
        public PlaybackState getPlaybackState() {
            if (project && state != null && state.getState()==PlaybackState.STATE_PLAYING) {
                long delta = android.os.SystemClock.elapsedRealtime()-state.getLastPositionUpdateTime();
                return new PlaybackState(PlaybackState.STATE_PLAYING, state.getPosition()+delta);
            }
            return state;
        }
        public TransportControls getTransportControls() { return commands; }
        public android.media.MediaMetadata getMetadata() { return item; }
        public boolean dispatchMediaButtonEvent(android.view.KeyEvent event) { buttons++; return true; }
        public void registerCallback(Callback cb, android.os.Handler main) { listeners.put(cb, main); }
        public void unregisterCallback(Callback cb) { listeners.remove(cb); }
        public void report(int value, long pos) {
            PlaybackState next = new PlaybackState(value, pos);
            state = next;
            listeners.forEach((cb, main) -> main.post(() -> cb.onPlaybackStateChanged(next)));
        }
    ''',
}

SIMULATION = '''
package org.ct1105.remotekeys.tv;

import android.content.Context;
import android.media.session.MediaController;
import android.os.Handler;
import android.view.KeyEvent;
import java.util.Arrays;
import static android.view.KeyEvent.*;
import static android.media.session.PlaybackState.*;

class MiniTest {
    final Context context = new Context();
    final Handler clock = new Handler();
    final java.util.List<Integer> calls = new java.util.ArrayList<>();
    String owner;
    final MiniPlayback mini = new MiniPlayback(context, () -> owner, calls::add);

    KeyEvent press(int code, int scan) {
        clock.advance(1);
        KeyEvent key = new KeyEvent(ACTION_DOWN, code);
        key.scan = scan;
        return key;
    }

    boolean tap(int code, int scan) {
        KeyEvent key = press(code, scan);
        boolean down = mini.key(key);
        assert mini.key(changeAction(key, ACTION_UP)) == down : code;
        return down;
    }

    MediaController session(String pkg, int state, long position) {
        MediaController player = new MediaController();
        player.pkg = pkg;
        player.report(state, position);
        context.manager.active.add(player);
        return player;
    }

    void keys() {
        assert !tap(KEYCODE_MEDIA_NEXT, 163);
        owner = "com.netflix.mediaclient";
        assert !tap(KEYCODE_DPAD_LEFT, 105) && !tap(KEYCODE_DPAD_CENTER, 352)
                && !tap(KEYCODE_DPAD_RIGHT, 106);
        KeyEvent other = press(KEYCODE_PROG_BLUE, 401);
        other.device = 2;
        assert !mini.key(other);
        KeyEvent canceled = press(KEYCODE_MEDIA_PLAY_PAUSE, 164);
        canceled.canceled = true;
        assert !mini.key(canceled);
        assert calls.isEmpty();

        assert tap(KEYCODE_PROG_RED, 398) && tap(KEYCODE_PROG_BLUE, 401);
        assert tap(KEYCODE_MEDIA_PREVIOUS, 165) && tap(KEYCODE_MEDIA_NEXT, 163);
        assert tap(KEYCODE_MEDIA_REWIND, 168) && tap(KEYCODE_MEDIA_FAST_FORWARD, 208);
        KeyEvent held = press(KEYCODE_MEDIA_PLAY_PAUSE, 164);
        assert mini.key(held);
        owner = null; // Neither a repeat nor the release should reach the next app.
        held.repeat = 1;
        assert mini.key(held);
        KeyEvent up = changeAction(held, ACTION_UP);
        up.device = 2;
        assert !mini.key(up);
        up.device = 1;
        assert mini.key(up) && !mini.key(up);
        assert calls.equals(Arrays.asList(89, 90, 89, 90, 89, 90, 85)) : calls;

        owner = "com.netflix.mediaclient";
        held = press(KEYCODE_MEDIA_PREVIOUS, 165);
        assert mini.key(held);
        up = changeAction(held, ACTION_UP);
        up.canceled = true;
        assert mini.key(up) && !mini.key(up);
        held = press(KEYCODE_MEDIA_NEXT, 163);
        assert mini.key(held);
        mini.clear();
        assert !mini.key(changeAction(held, ACTION_UP));
    }

    void localVideo() {
        MediaController music = session("com.metrolist.music", STATE_PLAYING, 80000);
        owner = music.pkg;
        assert !tap(KEYCODE_PROG_BLUE, 401);
        owner = "org.smarttube.stable";
        MediaController cast = session(owner, STATE_PLAYING, 90000);
        cast.route.type = MediaController.PlaybackInfo.PLAYBACK_TYPE_REMOTE;
        assert !tap(KEYCODE_MEDIA_NEXT, 163);
        MediaController player = session(owner, STATE_PLAYING, 40000);
        MediaController.TransportControls controls = player.commands;
        clock.advance(1249);
        assert tap(KEYCODE_MEDIA_FAST_FORWARD, 208);
        assert controls.seeks.equals(Arrays.asList(51250L)) : controls.seeks;
        assert tap(KEYCODE_MEDIA_PLAY_PAUSE, 164) && controls.pauses == 1;
        player.report(STATE_PAUSED, 51250);
        clock.advance(2000);
        assert tap(KEYCODE_MEDIA_PREVIOUS, 165);
        assert controls.seeks.equals(Arrays.asList(51250L,41250L)) && controls.plays == 0;
        assert tap(KEYCODE_MEDIA_PLAY_PAUSE, 164) && controls.plays == 1;
        player.report(STATE_PAUSED, 2500);
        assert tap(KEYCODE_PROG_RED, 398);
        player.report(STATE_PAUSED, 599900);
        assert tap(KEYCODE_PROG_BLUE, 401);
        assert controls.seeks.equals(Arrays.asList(51250L,41250L,0L,600000L)) : controls.seeks;
        player.report(STATE_PLAYING, 20000);
        player.getPlaybackState().actions = ACTION_SKIP_TO_NEXT;
        assert tap(KEYCODE_MEDIA_NEXT, 163);
        assert controls.seeks.size() == 4 && controls.forwards == 0 && player.buttons == 0;
        assert cast.commands.seeks.isEmpty() && cast.commands.pauses == 0;
        assert music.commands.seeks.isEmpty() && music.commands.pauses == 0;
    }

    void chzzkLive() {
        // CHZZK TV 1.5.1 publishes no controllable session for the live window.
        // Route each physical press to LivePanel, never to a background VOD.
        owner = "com.navercorp.game.android.community";
        MediaController other = session("org.smarttube.stable", STATE_PLAYING, 60000);
        MiniPlayback live = new MiniPlayback(context, () -> owner, k -> false,
                (pkg, key, event) -> pkg.equals(owner) && calls.add(key));
        int[] codes = {KEYCODE_MEDIA_REWIND, KEYCODE_MEDIA_PLAY_PAUSE,
                       KEYCODE_MEDIA_FAST_FORWARD, KEYCODE_MEDIA_PLAY_PAUSE};
        int[] scans = {168, 164, 208, 164};
        for (int i = 0; i < codes.length; i++) {
            KeyEvent key = press(codes[i], scans[i]);
            assert live.key(key);
            assert live.key(changeAction(key, ACTION_UP));
            assert calls.size() == i + 1 && calls.get(i) == codes[i];
        }
        assert other.commands.seeks.isEmpty() && other.commands.pauses == 0;
    }

    void usbVideo() {
        owner = "org.ct1105.homepanel.tv";
        MediaController music = session(owner, STATE_PLAYING, 8000);
        music.tag = "CtUsbMusic";
        assert !tap(KEYCODE_PROG_RED, 398);
        MediaController player = session(owner, STATE_PAUSED, 30000);
        player.tag = "CtUsbVideo";
        player.getPlaybackState().actions |= ACTION_REWIND | ACTION_FAST_FORWARD;
        assert tap(KEYCODE_PROG_RED, 398) && tap(KEYCODE_MEDIA_NEXT, 163);
        assert player.commands.rewinds == 1 && player.commands.forwards == 1;
        assert player.commands.seeks.isEmpty() && player.commands.plays == 0;
        assert tap(KEYCODE_MEDIA_PLAY_PAUSE, 164) && player.commands.plays == 1;
        assert music.commands.rewinds == 0 && music.commands.forwards == 0
                && music.commands.seeks.isEmpty() && music.commands.pauses == 0;
    }

    void repeatedSeek() {
        owner = "local.video.app";
        MediaController player = session(owner, STATE_PAUSED, 40000);
        assert !tap(KEYCODE_MEDIA_NEXT, 163);
        player.route.getAudioAttributes().content = android.media.AudioAttributes.CONTENT_TYPE_MOVIE;
        // Repeated presses can precede the player's position update.
        assert tap(KEYCODE_MEDIA_NEXT, 163) && tap(KEYCODE_MEDIA_NEXT, 163);
        assert tap(KEYCODE_MEDIA_PREVIOUS, 165);
        player.item.id = "another";
        assert tap(KEYCODE_MEDIA_PREVIOUS, 165);
        clock.advance(1000);
        assert tap(KEYCODE_MEDIA_NEXT, 163);
        assert player.commands.seeks.equals(Arrays.asList(50000L,60000L,50000L,30000L,50000L))
                : player.commands.seeks;
    }
}

public class PlaybackTest {
    private final Context context = new Context();
    private final Handler main = new Handler();
    private final MediaController player = new MediaController();
    private final MediaController.TransportControls controls = player.commands;
    private boolean active = true;
    private final NetflixPlayback transport = new NetflixPlayback(context, main, () -> active);

    PlaybackTest() { context.manager.active.add(player); }

    void settled() {
        main.advance(8000);
        assert player.listeners.isEmpty() && main.idle() : "listener not released";
        assert player.buttons == 0 : "pause restoration must not toggle";
    }

    // Paused positions and unexpected PLAYING reports from the 1.20 TV traces.
    void paused(int key, long start, long target, long landed) {
        player.report(STATE_PAUSED, start);
        assert transport.handle(key);
        assert controls.seeks.equals(Arrays.asList(target)) : controls.seeks;
        main.advance(80);
        int prior = controls.pauses;
        player.report(STATE_PLAYING, landed);
        main.advance(160);
        assert controls.pauses > prior : "autoplay was not stopped";
        player.report(STATE_PAUSED, landed);
        main.advance(700);
        assert controls.seeks.equals(Arrays.asList(target, target + Math.min(2500, target - landed))) : controls.seeks;

        // Even a corrective seek may restart playback. Bound retries even for wide plateaus.
        prior = controls.pauses;
        player.report(STATE_PLAYING, landed);
        main.advance(160);
        assert controls.pauses > prior;
        player.report(STATE_PAUSED, landed);
        settled();
        if (target - landed > 2500) {
            assert controls.seeks.equals(Arrays.asList(target,target+2500,target+target-landed)) : controls.seeks;
        } else assert controls.seeks.size()==2;
        assert controls.plays == 0;
    }

    void playing(int key, long target) {
        player.report(STATE_PLAYING, 40000);
        main.advance(1250);
        assert transport.handle(key);
        assert controls.seeks.equals(Arrays.asList(target));
        main.advance(100);
        player.report(STATE_PLAYING, target + 100);
        settled();
        assert controls.seeks.size() == 1 && controls.pauses == 0;
    }

    // Net displacement from each of the four playing traces, relative
    // to the continuing 1x clock. Simulate a second report at the target.
    void drift(int key, long net) {
        player.report(STATE_PLAYING, 70000);
        long goal = key == KEYCODE_DPAD_RIGHT ? 80000 : 60000;
        assert transport.handle(key);
        assert controls.seeks.equals(Arrays.asList(goal));
        main.advance(150);
        player.report(STATE_PLAYING, 70000+150+net);
        main.advance(400);
        assert controls.seeks.size()==2;
        long bias = goal - (70000+net);
        long second = controls.seeks.get(1);
        // First stable poll at 310 ms, plus 150 ms observed latency.
        assert second == goal+310+150+Math.min(2500,bias) : second;
        player.report(STATE_PLAYING, goal+550);
        settled();
        assert controls.seeks.size()==2 && controls.pauses==0;
    }

    void pauseRefinement() {
        player.report(STATE_PAUSED,132632);
        assert transport.handle(KEYCODE_DPAD_LEFT);
        main.advance(20);
        player.report(STATE_PAUSED,122632); // Immediate echo, not a landing.
        main.advance(260);
        player.report(STATE_BUFFERING,122632);
        main.advance(180);
        player.report(STATE_PAUSED,118535);
        main.advance(300);
        assert controls.seeks.equals(Arrays.asList(122632L,125132L)) : controls.seeks;
        player.report(STATE_PAUSED,124999);
        main.advance(400);
        assert controls.seeks.size()==3 : controls.seeks;
        player.report(STATE_PAUSED,118535);
        settled();
        assert controls.seeks.equals(Arrays.asList(122632L,125132L,123882L,125132L)) : controls.seeks;
        assert controls.pauses==4 && controls.plays==0;
    }

    void projectedClock() {
        player.projectClock();
        player.report(STATE_PLAYING,278119);
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(14);
        player.report(STATE_BUFFERING,288119);
        main.advance(324);
        player.report(STATE_PLAYING,279253);
        main.advance(450);
        assert controls.seeks.size()==2 : controls.seeks;
        long retry = controls.seeks.get(1);
        assert retry>290619 && retry<292000 : retry;
        player.report(STATE_PLAYING,288119+788);
        settled();
        assert controls.seeks.size()==2 && controls.pauses==0;
    }

    void largeMiss(long echo) {
        player.report(STATE_PAUSED,278042);
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(15);
        player.report(STATE_BUFFERING,echo);
        main.advance(125);
        player.report(STATE_PAUSED,279237);
        main.advance(250);
        if (echo == 288042) {
            assert controls.seeks.equals(Arrays.asList(288042L,290542L)) : controls.seeks;
            player.report(STATE_PAUSED,288042);
        } else assert controls.seeks.equals(Arrays.asList(288042L)) : controls.seeks;
        settled();
        assert controls.plays==0;
    }

    void confirmedLongRewind() {
        // Observed in the full player. A 10 s rewind first went back 16.6 s.
        player.report(STATE_PAUSED,338254);
        assert transport.handle(KEYCODE_DPAD_LEFT);
        main.advance(10);
        player.report(STATE_PAUSED,328254);
        main.advance(4);
        player.report(STATE_BUFFERING,328254);
        main.advance(160);
        player.report(STATE_PAUSED,321654);
        main.advance(250);
        assert controls.seeks.equals(Arrays.asList(328254L,330754L)) : controls.seeks;
        player.report(STATE_BUFFERING,330754);
        main.advance(160);
        player.report(STATE_PAUSED,328286);
        settled();
        assert controls.seeks.size()==2 && controls.plays==0 && controls.pauses==2;
    }

    void buffered(long request, long landing) {
        main.advance(15);
        player.report(STATE_BUFFERING,request);
        main.advance(200);
        player.report(STATE_PAUSED,landing);
        main.advance(330);
    }

    void repeatedSeek(boolean changed) {
        player.report(STATE_PAUSED,487778);
        assert transport.handle(KEYCODE_DPAD_LEFT);
        buffered(477778,476893);
        buffered(478663,476893);
        settled();
        assert controls.seeks.equals(Arrays.asList(477778L,478663L));
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        buffered(486893,484567);
        buffered(489219,487778);
        assert controls.seeks.get(4)==487777;
        buffered(487777,484567);
        // If necessary the better request is restored, never play to trim.
        if (controls.seeks.size()==6) buffered(489219,487778);
        settled();
        assert controls.plays==0;
        if (changed) player.item.id="different";
        int first=controls.seeks.size();
        player.report(STATE_PAUSED,487778);
        assert transport.handle(KEYCODE_DPAD_LEFT);
        buffered(477778,476893);
        settled();
        assert controls.seeks.get(first)==477778;
        assert controls.seeks.size()==first+(changed?2:1) : controls.seeks;
    }

    void discontinuity(int reason) {
        player.item.duration=1800000;
        player.report(STATE_PAUSED,483545);
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(12);
        player.report(STATE_BUFFERING,reason==1?493555:493545);
        main.advance(175);
        if (reason==2) player.item.id="new item";
        if (reason==3) transport.cancel();
        if (reason==4) main.advance(1500);
        player.report(STATE_PAUSED,827076);
        main.advance(350);
        if (reason==0) {
            assert controls.seeks.equals(Arrays.asList(493545L,493545L)) : controls.seeks;
            buffered(493545,827076);
        }
        settled();
        assert controls.seeks.size()==(reason==0?2:1) && controls.plays==0;
    }

    void exactPaused() {
        player.report(STATE_PAUSED, 42000);
        assert transport.handle(KEYCODE_DPAD_LEFT);
        main.advance(150);
        player.report(STATE_PAUSED, 32000);
        settled();
        assert controls.seeks.equals(Arrays.asList(32000L)) && controls.plays==0;
    }

    void chain(boolean seekable) {
        player.report(STATE_PAUSED, 50000);
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(80);
        player.report(STATE_BUFFERING, 50000);
        if (!seekable) player.getPlaybackState().actions = 0;
        main.advance(120);
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(150);
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        assert controls.seeks.equals(Arrays.asList(60000L)); // Wait until seekable.
        player.report(STATE_PAUSED, 60000);
        main.advance(200);
        assert controls.seeks.equals(Arrays.asList(60000L,80000L)) : controls.seeks;
        assert transport.handle(KEYCODE_DPAD_LEFT);
        assert controls.seeks.equals(Arrays.asList(60000L,80000L,70000L)) : controls.seeks;
        player.report(STATE_PAUSED, 70000);
        settled();
        assert controls.seeks.size() == 3;
    }

    void stale() {
        player.report(STATE_PLAYING, 40000);
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(300);
        player.report(STATE_PLAYING, 40300); // Normal progression, no seek acknowledgement.
        main.advance(400);
        assert controls.seeks.equals(Arrays.asList(50000L));
        player.report(STATE_PLAYING, 48700); // 2 s short of the moving target.
        main.advance(400);
        assert controls.seeks.size() == 2 : controls.seeks;
        long correction = controls.seeks.get(1);
        assert correction == 50000+860+650+2000 : correction;
        settled();
        assert controls.seeks.size() == 2 && controls.pauses == 0;
    }

    void cancel(int reason) {
        player.report(STATE_PAUSED, 40000);
        assert transport.handle(KEYCODE_DPAD_LEFT);
        main.advance(90);
        if (reason == 0) transport.cancel();
        if (reason == 1) active = false;
        if (reason == 2) context.manager.active.set(0, new MediaController());
        if (reason == 3) player.item.id = "next";
        if (reason == 4) player.route.type = MediaController.PlaybackInfo.PLAYBACK_TYPE_REMOTE;
        if (reason == 5) assert transport.handle(KEYCODE_DPAD_CENTER) && controls.plays == 1;
        if (reason == 6) new java.util.ArrayList<>(player.listeners.keySet())
                            .forEach(MediaController.Callback::onSessionDestroyed);
        if (reason == 7) main.advance(8000);
        int prior = controls.pauses;
        player.report(STATE_PLAYING, 27000);
        settled();
        assert controls.pauses == prior && controls.seeks.size() == 1 : "stale action " + reason;
    }

    void nextAfterPair(boolean external) {
        player.report(STATE_PAUSED, 50000);
        CodecSeek.gate=2;
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(200);
        player.report(STATE_PAUSED,58000);
        settled();
        if (external) player.report(STATE_PAUSED,59000);
        assert transport.handle(KEYCODE_DPAD_LEFT);
        assert CodecSeek.goal==(external?49000:50000) : CodecSeek.goal;
        settled();
        CodecSeek.gate=0;
    }
    void paired(boolean accepted) {
        player.report(STATE_PAUSED, 50000);
        CodecSeek.gate=1;
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        assert CodecSeek.start==50000 && CodecSeek.goal==60000;
        main.advance(80);
        player.report(STATE_PAUSED, 58000);
        main.advance(420);
        assert controls.seeks.size()==1;
        CodecSeek.gate=accepted?2:0;
        main.advance(300);
        if (accepted) {
            assert controls.seeks.size()==1;
            int prior=controls.pauses;
            player.report(STATE_PLAYING,58000);
            main.advance(1);
            assert controls.pauses>prior;
            player.report(STATE_PAUSED,58000);
        } else assert controls.seeks.size()==2;
        settled();
        CodecSeek.gate=0;
    }
    void latePosition(boolean confirmed, boolean updated) {
        CodecSeek.reports=0;
        player.report(STATE_PAUSED,50000);
        CodecSeek.gate=2;
        CodecSeek.delivered=false;
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(20);
        player.report(STATE_BUFFERING,60000);
        main.advance(260);
        player.report(STATE_PAUSED,58000);
        main.advance(300);
        assert controls.pauses==1 && controls.plays==0 && CodecSeek.reports==0;
        CodecSeek.delivered=confirmed;
        main.advance(500);
        assert controls.pauses==(confirmed ? 2 : 1);
        assert CodecSeek.reports==(confirmed ? 1 : 0);
        if (updated) player.report(STATE_PAUSED,60000);
        settled();
        assert controls.seeks.equals(Arrays.asList(60000L)) && controls.plays==0;
        assert transport.handle(KEYCODE_DPAD_LEFT);
        assert CodecSeek.goal==(confirmed || updated ? 50000 : 48000) : CodecSeek.goal;
        settled();
        CodecSeek.delivered=true;
        CodecSeek.gate=0;
    }

    void singleCorrection(boolean systemAligned, boolean delayed, boolean duplicate) {
        player.projectClock();
        player.report(STATE_PLAYING,50000);
        CodecSeek.gate=2;
        CodecSeek.delivered=false;
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(40);
        player.report(STATE_BUFFERING,60000);
        main.advance(140);
        player.report(STATE_PLAYING,59980);
        // Polls occur at +90 (buffering), +240. A receipt must not backdate
        // playing time to the raw callback, which was 60ms earlier.
        CodecSeek.delivered=true;
        main.advance(60);
        if(duplicate) {
            main.advance(85);
            player.report(STATE_PLAYING,59980);
        }
        if(systemAligned) player.report(STATE_PLAYING,60000);
        if(delayed) settled();
        else main.advance(80);
        long expected=50000+(duplicate ? 85 : 0)+(delayed ? 8000 : 80);
        assert transport.handle(KEYCODE_DPAD_LEFT);
        assert CodecSeek.goal==expected : "double shift " + CodecSeek.goal + " expected " + expected;
        settled();
        CodecSeek.gate=0;
    }
    void playingBufferChain() {
        player.report(STATE_PLAYING,50000);
        CodecSeek.gate=1;
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(35);
        player.report(STATE_BUFFERING,60000);
        main.advance(720);
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(240);
        assert transport.handle(KEYCODE_DPAD_RIGHT);
        main.advance(280);
        player.report(STATE_PLAYING,58000);
        main.advance(200);
        assert controls.seeks.equals(Arrays.asList(60000L,80000L)) : controls.seeks;
        assert CodecSeek.start==70000 && CodecSeek.goal==80000 : CodecSeek.goal;
        player.report(STATE_PLAYING,80000);
        settled();
        CodecSeek.gate=0;
    }

    public static void main(String[] args) {
        new MiniTest().keys();
        new MiniTest().localVideo();
        new MiniTest().chzzkLive();
        new MiniTest().usbVideo();
        new MiniTest().repeatedSeek();
        System.out.println("Mini playback checks passed: key ownership, 10s seeks, pause, boundaries, "
                + "local video, live, background music and USB session isolation.");
        new PlaybackTest().latePosition(true,false);
        new PlaybackTest().latePosition(true,true);
        new PlaybackTest().latePosition(false,false);
        new PlaybackTest().playingBufferChain();
        for(boolean delayed : new boolean[]{false,true}) {
            new PlaybackTest().singleCorrection(true,delayed,false);
            new PlaybackTest().singleCorrection(false,delayed,false);
            new PlaybackTest().singleCorrection(false,delayed,true);
        }

        new PlaybackTest().nextAfterPair(false);
        new PlaybackTest().nextAfterPair(true);
        new PlaybackTest().paired(true);
        new PlaybackTest().paired(false);
        new PlaybackTest().paused(KEYCODE_DPAD_RIGHT, 80797, 90797, 89813);
        new PlaybackTest().paused(KEYCODE_DPAD_LEFT, 94564, 84564, 79253);
        new PlaybackTest().paused(KEYCODE_DPAD_RIGHT, 112540, 122540, 118607);
        new PlaybackTest().paused(KEYCODE_DPAD_LEFT, 123733, 113733, 110848);
        new PlaybackTest().playing(KEYCODE_DPAD_RIGHT, 51250);
        new PlaybackTest().playing(KEYCODE_DPAD_LEFT, 31250);
        new PlaybackTest().drift(KEYCODE_DPAD_RIGHT, 9001);
        new PlaybackTest().drift(KEYCODE_DPAD_LEFT, -11679);
        new PlaybackTest().drift(KEYCODE_DPAD_RIGHT, 6630);
        new PlaybackTest().drift(KEYCODE_DPAD_LEFT, -12703);
        new PlaybackTest().exactPaused();
        new PlaybackTest().pauseRefinement();
        new PlaybackTest().repeatedSeek(false);
        new PlaybackTest().repeatedSeek(true);
        for (int i=0;i<=4;i++) new PlaybackTest().discontinuity(i);
        new PlaybackTest().projectedClock();
        new PlaybackTest().confirmedLongRewind();
        new PlaybackTest().largeMiss(288042);
        new PlaybackTest().largeMiss(280000);
        new PlaybackTest().chain(true);
        new PlaybackTest().chain(false);
        new PlaybackTest().stale();
        for (int reason=0; reason<8; ++reason) new PlaybackTest().cancel(reason);
        System.out.println("Offline media session checks passed: 4 playing and 4 paused traces, 10s steps, "
            + "buffering, correction limit, pause recovery, cancellation and session guards.");
    }
}
'''

with tempfile.TemporaryDirectory() as directory:
    out = Path(directory)
    for qualified, body in STUBS.items():
        package, name = qualified.rsplit('.', 1)
        (out / (name + '.java')).write_text(
            'package ' + package + '; import java.util.*; public class ' + name + '{' + body + '}')
    (out / 'PlaybackTest.java').write_text(SIMULATION)
    subprocess.run([JDK / 'javac', '-Xlint:-options', '--release', '8', '-encoding', 'UTF-8',
                    '-d', out, *out.glob('*.java'), SOURCE / 'NetflixPlayback.java',
                    SOURCE / 'NetflixTransport.java', SOURCE / 'MiniPlayback.java',
                    SOURCE / 'RemotePolicy.java', SOURCE / 'NetflixNavigationPolicy.java'], check=True)
    subprocess.run([JDK / 'java', '-ea', '-cp', out, PACKAGE + '.PlaybackTest'], check=True)
