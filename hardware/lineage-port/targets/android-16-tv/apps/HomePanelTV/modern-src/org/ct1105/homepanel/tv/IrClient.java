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

/** Talks to the root ct1105_ird helper over its private abstract UNIX socket (\0ct1105.ir.v1). */
final class IrClient {
    private static final LocalSocketAddress ADDRESS = new LocalSocketAddress(
            "ct1105.ir.v1", LocalSocketAddress.Namespace.ABSTRACT);
    private static final ExecutorService IO = Executors.newSingleThreadExecutor(
            task -> new Thread(task, "ir-control"));
    private static final Handler MAIN = new Handler(Looper.getMainLooper());

    static final int FLAG_T1860 = 1 << 0;
    static final int FLAG_T4150 = 1 << 1;
    static final int FLAG_T2051 = 1 << 2;
    static final int FLAG_E0000 = 1 << 3;

    static final int SLOT_AX85_FAN_UP = 1;
    static final int SLOT_AIR_POWER = 2;
    static final int SLOT_AIR_FAN_DOWN = 3;
    static final int SLOT_AIR_MODE = 4;
    static final int SLOT_AC_POWER = 5;
    static final int SLOT_AC_TEMP_UP = 6;
    static final int SLOT_AC_TEMP_DOWN = 7;
    static final int SLOT_FAN_POWER = 8;
    static final int SLOT_FAN_SPEED = 9;

    static final int KEY_POWER = 1;
    static final int KEY_VOL_UP = 6;
    static final int KEY_VOL_DOWN = 7;
    static final int KEY_MUTE = 8;
    static final int KEY_INPUT = 22;
    static final int KEY_INFO = 46;

    interface Transport {
        State send(char cmd, int value) throws IOException;
    }

    static final class State {
        final int status;
        final boolean chipReady;
        final int installedMask;
        final int activeTvCode;
        final int repeatCount;
        final int carrierHz;
        final int holdMs;
        final int presetMask;
        final int lastAckMs;
        final int lastTotalMs;

        State(int status, boolean chipReady, int installedMask, int activeTvCode,
              int repeatCount, int carrierHz, int holdMs, int presetMask,
              int lastAckMs, int lastTotalMs) {
            this.status = status;
            this.chipReady = chipReady;
            this.installedMask = installedMask;
            this.activeTvCode = activeTvCode;
            this.repeatCount = repeatCount;
            this.carrierHz = carrierHz;
            this.holdMs = holdMs;
            this.presetMask = presetMask;
            this.lastAckMs = lastAckMs;
            this.lastTotalMs = lastTotalMs;
        }

        State(DataInputStream in) throws IOException {
            this(in.readInt(), in.readInt() != 0, in.readInt(), in.readInt(),
                 in.readInt(), in.readInt(), in.readInt(), in.readInt(),
                 in.readInt(), in.readInt());
        }

        boolean hasCodeset(int tvCode) {
            if (tvCode == 1860) return (installedMask & FLAG_T1860) != 0;
            if (tvCode == 4150) return (installedMask & FLAG_T4150) != 0;
            if (tvCode == 2051) return (installedMask & FLAG_T2051) != 0;
            return false;
        }

        boolean hasPreset(int slot) {
            return slot >= 1 && slot <= 9 && (presetMask & (1 << slot)) != 0;
        }

        int installedCount() {
            return (installedMask >>> 16) & 0xff;
        }
    }

    static final Transport LOCAL_SOCKET = (cmd, value) -> {
        try (LocalSocket socket = new LocalSocket()) {
            socket.connect(ADDRESS);
            socket.setSoTimeout(6500);
            if (socket.getPeerCredentials().getUid() != 0) {
                throw new IOException("Untrusted IR peer");
            }
            DataOutputStream out = new DataOutputStream(socket.getOutputStream());
            out.writeByte(cmd);
            out.writeInt(value);
            out.flush();
            return new State(new DataInputStream(socket.getInputStream()));
        }
    };

    private static volatile Transport transport = LOCAL_SOCKET;

    static void setTransportForTest(Transport custom) {
        transport = custom != null ? custom : LOCAL_SOCKET;
    }

    static void request(final char cmd, final int value, final Consumer<State> done) {
        IO.execute(() -> {
            try {
                final State state = transport.send(cmd, value);
                if (done != null) MAIN.post(() -> done.accept(state));
            } catch (IOException | RuntimeException unavailable) {
                if (done != null) MAIN.post(() -> done.accept(null));
            }
        });
    }

    private IrClient() {}
}
