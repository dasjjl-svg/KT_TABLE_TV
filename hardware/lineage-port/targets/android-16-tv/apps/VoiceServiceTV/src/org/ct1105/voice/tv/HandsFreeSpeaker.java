package org.ct1105.voice.tv;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioDeviceInfo;
import android.media.AudioFocusRequest;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;

import java.io.IOException;
import java.io.InterruptedIOException;

/** Synchronous, single-playback output for the hands-free worker. No volume or route overrides. */
final class HandsFreeSpeaker {
    private static final String TAG = "HandsFreeSpeaker";
    private static final int RATE = 16000;
    private static final int FRAME_BYTES = 2;
    private static final int MAX_BYTES = 30 * RATE * FRAME_BYTES;
    private static final int CHANNEL = AudioFormat.CHANNEL_OUT_MONO;
    private static final int FORMAT = AudioFormat.ENCODING_PCM_16BIT;
    private static final byte[] SILENCE = new byte[4096];

    private final AudioManager audio;
    private final Object gate = new Object();
    private boolean cancelled;
    private Playback active;

    private static final class Playback {
        boolean focusLost;
    }

    HandsFreeSpeaker(Context context) {
        audio = context.getSystemService(AudioManager.class);
    }

    /** Permanent cancellation. Wake the worker immediately; only the worker owns the AudioTrack. */
    void cancel() {
        synchronized (gate) {
            cancelled = true;
            gate.notifyAll();
        }
    }

    void play(byte[] pcm) throws IOException {
        output(pcm, false);
    }

    void chime() throws IOException {
        // One 145 ms tone, smooth attack and decay, peak below -18 dBFS.
        final int frames = RATE * 145 / 1000;
        final int attack = RATE * 15 / 1000;
        byte[] pcm = new byte[frames * FRAME_BYTES];
        for (int i = 0; i < frames; ++i) {
            double ramp = i < attack ? (double) i / attack : (double) (frames - 1 - i) / (frames - 1 - attack);
            double gain = 0.5 - 0.5 * Math.cos(Math.PI * ramp);
            int sample = (int) Math.round(3900 * gain * Math.sin(2 * Math.PI * 660 * i / RATE));
            pcm[2 * i] = (byte) sample;
            pcm[2 * i + 1] = (byte) (sample >> 8);
        }
        output(pcm, true);
    }

    private void check(Playback session) throws IOException {
        synchronized (gate) {
            if (cancelled || Thread.currentThread().isInterrupted()) {
                throw new InterruptedIOException("음성 출력을 취소했습니다.");
            }
            if (session.focusLost) throw new IOException("다른 앱에서 소리 재생을 시작했습니다.");
        }
    }

    private void waitForSink(Playback session) throws IOException {
        synchronized (gate) {
            check(session);
            try {
                gate.wait(8);
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                throw new InterruptedIOException("음성 출력을 취소했습니다.");
            }
        }
    }

    private void output(byte[] pcm, boolean chime) throws IOException {
        if (pcm == null || pcm.length == 0 || pcm.length > MAX_BYTES || pcm.length % FRAME_BYTES != 0) {
            throw new IOException("16 kHz 모노 PCM16 오디오가 필요합니다. 최대 길이는 30초입니다.");
        }
        if (audio == null) throw new IOException("오디오 서비스를 사용할 수 없습니다.");
        Playback session = new Playback();
        synchronized (gate) {
            check(session);
            if (active != null) throw new IOException("이미 음성을 재생하고 있습니다.");
            active = session;
        }

        AudioFocusRequest focus = null;
        boolean granted = false;
        AudioTrack track = null;
        long start = SystemClock.elapsedRealtime();
        try {
            AudioAttributes attributes = new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ASSISTANT)
                    .setContentType(chime ? AudioAttributes.CONTENT_TYPE_SONIFICATION
                            : AudioAttributes.CONTENT_TYPE_SPEECH).build();
            focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                    .setAudioAttributes(attributes)
                    .setAcceptsDelayedFocusGain(false)
                    .setWillPauseWhenDucked(true)
                    .setOnAudioFocusChangeListener(change -> {
                        if (change >= 0) return;
                        synchronized (gate) {
                            // A delayed callback from an earlier chime must not stop the next reply.
                            if (active != session) return;
                            session.focusLost = true;
                            gate.notifyAll();
                        }
                    }, new Handler(Looper.getMainLooper())).build();

            int min = AudioTrack.getMinBufferSize(RATE, CHANNEL, FORMAT);
            if (min <= 0) throw new IOException("16 kHz 오디오 출력 형식을 지원하지 않습니다.");
            check(session);
            track = new AudioTrack.Builder()
                    .setAudioAttributes(attributes)
                    .setAudioFormat(new AudioFormat.Builder().setEncoding(FORMAT)
                            .setSampleRate(RATE).setChannelMask(CHANNEL).build())
                    .setTransferMode(AudioTrack.MODE_STREAM)
                    .setBufferSizeInBytes(Math.max(min, SILENCE.length)).build();
            if (track.getState() != AudioTrack.STATE_INITIALIZED) {
                throw new IOException("오디오 출력을 준비하지 못했습니다.");
            }
            check(session);
            granted = audio.requestAudioFocus(focus) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED;
            if (!granted) throw new IOException("오디오 재생 권한을 얻지 못했습니다.");
            stream(session, track, pcm, chime, start);
        } catch (RuntimeException unavailable) {
            throw new IOException("오디오 출력을 시작하거나 유지하지 못했습니다.", unavailable);
        } finally {
            if (track != null) {
                // stop() alone drains queued audio. Pause + flush also discards it on cancellation.
                try { track.pause(); } catch (RuntimeException ignored) {}
                try { track.flush(); } catch (RuntimeException ignored) {}
                try { track.release(); } catch (RuntimeException ignored) {}
            }
            if (granted) {
                try { audio.abandonAudioFocusRequest(focus); } catch (RuntimeException ignored) {}
            }
            synchronized (gate) {
                active = null;
            }
        }
    }

    private void stream(Playback session, AudioTrack track, byte[] pcm, boolean chime, long start)
            throws IOException {
        final int frames = pcm.length / FRAME_BYTES;
        // The head tracks mixer consumption. Follow the last sample with 100 ms of silence
        // before returning to microphone capture, and prime even a sub-buffer chime fully.
        final int finishAt = frames + RATE / 10;
        final int buffer = track.getBufferSizeInFrames();
        if (buffer <= 0 || buffer > RATE * 2) throw new IOException("오디오 버퍼 크기가 올바르지 않습니다.");
        final int queueTo = finishAt + buffer;
        final long deadline = start + (long) frames * 1000 / RATE + 4000;
        int submitted = 0;
        int head = 0;
        int route = AudioDeviceInfo.TYPE_UNKNOWN;
        boolean playing = false;
        long earliestChimeEnd = 0;
        long lastProgress = SystemClock.elapsedRealtime();

        while (true) {
            check(session);
            long now = SystemClock.elapsedRealtime();
            if (now >= deadline || now - lastProgress >= 2500) {
                throw new IOException("오디오 재생 시간이 초과됐습니다.");
            }
            int written = 0;
            if (submitted < queueTo) {
                boolean padding = submitted >= frames;
                int remaining = (padding ? queueTo : frames) - submitted;
                int bytes = Math.min(remaining * FRAME_BYTES, SILENCE.length);
                written = track.write(padding ? SILENCE : pcm, padding ? 0 : submitted * FRAME_BYTES,
                        bytes, AudioTrack.WRITE_NON_BLOCKING);
                if (written < 0 || written > bytes || written % FRAME_BYTES != 0) {
                    throw new IOException("오디오 버퍼를 채우지 못했습니다.");
                }
                submitted += written / FRAME_BYTES;
            }
            if (!playing) {
                if (submitted < buffer && written > 0) continue;
                check(session);
                track.play();
                // The mixer can consume a short chime before it reaches the speaker.
                if (chime) earliestChimeEnd = SystemClock.elapsedRealtime()
                        + (finishAt * 1000L + RATE - 1) / RATE;
                playing = true;
                lastProgress = SystemClock.elapsedRealtime();
            }
            check(session);
            int position = track.getPlaybackHeadPosition();
            if (position < head || position > submitted) {
                throw new IOException("오디오 재생 위치를 확인하지 못했습니다.");
            }
            if (position > head) {
                head = position;
                lastProgress = SystemClock.elapsedRealtime();
                if (route == AudioDeviceInfo.TYPE_UNKNOWN || head >= finishAt) {
                    AudioDeviceInfo device = track.getRoutedDevice();
                    if (device != null) route = device.getType();
                }
            }
            if (head >= finishAt) {
                if (chime && SystemClock.elapsedRealtime() < earliestChimeEnd) {
                    waitForSink(session);
                    continue;
                }
                check(session);
                Log.i(TAG, "playback_complete kind=" + (chime ? "chime" : "voice")
                        + " frames=" + Math.min(head, frames) + " expected=" + frames
                        + " head=" + head + " outputType=" + route
                        + " elapsedMs=" + (SystemClock.elapsedRealtime() - start));
                return;
            }
            if (written == 0) waitForSink(session);
        }
    }
}
