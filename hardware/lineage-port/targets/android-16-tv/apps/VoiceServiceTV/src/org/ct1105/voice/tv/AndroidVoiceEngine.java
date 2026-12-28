package org.ct1105.voice.tv;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.content.pm.ServiceInfo;
import android.content.pm.Signature;
import android.media.AudioFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.speech.RecognitionListener;
import android.speech.RecognitionService;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructPollfd;
import java.io.FileDescriptor;
import java.io.IOException;
import java.net.SocketTimeoutException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** Explicit delegation only. The default recognizer may be this service itself. */
final class AndroidVoiceEngine {
    static final String KEY = "android_engine";
    private static final String SIGNERS = "android_engine_signers";
    private static final int HEADER = 44;
    private static final long TIMEOUT_MS = 30_000L;
    private final Context context;
    private final String component;
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile boolean cancelled;
    private volatile Request active;

    AndroidVoiceEngine(Context context, String component) {
        this.context = context.getApplicationContext();
        this.component = component;
    }

    static final class Candidate {
        final ComponentName name;
        final String signers;

        private Candidate(ComponentName name, String signers) {
            this.name = name;
            this.signers = signers;
        }

        String id() { return name.flattenToString(); }

        void select(SharedPreferences prefs) {
            prefs.edit().putString(KEY, id()).putString(SIGNERS, signers).apply();
        }
    }

    static SharedPreferences.Editor clear(SharedPreferences.Editor editor) {
        return editor.putString(KEY, "").remove(SIGNERS);
    }

    @SuppressWarnings("deprecation")
    private static String signerPin(PackageManager pm, String pkg)
            throws PackageManager.NameNotFoundException, NoSuchAlgorithmException {
        PackageInfo info = pm.getPackageInfo(pkg, PackageManager.GET_SIGNING_CERTIFICATES);
        if (info.signingInfo == null) return null;
        Signature[] signers = info.signingInfo.getApkContentsSigners();
        if (signers == null || signers.length == 0) return null;
        MessageDigest hash = MessageDigest.getInstance("SHA-256");
        String[] values = new String[signers.length];
        for (int i = 0; i < signers.length; i++) {
            StringBuilder hex = new StringBuilder(64);
            for (byte b : hash.digest(signers[i].toByteArray())) {
                hex.append(Character.forDigit((b >>> 4) & 15, 16));
                hex.append(Character.forDigit(b & 15, 16));
            }
            values[i] = hex.toString();
        }
        Arrays.sort(values);
        return String.join(",", values);
    }

    @SuppressWarnings("deprecation")
    static List<Candidate> candidates(Context context) {
        if (Build.VERSION.SDK_INT < 33) return Collections.emptyList();
        PackageManager pm = context.getPackageManager();
        ArrayList<Candidate> result = new ArrayList<>();
        Intent intent = new Intent(RecognitionService.SERVICE_INTERFACE);
        List<ResolveInfo> services;
        try {
            services = pm.queryIntentServices(intent, 0);
        } catch (SecurityException e) {
            return result;
        }
        for (ResolveInfo resolved : services) {
            ServiceInfo s = resolved.serviceInfo;
            if (s == null || !s.exported || !s.enabled || s.applicationInfo == null
                    || !s.applicationInfo.enabled || s.packageName.equals(context.getPackageName())
                    || s.applicationInfo.uid == context.getApplicationInfo().uid) continue;
            try {
                String pin = signerPin(pm, s.packageName);
                if (pin != null) result.add(new Candidate(new ComponentName(s.packageName, s.name), pin));
            } catch (PackageManager.NameNotFoundException | SecurityException | NoSuchAlgorithmException ignored) {
                // A disappeared or unverifiable package must not be offered.
            }
        }
        result.sort((a, b) -> a.id().compareTo(b.id()));
        return result;
    }

    static Candidate selected(Context context, String component) {
        if (component == null || component.isEmpty()) return null;
        SharedPreferences prefs = VoiceRecognitionService.preferences(context);
        if (!component.equals(prefs.getString(KEY, ""))) return null;
        String pin = prefs.getString(SIGNERS, "");
        for (Candidate item : candidates(context)) {
            if (item.id().equals(component) && item.signers.equals(pin)) return item;
        }
        return null;
    }

    /** The worker supplies exactly the fixed WAV header created by VoicePolicy.encodeWav16kMono. */
    private static void validateWav(byte[] wav) {
        if (wav == null || wav.length < HEADER + VoicePolicy.MIN_PCM_BYTES
                || wav.length > HEADER + VoicePolicy.MAX_PCM_BYTES || (wav.length & 1) != 0)
            throw new IllegalArgumentException("Invalid speech duration");
        ByteBuffer b = ByteBuffer.wrap(wav).order(ByteOrder.LITTLE_ENDIAN);
        if (b.getInt(0) != 0x46464952 || b.getInt(4) != wav.length - 8
                || b.getInt(8) != 0x45564157 || b.getInt(12) != 0x20746d66
                || b.getInt(16) != 16 || b.getShort(20) != 1 || b.getShort(22) != 1
                || b.getInt(24) != 16000 || b.getInt(28) != 32000 || b.getShort(32) != 2
                || b.getShort(34) != 16 || b.getInt(36) != 0x61746164
                || b.getInt(40) != wav.length - HEADER)
            throw new IllegalArgumentException("Expected mono 16 kHz PCM16 WAV");
    }

    void cancel() {
        cancelled = true;
        Request request = active;
        if (request != null) request.complete(null, new InterruptedException());
    }

    String transcribe(byte[] wav, String lang) throws Exception {
        if (Looper.myLooper() == Looper.getMainLooper())
            throw new IllegalStateException("Call transcribe off the UI thread");
        validateWav(wav);
        if (!"ko".equals(lang) && !"en".equals(lang)) throw new IllegalArgumentException("Language");
        Request request = new Request();
        synchronized (this) {
            if (cancelled) throw new InterruptedException();
            if (active != null) throw new IllegalStateException("Recognition in progress");
            active = request;
        }
        try {
            return request.run(wav, "ko".equals(lang) ? "ko-KR" : "en-US");
        } finally {
            request.close();
            active = null;
        }
    }

    private final class Request implements RecognitionListener {
        private final CountDownLatch finished = new CountDownLatch(1);
        private final long deadline = SystemClock.elapsedRealtime() + TIMEOUT_MS;
        private SpeechRecognizer recognizer; // Main thread only.
        private volatile boolean closed;
        private String result;
        private Exception failure;

        synchronized void complete(String text, Exception error) {
            if (finished.getCount() == 0 || closed) return;
            result = text;
            failure = error;
            finished.countDown();
        }

        private long remaining() throws Exception {
            if (cancelled || Thread.currentThread().isInterrupted()) throw new InterruptedException();
            long left = deadline - SystemClock.elapsedRealtime();
            if (left <= 0) throw new SocketTimeoutException("Android recognizer timeout");
            return left;
        }

        private void start(String language, ParcelFileDescriptor source) {
            if (closed || cancelled) return;
            try {
                Candidate service = selected(context, component);
                if (service == null) throw new IOException("Recognizer unavailable or signer changed");
                if (closed || cancelled) return;
                recognizer = SpeechRecognizer.createSpeechRecognizer(context, service.name);
                recognizer.setRecognitionListener(this);
                Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                        .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                        .putExtra(RecognizerIntent.EXTRA_LANGUAGE, language)
                        .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
                        .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE, source)
                        .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_CHANNEL_COUNT, 1)
                        .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_ENCODING, AudioFormat.ENCODING_PCM_16BIT)
                        .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_SAMPLING_RATE, VoicePolicy.SAMPLE_RATE);
                if (!closed && !cancelled) recognizer.startListening(intent);
            } catch (Exception e) {
                complete(null, e);
            }
        }

        String run(byte[] wav, String language) throws Exception {
            if (Build.VERSION.SDK_INT < 33) throw new IOException("Audio source requires Android 13");
            remaining();
            ParcelFileDescriptor[] pipe = ParcelFileDescriptor.createPipe();
            int offset = HEADER;
            try (ParcelFileDescriptor source = pipe[0]) {
                // SpeechRecognizer marshals the Intent asynchronously. Keep the read end open until
                // the terminal callback. A provider ignoring the pipe must not block cancellation.
                try (ParcelFileDescriptor sink = pipe[1]) {
                    FileDescriptor fd = sink.getFileDescriptor();
                    int flags = Os.fcntlInt(fd, OsConstants.F_GETFL, 0);
                    Os.fcntlInt(fd, OsConstants.F_SETFL, flags | OsConstants.O_NONBLOCK);
                    if (!main.post(() -> start(language, source))) throw new IOException("No main looper");
                    while (offset < wav.length && finished.getCount() != 0) {
                        remaining();
                        try {
                            offset += Os.write(fd, wav, offset, Math.min(4096, wav.length - offset));
                        } catch (ErrnoException e) {
                            if (e.errno == OsConstants.EINTR) continue;
                            if (e.errno != OsConstants.EAGAIN) throw e;
                            finished.await(Math.min(10L, remaining()), TimeUnit.MILLISECONDS);
                        }
                    }
                }
                if (!finished.await(remaining(), TimeUnit.MILLISECONDS))
                    throw new SocketTimeoutException("Android recognizer timeout");
                if (failure != null) throw failure;
                if (cancelled) throw new InterruptedException();
                StructPollfd state = new StructPollfd();
                state.fd = source.getFileDescriptor();
                state.events = (short) OsConstants.POLLIN;
                Os.poll(new StructPollfd[]{state}, 0);
                // Even a short utterance may fit in the pipe without a single read by the provider.
                if (offset != wav.length || (state.revents & OsConstants.POLLIN) != 0)
                    throw new IOException("Recognizer did not consume supplied PCM");
                return result;
            }
        }

        void close() {
            closed = true;
            main.post(() -> {
                if (recognizer != null) {
                    try { recognizer.cancel(); } catch (RuntimeException ignored) {}
                    try { recognizer.destroy(); } catch (RuntimeException ignored) {}
                    recognizer = null;
                }
            });
        }

        @Override public void onResults(Bundle data) {
            ArrayList<String> items = data == null ? null :
                    data.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
            String text = items == null || items.isEmpty() ? null : items.get(0);
            if (text == null || text.length() > 4096) complete(null, new IOException("Invalid result"));
            else complete(text.trim(), null);
        }

        @Override public void onError(int code) {
            if (code == SpeechRecognizer.ERROR_NO_MATCH || code == SpeechRecognizer.ERROR_SPEECH_TIMEOUT)
                complete("", null);
            else complete(null, new IOException("Android recognizer error " + code));
        }

        @Override public void onReadyForSpeech(Bundle p) {}
        @Override public void onBeginningOfSpeech() {}
        @Override public void onRmsChanged(float rms) {}
        @Override public void onBufferReceived(byte[] data) {}
        @Override public void onEndOfSpeech() {}
        @Override public void onPartialResults(Bundle results) {}
        @Override public void onEvent(int event, Bundle data) {}
    }
}
