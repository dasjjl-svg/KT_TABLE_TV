import org.ct1105.voice.tv.VoicePolicy;
import java.util.Arrays;
import java.util.zip.CRC32;

public final class VoicePolicyTest {
    private static int checks;

    private static void check(boolean cond, String msg) {
        checks++;
        if (!cond) throw new AssertionError(msg);
    }

    private static void expectInvalid(String url, boolean allowLan) {
        checks++;
        try {
            VoicePolicy.validateEndpoint(url, allowLan);
            throw new AssertionError("Expected rejection for: " + url);
        } catch (IllegalArgumentException expected) {
            // pass
        }
    }

    private static void testKtNotifications() {
        check(VoicePolicy.isKtBleRemoteName("GBOX BT RCU"), "GBOX BT RCU name");
        check(VoicePolicy.isKtBleRemoteName(" kt-gbox-oh "), "KT-GBOX-OH name");
        for (String name : new String[]{null, "", "USB Audio Device", "RCU", "GBOX",
                "KT-speaker", "GIGAGENIE", "KT-GBOX-OH headphones", "another GBOX BT RCU"}) {
            check(!VoicePolicy.isKtBleRemoteName(name), "unrelated BLE device rejected");
        }
        VoicePolicy.ImaAdpcmState state = new VoicePolicy.ImaAdpcmState();
        byte[] start = {1};
        byte[] stop = {0};
        byte[] fragment = new byte[20];
        fragment[0] = 9;
        byte[] out = new byte[388];
        Arrays.fill(out, (byte) 0x5a);
        check(VoicePolicy.decodeKtBleVoicePacket(fragment, state, out, 2)
                == VoicePolicy.KT_PACKET_IGNORED, "no audio before FFF4 start");
        for (byte internal : new byte[]{4, 2}) {
            check(VoicePolicy.decodeKtBleVoicePacket(new byte[]{internal}, state, out, 2)
                    == VoicePolicy.KT_PACKET_INVALID, "internal control is not a notification");
        }
        check(VoicePolicy.decodeKtBleVoicePacket(start, state, out, 2)
                == VoicePolicy.KT_PACKET_START, "FFF4 start");
        CRC32 crc = new CRC32();
        // Reference generated with the stock CT1105-SB /system/bin/inno_rcu
        // (SHA-256 a3222ef68fd379c0...) decoder at 0x3740, mode 1. Feed
        // bytes 1..99 of each deterministic test frame and compare all 192
        // samples, including high-index signed delta overflow and clipping.
        for (int i = 0; i <= 88; i++) {
            byte[] frame = new byte[100];
            frame[0] = (byte) (((i + 1) << 3) | 1);
            frame[1] = (byte) (i * 3001);
            frame[2] = (byte) ((i * 3001) >> 8);
            frame[3] = (byte) i;
            for (int j = 0; j < 96; j++) frame[4 + j] = (byte) (j * 29 + 71 + i * 41);
            byte[] before = out.clone();
            for (int pos = 0; pos < 100; pos += 20) {
                int result = VoicePolicy.decodeKtBleVoicePacket(
                        Arrays.copyOfRange(frame, pos, pos + 20), state, out, 2);
                if (pos < 80) {
                    check(result == VoicePolicy.KT_PACKET_IGNORED && Arrays.equals(before, out),
                            "partial frame never produces PCM");
                } else {
                    check(result == 384, "five fragments produce one frame, including sequence rollover");
                }
            }
            check(out[0] == 0x5a && out[1] == 0x5a && out[386] == 0x5a && out[387] == 0x5a,
                    "honor PCM output bounds");
            crc.update(out, 2, 384);
        }
        check(crc.getValue() == 0xffca91d7L, "stock PCM across all 89 initial indices");
        check(VoicePolicy.decodeKtBleVoicePacket(stop, state, out, 2)
                == VoicePolicy.KT_PACKET_END, "FFF4 end");
        byte[] saved = out.clone();
        byte[] invalidIndex = fragment.clone();
        invalidIndex[3] = 89;
        byte[] invalidSync = fragment.clone();
        invalidSync[1] = 1;
        for (byte[] bad : new byte[][]{null, new byte[0], new byte[6], new byte[19], new byte[21],
                new byte[20], invalidIndex, invalidSync}) {
            VoicePolicy.decodeKtBleVoicePacket(start, state, out, 2);
            check(VoicePolicy.decodeKtBleVoicePacket(bad, state, out, 2)
                    == VoicePolicy.KT_PACKET_INVALID, "invalid length, header, sync or index");
            check(VoicePolicy.decodeKtBleVoicePacket(fragment, state, out, 2)
                    == VoicePolicy.KT_PACKET_IGNORED, "a fresh start is required after corruption");
        }
        VoicePolicy.decodeKtBleVoicePacket(start, state, out, 2);
        VoicePolicy.decodeKtBleVoicePacket(fragment, state, out, 2);
        check(VoicePolicy.decodeKtBleVoicePacket(stop, state, out, 2)
                == VoicePolicy.KT_PACKET_END, "truncated final frame discarded without padding");
        for (int offset : new int[]{-1, 5, Integer.MAX_VALUE}) {
            VoicePolicy.decodeKtBleVoicePacket(start, state, out, 2);
            for (int n = 0; n < 4; n++) VoicePolicy.decodeKtBleVoicePacket(fragment, state, out, offset);
            check(VoicePolicy.decodeKtBleVoicePacket(fragment, state, out, offset)
                    == VoicePolicy.KT_PACKET_INVALID, "invalid offset never truncates PCM");
        }
        check(Arrays.equals(saved, out), "malformed notifications never write PCM");
        VoicePolicy.decodeKtBleVoicePacket(start, state, out, 2);
        for (int n = 0; n < 5; n++) VoicePolicy.decodeKtBleVoicePacket(fragment, state, out, 2);
        check(VoicePolicy.decodeKtBleVoicePacket(fragment, state, out, 2)
                == VoicePolicy.KT_PACKET_INVALID, "duplicate frame rejected");
    }

    public static void main(String[] args) {
        check("ko".equals(VoicePolicy.normalizeLanguage(null)), "default ko");
        check("ko".equals(VoicePolicy.normalizeLanguage("")), "empty ko");
        check("ko".equals(VoicePolicy.normalizeLanguage("ko-KR")), "ko-KR");
        check("ko".equals(VoicePolicy.normalizeLanguage("ko_KR")), "ko_KR");
        check("en".equals(VoicePolicy.normalizeLanguage("en-US")), "en-US");
        check(VoicePolicy.normalizeLanguage("fr-FR") == null, "unsupported fr-FR");

        check(VoicePolicy.DEFAULT_LOCAL_ENDPOINT.equals(
                VoicePolicy.validateEndpoint("", false).toString()), "default loopback endpoint");
        check("http://127.0.0.1:18765/v1/transcribe".equals(
                VoicePolicy.validateEndpoint("http://127.0.0.1:18765", false).toString()), "loopback http allowed");
        check("http://localhost:18765/v1/transcribe".equals(
                VoicePolicy.validateEndpoint("http://localhost:18765/", false).toString()), "localhost http allowed");
        check("http://192.168.1.10:8443/v1/transcribe".equals(
                VoicePolicy.validateEndpoint("http://192.168.1.10:8443", true).toString()), "lan http opt-in");
        check("https://speech.example.com/v1/transcribe".equals(
                VoicePolicy.validateEndpoint("speech.example.com", false).toString()), "https public host");

        expectInvalid("http://192.168.1.10:8443", false);
        expectInvalid("http://8.8.8.8:8080", true);
        expectInvalid("javascript:alert(1)", true);
        expectInvalid("https://user:pass@example.com/v1/transcribe", false);
        expectInvalid("https://example.com/other-path", false);

        check("http://127.0.0.1:18765/v1/prewarm".equals(String.valueOf(VoicePolicy.prewarmEndpoint(
                VoicePolicy.validateEndpoint("", false)))), "prewarm on default loopback daemon");
        check("http://localhost:18765/v1/prewarm".equals(String.valueOf(VoicePolicy.prewarmEndpoint(
                VoicePolicy.validateEndpoint("http://localhost:18765/", false)))), "prewarm on localhost daemon");
        check(VoicePolicy.prewarmEndpoint(VoicePolicy.validateEndpoint("http://192.168.1.10:8443", true)) == null,
                "no prewarm for LAN server");
        check(VoicePolicy.prewarmEndpoint(VoicePolicy.validateEndpoint("speech.example.com", false)) == null,
                "no prewarm for remote https server");
        check(VoicePolicy.prewarmEndpoint(null) == null, "no prewarm without endpoint");

        check(VoicePolicy.validOptionalToken(""), "empty optional token");
        check(VoicePolicy.validOptionalToken("abcdefghijklmnopqrstuvwxyz012345"), "32-char token");
        check(!VoicePolicy.validOptionalToken("short-token"), "short token rejected");

        byte[] pcm = new byte[3200];
        pcm[0] = (byte) 0x00;
        pcm[1] = (byte) 0x10; // 4096 amplitude
        byte[] wav = VoicePolicy.encodeWav16kMono(pcm, pcm.length);
        check(wav.length == 44 + 3200, "WAV length");
        check(wav[0] == 'R' && wav[1] == 'I' && wav[2] == 'F' && wav[3] == 'F', "RIFF magic");
        check(VoicePolicy.computeRms(pcm, 0, pcm.length) > 10.0, "non-zero RMS");

        check("".equals(VoicePolicy.extractWakeCommand("지니야")), "wake word only");
        check("".equals(VoicePolicy.extractWakeCommand("  지니야! ")), "wake word with punctuation");
        check("유튜브 틀어줘".equals(VoicePolicy.extractWakeCommand("지니야, 유튜브 틀어줘.")), "wake + youtube");
        check("넷플릭스".equals(VoicePolicy.extractWakeCommand("기가지니 넷플릭스!")), "gigagenie + netflix");
        check(VoicePolicy.extractWakeCommand("오늘 날씨 어때") == null, "non-wake rejected");

        /* Strict Remote Mic -> Built-in Mic policy (never external USB mic) */
        check(VoicePolicy.selectPreferredInputDeviceType(new int[]{
                VoicePolicy.AUDIO_TYPE_USB_DEVICE, VoicePolicy.AUDIO_TYPE_USB_HEADSET
        }) == -1, "external USB mics rejected when no internal/remote mic");
        check(VoicePolicy.selectPreferredInputDeviceType(new int[]{
                VoicePolicy.AUDIO_TYPE_USB_DEVICE, VoicePolicy.AUDIO_TYPE_BUILTIN_MIC
        }) == VoicePolicy.AUDIO_TYPE_BUILTIN_MIC, "built-in mic chosen over external USB mic");
        check(VoicePolicy.selectPreferredInputDeviceType(new int[]{
                VoicePolicy.AUDIO_TYPE_BUILTIN_MIC, VoicePolicy.AUDIO_TYPE_BLUETOOTH_SCO
        }) == VoicePolicy.AUDIO_TYPE_BLUETOOTH_SCO, "remote BT SCO mic prioritized over built-in mic");
        check(VoicePolicy.selectPreferredInputDeviceType(new int[]{
                VoicePolicy.AUDIO_TYPE_BUILTIN_MIC,
                VoicePolicy.AUDIO_TYPE_BLUETOOTH_SCO,
                VoicePolicy.AUDIO_TYPE_BLE_HEADSET
        }) == VoicePolicy.AUDIO_TYPE_BLE_HEADSET, "remote BLE headset prioritized first");

        testKtNotifications();

        check(VoicePolicy.adaptiveSpeechThreshold(10.0) >= 85.0
                && VoicePolicy.adaptiveSpeechThreshold(10.0) < 120.0, "far-field quiet room threshold");
        check(VoicePolicy.adaptiveRawFarFieldThreshold(5.8) >= 18.0
                && VoicePolicy.adaptiveRawFarFieldThreshold(5.8) < 30.0, "CX20921 raw quiet room threshold");

        byte[] quietSpeech = new byte[]{
                (byte) 0xf4, 0x01, // 500
                (byte) 0x0c, (byte) 0xfe, // -500
                (byte) 0xee, 0x02, // 750
                0x00, 0x00
        };
        int normPeak = VoicePolicy.normalizePcmPeakInPlace(quietSpeech, quietSpeech.length);
        check(normPeak >= 15000 && normPeak <= 25000, "far-field AGC peak normalization");

        check("".equals(VoicePolicy.sanitizeTranscript("[뚜껑]")), "Whisper bracket hallucination stripped");
        check("".equals(VoicePolicy.sanitizeTranscript(" (음악) [박수] ♪ ")), "Whisper noise tags stripped");
        check("지니야 유튜브 틀어줘".equals(VoicePolicy.sanitizeTranscript("[소음] 지니야 유튜브 틀어줘 (박수)")),
                "Spoken words preserved while tags stripped");
        check("지니야 유튜브 틀어줘".equals(VoicePolicy.sanitizeTranscript("♪ 지니야 유튜브 틀어줘")),
                "Speech after an unpaired leading note preserved");
        check("지니야 유튜브 틀어줘".equals(VoicePolicy.sanitizeTranscript("지니야 ♪ 유튜브 틀어줘")),
                "Speech after an unpaired inner note preserved");
        check("지니야 유튜브 틀어줘".equals(VoicePolicy.sanitizeTranscript("지니야 유튜브 틀어줘 ♪")),
                "Trailing note stripped");
        check("지니야 유튜브 틀어줘".equals(VoicePolicy.sanitizeTranscript("♪ 음악 ♪ 지니야 유튜브 틀어줘")),
                "Paired note span stripped, speech after it preserved");
        check("".equals(VoicePolicy.sanitizeTranscript("♪ 음악 ♪")), "Paired note span alone is not speech");
        check("".equals(VoicePolicy.sanitizeTranscript("♪♪♪")), "Odd run of notes is not speech");
        check("지니야 불 켜줘".equals(VoicePolicy.sanitizeTranscript("♫ 음악 ♫ 지니야 불 켜줘 \uD83C\uDFB5")),
                "Other musical note symbols handled like ♪");
        check("유튜브 틀어줘".equals(VoicePolicy.extractWakeCommand(
                VoicePolicy.sanitizeTranscript("♪ 지니야 유튜브 틀어줘"))), "Wake command survives a leading note");

        System.out.println("Voice policy: " + checks + " checks passed");
    }
}
