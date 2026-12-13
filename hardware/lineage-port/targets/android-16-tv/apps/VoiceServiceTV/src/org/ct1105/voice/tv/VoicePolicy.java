package org.ct1105.voice.tv;

import java.net.URI;
import java.net.URISyntaxException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

public final class VoicePolicy {
    public static final int SAMPLE_RATE = 16000;
    public static final int MAX_SECONDS = 10;
    public static final int MIN_PCM_BYTES = 3200; // 100 ms
    public static final int MAX_PCM_BYTES = SAMPLE_RATE * 2 * MAX_SECONDS;
    public static final String DEFAULT_LOCAL_ENDPOINT = "http://127.0.0.1:18765/v1/transcribe";
    public static final String EXTRA_WAKE_STANDBY = "org.ct1105.voice.WAKE_STANDBY";

    /* ct1105_whisperd runs requests with this header value at nice 19 (wake-standby checks only) */
    public static final String PRIORITY_HEADER = "X-CT1105-Priority";
    public static final String PRIORITY_LOW = "low";

    /* Android AudioDeviceInfo constants (mirrored here for pure-JVM unit tests) */
    public static final int AUDIO_TYPE_BLUETOOTH_SCO = 7;
    public static final int AUDIO_TYPE_USB_DEVICE = 11;
    public static final int AUDIO_TYPE_BUILTIN_MIC = 15;
    public static final int AUDIO_TYPE_USB_HEADSET = 22;
    public static final int AUDIO_TYPE_BLE_HEADSET = 26;

    /* KT GiGA Genie BLE Remote (GBOX BT RCU / KT-GBOX-OH) GATT Voice UUIDs */
    public static final String UUID_KT_VOICE_SERVICE = "0000fff0-0000-1000-8000-00805f9b34fb";
    public static final String UUID_KT_VOICE_START = "0000fff1-0000-1000-8000-00805f9b34fb";
    public static final String UUID_KT_VOICE_RECV = "0000fff4-0000-1000-8000-00805f9b34fb";
    public static final String UUID_CLIENT_CHAR_CFG = "00002902-0000-1000-8000-00805f9b34fb";

    public static final int KT_PACKET_START = 0;
    public static final int KT_PACKET_IGNORED = -1;
    public static final int KT_PACKET_END = -2;

    private static final int[] IMA_INDEX_TABLE = {
        -1, -1, -1, -1, 2, 4, 6, 8,
        -1, -1, -1, -1, 2, 4, 6, 8
    };

    private static final int[] IMA_STEP_TABLE = {
        7, 8, 9, 10, 11, 12, 13, 14, 16, 17,
        19, 21, 23, 25, 28, 31, 34, 37, 41, 45,
        50, 55, 60, 66, 73, 80, 88, 97, 107, 118,
        130, 143, 157, 173, 190, 209, 230, 253, 279, 307,
        337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
        876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066,
        2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358,
        5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899,
        15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767
    };

    public static final class ImaAdpcmState {
        public int valpred;
        public int index;

        public void reset() {
            valpred = 0;
            index = 0;
        }
    }

    private VoicePolicy() {}

    public static String normalizeLanguage(String requested) {
        if (requested == null || requested.trim().isEmpty()) return "ko";
        String tag = requested.trim().replace('_', '-').toLowerCase(Locale.ROOT);
        if (tag.equals("ko") || tag.startsWith("ko-")) return "ko";
        if (tag.equals("en") || tag.startsWith("en-")) return "en";
        return null;
    }

    public static boolean isLoopbackHost(String host) {
        if (host == null) return false;
        return host.equalsIgnoreCase("localhost") || host.equals("127.0.0.1");
    }

    public static boolean isPrivateLanIpv4(String host) {
        if (host == null) return false;
        String[] parts = host.split("\\.", -1);
        if (parts.length != 4) return false;
        int[] n = new int[4];
        for (int i = 0; i < 4; i++) {
            if (!parts[i].matches("0|[1-9][0-9]{0,2}")) return false;
            n[i] = Integer.parseInt(parts[i]);
            if (n[i] > 255) return false;
        }
        return n[0] == 10 || n[0] == 127
                || (n[0] == 172 && n[1] >= 16 && n[1] <= 31)
                || (n[0] == 192 && n[1] == 168);
    }

    public static URI validateEndpoint(String input, boolean allowLanHttp) {
        if (input == null || input.trim().isEmpty()) {
            return URI.create(DEFAULT_LOCAL_ENDPOINT);
        }
        String value = input.trim();
        if (value.length() > 2048 || value.indexOf('\\') >= 0) {
            throw new IllegalArgumentException("서버 주소를 확인해 주세요.");
        }
        for (int i = 0; i < value.length(); i++) {
            if (Character.isWhitespace(value.charAt(i)) || Character.isISOControl(value.charAt(i))) {
                throw new IllegalArgumentException("주소에 공백이나 제어문자를 넣을 수 없어요.");
            }
        }
        if (!value.matches("^[A-Za-z][A-Za-z0-9+.-]*:.*")) value = "https://" + value;
        try {
            URI uri = new URI(value);
            String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
            String host = uri.getHost();
            if ((!scheme.equals("https") && !scheme.equals("http")) || host == null || host.isEmpty()
                    || uri.getRawUserInfo() != null || uri.getRawQuery() != null || uri.getRawFragment() != null
                    || uri.getPort() == 0 || uri.getPort() > 65535
                    || (uri.getRawAuthority() != null && uri.getRawAuthority().endsWith(":"))) {
                throw new IllegalArgumentException("HTTP(S) 서버 주소만 사용할 수 있어요.");
            }
            if (scheme.equals("http") && !isLoopbackHost(host) && (!allowLanHttp || !isPrivateLanIpv4(host))) {
                throw new IllegalArgumentException("암호화되지 않은 HTTP는 기기 내부(127.0.0.1) 또는 허용한 로컬 IPv4에서만 사용할 수 있어요.");
            }
            String path = uri.getRawPath();
            if (!(path == null || path.isEmpty() || path.equals("/") || path.equals("/v1/transcribe"))) {
                throw new IllegalArgumentException("서버 기본 주소 또는 /v1/transcribe 경로만 지원해요.");
            }
            return new URI(scheme, null, host.toLowerCase(Locale.ROOT), uri.getPort(), "/v1/transcribe", null, null);
        } catch (URISyntaxException error) {
            throw new IllegalArgumentException("서버 주소 형식이 올바르지 않아요.");
        }
    }

    /**
     * Returns the ct1105_whisperd prewarm URI for a validated transcribe endpoint, or {@code null}
     * unless the endpoint is the plain-HTTP on-device loopback daemon (remote servers have no
     * prewarm route, so nothing extra is ever sent to them).
     */
    public static URI prewarmEndpoint(URI transcribeEndpoint) {
        if (transcribeEndpoint == null || !"http".equals(transcribeEndpoint.getScheme())
                || !isLoopbackHost(transcribeEndpoint.getHost())) {
            return null;
        }
        try {
            return new URI("http", null, transcribeEndpoint.getHost(), transcribeEndpoint.getPort(),
                    "/v1/prewarm", null, null);
        } catch (URISyntaxException error) {
            return null;
        }
    }

    public static boolean validOptionalToken(String token) {
        return token == null || token.isEmpty() || token.matches("[A-Za-z0-9_-]{32,256}");
    }

    public static byte[] encodeWav16kMono(byte[] pcm, int count) {
        if (pcm == null || count < MIN_PCM_BYTES || count > pcm.length || count > MAX_PCM_BYTES || count % 2 != 0) {
            throw new IllegalArgumentException("Expected 100 ms..10 s of 16 kHz mono PCM16 audio");
        }
        ByteBuffer b = ByteBuffer.allocate(count + 44).order(ByteOrder.LITTLE_ENDIAN);
        b.put("RIFF".getBytes(StandardCharsets.US_ASCII)).putInt(count + 36);
        b.put("WAVEfmt ".getBytes(StandardCharsets.US_ASCII)).putInt(16).putShort((short) 1).putShort((short) 1);
        b.putInt(SAMPLE_RATE).putInt(SAMPLE_RATE * 2).putShort((short) 2).putShort((short) 16);
        b.put("data".getBytes(StandardCharsets.US_ASCII)).putInt(count).put(pcm, 0, count);
        return b.array();
    }

    public static double computeRms(byte[] pcm, int offset, int byteCount) {
        if (pcm == null || offset < 0 || byteCount < 2 || offset + byteCount > pcm.length) return 0.0;
        int samples = byteCount / 2;
        double sumSq = 0.0;
        for (int i = 0; i < samples; i++) {
            int idx = offset + i * 2;
            short s = (short) ((pcm[idx] & 0xff) | (pcm[idx + 1] << 8));
            sumSq += (double) s * (double) s;
        }
        return Math.sqrt(sumSq / samples);
    }

    public static float rmsToDb(double rms) {
        if (rms <= 1.0) return -2.0f;
        return (float) Math.min(12.0, Math.max(-2.0, 10.0 * Math.log10(rms / 200.0)));
    }

    public static double adaptiveSpeechThreshold(double noiseFloorRms) {
        double clamped = Math.max(0.0, Math.min(300.0, noiseFloorRms));
        return Math.max(85.0, Math.min(420.0, clamped * 2.2 + 55.0));
    }

    /**
     * Sensitive far-field speech onset threshold tuned for CT1105-SB's on-board CX20921 DSP,
     * where quiescent room noise is ~5..50 RMS and 2m..3m speech can begin at ~25..150 RMS.
     */
    public static double adaptiveRawFarFieldThreshold(double noiseFloorRms) {
        double clamped = Math.max(0.0, Math.min(300.0, noiseFloorRms));
        return Math.max(18.0, Math.min(420.0, clamped * 2.4 + 10.0));
    }

    /**
     * Normalizes captured far-field S16_LE PCM peak amplitude in-place up to ~-4.3 dBFS (20000),
     * capped at 32x (+30 dB) gain so Whisper receives clear speech without amplifying silence.
     */
    public static int normalizePcmPeakInPlace(byte[] pcm, int byteCount) {
        if (pcm == null || byteCount < 2 || byteCount > pcm.length) return 0;
        int samples = byteCount / 2;
        int maxAbs = 0;
        for (int i = 0; i < samples; i++) {
            int idx = i * 2;
            short s = (short) ((pcm[idx] & 0xff) | (pcm[idx + 1] << 8));
            int a = s < 0 ? -(int) s : (int) s;
            if (a > maxAbs) maxAbs = a;
        }
        if (maxAbs < 16 || maxAbs >= 18000) return maxAbs;
        int gainQ8 = Math.min(32 * 256, (20000 * 256) / maxAbs);
        if (gainQ8 <= 256) return maxAbs;
        int outMax = 0;
        for (int i = 0; i < samples; i++) {
            int idx = i * 2;
            short s = (short) ((pcm[idx] & 0xff) | (pcm[idx + 1] << 8));
            int scaled = ((int) s * gainQ8) >> 8;
            if (scaled > 32767) scaled = 32767;
            else if (scaled < -32768) scaled = -32768;
            pcm[idx] = (byte) (scaled & 0xff);
            pcm[idx + 1] = (byte) ((scaled >> 8) & 0xff);
            int a = scaled < 0 ? -scaled : scaled;
            if (a > outMax) outMax = a;
        }
        return outMax;
    }

    /**
     * Selects strictly between Remote Microphone (BLE Headset / BT SCO) and Built-in Far-Field
     * Microphone (CX20921 / AIAO RX0). External USB/wired microphones are intentionally ignored.
     */
    public static int selectPreferredInputDeviceType(int[] availableTypes) {
        if (availableTypes == null) return -1;
        boolean hasBtSco = false;
        boolean hasBuiltin = false;
        for (int t : availableTypes) {
            if (t == AUDIO_TYPE_BLE_HEADSET) return AUDIO_TYPE_BLE_HEADSET;
            if (t == AUDIO_TYPE_BLUETOOTH_SCO) hasBtSco = true;
            if (t == AUDIO_TYPE_BUILTIN_MIC) hasBuiltin = true;
        }
        if (hasBtSco) return AUDIO_TYPE_BLUETOOTH_SCO;
        if (hasBuiltin) return AUDIO_TYPE_BUILTIN_MIC;
        return -1;
    }

    public static boolean isKtBleRemoteName(String name) {
        if (name == null) return false;
        String upper = name.trim().toUpperCase(Locale.ROOT);
        return upper.contains("GBOX") || upper.contains("RCU")
                || upper.contains("GIGAGENIE") || upper.contains("KT-");
    }

    private static int decodeImaNibble(int nibble, ImaAdpcmState state) {
        int step = IMA_STEP_TABLE[state.index];
        int vpdiff = step >> 3;
        if ((nibble & 4) != 0) vpdiff += step;
        if ((nibble & 2) != 0) vpdiff += (step >> 1);
        if ((nibble & 1) != 0) vpdiff += (step >> 2);
        if ((nibble & 8) != 0) {
            state.valpred = Math.max(-32768, state.valpred - vpdiff);
        } else {
            state.valpred = Math.min(32767, state.valpred + vpdiff);
        }
        state.index = Math.max(0, Math.min(88, state.index + IMA_INDEX_TABLE[nibble & 0x0f]));
        return state.valpred;
    }

    /**
     * Decodes a KT GiGA Genie BLE Remote GATT voice notification packet (UUID 0xfff4)
     * into 16 kHz S16_LE mono PCM bytes.
     */
    public static int decodeKtBleVoicePacket(byte[] packet, ImaAdpcmState state,
                                             byte[] outPcm16Le, int outOffset) {
        if (packet == null || packet.length == 0 || state == null) return KT_PACKET_IGNORED;
        int type = packet[0] & 0x07;
        if (type == 4) {
            state.reset();
            return KT_PACKET_START;
        }
        if (type == 2) {
            return KT_PACKET_END;
        }
        if (type != 1 || packet.length < 5 || outPcm16Le == null || outOffset < 0) {
            return KT_PACKET_IGNORED;
        }
        int adpcmBytes = packet.length - 4;
        int pcmBytes = adpcmBytes * 4;
        if (outOffset + pcmBytes > outPcm16Le.length) {
            adpcmBytes = (outPcm16Le.length - outOffset) / 4;
            pcmBytes = adpcmBytes * 4;
        }
        if (adpcmBytes <= 0) return 0;

        state.valpred = (short) ((packet[1] & 0xff) | (packet[2] << 8));
        state.index = Math.max(0, Math.min(88, packet[3] & 0xff));

        int pos = outOffset;
        for (int i = 0; i < adpcmBytes; i++) {
            int b = packet[4 + i] & 0xff;
            int s0 = decodeImaNibble(b & 0x0f, state);
            outPcm16Le[pos++] = (byte) (s0 & 0xff);
            outPcm16Le[pos++] = (byte) ((s0 >> 8) & 0xff);
            int s1 = decodeImaNibble((b >>> 4) & 0x0f, state);
            outPcm16Le[pos++] = (byte) (s1 & 0xff);
            outPcm16Le[pos++] = (byte) ((s1 >> 8) & 0xff);
        }
        return pcmBytes;
    }

    private static final String[] WAKE_PREFIXES = {
        "기가지니야", "기가 지니야", "기가지니", "기가 지니",
        "헤이지니", "헤이 지니", "지니야", "지니 야", "지니아",
        "진이야", "진이 야", "진이아", "진희야", "진희 야", "지내야", "친이야", "지니요",
        "hey genie", "genie"
    };

    /**
     * Checks whether {@code transcript} starts with the "지니야" wake word.
     * Returns {@code null} if no wake word prefix is present, {@code ""} if only the wake word
     * was spoken, or the trimmed command string following the wake word.
     */
    public static String extractWakeCommand(String transcript) {
        if (transcript == null) return null;
        String cleaned = transcript.trim().replaceAll("^[\\s,.:;!?~\"'·]+", "");
        if (cleaned.isEmpty()) return null;
        String lower = cleaned.toLowerCase(Locale.ROOT);
        for (String wake : WAKE_PREFIXES) {
            if (lower.startsWith(wake)) {
                String rest = cleaned.substring(wake.length())
                        .replaceAll("^[\\s,.:;!?~\"'·]+", "")
                        .replaceAll("[\\s.!?~\"']+$", "")
                        .trim();
                return rest;
            }
        }
        return null;
    }

    /* ♩ ♪ ♫ ♬ and the two musical-note emoji that Whisper emits for music or singing. */
    private static final String NOTE_SYMBOLS = "\\u2669-\\u266C\\x{1F3B5}\\x{1F3B6}";
    private static final String NOTE_SYMBOL = "[" + NOTE_SYMBOLS + "]";

    /**
     * Strips Whisper non-speech bracketed/parenthesized/musical-note hallucinations
     * (e.g. "[뚜껑]", "[음악]", "(소음)", "♪ 음악 ♪", "♪") and returns "" when no spoken
     * alphanumeric or Hangul content remains. Text between two note symbols is treated as
     * music; a note symbol without a partner is dropped on its own, so the speech that
     * follows it survives ("♪ 지니야 유튜브 틀어줘" keeps the command).
     */
    public static String sanitizeTranscript(String raw) {
        if (raw == null) return "";
        String cleaned = raw
                .replaceAll("\\[[^\\]]*\\]", " ")
                .replaceAll("\\([^)]*\\)", " ")
                .replaceAll(NOTE_SYMBOL + "[^" + NOTE_SYMBOLS + "]*" + NOTE_SYMBOL, " ")
                .replaceAll(NOTE_SYMBOL, " ")
                .replaceAll("\\s+", " ")
                .trim();
        if (cleaned.isEmpty()) return "";
        boolean hasSpokenChar = false;
        for (int i = 0; i < cleaned.length(); i++) {
            if (Character.isLetterOrDigit(cleaned.charAt(i))) {
                hasSpokenChar = true;
                break;
            }
        }
        return hasSpokenChar ? cleaned : "";
    }
}
