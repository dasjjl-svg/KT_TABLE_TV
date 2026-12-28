package org.ct1105.homepanel.tv;

import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.os.Handler;
import android.os.Looper;
import java.io.IOException;
import java.util.Calendar;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Own the scaler only while the clock window is visible and focused. */
final class LcdClock {
    private static final LocalSocketAddress ADDRESS = new LocalSocketAddress(
            "ct1105.lcd-clock.v1", LocalSocketAddress.Namespace.ABSTRACT);
    private final Handler main = new Handler(Looper.getMainLooper());
    private final StandbyClockView view;
    // Serialize release and re-entry even across two separate clock windows.
    private static final ExecutorService IO = Executors.newSingleThreadExecutor(
            task -> new Thread(task, "lcd-clock"));
    private int generation;
    private LocalSocket socket;
    private boolean visible;

    LcdClock(StandbyClockView view) { this.view = view; }

    void setVisible(boolean show) {
        if (visible == show) return;
        visible = show;
        generation++;
        main.removeCallbacks(tick);
        if (show) {
            tick.run();
        } else {
            view.showFallback(false);
            IO.execute(this::disconnect);
        }
    }

    private final Runnable tick = () -> {
        int current = generation;
        IO.execute(() -> sync(current));
    };

    private void sync(int current) {
        boolean verified = false;
        try {
            if (socket == null) {
                socket = new LocalSocket();
                socket.connect(ADDRESS);
                socket.setSoTimeout(1800);
                if (socket.getPeerCredentials().getUid() != 1000) throw new IOException("Not system");
            }
            Calendar now = Calendar.getInstance();
            socket.getOutputStream().write(new byte[]{
                    (byte)now.get(Calendar.HOUR_OF_DAY), (byte)now.get(Calendar.MINUTE)});
            verified = socket.getInputStream().read() == '1';
        } catch (IOException | RuntimeException unavailable) {
            // Also the normal path on builds without the helper.
        }
        if (!verified) disconnect();
        final boolean active = verified;
        main.post(() -> {
            if (!visible || generation != current) return;
            view.showFallback(!active);
            // The helper releases the clock if the UI thread stops sending heartbeats.
            long minute = 60000L - System.currentTimeMillis() % 60000L;
            main.postDelayed(tick, Math.min(minute + 30, active ? 10000L : 30000L));
        });
    }

    private void disconnect() {
        if (socket != null) {
            try { socket.close(); } catch (IOException ignored) {}
            socket = null;
        }
    }
}
