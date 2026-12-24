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
import android.content.Context;
import android.content.pm.PackageManager;
import android.os.Build;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;

/**
 * Native GATT Voice client for KT GiGA Genie BLE Remotes (GBOX BT RCU / KT-GBOX-OH).
 *
 * Service 0xfff0:
 *   - 0xfff1 (WRITE): {0x01} start voice capture, {0x00} stop voice capture
 *   - 0xfff4 (NOTIFY): IMA-ADPCM 16 kHz mono voice stream
 */
final class KtBleRemoteVoiceClient {
    private static final UUID SERVICE_UUID = UUID.fromString(VoicePolicy.UUID_KT_VOICE_SERVICE);
    private static final UUID START_UUID = UUID.fromString(VoicePolicy.UUID_KT_VOICE_START);
    private static final UUID RECV_UUID = UUID.fromString(VoicePolicy.UUID_KT_VOICE_RECV);
    private static final UUID CCCD_UUID = UUID.fromString(VoicePolicy.UUID_CLIENT_CHAR_CFG);

    private static final int RING_CAPACITY = VoicePolicy.MAX_PCM_BYTES;

    private final Context context;
    private final Object lock = new Object();
    private final byte[] pcmRing = new byte[RING_CAPACITY];
    private final byte[] decodeScratch = new byte[2048];
    private final VoicePolicy.ImaAdpcmState adpcmState = new VoicePolicy.ImaAdpcmState();

    private BluetoothGatt activeGatt;
    private BluetoothDevice activeDevice;
    private BluetoothGattCharacteristic startChar;
    private BluetoothGattCharacteristic recvChar;
    private boolean gattReady;
    private boolean streaming;
    private boolean receivedAudio;
    private boolean remoteEnded;
    private int readPos;
    private int writePos;
    private int bufferedBytes;

    KtBleRemoteVoiceClient(Context context) {
        this.context = context.getApplicationContext();
    }

    private boolean hasBtConnectPermission() {
        if (Build.VERSION.SDK_INT >= 31) {
            return context.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)
                    == PackageManager.PERMISSION_GRANTED;
        }
        return true;
    }

    boolean startSession() {
        if (!hasBtConnectPermission()) return false;
        BluetoothManager bm = (BluetoothManager) context.getSystemService(Context.BLUETOOTH_SERVICE);
        if (bm == null) return false;
        BluetoothAdapter adapter = bm.getAdapter();
        if (adapter == null || !adapter.isEnabled()) return false;

        synchronized (lock) {
            adpcmState.reset();
            readPos = 0;
            writePos = 0;
            bufferedBytes = 0;
            receivedAudio = false;
            remoteEnded = false;
            streaming = true;

            if (activeGatt != null && gattReady && startChar != null) {
                writeStartFlagLocked(true);
                return true;
            }
        }

        BluetoothDevice candidate = findCandidateRemote(bm, adapter);
        if (candidate == null) {
            synchronized (lock) {
                streaming = false;
            }
            return false;
        }

        synchronized (lock) {
            if (activeGatt != null && (!candidate.equals(activeDevice) || !gattReady)) {
                releaseGattLocked(activeGatt, false);
            }
            if (activeGatt == null) {
                activeDevice = candidate;
                try {
                    activeGatt = candidate.connectGatt(
                            context, false, gattCallback, BluetoothDevice.TRANSPORT_LE);
                } catch (RuntimeException err) {
                    streaming = false;
                    activeDevice = null;
                    activeGatt = null;
                    return false;
                }
                if (activeGatt == null) {
                    streaming = false;
                    activeDevice = null;
                    return false;
                }
            }
            return true;
        }
    }

    private void releaseGattLocked(BluetoothGatt gatt, boolean endActiveUtterance) {
        if (gatt != null) {
            try { gatt.disconnect(); } catch (RuntimeException ignored) {}
            try { gatt.close(); } catch (RuntimeException ignored) {}
        }
        if (gatt == null || gatt == activeGatt) {
            if (endActiveUtterance && streaming && receivedAudio) {
                remoteEnded = true;
            }
            streaming = false;
            gattReady = false;
            startChar = null;
            recvChar = null;
            activeDevice = null;
            activeGatt = null;
        }
    }

    void stopSession() {
        synchronized (lock) {
            if (streaming && activeGatt != null && gattReady && startChar != null) {
                writeStartFlagLocked(false);
            }
            streaming = false;
        }
    }

    void close() {
        synchronized (lock) {
            releaseGattLocked(activeGatt, false);
        }
    }

    boolean hasReceivedAudio() {
        synchronized (lock) {
            return receivedAudio;
        }
    }

    boolean isRemoteUtteranceEnded() {
        synchronized (lock) {
            return remoteEnded;
        }
    }

    int readPcm(byte[] dst, int offset, int maxLen) {
        synchronized (lock) {
            if (bufferedBytes <= 0 || maxLen <= 0) return 0;
            int toRead = Math.min(bufferedBytes, maxLen) & ~1;
            if (toRead <= 0) return 0;
            int first = Math.min(toRead, RING_CAPACITY - readPos);
            System.arraycopy(pcmRing, readPos, dst, offset, first);
            if (first < toRead) {
                System.arraycopy(pcmRing, 0, dst, offset + first, toRead - first);
            }
            readPos = (readPos + toRead) % RING_CAPACITY;
            bufferedBytes -= toRead;
            return toRead;
        }
    }

    private BluetoothDevice findCandidateRemote(BluetoothManager bm, BluetoothAdapter adapter) {
        try {
            Set<BluetoothDevice> candidates = new LinkedHashSet<>();
            List<BluetoothDevice> gattDevs = bm.getConnectedDevices(BluetoothProfile.GATT);
            if (gattDevs != null) candidates.addAll(gattDevs);
            Set<BluetoothDevice> bonded = adapter.getBondedDevices();
            if (bonded != null) candidates.addAll(bonded);

            BluetoothDevice fallbackLe = null;
            for (BluetoothDevice dev : candidates) {
                int type = dev.getType();
                if (type != BluetoothDevice.DEVICE_TYPE_LE
                        && type != BluetoothDevice.DEVICE_TYPE_DUAL
                        && type != BluetoothDevice.DEVICE_TYPE_UNKNOWN) {
                    continue;
                }
                if (VoicePolicy.isKtBleRemoteName(dev.getName())) {
                    return dev;
                }
                if (fallbackLe == null && gattDevs != null && gattDevs.contains(dev)) {
                    fallbackLe = dev;
                }
            }
            return fallbackLe;
        } catch (RuntimeException err) {
            return null;
        }
    }

    @SuppressWarnings("deprecation")
    private void writeStartFlagLocked(boolean start) {
        if (activeGatt == null || startChar == null) return;
        byte[] cmd = new byte[]{(byte) (start ? 0x01 : 0x00)};
        try {
            if (Build.VERSION.SDK_INT >= 33) {
                activeGatt.writeCharacteristic(
                        startChar, cmd, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT);
            } else {
                startChar.setValue(cmd);
                activeGatt.writeCharacteristic(startChar);
            }
        } catch (RuntimeException ignored) {}
    }

    @SuppressWarnings("deprecation")
    private void enableRecvNotificationsLocked(BluetoothGatt gatt, BluetoothGattCharacteristic ch) {
        try {
            gatt.setCharacteristicNotification(ch, true);
            BluetoothGattDescriptor cccd = ch.getDescriptor(CCCD_UUID);
            if (cccd != null) {
                if (Build.VERSION.SDK_INT >= 33) {
                    gatt.writeDescriptor(cccd, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE);
                } else {
                    cccd.setValue(BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE);
                    gatt.writeDescriptor(cccd);
                }
            } else if (streaming) {
                writeStartFlagLocked(true);
            }
        } catch (RuntimeException ignored) {}
    }

    private void onVoicePacket(byte[] value) {
        if (value == null || value.length == 0) return;
        synchronized (lock) {
            if (!streaming) return;
            int res = VoicePolicy.decodeKtBleVoicePacket(value, adpcmState, decodeScratch, 0);
            if (res == VoicePolicy.KT_PACKET_END) {
                remoteEnded = true;
                return;
            }
            if (res <= 0) return;
            receivedAudio = true;
            int writable = Math.min(res, RING_CAPACITY - bufferedBytes) & ~1;
            if (writable <= 0) return;
            int first = Math.min(writable, RING_CAPACITY - writePos);
            System.arraycopy(decodeScratch, 0, pcmRing, writePos, first);
            if (first < writable) {
                System.arraycopy(decodeScratch, first, pcmRing, 0, writable - first);
            }
            writePos = (writePos + writable) % RING_CAPACITY;
            bufferedBytes += writable;
        }
    }

    private final BluetoothGattCallback gattCallback = new BluetoothGattCallback() {
        @Override
        public void onConnectionStateChange(BluetoothGatt gatt, int status, int newState) {
            synchronized (lock) {
                if (newState == BluetoothProfile.STATE_CONNECTED && status == BluetoothGatt.GATT_SUCCESS) {
                    boolean started = false;
                    try {
                        started = gatt.discoverServices();
                    } catch (RuntimeException ignored) {
                    }
                    if (!started) {
                        releaseGattLocked(gatt, true);
                    }
                } else if (newState == BluetoothProfile.STATE_DISCONNECTED || status != BluetoothGatt.GATT_SUCCESS) {
                    releaseGattLocked(gatt, true);
                }
            }
        }

        @Override
        public void onServicesDiscovered(BluetoothGatt gatt, int status) {
            if (status != BluetoothGatt.GATT_SUCCESS) {
                synchronized (lock) {
                    releaseGattLocked(gatt, true);
                }
                return;
            }
            BluetoothGattService svc = gatt.getService(SERVICE_UUID);
            if (svc == null) {
                synchronized (lock) {
                    releaseGattLocked(gatt, true);
                }
                return;
            }
            synchronized (lock) {
                startChar = svc.getCharacteristic(START_UUID);
                recvChar = svc.getCharacteristic(RECV_UUID);
                if (recvChar != null) {
                    gattReady = true;
                    enableRecvNotificationsLocked(gatt, recvChar);
                } else {
                    releaseGattLocked(gatt, true);
                }
            }
        }

        @Override
        public void onDescriptorWrite(BluetoothGatt gatt, BluetoothGattDescriptor descriptor, int status) {
            synchronized (lock) {
                if (streaming && gattReady && startChar != null && CCCD_UUID.equals(descriptor.getUuid())) {
                    writeStartFlagLocked(true);
                }
            }
        }

        @Override
        public void onCharacteristicChanged(BluetoothGatt gatt, BluetoothGattCharacteristic characteristic, byte[] value) {
            if (RECV_UUID.equals(characteristic.getUuid())) {
                onVoicePacket(value);
            }
        }

        @Override
        @SuppressWarnings("deprecation")
        public void onCharacteristicChanged(BluetoothGatt gatt, BluetoothGattCharacteristic characteristic) {
            if (Build.VERSION.SDK_INT < 33 && RECV_UUID.equals(characteristic.getUuid())) {
                onVoicePacket(characteristic.getValue());
            }
        }
    };
}
