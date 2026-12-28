package org.ct1105.voice.tv;

import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.zip.CRC32;

/**
 * Isolated wake-word verifier. Feed consecutive mono PCM16LE at 16 kHz.
 * No microphone, network, file or Android APIs; one caller per instance.
 * A short pause after the word is required. Nothing is decoded as text.
 */
public final class GenieTemplate {
    static final int MAGIC = 0x47545731; // GTW1
    static final int STEP = 160, DIM = 12, SCALE = 96;
    private static final int HISTORY = 128;
    private static final int PAUSE = 17; // 170 ms at 10 ms/tick
    private static final int MAX_WORD = 95, MIN_WORD = 29;
    private final short[] history = new short[STEP * HISTORY];
    private final float[] levels = new float[HISTORY];
    private final Features features = new Features();
    private final float[][] templates;
    private final int positives;
    private final float[] a = new float[65], b = new float[65];
    private int pos, duration, quiet;
    private float noise = 5, peak;
    private static final int SAMPLE = 0x47545331, OWNER = 0x47544f31; // GTS1, GTO1
    private byte[] latest;
    private float[][] owner;
    private float ownerLimit;
    // Best distances since reset. Feature data and input are not logged.
    float best = Float.MAX_VALUE, rival = Float.MAX_VALUE;

    public GenieTemplate(InputStream source) throws IOException {
        DataInputStream data = new DataInputStream(source);
        if (data.readInt() != MAGIC) throw new IOException("Unexpected GenieTemplate model");
        positives = data.readUnsignedByte();
        int total = data.readUnsignedByte();
        if (positives < 1 || positives >= total || total > 96)
            throw new IOException("Invalid GenieTemplate count");
        templates = new float[total][];
        for (int i = 0; i < total; ++i) {
            int frames = data.readUnsignedByte();
            if (frames < 10 || frames > 64) throw new IOException("Invalid GenieTemplate length");
            float[] v = templates[i] = new float[frames * DIM];
            for (int j = 0; j < v.length; ++j) v[j] = data.readByte() / (float) SCALE;
        }
        if (data.read() != -1) throw new IOException("Trailing GenieTemplate bytes");
    }

    public void reset() {
        latest = null;
        pos = duration = quiet = 0;
        noise = 5;
        peak = 0;
        best = rival = Float.MAX_VALUE;
        Arrays.fill(history, (short) 0);
        Arrays.fill(levels, 0);
        features.clear();
    }

    /** The last eligible isolated word, as quantized features only. Reset between takes. */
    public byte[] sample() {
        return latest == null ? null : latest.clone();
    }

    private static byte[] encode(float[] f) {
        ByteBuffer out = ByteBuffer.allocate(9 + f.length);
        out.putInt(SAMPLE).put((byte)(f.length / DIM));
        for (float x : f) out.put((byte)Math.max(-127, Math.min(127, Math.round(x * SCALE))));
        CRC32 crc = new CRC32();
        crc.update(out.array(), 0, out.position());
        out.putInt((int)crc.getValue());
        return out.array();
    }

    private static IOException invalid() {
        return new IOException("호출어 등록 정보를 확인할 수 없습니다. 다시 등록해 주세요.");
    }

    private float[] decode(ByteBuffer in) throws IOException {
        if (in.remaining() < 9 || in.getInt() != SAMPLE) throw invalid();
        int frames = in.get() & 255;
        if (frames < MIN_WORD / 2 || frames > MAX_WORD / 2 || in.remaining() < frames * DIM + 4)
            throw invalid();
        CRC32 crc = new CRC32();
        crc.update(in.array(), in.position() - 5, 5 + frames * DIM);
        float[] f = new float[frames * DIM];
        for (int k = 0; k < f.length; ++k) f[k] = in.get() / (float)SCALE;
        if (in.getInt() != (int)crc.getValue()) throw invalid();
        float yes = closest(f, 0, positives);
        if (!plausible(yes, closest(f, positives, templates.length))) throw invalid();
        return f;
    }

    /** Three consistent renditions personalize a wake word. This does not authenticate a speaker. */
    public byte[] enroll(byte[][] samples) throws IOException {
        if (samples == null || samples.length != 3) throw invalid();
        float[][] takes = new float[3][];
        int length = 4;
        for (int i = 0; i < 3; ++i) {
            if (samples[i] == null || samples[i].length > 9 + MAX_WORD / 2 * DIM) throw invalid();
            ByteBuffer in = ByteBuffer.wrap(samples[i]);
            takes[i] = decode(in);
            if (in.hasRemaining()) throw invalid();
            length += samples[i].length;
        }
        consistency(takes);
        ByteBuffer out = ByteBuffer.allocate(length).putInt(OWNER);
        for (byte[] item : samples) out.put(item);
        return out.array();
    }

    /** A failed replacement leaves the previous profile intact. reset() retains this profile. */
    public void setOwner(byte[] encoded) throws IOException {
        if (encoded == null || encoded.length == 0) {
            owner = null;
            ownerLimit = 0;
        } else {
            ByteBuffer in = ByteBuffer.wrap(encoded);
            if (in.remaining() < 4 || in.getInt() != OWNER) throw invalid();
            float[][] next = {decode(in), decode(in), decode(in)};
            if (in.hasRemaining()) throw invalid();
            ownerLimit = consistency(next);
            owner = next;
        }
        reset();
    }

    private float consistency(float[][] t) throws IOException {
        float[] d = {dtw(t[0],t[1]), dtw(t[0],t[2]), dtw(t[1],t[2])};
        Arrays.sort(d);
        if (d[2] > .48f || d[1] > .35f) {
            throw new IOException("세 번의 발음이 서로 다릅니다. 같은 거리에서 비슷한 속도로 다시 말해 주세요.");
        }
        return Math.min(.34f, .17f + .7f * d[1]);
    }

    private float closest(float[] f, int from, int until) {
        float score = Float.MAX_VALUE;
        for (int i = from; i < until; ++i) score = Math.min(score, dtw(f, templates[i]));
        return score;
    }

    private static boolean plausible(float yes, float no) {
        return yes <= .80f && no < Float.MAX_VALUE && yes <= 1.07f * no;
    }

    private boolean personalMatch(float[] f) {
        if (owner == null) return false;
        // Two of three examples must match, even if one take contains a transient.
        int votes = 0;
        for (float[] t : owner) if (dtw(f, t) < ownerLimit) ++votes;
        return votes >= 2;
    }

    public boolean feed(byte[] block) {
        if (block == null || block.length != 1280) throw new IllegalArgumentException("Expected 40 ms PCM16LE");
        for (int off = 0; off < block.length; off += STEP * 2) {
            // Variance removes microphone DC. Only the energy gate runs while idle.
            int sum = 0, write = pos * STEP;
            long sq = 0;
            for (int k = off; k < off + STEP * 2; k += 2) {
                int v = (block[k] & 255) | (block[k+1] << 8);
                history[write++] = (short) v;
                sum += v;
                sq += v * v;
            }
            float level = (float) Math.sqrt(Math.max(0, (sq - (double)sum * sum / STEP) / STEP));
            levels[pos] = level;
            pos = (pos + 1) & (HISTORY - 1);
            if (observe(level)) return true;
        }
        return false;
    }

    private boolean observe(float level) {
        if (duration == 0) {
            float onset = owner == null ? Math.max(16, 2.65f * noise + 5)
                    : Math.max(10, 1.85f * noise + 3);
            if (level < onset) {
                noise += .08f * (level - noise);
                return false;
            }
            peak = 0;
            quiet = 0;
        }
        ++duration;
        peak = Math.max(level, peak);
        // Settle promptly when capture opens on steady microphone hiss instead of silence.
        if (duration == 10 && peak > 16) {
            float min = peak;
            for (int i = 1; i <= duration; ++i) min = Math.min(min, levels[(pos-i) & (HISTORY-1)]);
            if (min > peak * .69f) {
                noise = (min + peak) * .5f;
                duration = quiet = 0;
                return false;
            }
        }
        if (duration > MAX_WORD + PAUSE + 8) {
            // Long speech is ineligible. A stationary background can settle even on cold start.
            duration = MAX_WORD + PAUSE + 9;
            noise += .05f * (Math.min(level, 500) - noise);
            peak *= .99f;
        }
        float gate = Math.max(owner == null ? Math.max(12, 1.8f * noise + 4)
                : Math.max(8, 1.48f * noise + 2), .045f * peak);
        quiet = level >= gate ? 0 : quiet + 1;
        if (quiet < PAUSE) return false;
        int ticks = duration - quiet;
        duration = quiet = 0;
        if (ticks < MIN_WORD || ticks > MAX_WORD || peak < (owner == null ? 25 : 16)) return false;
        // Revisit the onset at a threshold relative to the completed word, including
        // up to 60 ms before crossing the initial energy gate (weak initial fricative).
        int first = pos + HISTORY - PAUSE - ticks - 6;
        int end = first + ticks + 6;
        float cut = Math.max(owner == null ? noise * 1.8f + 4 : noise * 1.35f + 1, peak * .035f);
        while (first < end && levels[first & (HISTORY - 1)] < cut) first++;
        if (end - first < MIN_WORD || end - first > MAX_WORD) return false;
        float[] f = features.extract(history, first * STEP, end - first);
        float yes = closest(f, 0, positives);
        float no = yes <= .80f ? closest(f, positives, templates.length) : Float.MAX_VALUE;
        if (yes < best) { best = yes; rival = no; }
        boolean basic = yes <= .60f && yes < .92f * no;
        if (!plausible(yes, no)) return basic;
        if (peak >= Math.max(24, 2.55f * noise)) latest = encode(f);
        // With little headroom, ambiguous generic matches are especially error-prone.
        boolean personal = peak > 2.1f * noise && personalMatch(f);
        if (peak < 10f * noise) return personal || (basic && yes < .76f * no);
        return basic || personal;
    }

    // Symmetric, slope-penalized DTW, restricted to a band about the scaled diagonal.
    private float dtw(float[] x, float[] y) {
        int n = x.length / DIM, m = y.length / DIM;
        if (n * 10 > m * 16 || m * 10 > n * 16) return Float.MAX_VALUE;
        float[] prev = a, curr = b;
        Arrays.fill(prev, Float.MAX_VALUE);
        prev[0] = 0;
        int band = Math.max(3, m / 5);
        for (int i = 1; i <= n; ++i) {
            int center = (i * m + n / 2) / n;
            int lo = Math.max(1, center - band), hi = Math.min(m, center + band);
            Arrays.fill(curr, Float.MAX_VALUE);
            for (int j = lo; j <= hi; ++j) {
                float dist = 0;
                for (int k = 0, u = (i-1)*DIM, v = (j-1)*DIM; k < DIM; ++k) {
                    float d = x[u+k] - y[v+k];
                    dist += d*d;
                }
                curr[j] = dist + Math.min(prev[j-1] + dist, .10f + Math.min(prev[j], curr[j-1]));
            }
            float[] temp = prev; prev = curr; curr = temp;
        }
        return prev[m] / (n + m);
    }

    /** 25 ms Hann, 20 ms step, 512 FFT, 26 log-mel filters, cepstra 1..12. */
    static final class Features {
        private static final int N = 512, WIN = 400, BANK = 26;
        private final float[] wr = new float[N/2], wi = new float[N/2], window = new float[WIN];
        private final int[] reverse = new int[N], left = new int[N/2+1];
        private final float[] weight = new float[N/2+1], dct = new float[BANK*DIM];
        private final float[] real = new float[N], imag = new float[N], mel = new float[BANK+2];
        private final float[] mean = new float[DIM];

        void clear() {
            Arrays.fill(real, 0);
            Arrays.fill(imag, 0);
            Arrays.fill(mel, 0);
            Arrays.fill(mean, 0);
        }

        Features() {
            for (int i = 0; i < N; ++i) reverse[i] = Integer.reverse(i) >>> 23;
            for (int i = 0; i < WIN; ++i) window[i] = (float)(.5 - .5 * Math.cos(2 * Math.PI * i / (WIN-1)));
            for (int i = 0; i < N/2; ++i) {
                wr[i] = (float)Math.cos(2*Math.PI*i/N);
                wi[i] = (float)-Math.sin(2*Math.PI*i/N);
            }
            double low = Math.log(700+110), high = Math.log(700+7400);
            for (int i = 0; i <= N/2; ++i) {
                double v = (Math.log(700 + i * 16000.0 / N) - low) * (BANK+1) / (high - low);
                if (v < 0 || v >= BANK+1) { left[i] = -1; continue; }
                left[i] = (int)v;
                weight[i] = (float)(v - left[i]);
            }
            for (int k = 0; k < DIM; ++k) for (int j = 0; j < BANK; ++j) {
                dct[k*BANK+j] = (float)Math.cos(Math.PI * (k+1) * (j+.5) / BANK);
            }
        }

        float[] extract(short[] pcm, int start, int ticks) {
            int count = ticks / 2;
            float[] f = new float[count * DIM];
            Arrays.fill(mean, 0);
            for (int t = 0; t < count; ++t) {
                Arrays.fill(real, 0);
                Arrays.fill(imag, 0);
                int off = (start + t * STEP * 2) % pcm.length;
                int last = pcm[(off + pcm.length - 1) % pcm.length];
                for (int s = 0; s < WIN; ++s) {
                    int v = pcm[off++];
                    if (off == pcm.length) off = 0;
                    real[reverse[s]] = (v - .97f * last) * window[s];
                    last = v;
                }
                for (int h = 1; h < N; h <<= 1) {
                    int inc = N / (h * 2);
                    for (int base = 0; base < N; base += h*2) {
                        for (int k = 0, j = base; j < base+h; ++j, k+=inc) {
                            int b = j+h;
                            float r = wr[k] * real[b] - wi[k] * imag[b];
                            float i = wr[k] * imag[b] + wi[k] * real[b];
                            real[b] = real[j] - r;
                            imag[b] = imag[j] - i;
                            real[j] += r;
                            imag[j] += i;
                        }
                    }
                }
                Arrays.fill(mel, 0);
                for (int j = 0; j <= N/2; ++j) {
                    int m = left[j];
                    if (m < 0) continue;
                    float energy = real[j]*real[j] + imag[j]*imag[j];
                    mel[m] += (1-weight[j]) * energy;
                    mel[m+1] += weight[j] * energy;
                }
                float max = 1;
                for (int j = 1; j <= BANK; ++j) max = Math.max(max, mel[j]);
                for (int j = 1; j <= BANK; ++j) mel[j] = (float)Math.log(mel[j] + max*1e-5f);
                for (int k = 0; k < DIM; ++k) {
                    float v = 0;
                    for (int j = 0; j < BANK; ++j) v += dct[k*BANK+j] * mel[j+1];
                    mean[k] += v;
                    f[t*DIM+k] = v;
                }
            }
            // Suppress the stationary speaker and room response, then normalize gain.
            double energy = 0;
            for (int k = 0; k < DIM; ++k) {
                float mu = mean[k] / count;
                for (int i = k; i < f.length; i += DIM) {
                    float v = f[i] -= mu;
                    energy += v*v;
                }
            }
            float scale = (float)Math.sqrt(count / (energy + 1e-8));
            for (int i = 0; i < f.length; ++i) f[i] *= scale;
            return f;
        }
    }
}
