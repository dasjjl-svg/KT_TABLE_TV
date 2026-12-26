package org.ct1105.av1player;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.view.*;
import android.widget.FrameLayout;
import android.widget.Toast;

import androidx.media3.common.*;
import androidx.media3.exoplayer.*;
import androidx.media3.exoplayer.analytics.AnalyticsListener;
import org.ct1105.media3.Ct1105RenderersFactory;
import org.json.JSONObject;
import org.ct1105.media3.FrameBridge;

@androidx.media3.common.util.UnstableApi
public final class PlayerActivity extends Activity implements Player.Listener {
    private ExoPlayer player;
    private Ct1105RenderersFactory factory;
    private SurfaceView video;
    private FrameLayout root;
    private String codec = "";
    private long start;
    private Surface readerSurface;
    private boolean starting, bridgeStarted, detached, shutting;
    private final android.os.Handler main = new android.os.Handler(android.os.Looper.getMainLooper());
    private JSONObject pending;
    private int expected;
    private long eosAt, detachedAt;
    private final SurfaceHolder.Callback surfaces = new SurfaceHolder.Callback() {
        @Override public void surfaceCreated(SurfaceHolder holder) {}
        @Override public void surfaceChanged(SurfaceHolder holder,int format,int width,int height) {
            if (done || starting || width<=0 || height<=0) return;
            SurfaceControl parent=video.getSurfaceControl();
            if(parent==null || !parent.isValid()) { end("invalidParent"); return; }
            starting=true;
            bridgeStarted=true;
            int images=Math.max(4,Math.min(14,getIntent().getIntExtra("images",7)));
            readerSurface=FrameBridge.open(parent,width,height,images,
                  getIntent().getBooleanExtra("yuv",false),getIntent().getBooleanExtra("timeline",false));
            if(readerSurface!=null) factory.setBridge(readerSurface);
            else {FrameBridge.destroy();bridgeStarted=false;}
            player.setVideoSurface(holder.getSurface());
            player.setMediaItem(MediaItem.fromUri(getIntent().getData()));
            // Let the TV finish its foreground window transition before starting the
            // decoder pool. No play clock or audio track is active during this wait.
            main.postDelayed(() -> {
                if (!done && !shutting && player != null) player.prepare();
            }, 240);
        }
        @Override public void surfaceDestroyed(SurfaceHolder holder) { if(!done) end("surfaceDestroyed"); }
    };
    private long playing;
    private int starts;
    private VideoSize size = VideoSize.UNKNOWN;
    private boolean done;
    private boolean firstFrame, startRequested;
    private long readyMs, initialWaitMs, bridgeReadyAfter;
    private final Runnable startIfReady = () -> {
        if (player == null || done || startRequested ||
                player.getPlaybackState() != Player.STATE_READY) return;
        // Let the codec finish filling its output pool while the playback clock
        // is stopped. Only the first verified ImageReader output starts this timer.
        long guardMs = bridgeReadyAfter - SystemClock.elapsedRealtime();
        if (guardMs > 0) {
            main.postDelayed(this::startAfterGuard, guardMs);
            return;
        }
        startRequested = true;
        initialWaitMs = SystemClock.elapsedRealtime() - readyMs;
        player.play();
    };

    private void startAfterGuard() { startIfReady.run(); }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        Uri uri = getIntent().getData();
        if (!Intent.ACTION_VIEW.equals(getIntent().getAction()) || uri == null ||
                !("https".equals(uri.getScheme()) || "http".equals(uri.getScheme())
                || "content".equals(uri.getScheme()))) {
            finish();
            return;
        }
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        video = new SurfaceView(this);
        video.setKeepScreenOn(true);
        root.addView(video);
        setContentView(root);
        root.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob) -> fit());
        factory = new Ct1105RenderersFactory(this, new Ct1105RenderersFactory.Settings(8, 3, 5, 12, 100));
        player = new ExoPlayer.Builder(this, factory).build();

        player.setAudioAttributes(AudioAttributes.DEFAULT, true);
        player.setHandleAudioBecomingNoisy(true);
        player.addListener(this);
        player.addAnalyticsListener(new AnalyticsListener() {
            @Override public void onVideoDecoderInitialized(EventTime e, String name, long t, long ms) {
                codec = name;
            }
            // ExoPlayer filters Player.Listener by output identity. The AV1 codec
            // renders into our reader, so listen to that exact output as well.
            @Override public void onRenderedFirstFrame(EventTime e, Object output, long timeMs) {
                if (!shutting && !done && readerSurface != null && output == readerSurface) {
                    if (!firstFrame && !startRequested)
                        bridgeReadyAfter = SystemClock.elapsedRealtime() + 50;
                    PlayerActivity.this.onRenderedFirstFrame();
                }
            }
        });
        start = SystemClock.elapsedRealtime();
        video.getHolder().addCallback(surfaces);
        if ("127.0.0.1".equals(uri.getHost()) && getIntent().getBooleanExtra("timing",false))
            main.postDelayed(()->end("timeout"),60000);
    }

    private void fit() {
        int w = root.getWidth(), h = root.getHeight();
        if (w <= 0 || h <= 0 || size.width <= 0 || size.height <= 0) return;
        float aspect = size.width * size.pixelWidthHeightRatio / size.height;
        int width = Math.min(w, Math.round(h * aspect));
        int height = Math.min(h, Math.round(w / aspect));
        if (video.getWidth() != width || video.getHeight() != height)
            video.setLayoutParams(new FrameLayout.LayoutParams(width, height, Gravity.CENTER));
    }

    @Override public void onVideoSizeChanged(VideoSize s) {
        size = s;
        fit();
    }

    @Override public void onIsPlayingChanged(boolean active) {
        if (active) {
            if (playing == 0) playing = SystemClock.elapsedRealtime();
            starts++;
        }
        video.setKeepScreenOn(active);
    }

    @Override public void onPlayerError(PlaybackException e) {
        Toast.makeText(this, "재생 오류 (" + e.getErrorCodeName() + ")", Toast.LENGTH_SHORT).show();
        end(e.getErrorCodeName());
    }

    @Override public void onRenderedFirstFrame() {
        firstFrame = true;
        if (!startRequested && readyMs != 0) startIfReady.run();
    }

    @Override public void onPlaybackStateChanged(int state) {
        if (state == Player.STATE_ENDED) end(null);
        if (state == Player.STATE_READY && !startRequested) {
            readyMs = SystemClock.elapsedRealtime();
            Format f = player.getVideoFormat();
            // Start the clock after the first video output, before the second frame.
            // Don't wait indefinitely for decoders that only render after play().
            if (firstFrame || f == null || !MimeTypes.VIDEO_AV1.equals(f.sampleMimeType)
                    || f.drmInitData != null) startIfReady.run();
            else video.postDelayed(startIfReady, 100);
        }
    }

    private void end(String error) {
        if (done) return;
        done = true;
        long now = SystemClock.elapsedRealtime();
        DecoderCounters c = player.getVideoDecoderCounters();
        if (c != null) c.ensureUpdated();
        expected = c == null ? 0 : c.renderedOutputBufferCount;
        // Emit counters for loopback tests only. Never log a user's video URI.
        Uri uri = getIntent().getData();
        if ("127.0.0.1".equals(uri.getHost())) {
            try {
                JSONObject r = new JSONObject().put("clip", uri.getLastPathSegment())
                    .put("codec", codec).put("eos", error == null).put("error", error)
                    .put("durationMs", player.getDuration()).put("wallMs", now - start)
                    .put("playMs", playing > 0 ? now - playing : -1).put("playingStarts", starts)
                    .put("speed", player.getPlaybackParameters().speed)
                    .put("firstFrame", firstFrame).put("initialWaitMs", initialWaitMs)
                    .put("width", size.width).put("height", size.height);
                if (c != null) {
                    c.ensureUpdated();
                    r.put("queued", c.queuedInputBufferCount).put("rendered", c.renderedOutputBufferCount)
                     .put("dropped", c.droppedBufferCount).put("skipped", c.skippedOutputBufferCount)
                     .put("avgOffsetUs", c.totalVideoFrameProcessingOffsetUs /
                             Math.max(1, c.videoFrameProcessingOffsetCount))
                     .put("droppedInputs", c.droppedInputBufferCount)
                     .put("droppedToKey", c.droppedToKeyframeCount)
                     .put("skippedInputs", c.skippedInputBufferCount);
                }
                pending=r;
            } catch (org.json.JSONException ex) {
                Log.e("WebCheck", "Counters unavailable", ex);
            }
        }
        eosAt=now;
        main.postDelayed(this::checkDrain,40);
    }

    private void checkDrain(){
        if(shutting)return;
        long now=SystemClock.elapsedRealtime();
        if(bridgeStarted && !detached) {
            if(!FrameBridge.drained(expected) && now-eosAt<1800) {
                main.postDelayed(this::checkDrain,16);
                return;
            }
            FrameBridge.detach();
            detached=true;
            detachedAt=now;
        }
        if(bridgeStarted && !FrameBridge.finished() && now-detachedAt<900){
            main.postDelayed(this::checkDrain,16);
            return;
        }
        if(pending!=null){
            try {
                JSONObject b=new JSONObject(bridgeStarted?FrameBridge.result():"{}");
                boolean valid=expected>0 && pending.optBoolean("eos") &&
                    pending.optInt("queued",-1)==expected && pending.optInt("skipped",-1)==0 &&
                    pending.optInt("dropped",-1)==0 && b.optString("error","missing").isEmpty();
                for(String k:new String[]{"marks","acquired","submitted","completed","released",
                         "latches","presentedFences","matchedTargets"})valid&=b.optInt(k,-1)==expected;
                for(String k:new String[]{"ptsOrderErrors","timestampOrderErrors","latchOrderErrors",
                        "presentOrderErrors","missingReleases","noPresentFence","badPresentFence",
                        "truncated"})valid&=b.optInt(k,-1)==0;
                pending.put("drainMs",now-eosAt).put("bridge",b).put("bridgeComplete",valid);
                Log.i("WebCheck","RESULT "+pending);
            }catch(Exception e){Log.e("WebCheck","Bridge report",e);}
        }
        main.postDelayed(this::finish,100);
    }

    @Override public boolean onKeyDown(int key, KeyEvent event) {
        if (player == null || done || !startRequested) return super.onKeyDown(key, event);
        switch (key) {
            case KeyEvent.KEYCODE_DPAD_CENTER:
            case KeyEvent.KEYCODE_ENTER:
            case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
                if (event.getRepeatCount() == 0) player.setPlayWhenReady(!player.getPlayWhenReady());
                return true;
            case KeyEvent.KEYCODE_MEDIA_PAUSE: player.pause(); return true;
            case KeyEvent.KEYCODE_MEDIA_PLAY: player.play(); return true;
            case KeyEvent.KEYCODE_DPAD_LEFT: player.seekBack(); return true;
            case KeyEvent.KEYCODE_DPAD_RIGHT: player.seekForward(); return true;
            default: return super.onKeyDown(key, event);
        }
    }

    @Override protected void onStop() {
        shutting=true;
        main.removeCallbacksAndMessages(null);
        if(video!=null)video.getHolder().removeCallback(surfaces);
        if (player != null) {
            player.removeListener(this);
            player.release();
            player = null;
        }
        if(readerSurface!=null){readerSurface.release();readerSurface=null;}
        if(bridgeStarted){FrameBridge.destroy();bridgeStarted=false;}
        super.onStop();
        if (!isFinishing()) finish();
    }
}
