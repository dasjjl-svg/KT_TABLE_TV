package org.ct1105.voice.tv;

import android.Manifest;
import android.content.Context;
import android.content.ContextParams;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.media.AudioDeviceInfo;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.RemoteException;
import android.os.SystemClock;
import android.speech.RecognitionService;
import android.speech.RecognitionSupport;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.SocketTimeoutException;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.JSONObject;

public final class VoiceRecognitionService extends RecognitionService {
    private static final long INITIAL_SILENCE_TIMEOUT_MS = 6500L;
    private static final long TRAILING_SILENCE_STOP_MS = 850L;
    private static final long MAX_UTTERANCE_MS = 8500L;
    private static final int PREROLL_CHUNKS = 12; // 12 * 50ms = 600ms pre-roll before VAD onset
    private static final int CHUNK_BYTES = 1600;  // 50ms @ 16 kHz S16_LE mono

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final ExecutorService prewarmWorker = Executors.newSingleThreadExecutor();
    private final AtomicBoolean prewarmPending = new AtomicBoolean();
    private KtBleRemoteVoiceClient bleRemoteClient;
    private volatile Session active;
    private volatile boolean destroyed;

    static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences("ct1105-voice-prefs", Context.MODE_PRIVATE);
    }

    private synchronized KtBleRemoteVoiceClient getBleRemoteClient() {
        if (bleRemoteClient == null) {
            bleRemoteClient = new KtBleRemoteVoiceClient(this);
        }
        return bleRemoteClient;
    }

    private static final class Session {
        final Callback callback;
        final String language;
        final URI endpoint;
        final String token;
        final boolean wakeStandby;
        final CountDownLatch workerDone = new CountDownLatch(1);
        long startedAt = SystemClock.elapsedRealtime();
        AudioRecord recorder;
        AudioManager audioManager;
        boolean scoStarted;
        boolean bleSessionActive;
        volatile HttpURLConnection conn;
        volatile boolean stopRequested;
        volatile boolean cancelled;
        volatile boolean finished;
        Runnable watchdog;

        Session(Callback callback, String language, URI endpoint, String token, boolean wakeStandby) {
            this.callback = callback;
            this.language = language;
            this.endpoint = endpoint;
            this.token = token;
            this.wakeStandby = wakeStandby;
        }

        synchronized boolean claimTerminal() {
            if (finished || cancelled) return false;
            finished = true;
            stopRequested = true;
            return true;
        }
    }

    private static final class Failure extends Exception {
        final int code;
        Failure(int code) { this.code = code; }
    }

    @Override
    public void onCheckRecognitionSupport(Intent recognizerIntent, SupportCallback supportCallback) {
        if (Build.VERSION.SDK_INT >= 33) {
            List<String> langs = Arrays.asList("ko-KR", "en-US");
            RecognitionSupport support = new RecognitionSupport.Builder()
                    .setInstalledOnDeviceLanguages(langs)
                    .setOnlineLanguages(langs)
                    .build();
            supportCallback.onSupportResult(support);
        } else {
            supportCallback.onError(SpeechRecognizer.ERROR_CANNOT_CHECK_SUPPORT);
        }
    }

    /**
     * Resolves strictly between Remote Bluetooth Microphone (BLE Headset / SCO) and CT1105-SB's
     * Built-in Far-Field Microphone (CX20921 / AIAO RX0). External USB/wired mics are ignored.
     */
    private AudioDeviceInfo resolveInternalOrRemoteMic(AudioManager am) {
        if (am == null) return null;
        AudioDeviceInfo[] inputs = am.getDevices(AudioManager.GET_DEVICES_INPUTS);
        if (inputs == null || inputs.length == 0) return null;

        int[] types = new int[inputs.length];
        for (int i = 0; i < inputs.length; i++) {
            types[i] = inputs[i].getType();
        }
        int chosenType = VoicePolicy.selectPreferredInputDeviceType(types);
        if (chosenType < 0) return null;
        for (AudioDeviceInfo dev : inputs) {
            if (dev.getType() == chosenType) {
                return dev;
            }
        }
        return null;
    }

    private void preemptExistingSession() {
        Session prev = active;
        if (prev == null) return;
        prev.cancelled = true;
        prev.stopRequested = true;
        closeInputs(prev);
        disconnect(prev);
        if (prev.watchdog != null) main.removeCallbacks(prev.watchdog);
        active = null;
        try {
            prev.workerDone.await(120L, TimeUnit.MILLISECONDS);
        } catch (InterruptedException ignored) {
            Thread.currentThread().interrupt();
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    protected void onStartListening(Intent intent, Callback listener) {
        if (destroyed) { sendError(listener, SpeechRecognizer.ERROR_CLIENT); return; }
        if (active != null) {
            preemptExistingSession();
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            sendError(listener, SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS); return;
        }
        String lang = VoicePolicy.normalizeLanguage(
                intent == null ? null : intent.getStringExtra(RecognizerIntent.EXTRA_LANGUAGE));
        if (lang == null) {
            sendError(listener, SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED); return;
        }
        boolean wakeStandby = intent != null && intent.getBooleanExtra(VoicePolicy.EXTRA_WAKE_STANDBY, false);

        SharedPreferences prefs = preferences(this);
        URI endpoint;
        String token;
        try {
            endpoint = VoicePolicy.validateEndpoint(
                    prefs.getString("endpoint", VoicePolicy.DEFAULT_LOCAL_ENDPOINT),
                    prefs.getBoolean("allow_lan_http", false));
            token = prefs.getString("token", "");
            if (!VoicePolicy.validOptionalToken(token)) {
                sendError(listener, SpeechRecognizer.ERROR_CLIENT); return;
            }
        } catch (IllegalArgumentException badEndpoint) {
            sendError(listener, SpeechRecognizer.ERROR_CLIENT); return;
        }

        final Session session = new Session(listener, lang, endpoint, token, wakeStandby);
        active = session;

        try {
            KtBleRemoteVoiceClient bleClient = getBleRemoteClient();
            session.bleSessionActive = bleClient.startSession();

            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            session.audioManager = am;
            AudioDeviceInfo preferredMic = resolveInternalOrRemoteMic(am);

            int minBuf = AudioRecord.getMinBufferSize(
                    VoicePolicy.SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
            if (minBuf <= 0 || minBuf > 65536) throw new IllegalStateException("Audio format unsupported");

            AudioRecord rec = null;
            if (preferredMic != null) {
                int source = (preferredMic.getType() == AudioDeviceInfo.TYPE_BLUETOOTH_SCO)
                        ? MediaRecorder.AudioSource.VOICE_COMMUNICATION
                        : MediaRecorder.AudioSource.VOICE_RECOGNITION;
                rec = buildAudioRecord(listener, source, Math.max(minBuf * 2, 16384));
                if (rec.getState() != AudioRecord.STATE_INITIALIZED) {
                    rec.release();
                    rec = buildAudioRecord(listener, MediaRecorder.AudioSource.MIC, Math.max(minBuf * 2, 16384));
                }
                if (rec.getState() == AudioRecord.STATE_INITIALIZED) {
                    rec.setPreferredDevice(preferredMic);
                    if (preferredMic.getType() == AudioDeviceInfo.TYPE_BLUETOOTH_SCO && am != null) {
                        try {
                            am.startBluetoothSco();
                            am.setBluetoothScoOn(true);
                            session.scoStarted = true;
                        } catch (RuntimeException ignored) {}
                    }
                    rec.startRecording();
                    if (rec.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) {
                        rec.release();
                        rec = null;
                    }
                } else {
                    rec.release();
                    rec = null;
                }
            }

            if (rec == null && !session.bleSessionActive) {
                throw new IllegalStateException("Neither remote mic nor built-in mic available");
            }
            session.recorder = rec;

            listener.readyForSpeech(new Bundle());
            if (!wakeStandby) {
                session.watchdog = () -> {
                    if (active == session && !destroyed && session.claimTerminal()) {
                        closeInputs(session);
                        disconnect(session);
                        sendError(listener, SpeechRecognizer.ERROR_NETWORK_TIMEOUT);
                        active = null;
                    }
                };
                main.postDelayed(session.watchdog, 60000L);
            }
            // Every session, manual ones included (the voice key from another app and RECOGNIZE_SPEECH
            // never open a standby session first): a model freed by whisperd's idle reaper then reloads
            // while the user is still speaking instead of after the utterance.
            requestPrewarm(endpoint);
            worker.execute(() -> runSessionLoop(session));
        } catch (SecurityException denied) {
            abortSession(session, SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS);
        } catch (RuntimeException | RemoteException audioError) {
            abortSession(session, SpeechRecognizer.ERROR_AUDIO);
        }
    }

    private AudioRecord buildAudioRecord(Callback listener, int source, int bufBytes) {
        AudioRecord.Builder builder = new AudioRecord.Builder()
                .setAudioSource(source)
                .setAudioFormat(new AudioFormat.Builder()
                        .setSampleRate(VoicePolicy.SAMPLE_RATE)
                        .setChannelMask(AudioFormat.CHANNEL_IN_MONO)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .build())
                .setBufferSizeInBytes(Math.max(bufBytes, 8192));
        if (Build.VERSION.SDK_INT >= 31) {
            Context attr = createContext(new ContextParams.Builder()
                    .setNextAttributionSource(listener.getCallingAttributionSource()).build());
            builder.setContext(attr);
        }
        return builder.build();
    }

    private void abortSession(Session session, int code) {
        session.cancelled = true;
        session.stopRequested = true;
        closeInputs(session);
        disconnect(session);
        if (session.watchdog != null) main.removeCallbacks(session.watchdog);
        if (active == session) active = null;
        session.workerDone.countDown();
        sendError(session.callback, code);
    }

    @Override
    protected void onStopListening(Callback listener) {
        Session s = active;
        if (s != null) {
            s.stopRequested = true;
            if (!s.wakeStandby) {
                closeInputs(s);
            }
        }
    }

    @Override
    protected void onCancel(Callback listener) {
        Session s = active;
        if (s != null) {
            s.cancelled = true;
            s.stopRequested = true;
            closeInputs(s);
            disconnect(s);
            if (s.watchdog != null) main.removeCallbacks(s.watchdog);
            if (active == s) active = null;
        }
    }

    @Override
    public void onDestroy() {
        destroyed = true;
        Session s = active;
        if (s != null) {
            s.cancelled = true;
            s.stopRequested = true;
            closeInputs(s);
            disconnect(s);
        }
        synchronized (this) {
            if (bleRemoteClient != null) {
                bleRemoteClient.close();
                bleRemoteClient = null;
            }
        }
        main.removeCallbacksAndMessages(null);
        worker.shutdownNow();
        prewarmWorker.shutdownNow();
        super.onDestroy();
    }

    @SuppressWarnings("deprecation")
    private void closeInputs(Session session) {
        synchronized (session) {
            if (session.bleSessionActive) {
                session.bleSessionActive = false;
                KtBleRemoteVoiceClient c = bleRemoteClient;
                if (c != null) c.stopSession();
            }
            if (session.recorder != null) {
                try { session.recorder.stop(); } catch (IllegalStateException ignored) {}
                session.recorder.release();
                session.recorder = null;
            }
            if (session.scoStarted && session.audioManager != null) {
                session.scoStarted = false;
                try {
                    session.audioManager.setBluetoothScoOn(false);
                    session.audioManager.stopBluetoothSco();
                } catch (RuntimeException ignored) {}
            }
        }
    }

    private static void disconnect(Session session) {
        HttpURLConnection c = session.conn;
        if (c != null) c.disconnect();
    }

    private void runSessionLoop(Session session) {
        byte[] pcm = new byte[VoicePolicy.MAX_PCM_BYTES];
        byte[][] preroll = new byte[PREROLL_CHUNKS][CHUNK_BYTES];
        int[] prerollLens = new int[PREROLL_CHUNKS];
        byte[] tmpChunk = new byte[CHUNK_BYTES];
        byte[] wav = null;

        try {
            KtBleRemoteVoiceClient bleClient = getBleRemoteClient();
            double noiseFloorRms = 12.0;
            int noiseFrames = 0;

            while (!session.cancelled && !session.finished) {
                int count = 0;
                int prerollHead = 0;
                int prerollCount = 0;
                int activeStreak = 0;
                boolean speechBegun = false;
                boolean lockedToBleGatt = false;
                session.startedAt = SystemClock.elapsedRealtime();
                long speechStartedAt = session.startedAt;
                long lastSpeechMs = session.startedAt;
                long lastRmsPostMs = 0L;

                while (!session.stopRequested && !session.cancelled && count < pcm.length) {
                    long now = SystemClock.elapsedRealtime();
                    if (!session.wakeStandby && !speechBegun && now - session.startedAt >= INITIAL_SILENCE_TIMEOUT_MS) {
                        break;
                    }
                    if (speechBegun && now - speechStartedAt >= MAX_UTTERANCE_MS) {
                        break;
                    }
                    if (speechBegun && now - lastSpeechMs >= TRAILING_SILENCE_STOP_MS) {
                        break;
                    }

                    int read = 0;
                    if (bleClient != null && bleClient.hasReceivedAudio()) {
                        if (!lockedToBleGatt) {
                            lockedToBleGatt = true;
                            count = 0;
                            prerollCount = 0;
                        }
                        read = bleClient.readPcm(tmpChunk, 0, CHUNK_BYTES);
                        if (read == 0 && bleClient.isRemoteUtteranceEnded()) {
                            break;
                        }
                    } else if (!lockedToBleGatt) {
                        synchronized (session) {
                            if (session.stopRequested || session.cancelled) break;
                            if (session.recorder != null) {
                                read = session.recorder.read(tmpChunk, 0, CHUNK_BYTES, AudioRecord.READ_NON_BLOCKING);
                            }
                        }
                    }

                    if (read < 0) throw new Failure(SpeechRecognizer.ERROR_AUDIO);
                    if (read == 0) {
                        Thread.sleep(15L);
                        continue;
                    }
                    read -= (read % 2);
                    if (read <= 0) continue;

                    double rms = VoicePolicy.computeRms(tmpChunk, 0, read);
                    now = SystemClock.elapsedRealtime();

                    double speechThreshold = VoicePolicy.adaptiveRawFarFieldThreshold(noiseFloorRms);

                    if (!session.wakeStandby && now - lastRmsPostMs >= 90L) {
                        lastRmsPostMs = now;
                        final float db = VoicePolicy.rmsToDb(rms * 8.0);
                        main.post(() -> {
                            if (active == session && !session.cancelled && !session.finished) {
                                try { session.callback.rmsChanged(db); } catch (RemoteException ignored) {}
                            }
                        });
                    }

                    boolean voiceActive = (rms >= speechThreshold) || (lockedToBleGatt && rms >= 35.0);
                    if (!speechBegun) {
                        if (noiseFrames < 6) {
                            noiseFloorRms = (noiseFrames == 0) ? rms : (noiseFloorRms * 0.7 + rms * 0.3);
                            noiseFrames++;
                        } else if (rms < noiseFloorRms * 1.6) {
                            noiseFloorRms = noiseFloorRms * 0.92 + rms * 0.08;
                        } else if (!voiceActive) {
                            noiseFloorRms = noiseFloorRms * 0.96 + rms * 0.04;
                        }
                    }
                    if (!speechBegun) {
                        System.arraycopy(tmpChunk, 0, preroll[prerollHead], 0, read);
                        prerollLens[prerollHead] = read;
                        prerollHead = (prerollHead + 1) % PREROLL_CHUNKS;
                        if (prerollCount < PREROLL_CHUNKS) prerollCount++;

                        if (voiceActive) {
                            activeStreak++;
                            if (activeStreak >= 2 || lockedToBleGatt) {
                                speechBegun = true;
                                speechStartedAt = now;
                                lastSpeechMs = now;
                                // Copy up to 600ms pre-roll so initial "지-" of "지니야" is preserved intact
                                int startIdx = (prerollHead - prerollCount + PREROLL_CHUNKS) % PREROLL_CHUNKS;
                                for (int k = 0; k < prerollCount; k++) {
                                    int slot = (startIdx + k) % PREROLL_CHUNKS;
                                    int plen = Math.min(prerollLens[slot], pcm.length - count);
                                    if (plen > 0) {
                                        System.arraycopy(preroll[slot], 0, pcm, count, plen);
                                        count += plen;
                                    }
                                }
                                if (!session.wakeStandby) {
                                    main.post(() -> {
                                        if (active == session && !session.cancelled && !session.finished) {
                                            try { session.callback.beginningOfSpeech(); } catch (RemoteException ignored) {}
                                        }
                                    });
                                } else {
                                    // A standby session can stay quiet past whisperd's 5-minute idle unload;
                                    // reload the model while the user is still speaking.
                                    requestPrewarm(session.endpoint);
                                }
                            }
                        } else {
                            activeStreak = 0;
                        }
                    } else {
                        int copyLen = Math.min(read, pcm.length - count);
                        if (copyLen > 0) {
                            System.arraycopy(tmpChunk, 0, pcm, count, copyLen);
                            count += copyLen;
                        }
                        if (voiceActive) {
                            lastSpeechMs = now;
                        }
                    }
                }

                if (session.cancelled || session.finished) return;

                count -= (count % 2);
                if (!speechBegun || count < VoicePolicy.MIN_PCM_BYTES) {
                    if (session.wakeStandby && !session.stopRequested) {
                        continue;
                    }
                    throw new Failure(SpeechRecognizer.ERROR_SPEECH_TIMEOUT);
                }

                if (!session.wakeStandby) {
                    closeInputs(session);
                    main.post(() -> {
                        if (active == session && !session.cancelled && !session.finished) {
                            try { session.callback.endOfSpeech(); } catch (RemoteException ignored) {}
                        }
                    });
                }

                VoicePolicy.normalizePcmPeakInPlace(pcm, count);
                wav = VoicePolicy.encodeWav16kMono(pcm, count);
                Arrays.fill(pcm, 0, count, (byte) 0);

                String transcript = "";
                try {
                    transcript = postTranscribe(session, wav);
                } catch (Failure f) {
                    if (session.wakeStandby && f.code == SpeechRecognizer.ERROR_NO_MATCH && !session.stopRequested) {
                        continue;
                    }
                    throw f;
                } finally {
                    if (wav != null) {
                        Arrays.fill(wav, (byte) 0);
                        wav = null;
                    }
                }

                if (session.wakeStandby) {
                    // In continuous standby mode, only return to HomePanelTV when "지니야" wake word is spoken!
                    if (VoicePolicy.extractWakeCommand(transcript) == null && !session.stopRequested) {
                        continue;
                    }
                }

                closeInputs(session);
                final String resultText = transcript;
                main.post(() -> complete(session, resultText, 0));
                return;
            }
        } catch (Failure f) {
            main.post(() -> complete(session, null, f.code));
        } catch (SocketTimeoutException timeout) {
            main.post(() -> complete(session, null, SpeechRecognizer.ERROR_NETWORK_TIMEOUT));
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            main.post(() -> complete(session, null, SpeechRecognizer.ERROR_CLIENT));
        } catch (Exception netErr) {
            main.post(() -> complete(session, null, SpeechRecognizer.ERROR_NETWORK));
        } finally {
            closeInputs(session);
            disconnect(session);
            session.conn = null;
            Arrays.fill(pcm, (byte) 0);
            if (wav != null) Arrays.fill(wav, (byte) 0);
            session.workerDone.countDown();
            main.post(() -> {
                if (session.watchdog != null) main.removeCallbacks(session.watchdog);
                if (active == session) active = null;
            });
        }
    }

    private String postTranscribe(Session session, byte[] wav) throws Exception {
        if (session.cancelled || session.finished) throw new Failure(SpeechRecognizer.ERROR_CLIENT);
        HttpURLConnection conn = (HttpURLConnection) session.endpoint.toURL().openConnection();
        session.conn = conn;
        conn.setInstanceFollowRedirects(false);
        conn.setConnectTimeout(4000);
        conn.setReadTimeout(45000);
        conn.setRequestMethod("POST");
        conn.setDoOutput(true);
        conn.setRequestProperty("Content-Type", "audio/wav");
        conn.setRequestProperty("Accept", "application/json");
        conn.setRequestProperty("X-Language", session.language);
        if (session.wakeStandby) {
            // Speculative "지니야" checks are mostly discarded: let whisperd run them at low CPU priority.
            conn.setRequestProperty(VoicePolicy.PRIORITY_HEADER, VoicePolicy.PRIORITY_LOW);
        }
        if (session.token != null && !session.token.isEmpty()) {
            conn.setRequestProperty("Authorization", "Bearer " + session.token);
        }
        conn.setFixedLengthStreamingMode(wav.length);
        try (OutputStream out = conn.getOutputStream()) {
            int offset = 0;
            while (offset < wav.length) {
                if (session.cancelled || session.finished) throw new Failure(SpeechRecognizer.ERROR_CLIENT);
                int step = Math.min(8192, wav.length - offset);
                out.write(wav, offset, step);
                offset += step;
            }
            out.flush();
        }
        if (conn.getResponseCode() != 200) throw new Failure(SpeechRecognizer.ERROR_SERVER);
        ByteArrayOutputStream resp = new ByteArrayOutputStream();
        try (InputStream in = conn.getInputStream()) {
            byte[] buf = new byte[4096];
            int n;
            while ((n = in.read(buf)) != -1) {
                if (session.cancelled || session.finished) throw new Failure(SpeechRecognizer.ERROR_CLIENT);
                if (resp.size() + n > 65536) throw new Failure(SpeechRecognizer.ERROR_SERVER);
                resp.write(buf, 0, n);
            }
        }
        JSONObject json = new JSONObject(new String(resp.toByteArray(), StandardCharsets.UTF_8));
        String text = VoicePolicy.sanitizeTranscript(json.optString("text", ""));
        if (text.isEmpty() || text.length() > 4096) throw new Failure(SpeechRecognizer.ERROR_NO_MATCH);
        return text;
    }

    /**
     * Asks the on-device whisperd to reload its model in the background if its idle reaper freed
     * it. Best effort: loopback daemon only, at most one request in flight, short timeouts, and
     * every error is ignored (the next transcription loads the model on demand anyway).
     */
    private void requestPrewarm(URI endpoint) {
        final URI target = VoicePolicy.prewarmEndpoint(endpoint);
        if (target == null || destroyed || !prewarmPending.compareAndSet(false, true)) return;
        try {
            prewarmWorker.execute(() -> {
                HttpURLConnection conn = null;
                try {
                    conn = (HttpURLConnection) target.toURL().openConnection();
                    conn.setInstanceFollowRedirects(false);
                    conn.setUseCaches(false);
                    conn.setConnectTimeout(1000);
                    conn.setReadTimeout(2000);
                    conn.setRequestMethod("POST");
                    conn.setDoOutput(true);
                    conn.setFixedLengthStreamingMode(0);
                    conn.getOutputStream().close();
                    conn.getResponseCode();
                } catch (Exception ignored) {
                    // Prewarm is only a hint.
                } finally {
                    if (conn != null) conn.disconnect();
                    prewarmPending.set(false);
                }
            });
        } catch (RuntimeException rejected) {
            prewarmPending.set(false);
        }
    }

    private void complete(Session session, String text, int errorCode) {
        if (destroyed || active != session || !session.claimTerminal()) return;
        if (errorCode != 0) {
            sendError(session.callback, errorCode);
            return;
        }
        Bundle bundle = new Bundle();
        bundle.putStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION,
                new ArrayList<>(Collections.singletonList(text)));
        bundle.putFloatArray(SpeechRecognizer.CONFIDENCE_SCORES, new float[]{1.0f});
        try { session.callback.results(bundle); } catch (RemoteException ignored) {}
    }

    private static void sendError(Callback callback, int code) {
        try { callback.error(code); } catch (RemoteException ignored) {}
    }
}
