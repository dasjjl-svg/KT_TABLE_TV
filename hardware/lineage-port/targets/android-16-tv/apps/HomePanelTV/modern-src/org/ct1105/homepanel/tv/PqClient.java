package org.ct1105.homepanel.tv;

import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;

/** Talks to the root ct1105_pqd helper over its private abstract UNIX socket. */
final class PqClient {
    private static final LocalSocketAddress ADDRESS = new LocalSocketAddress(
            "ct1105.pq.v1", LocalSocketAddress.Namespace.ABSTRACT);

    interface Transport {
        State send(char cmd, int value) throws IOException;
    }

    static final class State {
        final int status;
        final int preset;
        final int eyecare;
        final int brightness;
        final int contrast;
        final int saturation;
        final int hue;
        final int sharpness;
        final int flags;

        State(int status, int preset, int eyecare, int brightness, int contrast,
              int saturation, int hue, int sharpness, int flags) {
            this.status = status;
            this.preset = preset;
            this.eyecare = eyecare;
            this.brightness = brightness;
            this.contrast = contrast;
            this.saturation = saturation;
            this.hue = hue;
            this.sharpness = sharpness;
            this.flags = flags;
        }

        State(DataInputStream in) throws IOException {
            this(in.readInt(), in.readInt(), in.readInt(), in.readInt(),
                 in.readInt(), in.readInt(), in.readInt(), in.readInt(), in.readInt());
        }
    }

    static final Transport LOCAL_SOCKET = (cmd, value) -> {
        try (LocalSocket socket = new LocalSocket()) {
            socket.connect(ADDRESS);
            socket.setSoTimeout(2500);
            if (socket.getPeerCredentials().getUid() != 0) {
                throw new IOException("Untrusted PQ peer");
            }
            DataOutputStream out = new DataOutputStream(socket.getOutputStream());
            out.writeByte(cmd);
            out.writeInt(value);
            out.flush();
            return new State(new DataInputStream(socket.getInputStream()));
        }
    };

    private PqClient() {}
}
