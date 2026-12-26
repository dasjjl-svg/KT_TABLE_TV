package org.ct1105.media3;

import android.content.Context;
import android.media.MediaCodecInfo.CodecCapabilities;
import android.media.MediaFormat;
import android.os.Build;
import android.os.Handler;
import android.os.SystemClock;
import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.MimeTypes;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.exoplayer.DefaultRenderersFactory;
import androidx.media3.exoplayer.ExoPlaybackException;
import androidx.media3.exoplayer.Renderer;
import androidx.media3.exoplayer.RendererCapabilities;
import androidx.media3.exoplayer.mediacodec.MediaCodecAdapter;
import androidx.media3.exoplayer.mediacodec.MediaCodecInfo;
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector;
import androidx.media3.exoplayer.mediacodec.MediaCodecUtil.DecoderQueryException;
import androidx.media3.exoplayer.video.MediaCodecVideoRenderer;
import androidx.media3.exoplayer.video.VideoRendererEventListener;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

/** Media3 1.12.0-rc01. Uses the platform's decoder order and leaves the default renderer available. */
@UnstableApi
public final class Ct1105RenderersFactory extends DefaultRenderersFactory {
    static final String CODEC = "c2.ct1105.av1.decoder";

    /** Immutable, per-player settings. Zero disables the corresponding queue or time limit. */
    public static final class Settings {
        public static final Settings DEFAULT = new Settings(6, 3, 5, 33, 70);
        public final int prefillFrames;
        public final int maxInputsPerRender;
        public final int renderLimitMs;
        public final int padMs;
        public final int leadMs;

        public Settings(int prefillFrames, int maxInputsPerRender, int renderLimitMs,
                        int padMs, int leadMs) {
            this.prefillFrames = range("prefillFrames", prefillFrames, 0, 40);
            this.maxInputsPerRender = range("maxInputsPerRender", maxInputsPerRender, 0, 12);
            this.renderLimitMs = range("renderLimitMs", renderLimitMs, 0, 20);
            this.padMs = range("padMs", padMs, 0, 100);
            this.leadMs = range("leadMs", leadMs, 1, 150);
        }

        private static int range(String field, int value, int min, int max) {
            if (value < min || value > max) {
                throw new IllegalArgumentException(field + " must be in [" + min + ", " + max + "]");
            }
            return value;
        }
    }

    private final Settings settings;
    // The ordinary video renderer keeps the original display Surface. Only the
    // selected, clear AV1 renderer uses the bridge. Set this before preparation.
    private volatile android.view.Surface bridge;
    public void setBridge(android.view.Surface surface) { this.bridge = surface; }

    public Ct1105RenderersFactory(Context context) {
        this(context, Settings.DEFAULT);
    }

    public Ct1105RenderersFactory(Context context, Settings settings) {
        super(context);
        this.settings = Objects.requireNonNull(settings);
    }

    @androidx.annotation.OptIn(markerClass = androidx.media3.common.util.ExperimentalApi.class)
    @Override
    protected void buildVideoRenderers(Context context, int extensionMode, MediaCodecSelector selector,
                                       boolean fallback, Handler handler,
                                       VideoRendererEventListener listener, long joiningTimeMs,
                                       ArrayList<Renderer> out) {
        // Skip the specialized renderer if an app requests alternatives on decoder init failure
        // or lets extension renderers take precedence. Those policies belong to the base factory.
        if (!fallback && extensionMode != EXTENSION_RENDERER_MODE_PREFER) {
            MediaCodecAdapter.Factory base = getCodecAdapterFactory();
            MediaCodecVideoRenderer.Builder builder = new MediaCodecVideoRenderer.Builder(context)
                    .setMediaCodecSelector(selector)
                    .setCodecAdapterFactory(config -> {
                        // Android 15+ can initialize a video codec with a detached Surface.
                        if (!eligible(config.format, config.codecInfo) || config.crypto != null
                                || isTunneled(config.mediaFormat)) {
                            return base.createAdapter(config);
                        }
                        if (Build.VERSION.SDK_INT >= 31) {
                            config.mediaFormat.setInteger(MediaFormat.KEY_ALLOW_FRAME_DROP, 0);
                        }
                        return new PrefillAdapter(base.createAdapter(config), settings,
                                SystemClock::elapsedRealtime);
                    })
                    .setAllowedJoiningTimeMs(joiningTimeMs)
                    .setEventHandler(handler)
                    .setEventListener(listener)
                    .setMaxDroppedFramesToNotify(50)
                    .setSkipBuffersWithIdenticalReleaseTime(false)
                    .setEarlySchedulingThresholdUs(settings.leadMs * 1000L);
            out.add(new Av1Renderer(builder, settings));
        }
        // The stock node retains its own release and skip policy for all other tracks.
        super.buildVideoRenderers(context, extensionMode, selector, fallback, handler,
                listener, joiningTimeMs, out);
    }

    private static boolean isTunneled(MediaFormat format) {
        String feature = CodecCapabilities.FEATURE_TunneledPlayback;
        return format.containsFeature(feature) && format.getFeatureEnabled(feature);
    }

    static boolean clearAv1(Format format) {
        return MimeTypes.VIDEO_AV1.equals(format.sampleMimeType)
                && format.drmInitData == null && format.cryptoType == C.CRYPTO_TYPE_NONE;
    }

    static boolean eligible(Format format, MediaCodecInfo info) {
        return clearAv1(format) && CODEC.equals(info.name) && !info.secure && !info.tunneling;
    }

    private final class Av1Renderer extends MediaCodecVideoRenderer {
        private boolean normalSpeed = true;

        Av1Renderer(Builder builder, Settings settings) {
            super(builder);
            if (settings.renderLimitMs > 0) setRenderTimeLimitMs(settings.renderLimitMs);
        }

        @Override
        protected int supportsFormat(MediaCodecSelector selector, Format format)
                throws DecoderQueryException {
            int unsupported = RendererCapabilities.create(C.FORMAT_UNSUPPORTED_TYPE);
            if (!clearAv1(format) || bridge == null || format.width != 1920
                    || format.height != 1080 || format.rotationDegrees != 0
                    || (format.frameRate != Format.NO_VALUE && (format.frameRate < 59f || format.frameRate > 60.1f))
                    || (format.colorInfo != null && (format.colorInfo.colorTransfer == C.COLOR_TRANSFER_ST2084
                            || format.colorInfo.colorTransfer == C.COLOR_TRANSFER_HLG))) return unsupported;
            int support = super.supportsFormat(selector, format);
            if (RendererCapabilities.getFormatSupport(support) != C.FORMAT_HANDLED
                    || RendererCapabilities.getTunnelingSupport(support)
                       == RendererCapabilities.TUNNELING_SUPPORTED) {
                return unsupported;
            }
            List<MediaCodecInfo> decoders = super.getDecoderInfos(selector, format, false);
            return !decoders.isEmpty() && eligible(format, decoders.get(0)) ? support : unsupported;
        }

        @Override
        public void handleMessage(int type, Object value) throws ExoPlaybackException {
            android.view.Surface dst = bridge;
            if (type == Renderer.MSG_SET_VIDEO_OUTPUT && value instanceof android.view.Surface
                    && dst != null && dst.isValid()) value = dst;
            super.handleMessage(type, value);
        }

        @Override
        public void render(long positionUs, long elapsedRealtimeUs) throws ExoPlaybackException {
            MediaCodecAdapter codec = getCodec();
            if (codec instanceof PrefillAdapter) ((PrefillAdapter) codec).beginRender();
            super.render(positionUs, elapsedRealtimeUs);
        }

        @Override
        protected void renderOutputBufferV21(MediaCodecAdapter codec, int index, long ptsUs,
                                               long releaseNs) {
            if (normalSpeed && codec instanceof PrefillAdapter) {
                releaseNs = ((PrefillAdapter) codec).deadlines.at(ptsUs, releaseNs);
            }
            FrameBridge.mark(ptsUs,releaseNs);
            super.renderOutputBufferV21(codec, index, ptsUs, releaseNs);
        }

        private void resetDeadlines() {
            MediaCodecAdapter codec = getCodec();
            if (codec instanceof PrefillAdapter) ((PrefillAdapter) codec).deadlines.reset();
        }

        @Override
        protected void onPositionReset(long positionUs, boolean joining, boolean resetToKeyFrame)
                throws ExoPlaybackException {
            resetDeadlines();
            super.onPositionReset(positionUs, joining, resetToKeyFrame);
        }

        @Override
        protected void resetCodecStateForFlush() {
            resetDeadlines();
            super.resetCodecStateForFlush();
        }

        @Override
        protected void onProcessedStreamChange() {
            resetDeadlines();
            super.onProcessedStreamChange();
        }

        @Override
        protected void onStopped() {
            resetDeadlines();
            super.onStopped();
        }

        @Override
        public void setPlaybackSpeed(float current, float target) throws ExoPlaybackException {
            resetDeadlines();
            normalSpeed = current == 1f;
            super.setPlaybackSpeed(current, target);
        }
    }
}
