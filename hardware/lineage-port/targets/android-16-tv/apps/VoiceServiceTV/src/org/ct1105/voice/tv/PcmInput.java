package org.ct1105.voice.tv;

import android.content.Intent;
import android.media.AudioFormat;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.speech.RecognizerIntent;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructPollfd;
import java.io.IOException;
import java.io.InputStream;

/** A supplied file descriptor is exclusive. Never open a microphone if this input is invalid. */
final class PcmInput implements AutoCloseable {
    private final ParcelFileDescriptor fd;
    private volatile boolean stopped;

    PcmInput(Intent intent) throws IOException {
        fd = intent.getParcelableExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE, ParcelFileDescriptor.class);
        if (fd == null) throw new IOException("Missing audio FD");
        if (intent.getIntExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_SAMPLING_RATE, 16000) != 16000
                || intent.getIntExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_CHANNEL_COUNT, 1) != 1
                || intent.getIntExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_ENCODING,
                        AudioFormat.ENCODING_PCM_16BIT) != AudioFormat.ENCODING_PCM_16BIT) {
            close();
            throw new IOException("Expected mono PCM16 at 16 kHz");
        }
    }

    int read(byte[] pcm) throws IOException, ErrnoException {
        int count = 0;
        long deadline = SystemClock.elapsedRealtime() + 15000L;
        StructPollfd poll = new StructPollfd();
        poll.fd = fd.getFileDescriptor();
        poll.events = (short) OsConstants.POLLIN;
        StructPollfd[] polls = {poll};
        try (InputStream in = new ParcelFileDescriptor.AutoCloseInputStream(fd)) {
            while (!stopped && count < pcm.length) {
                if (SystemClock.elapsedRealtime() > deadline) throw new IOException("PCM timeout");
                if (Os.poll(polls, 100) == 0) continue;
                if (stopped) break;
                int n = in.read(pcm, count, Math.min(pcm.length - count, 8192));
                if (n < 0) break;
                count += n;
            }
        }
        if ((count & 1) != 0) throw new IOException("Incomplete PCM16 sample");
        return count;
    }

    void stop() { stopped = true; }

    @Override public void close() {
        stopped = true;
        try { fd.close(); } catch (IOException ignored) {}
    }
}
