import org.ct1105.voice.tv.VoicePolicy;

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

        /* KT GiGA Genie BLE Remote name & IMA-ADPCM packet decoding */
        check(VoicePolicy.isKtBleRemoteName("GBOX BT RCU"), "GBOX BT RCU name");
        check(VoicePolicy.isKtBleRemoteName("KT-GBOX-OH"), "KT-GBOX-OH name");
        check(!VoicePolicy.isKtBleRemoteName("USB Audio Device"), "non-KT USB name rejected");

        VoicePolicy.ImaAdpcmState adpcm = new VoicePolicy.ImaAdpcmState();
        byte[] decoded = new byte[64];
        check(VoicePolicy.decodeKtBleVoicePacket(new byte[]{0x04}, adpcm, decoded, 0)
                == VoicePolicy.KT_PACKET_START, "KT BLE start packet");
        byte[] dataPkt = new byte[]{
                0x01,
                (byte) 0xe8, 0x03, // valpred = 1000
                0x14,              // index = 20 (step = 50)
                0x47,              // low nibble = 7 (+), high nibble = 4 (+)
                (byte) 0xcf        // low nibble = 15 (-), high nibble = 12 (-)
        };
        int nBytes = VoicePolicy.decodeKtBleVoicePacket(dataPkt, adpcm, decoded, 0);
        check(nBytes == 8, "2 ADPCM bytes -> 4 S16_LE samples (8 bytes)");
        check(VoicePolicy.computeRms(decoded, 0, nBytes) > 900.0, "decoded KT BLE voice RMS > 900");
        check(VoicePolicy.decodeKtBleVoicePacket(new byte[]{0x02}, adpcm, decoded, 0)
                == VoicePolicy.KT_PACKET_END, "KT BLE stop packet");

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
