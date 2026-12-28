package org.ct1105.voice.tv;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.media.*;
import android.os.*;
import android.util.Log;
import java.io.IOException;
import java.util.Arrays;

/** Single-user, explicit opt-in, local wake and STT. Never launches apps or interprets an AI reply. */
public final class HandsFreeService extends Service {
    private static final String TAG = "GenieVoice", CHANNEL = "genie_listening";
    private static final String STOP = "org.ct1105.voice.tv.STOP_LISTENING";
    private static final int ID = 1051, FRAME = 1280;
    private static final Object MIC = new Object();
    private static boolean manual;
    private static AudioRecord standbyMic;
    private static volatile HandsFreeService running;
    private volatile String status = "준비 중";
    private volatile boolean stopped;
    private WakeEnrollment enrollment;
    private volatile boolean waiting;
    static WakeEnrollment enroll() {
        HandsFreeService current = running;
        return current == null || !current.waiting ? null : current.enrollment;
    }
    private Thread worker;
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile LocalVoiceEngine engine;
    private volatile PersonalAi ai;
    private volatile HandsFreeSpeaker speaker;
    static boolean enabled(Context c) {
        return c.getSharedPreferences("genie_activation", MODE_PRIVATE).getBoolean("enabled", false);
    }
    static boolean active() { return running != null; }
    static String state() {
        HandsFreeService s = running;
        return s == null ? "꺼짐" : s.status;
    }
    static void enable(Context c) {
        c.getSharedPreferences("genie_activation", MODE_PRIVATE).edit().putBoolean("enabled", true).apply();
        c.startForegroundService(new Intent(c, HandsFreeService.class));
    }
    static void disable(Context c) {
        c.getSharedPreferences("genie_activation", MODE_PRIVATE).edit().putBoolean("enabled", false).apply();
        c.stopService(new Intent(c, HandsFreeService.class));
    }
    // Priority always goes to an explicit microphone request such as the remote button.
    static void reserveMic(boolean value) {
        synchronized (MIC) {
            manual = value;
            if (manual && standbyMic != null) {
                try { standbyMic.stop(); } catch (RuntimeException ignored) {}
            }
        }
    }
    private static boolean manual() { synchronized (MIC) { return manual; } }
    private Notification notification() {
        PendingIntent settings = PendingIntent.getActivity(this,0,new Intent(this, VoiceSettingsActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stop = PendingIntent.getService(this,1,new Intent(this, HandsFreeService.class).setAction(STOP),
                PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this,CHANNEL).setSmallIcon(android.R.drawable.ic_btn_speak_now)
                .setContentTitle("‘지니야’ 음성 비서").setContentText(status)
                .setContentIntent(settings).setOnlyAlertOnce(true).setOngoing(true)
                .setCategory(Notification.CATEGORY_SERVICE)
                .addAction(new Notification.Action.Builder(null,"호출 대기 끄기",stop).build()).build();
    }
    private void state(String value) {
        if (stopped || value.equals(status)) return;
        status = value;
        main.post(() -> {
            if (!stopped) getSystemService(NotificationManager.class).notify(ID, notification());
        });
    }
    @Override public IBinder onBind(Intent intent) { return null; }
    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if ((intent != null && STOP.equals(intent.getAction())) || !enabled(this)
                || checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED
                || !PersonalAi.paired(this) || !LocalVoiceEngine.installed()) {
            disable(this);
            stopSelf();
            return START_NOT_STICKY;
        }
        if (running == this) return START_STICKY;
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CHANNEL,"호출어 대기", NotificationManager.IMPORTANCE_LOW));
        startForeground(ID,notification());
        enrollment = new WakeEnrollment(this);
        running = this;
        worker = new Thread(this::loop, "GenieListener");
        worker.start();
        return START_STICKY;
    }
    @Override public void onDestroy() {
        stopped = true;
        if (enrollment != null) enrollment.cancel();
        boolean owner = running == this;
        if (owner) running = null;
        main.removeCallbacksAndMessages(null);
        if (worker != null) worker.interrupt();
        synchronized (MIC) {
            if (owner && standbyMic != null) try { standbyMic.stop(); } catch (RuntimeException ignored) {}
        }
        LocalVoiceEngine e = engine; if (e != null) e.cancel();
        PersonalAi a = ai; if (a != null) a.cancel();
        HandsFreeSpeaker s = speaker; if (s != null) s.cancel();
        stopForeground(STOP_FOREGROUND_REMOVE);
        Log.i(TAG,"stopped");
        super.onDestroy();
    }
    private void check() throws InterruptedException {
        if (stopped || Thread.currentThread().isInterrupted()) throw new InterruptedException();
    }
    private void loop() {
        android.os.Process.setThreadPriority(0);
        AudioManager manager = getSystemService(AudioManager.class);
        try {
            GenieTemplate spotter;
            try (java.io.InputStream model = getAssets().open("genie.gtw")) {
                spotter = new GenieTemplate(model);
            }
            Log.i(TAG,"model_ready");
            while (!stopped && PersonalAi.paired(this)) {
                if (manual() || manager.isMicrophoneMute()) {
                    state(manual() ? "버튼 음성 입력 중" : "마이크 음소거 중");
                    Thread.sleep(300);
                    continue;
                }
                try {
                    double floor = awaitWake(spotter,manager);
                    if (floor < 0 || manual()) continue;
                    check();
                    Log.i(TAG,"wake_detected");
                    state("신호음 뒤에 질문하세요");
                    speaker = new HandsFreeSpeaker(this);
                    check();
                    speaker.chime();
                    if (manual() || manager.isMicrophoneMute()) continue;
                    byte[] question = capture(manager,floor);
                    if (question != null) answer(question);
                    else Log.i(TAG,"no_question");
                    Thread.sleep(450);
                } catch (InterruptedException stop) {
                    break;
                } catch (Exception e) {
                    if (!stopped && !manual()) {
                        Log.w(TAG,"cycle_failed stage="+status+" type="+e.getClass().getSimpleName());
                        state("연결 또는 오디오 확인 필요");
                        Thread.sleep(1700);
                    }
                } finally {
                    speaker = null;
                    spotter.reset();
                }
            }
        } catch (InterruptedException ignored) {
        } catch (RuntimeException | IOException | LinkageError error) {
            Log.e(TAG,"initialization_failed "+error.getClass().getSimpleName());
        } finally {
            if (!stopped) stopSelf();
        }
    }
    private AudioRecord open(AudioManager am) throws Exception {
        synchronized (MIC) {
            check();
            if (manual || am.isMicrophoneMute()) throw new IOException();
            AudioDeviceInfo builtin = null;
            for (AudioDeviceInfo dev : am.getDevices(AudioManager.GET_DEVICES_INPUTS))
                if (dev.getType() == AudioDeviceInfo.TYPE_BUILTIN_MIC) { builtin = dev; break; }
            if (builtin == null) throw new IOException();
            AudioRecord record = new AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.VOICE_RECOGNITION)
                    .setAudioFormat(new AudioFormat.Builder().setSampleRate(16000)
                    .setChannelMask(AudioFormat.CHANNEL_IN_MONO).setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
                    .setBufferSizeInBytes(32768).build();
            try {
                if (!record.setPreferredDevice(builtin)) throw new IOException();
                record.startRecording();
                if (record.getRecordingState()!=AudioRecord.RECORDSTATE_RECORDING) throw new IOException();
                standbyMic = record;
                return record;
            } catch (Exception failure) { record.release(); throw failure; }
        }
    }
    private static void close(AudioRecord record) {
        synchronized (MIC) {
            try { record.stop(); } catch (RuntimeException ignored) {}
            record.release();
            if (record == standbyMic) standbyMic = null;
        }
    }
    private boolean read(AudioRecord record, byte[] frame) throws Exception {
        check();
        if (manual()) return false;
        int count = record.read(frame,0,FRAME,AudioRecord.READ_BLOCKING);
        if (manual()) return false;
        if (count != FRAME) throw new IOException();
        return true;
    }
    private double awaitWake(GenieTemplate spotter, AudioManager am) throws Exception {
        byte[] frame = new byte[FRAME];
        double floor = 40;
        AudioRecord record = open(am);
        try {
            state("본체 마이크로 ‘지니야’ 대기 중");
            waiting = true;
            Log.i(TAG,"standby");
            int frames = 0;
            while (read(record,frame)) {
                if (frames++ % 25 == 0) {
                    AudioDeviceInfo route = record.getRoutedDevice();
                    if (am.isMicrophoneMute() || route == null ||
                            route.getType() != AudioDeviceInfo.TYPE_BUILTIN_MIC) return -1;
                }
                double rms = VoicePolicy.computeRms(frame,0,FRAME);
                if (rms < floor) floor += (rms-floor)*.1;
                else floor += (Math.min(2*floor+5,rms)-floor)*.009;
                if (enrollment.observe(spotter,frame,rms,floor)) {
                    // The matcher has already applied a 10 ms speech/noise gate.
                    return Math.min(220,floor);
                }
            }
            return -1;
        } finally {
            waiting = false;
            close(record);
            Arrays.fill(frame,(byte)0);
            spotter.reset();
        }
    }
    /** 40 ms blocks, bounded pre-roll after the chime only. Stop after 800 ms of silence. */
    private byte[] capture(AudioManager am, double floor) throws Exception {
        byte[] frame = new byte[FRAME], pcm = new byte[VoicePolicy.MAX_PCM_BYTES];
        AudioRecord record = open(am);
        int hit = 0, count = 0, voiced = 0, quiet = 0;
        boolean started = false;
        try {
            state("질문을 듣고 있습니다");
            Log.i(TAG,"listening");
            // A chime opens one short near-field capture window; use hysteresis
            // so soft syllables after the initial onset can extend the utterance.
            final double threshold = Math.max(25,Math.min(420,1.85*floor+8));
            final double sustain = Math.max(20, Math.min(350,1.5*floor+6));
            for (int i=0; count+FRAME<=pcm.length && (started || i<145); i++) {
                if (!read(record,frame)) return null;
                if (i%12==0) {
                    AudioDeviceInfo d = record.getRoutedDevice();
                    if (d==null || d.getType()!=AudioDeviceInfo.TYPE_BUILTIN_MIC || am.isMicrophoneMute()) return null;
                }
                double rms = VoicePolicy.computeRms(frame,0,FRAME);
                boolean on = rms >= (started ? sustain : threshold);
                if (!started && count>=8*FRAME) {
                    System.arraycopy(pcm,FRAME,pcm,0,7*FRAME);
                    count = 7*FRAME;
                }
                System.arraycopy(frame,0,pcm,count,FRAME);
                count+=FRAME;
                hit = on ? hit+1 : 0;
                if (!started && hit>=2) started = true;
                if (started) {
                    if (on) { voiced++; quiet=0; }
                    else if (++quiet>=20) break;
                }
            }
            if (!started || voiced < 5 || manual()) return null;
            count -= Math.max(0,quiet-6)*FRAME;
            VoicePolicy.normalizePcmPeakInPlace(pcm,count);
            return VoicePolicy.encodeWav16kMono(pcm,count);
        } finally {
            close(record);
            Arrays.fill(frame,(byte)0);
            Arrays.fill(pcm,(byte)0);
        }
    }
    private void answer(byte[] question) throws Exception {
        String text;
        state("TV에서 음성 인식 중");
        LocalVoiceEngine local = new LocalVoiceEngine(false);
        engine = local;
        Runnable timeout = local::cancel;
        main.postDelayed(timeout,45000);
        try {
            check();
            text = VoicePolicy.sanitizeTranscript(local.transcribe(question,"ko"));
        } finally {
            main.removeCallbacks(timeout);
            Arrays.fill(question,(byte)0);
            engine = null;
        }
        String rest = VoicePolicy.extractWakeCommand(text);
        if (rest != null) text = rest;
        if (text.isEmpty() || text.matches("(그만|취소|됐어|아니야|멈춰)[.!? ]*") || manual()) {
            Log.i(TAG,"empty_or_cancelled");
            return;
        }
        check();
        state("내 AI가 답변을 준비하고 있습니다");
        Log.i(TAG,"local_asr_complete");
        PersonalAi request = new PersonalAi(this);
        ai = request;
        byte[] pcm;
        try {
            check();
            pcm = request.converse(text);
        } finally { ai = null; }
        try {
            check();
            if (manual()) return;
            state("답변을 읽고 있습니다");
            Log.i(TAG,"tts_received");
            speaker.play(pcm);
            Log.i(TAG,"answer_complete");
        } finally { Arrays.fill(pcm,(byte)0); }
    }
}
