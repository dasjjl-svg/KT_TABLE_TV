package org.ct1105.homepanel.tv;

import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.os.Handler;
import android.os.Looper;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

/** Only the system image has the companion driver and the trusted local service. */
final class HdmiClient {
    private static final LocalSocketAddress ADDRESS = new LocalSocketAddress(
            "ct1105.hdmi.v1", LocalSocketAddress.Namespace.ABSTRACT);
    private static final ExecutorService IO = Executors.newSingleThreadExecutor(
            task -> new Thread(task, "hdmi-control"));
    private static final Handler MAIN = new Handler(Looper.getMainLooper());

    static final class State {
        final int error, vic, supported, trial, seconds, event, reason;
        final boolean automatic, cec, sync;

        State(DataInputStream in) throws IOException {
            error = in.readInt();
            vic = in.readInt();
            supported = in.readInt();
            automatic = in.readInt() != 0;
            trial = in.readInt();
            seconds = in.readInt();
            cec = in.readInt() != 0;
            sync = in.readInt() != 0;
            event = in.readInt();
            reason = in.readInt();
        }
    }

    static void request(char cmd, int value, Consumer<State> done) {
        IO.execute(() -> {
            try (LocalSocket socket = new LocalSocket()) {
                socket.connect(ADDRESS);
                socket.setSoTimeout(6500);
                if (socket.getPeerCredentials().getUid() != 0) throw new IOException("HDMI peer");
                DataOutputStream out = new DataOutputStream(socket.getOutputStream());
                out.writeByte(cmd);
                out.writeInt(value);
                State state = new State(new DataInputStream(socket.getInputStream()));
                if (done != null) MAIN.post(() -> done.accept(state));
            } catch (IOException | RuntimeException unavailable) {
                if (done != null) MAIN.post(() -> done.accept(null));
            }
        });
    }

    // Listen for the TV only when Home is in front and sync is enabled.
    // An inactive app, a dream or a notification overlay cannot take over the TV.
    private int generation;
    private Runnable next;
    private boolean fromTv;

    void listen(Runnable standby, Runnable wake) {
        stop();
        int current = generation;
        next = () -> request('E', 0, state -> {
            if (generation != current || state == null || !state.sync) return;
            fromTv = true;
            try {
                if (state.event == 1) standby.run();
                if (state.event == 2) wake.run();
            } finally {
                fromTv = false;
            }
            if (generation == current) MAIN.postDelayed(next, 750);
        });
        next.run();
    }

    void stop() {
        generation++;
        if (next != null) MAIN.removeCallbacks(next);
        next = null;
    }

    void power(boolean idle) {
        request(fromTv ? 'R' : 'P', idle ? 1 : 0, null);
    }
}
