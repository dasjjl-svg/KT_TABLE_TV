package org.ct1105.homepanel.tv;

import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;

/** Talks to the root ct1105_qbsd helper over its private abstract UNIX socket. */
final class QbsClient {
    private static final LocalSocketAddress ADDRESS = new LocalSocketAddress(
            "ct1105.qbs.v1", LocalSocketAddress.Namespace.ABSTRACT);

    static final int TRIM_MIN = -12;
    static final int TRIM_MAX = 12;
    static final int DRC_MAX = 100;
    static final int VOL_MAX = 100;

    static final int FLAG_INVERT_R = 1 << 0;
    static final int FLAG_STOCK_LATENCY = 1 << 1;
    static final int FLAG_SUB_HPF = 1 << 2;
    static final int FLAG_USER_MASK = FLAG_INVERT_R | FLAG_STOCK_LATENCY | FLAG_SUB_HPF;
    static final int FLAG_DSP_ACTIVE = 1 << 16;
    static final int FLAG_TX2_RUNNING = 1 << 17;
    static final int DEFAULT_FLAGS = FLAG_INVERT_R | FLAG_SUB_HPF;
    static final int STOCK_VERSION = 0x19100101;

    interface Transport {
        State send(char cmd, int value) throws IOException;
    }

    static final class State {
        final int status;
        final int mode;
        final int bassDbX2;
        final int trebleDbX2;
        final int vocalDbX2;
        final int drcStrength;
        final int qbsVolume;
        final int flags;
        final int version;

        State(int status, int mode, int bassDbX2, int trebleDbX2, int vocalDbX2,
              int drcStrength, int qbsVolume, int flags, int version) {
            this.status = status;
            this.mode = mode;
            this.bassDbX2 = bassDbX2;
            this.trebleDbX2 = trebleDbX2;
            this.vocalDbX2 = vocalDbX2;
            this.drcStrength = drcStrength;
            this.qbsVolume = qbsVolume;
            this.flags = flags;
            this.version = version;
        }

        State(DataInputStream in) throws IOException {
            this(in.readInt(), in.readInt(), in.readInt(), in.readInt(),
                 in.readInt(), in.readInt(), in.readInt(), in.readInt(), in.readInt());
        }
    }

    static int packAtomic(int mode, int bassDbX2, int trebleDbX2,
                          int vocalDbX2, int drcStrength, int flags) {
        return (mode & 0xf)
                | (((bassDbX2 - TRIM_MIN) & 0x1f) << 4)
                | (((trebleDbX2 - TRIM_MIN) & 0x1f) << 9)
                | (((vocalDbX2 - TRIM_MIN) & 0x1f) << 14)
                | ((drcStrength & 0x7f) << 19)
                | (((flags & FLAG_USER_MASK) & 0x7) << 26);
    }

    static final Transport LOCAL_SOCKET = (cmd, value) -> {
        try (LocalSocket socket = new LocalSocket()) {
            socket.connect(ADDRESS);
            socket.setSoTimeout(2500);
            if (socket.getPeerCredentials().getUid() != 0) {
                throw new IOException("Untrusted QBS peer");
            }
            DataOutputStream out = new DataOutputStream(socket.getOutputStream());
            out.writeByte(cmd);
            out.writeInt(value);
            out.flush();
            return new State(new DataInputStream(socket.getInputStream()));
        }
    };

    private QbsClient() {}
}
