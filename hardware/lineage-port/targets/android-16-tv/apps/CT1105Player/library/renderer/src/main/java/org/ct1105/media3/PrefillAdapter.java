package org.ct1105.media3;

import android.media.MediaCodec;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.exoplayer.mediacodec.ForwardingMediaCodecAdapter;
import androidx.media3.exoplayer.mediacodec.MediaCodecAdapter;
import java.util.function.LongSupplier;

/** The codec owns the pixels. This adapter briefly queues output indices on the playback thread. */
@UnstableApi
final class PrefillAdapter extends ForwardingMediaCodecAdapter {
    private static final long MAX_WAIT_MS = 720;
    private static final long QUIET_MS = 110;

    final PresentationDeadlines deadlines;
    private final LongSupplier nowMs;
    private final int budget;
    private final MediaCodec.BufferInfo[] batch;
    private final int[] indices;
    private int read;
    private int end;
    private int submitted;
    private boolean filling;
    private long firstOutputMs;
    private long lastOutputMs;

    PrefillAdapter(MediaCodecAdapter codec, Ct1105RenderersFactory.Settings settings,
                   LongSupplier nowMs) {
        super(codec);
        this.nowMs = nowMs;
        deadlines = new PresentationDeadlines(settings.padMs);
        budget = settings.maxInputsPerRender;
        indices = new int[settings.prefillFrames];
        batch = new MediaCodec.BufferInfo[indices.length];
        for (int i = 0; i < batch.length; ++i) batch[i] = new MediaCodec.BufferInfo();
        filling = indices.length != 0;
    }

    void beginRender() {
        submitted = 0;
    }

    @Override
    public int dequeueInputBufferIndex() {
        if (budget > 0 && submitted >= budget) return MediaCodec.INFO_TRY_AGAIN_LATER;
        return super.dequeueInputBufferIndex();
    }

    @Override
    public void queueInputBuffer(int index, int offset, int size, long ptsUs, int flags) {
        super.queueInputBuffer(index, offset, size, ptsUs, flags);
        ++submitted;
    }

    @Override
    public int dequeueOutputBufferIndex(MediaCodec.BufferInfo out) {
        while (filling) {
            MediaCodec.BufferInfo info = batch[end];
            int index = super.dequeueOutputBufferIndex(info);
            if (index == MediaCodec.INFO_TRY_AGAIN_LATER) {
                if (end == 0) return index;
                long now = nowMs.getAsLong();
                if (now - firstOutputMs < MAX_WAIT_MS && now - lastOutputMs < QUIET_MS) return index;
                filling = false;
                break;
            }
            if (index < 0) {
                if (end == 0) return index;
                // A format event stays behind the frames that preceded it.
                indices[end++] = index;
                filling = false;
                break;
            }
            lastOutputMs = nowMs.getAsLong();
            if (end == 0) firstOutputMs = lastOutputMs;
            indices[end++] = index;
            filling = end < indices.length && lastOutputMs - firstOutputMs < MAX_WAIT_MS
                    && (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) == 0;
        }
        if (read == end) return super.dequeueOutputBufferIndex(out);
        int i = read++;
        if (indices[i] >= 0) {
            MediaCodec.BufferInfo info = batch[i];
            out.offset = info.offset;
            out.size = info.size;
            out.presentationTimeUs = info.presentationTimeUs;
            out.flags = info.flags;
        }
        return indices[i];
    }

    @Override
    public void flush() {
        // MediaCodec invalidates all outstanding indices. Resume seeks without startup buffering.
        super.flush();
        read = end = submitted = 0;
        filling = false;
        deadlines.reset();
    }
}
