package org.ct1105.voice.tv;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import org.json.JSONObject;

/** One app-owned child per utterance. Only pipes carry audio and text. */
final class LocalVoiceEngine {
    private static final File ROOT = new File("/data/local/ct1105-voice");
    private static final File WORKER = new File(ROOT, "voice-engine");
    private static final File MODEL = new File(ROOT, "ggml-base-q5_1.bin");
    private final boolean command;
    LocalVoiceEngine(boolean command) { this.command = command; }
    private volatile Process process;
    private volatile boolean cancelled;

    static boolean installed() {
        return WORKER.canExecute() && MODEL.canRead();
    }

    void cancel() {
        cancelled = true;
        Process child = process;
        if (child != null) child.destroyForcibly();
    }

    String transcribe(byte[] wav, String language) throws Exception {
        if (cancelled || !installed()) throw new IOException("Local recognizer unavailable");
        Process child = new ProcessBuilder(WORKER.getPath(), command ? "--command" : "--pipe", MODEL.getPath(), language)
                .redirectError(new File("/dev/null")).start();
        process = child;
        try {
            if (cancelled) throw new InterruptedException();
            try (OutputStream out = child.getOutputStream()) {
                out.write(wav);
            }
            ByteArrayOutputStream response = new ByteArrayOutputStream();
            try (InputStream in = child.getInputStream()) {
                byte[] buf = new byte[2048];
                for (int n; (n = in.read(buf)) != -1;) {
                    if (response.size() + n > 65536) throw new IOException("Excess response");
                    response.write(buf, 0, n);
                }
            }
            if (child.waitFor() != 0 || response.size() == 0) throw new IOException("Inference failed");
            return new JSONObject(response.toString("UTF-8")).getString("text");
        } finally {
            if (child.isAlive()) child.destroyForcibly();
            process = null;
        }
    }
}
