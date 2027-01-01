package com.android.tv.settings.ct1105;

import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.BluetoothStatusCodes;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import java.util.UUID;

/** One short-lived GATT client per bonded remote. All state changes run on the main thread. */
final class KtRemoteGatt {
    interface Listener {
        void changed(int percent, boolean finding, String message);
    }

    private static UUID uuid(String id) {
        return UUID.fromString("0000" + id + "-0000-1000-8000-00805f9b34fb");
    }
    private static final UUID BATTERY = uuid("180f"), LEVEL = uuid("2a19");
    private static final UUID ALERT = uuid("1802"), LOCATE = uuid("2a06");
    private static final int READ = BluetoothGattCharacteristic.PROPERTY_READ;
    private static final int WRITE = BluetoothGattCharacteristic.PROPERTY_WRITE;
    private static final int FAST = BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE;
    private enum Step { IDLE, CONNECT, DISCOVER, READ_LEVEL, START, ACTIVE, STOP }

    private final Context context;
    private final BluetoothDevice device;
    private final Handler main = new Handler(Looper.getMainLooper());
    private BluetoothGatt link;
    private BluetoothGattCharacteristic active, locator;
    private Step step = Step.IDLE;
    private Listener listener;
    private boolean requested, closed;
    private int percent = -1;

    KtRemoteGatt(Context context, BluetoothDevice device, Listener listener) {
        this.context = context.getApplicationContext();
        this.device = device;
        this.listener = listener;
    }

    static int percent(byte[] value) {
        if (value == null || value.length != 1) return -1;
        int n = value[0] & 255;
        return n <= 100 ? n : -1;
    }

    private void display(String message) {
        if (!closed) listener.changed(percent, requested, message);
    }

    void read() {
        if (!closed && step == Step.IDLE) open();
    }

    boolean isIdle() { return step == Step.IDLE; }

    void toggleFind() {
        if (closed || step == Step.STOP || (step == Step.START && !requested)) return;
        if (requested) {
            stopFind();
            return;
        }
        requested = true;
        if (step == Step.IDLE) open();
        else display("찾기 준비 중…");
    }

    void stopFind() {
        requested = false;
        if (step == Step.ACTIVE) stopAlert();
        else if (step == Step.START) display("찾기 중지 중…");
        else if (step != Step.IDLE && step != Step.STOP) finish("");
    }

    void close() {
        closed = true;
        listener = null;
        stopFind();
    }

    private void move(Step next, int millis) {
        main.removeCallbacks(deadline);
        step = next;
        if (millis > 0) main.postDelayed(deadline, millis);
    }

    private final Runnable deadline = this::expired;

    private void expired() {
        if (step == Step.START || step == Step.ACTIVE) stopAlert();
        else if (step == Step.STOP) finish("중지 응답 없음");
        else if (step == Step.READ_LEVEL && requested) {
            // A stuck read may still own the GATT queue. Reopen once for the pending locator.
            BluetoothGatt old = link;
            link = null;
            try { old.close(); } catch (SecurityException | IllegalStateException ignored) {}
            open();
        }
        else finish("리모컨 응답 없음");
    }

    private void open() {
        try {
            if (!KtRemote.allowed(context) || !KtRemote.bonded(device)) {
                finish("리모컨 등록 상태를 확인하세요");
                return;
            }
            move(Step.CONNECT, 8_000);
            display(requested ? "찾기 준비 중…" : "배터리 확인 중…");
            link = device.connectGatt(context, false, callbacks, BluetoothDevice.TRANSPORT_LE);
            if (link == null) finish("리모컨 연결 실패");
        } catch (SecurityException | IllegalStateException | IllegalArgumentException e) {
            finish("블루투스 연결을 확인하세요");
        }
    }

    private void finish(String message) {
        move(Step.IDLE, 0);
        BluetoothGatt old = link;
        link = null;
        active = locator = null;
        requested = false;
        if (old != null) {
            // close() releases this app's client only. Do not disconnect the input profile.
            try { old.close(); } catch (SecurityException | IllegalStateException ignored) {}
        }
        display(message);
    }

    // Prefer the assigned service. Like KT's client, also accept a unique matching
    // characteristic in another service. Never write an ambiguous characteristic.
    static BluetoothGattCharacteristic find(BluetoothGatt gatt, UUID service, UUID id, int props) {
        BluetoothGattCharacteristic result = null;
        boolean ambiguous = false;
        for (BluetoothGattService s : gatt.getServices()) {
            for (BluetoothGattCharacteristic ch : s.getCharacteristics()) {
                if (!id.equals(ch.getUuid()) || (ch.getProperties() & props) == 0) continue;
                if (service.equals(s.getUuid())) return ch;
                if (result != null) ambiguous = true;
                result = ch;
            }
        }
        return ambiguous ? null : result;
    }

    private void services() {
        locator = find(link, ALERT, LOCATE, WRITE | FAST);
        if (requested) {
            startAlert();
            return;
        }
        active = find(link, BATTERY, LEVEL, READ);
        if (active == null) {
            finish("배터리 정보 없음");
            return;
        }
        move(Step.READ_LEVEL, 4_000);
        if (!link.readCharacteristic(active)) finish("배터리 조회 실패");
    }

    private boolean write(int value) {
        if (link == null || locator == null) return false;
        try {
            if (!device.equals(link.getDevice()) || !KtRemote.bonded(device)
                    || (value == 1 && (closed || !requested || !KtRemote.allowed(context)))) return false;
            int type = (locator.getProperties() & FAST) != 0
                    ? BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
                    : BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT;
            return link.writeCharacteristic(locator, new byte[]{(byte) value}, type)
                    == BluetoothStatusCodes.SUCCESS;
        } catch (IllegalStateException | IllegalArgumentException | SecurityException e) {
            return false;
        }
    }

    private void startAlert() {
        if (locator == null) {
            finish("찾기를 지원하지 않는 리모컨입니다");
            return;
        }
        move(Step.START, 3_000);
        if (!write(1)) finish("찾기 시작 실패");
    }

    private void stopAlert() {
        requested = false;
        move(Step.STOP, 2_000);
        display("찾기 중지 중…");
        if (!write(0)) finish("찾기 중지 요청 실패");
    }

    private void post(BluetoothGatt client, Runnable work) {
        main.post(() -> {
            if (client != link || link == null) return;
            try {
                work.run();
            } catch (SecurityException | IllegalStateException | IllegalArgumentException e) {
                if (step == Step.START || step == Step.ACTIVE) stopAlert();
                else finish("리모컨 통신 실패");
            }
        });
    }

    private final BluetoothGattCallback callbacks = new BluetoothGattCallback() {
        @Override public void onConnectionStateChange(BluetoothGatt client, int status, int state) {
            post(client, () -> {
                if (status != BluetoothGatt.GATT_SUCCESS || state == BluetoothProfile.STATE_DISCONNECTED) {
                    finish("리모컨 연결 끊김");
                } else if (state == BluetoothProfile.STATE_CONNECTED && step == Step.CONNECT) {
                    move(Step.DISCOVER, 5_000);
                    if (!client.discoverServices()) finish("리모컨 기능 확인 실패");
                }
            });
        }

        @Override public void onServicesDiscovered(BluetoothGatt client, int status) {
            post(client, () -> {
                if (step != Step.DISCOVER) return;
                if (status == BluetoothGatt.GATT_SUCCESS && KtRemote.bonded(device)) services();
                else finish("리모컨 기능 확인 실패");
            });
        }

        @Override public void onCharacteristicRead(BluetoothGatt client, BluetoothGattCharacteristic ch,
                byte[] value, int status) {
            int result = status == BluetoothGatt.GATT_SUCCESS ? percent(value) : -1;
            post(client, () -> {
                if (step != Step.READ_LEVEL || ch != active) return;
                percent = result;
                if (requested) startAlert();
                else finish(result < 0 ? "배터리 정보 없음" : "");
            });
        }

        @Override public void onCharacteristicWrite(BluetoothGatt client, BluetoothGattCharacteristic ch,
                int status) {
            post(client, () -> {
                if (ch != locator) return;
                if (step == Step.START) {
                    if (status != BluetoothGatt.GATT_SUCCESS) finish("찾기 시작 실패");
                    else if (!requested || closed) stopAlert();
                    else {
                        move(Step.ACTIVE, 12_000);
                        display("찾는 중 · 12초 후 자동 중지");
                    }
                } else if (step == Step.STOP) {
                    finish(status == BluetoothGatt.GATT_SUCCESS ? "" : "찾기 중지 실패");
                }
            });
        }
    };
}
