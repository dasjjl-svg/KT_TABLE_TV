package org.ct1105.homepanel.tv;

import android.app.Application;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.media.AudioManager;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.provider.Settings;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;

public final class HomePanelApp extends Application implements VolumePersistence {
    private static final String ACTION_VOLUME_CHANGED = "android.media.VOLUME_CHANGED_ACTION";
    private static final String EXTRA_VOLUME_STREAM_TYPE = "android.media.EXTRA_VOLUME_STREAM_TYPE";
    private static final String VOL_FILE = "last_music_volume.txt";
    private static final String SESSION_FILE = "last_boot_session.txt";
    private static final long VOLUME_WRITE_DEBOUNCE_MS = 600L;

    // Only held from onResume through onPause on the main looper.
    HomeActivity resumedHome;
    private Context storageCtx;
    private Handler volumeWriter;
    private SoundTuner soundTuner;
    private PqTuner pqTuner;
    private Runnable pendingVolumeWrite;
    private int lastPersistedVolume = -1;

    private final BroadcastReceiver volumeReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (intent == null || !ACTION_VOLUME_CHANGED.equals(intent.getAction())) return;
            int stream = intent.getIntExtra(EXTRA_VOLUME_STREAM_TYPE, -1);
            if (stream != AudioManager.STREAM_MUSIC && stream != -1) return;
            persistCurrentIfNonZero();
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        storageCtx = Build.VERSION.SDK_INT >= 24 ? createDeviceProtectedStorageContext() : this;
        HandlerThread writer = new HandlerThread("volume-store");
        writer.start();
        volumeWriter = new Handler(writer.getLooper());
        volumeWriter.post(this::ensureStartupVolumeRestored);
        soundTuner = new SoundTuner(storageCtx, volumeWriter);
        soundTuner.restore();
        pqTuner = new PqTuner(storageCtx, volumeWriter);
        pqTuner.restore();
        IntentFilter filter = new IntentFilter(ACTION_VOLUME_CHANGED);
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(volumeReceiver, filter, Context.RECEIVER_EXPORTED);
        } else {
            registerReceiver(volumeReceiver, filter);
        }
    }

    SoundTuner soundTuner() { return soundTuner; }
    PqTuner pqTuner() { return pqTuner; }

    private void ensureStartupVolumeRestored() {
        AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        if (am == null) return;
        int max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
        if (max <= 0) return;

        String bootId = readBootId();
        String prevBootId = readSmallFile(new File(storageCtx.getFilesDir(), SESSION_FILE));
        int saved = VolumePolicy.parseSavedVolume(readSmallFile(new File(storageCtx.getFilesDir(), VOL_FILE)));
        lastPersistedVolume = saved;
        int cur = am.getStreamVolume(AudioManager.STREAM_MUSIC);
        boolean muted = am.isStreamMute(AudioManager.STREAM_MUSIC);

        boolean newBootSession = prevBootId == null || (!bootId.isEmpty() && !bootId.equals(prevBootId));
        if (newBootSession) {
            // AudioService persists the speaker level even while the launcher process is stopped.
            int speaker = Settings.System.getInt(getContentResolver(), "volume_music_speaker", -1);
            int target = VolumePolicy.resolveSpeakerStartupVolume(speaker, saved, max);
            if (muted) {
                try {
                    am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_UNMUTE, 0);
                } catch (RuntimeException ignored) {}
            }
            if (target > 0 && cur != target) {
                try {
                    am.setStreamVolume(AudioManager.STREAM_MUSIC, target, 0);
                } catch (RuntimeException ignored) {}
            }
            int actual = am.getStreamVolume(AudioManager.STREAM_MUSIC);
            if (actual != target || am.isStreamMute(AudioManager.STREAM_MUSIC)) return;
            if (storeVolume(actual) && !bootId.isEmpty()) {
                writeAtomicFsync(new File(storageCtx.getFilesDir(), SESSION_FILE), bootId);
            }
        } else if (VolumePolicy.shouldPersistVolume(cur, muted) && cur != saved) {
            scheduleVolumeWrite(cur);
        }
    }

    @Override
    public void persistCurrentIfNonZero() {
        AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        if (am == null) return;
        int cur = am.getStreamVolume(AudioManager.STREAM_MUSIC);
        boolean muted = am.isStreamMute(AudioManager.STREAM_MUSIC);
        if (!VolumePolicy.shouldPersistVolume(cur, muted)) return;
        scheduleVolumeWrite(cur);
    }

    private synchronized void scheduleVolumeWrite(final int volume) {
        if (pendingVolumeWrite != null) {
            volumeWriter.removeCallbacks(pendingVolumeWrite);
        }
        pendingVolumeWrite = () -> storeVolume(volume);
        volumeWriter.postDelayed(pendingVolumeWrite, VOLUME_WRITE_DEBOUNCE_MS);
    }

    private boolean storeVolume(int value) {
        if (value == lastPersistedVolume) return true;
        if (!writeAtomicFsync(new File(storageCtx.getFilesDir(), VOL_FILE), Integer.toString(value))) return false;
        lastPersistedVolume = value;
        return true;
    }

    private String readBootId() {
        try {
            int count = Settings.Global.getInt(getContentResolver(), Settings.Global.BOOT_COUNT, -1);
            if (count >= 0) return "boot-count:" + count;
        } catch (SecurityException unavailable) {
            // Fall back to the kernel boot identifier on older builds.
        }
        String id = readSmallFile(new File("/proc/sys/kernel/random/boot_id"));
        return id == null ? "" : id.trim();
    }

    private static String readSmallFile(File file) {
        if (file == null || !file.isFile()) return null;
        try (BufferedReader br = new BufferedReader(
                new InputStreamReader(new FileInputStream(file), StandardCharsets.UTF_8))) {
            String line = br.readLine();
            return line == null ? null : line.trim();
        } catch (Exception ignored) {
            return null;
        }
    }

    private static boolean writeAtomicFsync(File dest, String value) {
        File dir = dest.getParentFile();
        if (dir != null && !dir.exists()) dir.mkdirs();
        File tmp = new File(dest.getPath() + ".tmp");
        try (FileOutputStream fos = new FileOutputStream(tmp, false)) {
            fos.write((value + "\n").getBytes(StandardCharsets.UTF_8));
            fos.flush();
            fos.getFD().sync();
        } catch (Exception ignored) {
            return false;
        }
        if (!tmp.renameTo(dest) || dir == null) return false;
        try {
            FileDescriptor directory = Os.open(dir.getPath(),
                    OsConstants.O_RDONLY | OsConstants.O_CLOEXEC, 0);
            try {
                Os.fsync(directory);
            } finally {
                Os.close(directory);
            }
            return true;
        } catch (ErrnoException e) {
            return false;
        }
    }
}
