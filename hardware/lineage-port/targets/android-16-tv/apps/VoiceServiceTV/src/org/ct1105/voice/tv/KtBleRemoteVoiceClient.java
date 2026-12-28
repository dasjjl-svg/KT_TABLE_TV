package org.ct1105.voice.tv;

import android.Manifest;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattDescriptor;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.BluetoothStatusCodes;
import android.content.Context;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import java.util.Arrays;
import java.util.Set;
import java.util.UUID;

/**
 * One bonded KT remote and one fresh GATT connection per utterance. All callbacks
 * are dispatched to the same handler and checked against the active connection.
 * FFF1 writes and CCCD writes must never overlap, even during cancellation.
 */
final class KtBleRemoteVoiceClient {
    private static final UUID SERVICE_UUID = UUID.fromString(VoicePolicy.UUID_KT_VOICE_SERVICE);
    private static final UUID START_UUID = UUID.fromString(VoicePolicy.UUID_KT_VOICE_START);
    private static final UUID RECV_UUID = UUID.fromString(VoicePolicy.UUID_KT_VOICE_RECV);
    private static final UUID CCCD_UUID = UUID.fromString(VoicePolicy.UUID_CLIENT_CHAR_CFG);
    private static final long SETUP_TIMEOUT_MS = 4500;
    private static final long STOP_TIMEOUT_MS = 750;

    private enum Phase {
        IDLE, CONNECTING, DISCOVERING, SUBSCRIBING, STARTING, RECEIVING, STOP_AFTER_START, STOPPING
    }

    private final Context context;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Object lock = new Object();
    private final VoicePolicy.ImaAdpcmState decoder = new VoicePolicy.ImaAdpcmState();
    private final byte[] pcm = new byte[VoicePolicy.MAX_PCM_BYTES];
    private final byte[] frame = new byte[VoicePolicy.KT_FRAME_PCM_BYTES];
    private int readPos;
    private int writePos;
    private boolean remoteEnded;
    private boolean failed;
    private BluetoothGatt activeGatt;
    private BluetoothGattCharacteristic startChar;
    private BluetoothGattCharacteristic recvChar;
    private BluetoothGattDescriptor cccd;
    private Phase phase = Phase.IDLE;
    private Runnable timeout;

    KtBleRemoteVoiceClient(Context context) {
        this.context = context.getApplicationContext();
    }

    private boolean hasPermissions() {
        return context.checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                == PackageManager.PERMISSION_GRANTED
                && (Build.VERSION.SDK_INT < 31
                || context.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)
                == PackageManager.PERMISSION_GRANTED);
    }

    // No scans or fallback to unrelated connected devices. If two remotes are
    // paired there is no reliable way to tell which microphone the user wants.
    private BluetoothDevice findCandidateRemote() {
        BluetoothManager manager = context.getSystemService(BluetoothManager.class);
        if (manager == null) return null;
        BluetoothAdapter adapter = manager.getAdapter();
        if (adapter == null || !adapter.isEnabled()) return null;
        Set<BluetoothDevice> devices = adapter.getBondedDevices();
        if (devices == null) return null;
        BluetoothDevice match = null;
        for (BluetoothDevice device : devices) {
            int type = device.getType();
            if ((type != BluetoothDevice.DEVICE_TYPE_LE && type != BluetoothDevice.DEVICE_TYPE_DUAL)
                    || device.getBondState() != BluetoothDevice.BOND_BONDED
                    || !VoicePolicy.isKtBleRemoteName(device.getName())) continue;
            if (match != null) return null;
            match = device;
        }
        return match;
    }

    boolean startSession() {
        synchronized (lock) {
            if (phase != Phase.IDLE) return false;
            clearAudioLocked();
            remoteEnded = failed = false;
            try {
                if (!hasPermissions()) return false;
                BluetoothDevice device = findCandidateRemote();
                if (device == null) return false;
                phase = Phase.CONNECTING;
                activeGatt = device.connectGatt(context, false, gattCallback,
                        BluetoothDevice.TRANSPORT_LE, BluetoothDevice.PHY_LE_1M_MASK, handler);
                if (activeGatt != null) {
                    armTimeoutLocked(SETUP_TIMEOUT_MS);
                    return true;
                }
            } catch (RuntimeException ignored) {
                // Permission revocation and an adapter going away can race any call.
            }
            releaseLocked();
            return false;
        }
    }

    private void clearAudioLocked() {
        Arrays.fill(pcm, 0, writePos, (byte) 0);
        Arrays.fill(frame, (byte) 0);
        readPos = writePos = 0;
        decoder.reset();
    }

    private void releaseLocked() {
        if (timeout != null) handler.removeCallbacks(timeout);
        timeout = null;
        BluetoothGatt gatt = activeGatt;
        activeGatt = null;
        phase = Phase.IDLE;
        startChar = recvChar = null;
        cccd = null;
        decoder.reset();
        if (gatt != null) {
            try { gatt.disconnect(); } catch (RuntimeException ignored) {}
            try { gatt.close(); } catch (RuntimeException ignored) {}
        }
    }

    private void armTimeoutLocked(long millis) {
        if (timeout != null) handler.removeCallbacks(timeout);
        timeout = new Runnable() {
            @Override public void run() {
                synchronized (lock) {
                    if (timeout != this) return;
                    if (phase == Phase.RECEIVING) {
                        // No first frame, or the remote kept talking beyond the limit.
                        finishLocked(writePos == 0);
                    } else if (phase == Phase.STOP_AFTER_START || phase == Phase.STOPPING) {
                        releaseLocked();
                    } else {
                        failLocked();
                    }
                }
            }
        };
        handler.postDelayed(timeout, millis);
    }

    private void failLocked() {
        if (!remoteEnded) remoteEnded = failed = true;
        releaseLocked();
    }

    private void finishLocked(boolean error) {
        remoteEnded = true;
        failed |= error;
        if (phase == Phase.STARTING) {
            phase = Phase.STOP_AFTER_START;
            armTimeoutLocked(STOP_TIMEOUT_MS);
        } else if (phase == Phase.RECEIVING) {
            sendStopLocked();
        } else if (phase != Phase.STOPPING && phase != Phase.STOP_AFTER_START) {
            releaseLocked();
        }
    }

    private void sendStopLocked() {
        phase = Phase.STOPPING;
        if (writeFlagLocked(false)) armTimeoutLocked(STOP_TIMEOUT_MS);
        else releaseLocked();
    }

    void stopSession() {
        synchronized (lock) {
            finishLocked(false);
            clearAudioLocked();
        }
    }

    void close() {
        synchronized (lock) {
            if (phase == Phase.RECEIVING) writeFlagLocked(false);
            remoteEnded = true;
            releaseLocked();
            clearAudioLocked();
        }
    }

    boolean hasReceivedAudio() {
        synchronized (lock) { return writePos > 0; }
    }

    boolean isRemoteUtteranceEnded() {
        // A last frame and the stop notification may both arrive between
        // readPcm() returning zero and this check on the recognition thread.
        synchronized (lock) { return remoteEnded && readPos == writePos; }
    }

    // Completed PCM survives a remote stop or disconnect until the caller drains
    // it. Return -1 for a failed session, 0 while waiting or after a clean stop.
    int readPcm(byte[] dst, int offset, int maxLen) {
        synchronized (lock) {
            if (dst == null || offset < 0 || maxLen < 0 || offset > dst.length - maxLen) return -1;
            int count = Math.min(writePos - readPos, maxLen) & ~1;
            if (count == 0) return failed ? -1 : 0;
            System.arraycopy(pcm, readPos, dst, offset, count);
            readPos += count;
            return count;
        }
    }

    @SuppressWarnings("deprecation")
    private boolean writeFlagLocked(boolean start) {
        byte[] cmd = { (byte) (start ? 1 : 0) };
        int type = (startChar.getProperties() & BluetoothGattCharacteristic.PROPERTY_WRITE) != 0
                ? BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                : BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE;
        try {
            if (Build.VERSION.SDK_INT >= 33) {
                return activeGatt.writeCharacteristic(startChar, cmd, type) == BluetoothStatusCodes.SUCCESS;
            }
            startChar.setWriteType(type);
            return startChar.setValue(cmd) && activeGatt.writeCharacteristic(startChar);
        } catch (RuntimeException err) {
            return false;
        }
    }

    private boolean beginCaptureLocked() {
        if (!hasPermissions() || activeGatt.getDevice().getBondState() != BluetoothDevice.BOND_BONDED) {
            return false;
        }
        phase = Phase.STARTING;
        return writeFlagLocked(true);
    }

    @SuppressWarnings("deprecation")
    private boolean subscribeLocked(BluetoothGatt gatt) {
        BluetoothGattService svc = gatt.getService(SERVICE_UUID);
        if (svc == null) return false;
        startChar = svc.getCharacteristic(START_UUID);
        recvChar = svc.getCharacteristic(RECV_UUID);
        if (startChar == null || recvChar == null
                || (startChar.getProperties() & (BluetoothGattCharacteristic.PROPERTY_WRITE
                    | BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE)) == 0
                || (recvChar.getProperties() & BluetoothGattCharacteristic.PROPERTY_NOTIFY) == 0
                || !gatt.setCharacteristicNotification(recvChar, true)) return false;
        cccd = recvChar.getDescriptor(CCCD_UUID);
        // The stock service registers locally only. Some remotes omit a CCCD.
        if (cccd == null) return beginCaptureLocked();
        phase = Phase.SUBSCRIBING;
        byte[] enable = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE;
        if (Build.VERSION.SDK_INT >= 33) {
            return gatt.writeDescriptor(cccd, enable) == BluetoothStatusCodes.SUCCESS;
        }
        return cccd.setValue(enable) && gatt.writeDescriptor(cccd);
    }

    private void onVoicePacket(BluetoothGatt gatt, BluetoothGattCharacteristic ch, byte[] value) {
        synchronized (lock) {
            if (gatt != activeGatt || ch != recvChar
                    || (phase != Phase.STARTING && phase != Phase.RECEIVING)) return;
            if (!hasPermissions()) {
                clearAudioLocked();
                finishLocked(true);
                return;
            }
            int result = VoicePolicy.decodeKtBleVoicePacket(value, decoder, frame, 0);
            if (result == VoicePolicy.KT_PACKET_END) {
                remoteEnded = true;
                releaseLocked();
            } else if (result == VoicePolicy.KT_PACKET_INVALID
                    || (result == VoicePolicy.KT_PACKET_START && writePos != 0)) {
                finishLocked(true);
            } else if (result > 0) {
                if (writePos == 0) armTimeoutLocked(VoicePolicy.MAX_SECONDS * 1000L);
                System.arraycopy(frame, 0, pcm, writePos, result);
                writePos += result;
                if (pcm.length - writePos < frame.length) finishLocked(false);
            }
        }
    }

    private final BluetoothGattCallback gattCallback = new BluetoothGattCallback() {
        @Override
        public void onConnectionStateChange(BluetoothGatt gatt, int status, int state) {
            synchronized (lock) {
                if (gatt != activeGatt) return;
                if (status != BluetoothGatt.GATT_SUCCESS || state == BluetoothProfile.STATE_DISCONNECTED) {
                    failLocked();
                } else if (phase == Phase.CONNECTING && state == BluetoothProfile.STATE_CONNECTED) {
                    phase = Phase.DISCOVERING;
                    try {
                        if (!gatt.discoverServices()) failLocked();
                    } catch (RuntimeException err) { failLocked(); }
                }
            }
        }

        @Override
        public void onServicesDiscovered(BluetoothGatt gatt, int status) {
            synchronized (lock) {
                if (gatt != activeGatt || phase != Phase.DISCOVERING) return;
                try {
                    if (status != BluetoothGatt.GATT_SUCCESS || !subscribeLocked(gatt)) failLocked();
                } catch (RuntimeException err) { failLocked(); }
            }
        }

        @Override
        public void onDescriptorWrite(BluetoothGatt gatt, BluetoothGattDescriptor descriptor, int status) {
            synchronized (lock) {
                if (gatt != activeGatt || phase != Phase.SUBSCRIBING || descriptor != cccd) return;
                try {
                    if (status != BluetoothGatt.GATT_SUCCESS || !beginCaptureLocked()) failLocked();
                } catch (RuntimeException err) { failLocked(); }
            }
        }

        @Override
        public void onCharacteristicWrite(BluetoothGatt gatt, BluetoothGattCharacteristic ch, int status) {
            synchronized (lock) {
                if (gatt != activeGatt || ch != startChar) return;
                if (phase == Phase.STOPPING) releaseLocked();
                else if (status != BluetoothGatt.GATT_SUCCESS) failLocked();
                else if (phase == Phase.STOP_AFTER_START) sendStopLocked();
                else if (phase == Phase.STARTING) phase = Phase.RECEIVING;
            }
        }

        @Override
        public void onCharacteristicChanged(BluetoothGatt gatt, BluetoothGattCharacteristic ch, byte[] value) {
            onVoicePacket(gatt, ch, value);
        }

        @Override
        @SuppressWarnings("deprecation")
        public void onCharacteristicChanged(BluetoothGatt gatt, BluetoothGattCharacteristic ch) {
            if (Build.VERSION.SDK_INT < 33) onVoicePacket(gatt, ch, ch.getValue());
        }
    };
}
