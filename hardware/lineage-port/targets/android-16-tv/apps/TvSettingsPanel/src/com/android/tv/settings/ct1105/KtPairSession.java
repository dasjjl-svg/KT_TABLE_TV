package com.android.tv.settings.ct1105;

import android.Manifest;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanRecord;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Handler;
import android.os.Looper;
import com.android.settingslib.bluetooth.CachedBluetoothDevice;
import com.android.tv.settings.accessories.AccessoryUtils;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/** Finite, foreground-only registration initiated by the dedicated KT remote key. */
final class KtPairSession {
    interface Screen {
        void progress(String title, String detail);
        void choose(List<BluetoothDevice> devices);
        void failed(String explanation);
        void connected(BluetoothDevice device);
    }

    private enum Phase { NEW, ENABLE, SCAN, CHOOSE, BOND, HID, FINISHED }
    private final Context context;
    private final Screen screen;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Set<BluetoothDevice> candidates = new LinkedHashSet<>();
    private final Set<BluetoothDevice> seen = new LinkedHashSet<>();
    private BluetoothAdapter radio;
    private BluetoothLeScanner scanner;
    private BluetoothDevice target;
    private Phase phase = Phase.NEW;
    private boolean registered, ownDiscovery, sawBonding, requestedHid;
    private int ticks;

    KtPairSession(Context context, Screen screen) {
        this.context = context;
        this.screen = screen;
    }

    private void guarded(Runnable task) {
        if (phase == Phase.FINISHED) return;
        try {
            if (KtRemote.allowed(context)) task.run();
            else fail("현재 사용자에게 블루투스 설정 권한이 없습니다.");
        } catch (SecurityException e) {
            fail("TV 설정의 주변 기기 권한을 확인해 주세요.");
        } catch (IllegalStateException | IllegalArgumentException e) {
            fail("블루투스를 사용할 수 없습니다. 잠시 후 다시 시도해 주세요.");
        }
    }

    @SuppressWarnings("deprecation") // Same platform-signed Settings app as the manual scan.
    void start() {
        guarded(() -> {
            if (phase != Phase.NEW) return;
            BluetoothManager manager = context.getSystemService(BluetoothManager.class);
            radio = manager == null ? null : manager.getAdapter();
            if (radio == null) {
                fail("블루투스 어댑터가 없습니다.");
                return;
            }
            IntentFilter filter = new IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED);
            filter.addAction(BluetoothDevice.ACTION_FOUND);
            filter.addAction(BluetoothDevice.ACTION_NAME_CHANGED);
            filter.addAction(BluetoothDevice.ACTION_BOND_STATE_CHANGED);
            context.registerReceiver(events, filter, Manifest.permission.BLUETOOTH_PRIVILEGED,
                    null, Context.RECEIVER_EXPORTED);
            registered = true;
            AccessoryUtils.getLocalBluetoothManager(context);
            if (radio.isEnabled()) scan();
            else {
                phase = Phase.ENABLE;
                screen.progress("블루투스 켜는 중", "리모컨 연결을 준비하고 있어요.");
                if (radio.getState() != BluetoothAdapter.STATE_TURNING_ON && !radio.enable()) {
                    fail("블루투스를 켤 수 없습니다.");
                    return;
                }
                main.postDelayed(tick, 500);
            }
        });
    }

    private final BroadcastReceiver events = new BroadcastReceiver() {
        @Override public void onReceive(Context ctx, Intent intent) {
            guarded(() -> {
                if (BluetoothAdapter.ACTION_STATE_CHANGED.equals(intent.getAction())) {
                    if (phase == Phase.ENABLE && radio.isEnabled()) scan();
                    else if (phase != Phase.ENABLE && !radio.isEnabled()) fail("블루투스가 꺼졌습니다.");
                    return;
                }
                BluetoothDevice device = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE, BluetoothDevice.class);
                if (device == null) return;
                if (phase == Phase.SCAN && scanner == null && BluetoothDevice.ACTION_FOUND.equals(intent.getAction())) {
                    seen.add(device);
                    found(device, intent.getStringExtra(BluetoothDevice.EXTRA_NAME));
                } else if (phase == Phase.SCAN && BluetoothDevice.ACTION_NAME_CHANGED.equals(intent.getAction())
                        && seen.contains(device)) {
                    found(device, null);
                } else if (device.equals(target) && phase == Phase.BOND
                        && BluetoothDevice.ACTION_BOND_STATE_CHANGED.equals(intent.getAction())) {
                    bondState(true);
                }
            });
        }
    };

    private final ScanCallback le = new ScanCallback() {
        @Override public void onScanResult(int type, ScanResult result) {
            main.post(() -> guarded(() -> {
                if (phase != Phase.SCAN || scanner == null || result == null || !result.isConnectable()) return;
                ScanRecord record = result.getScanRecord();
                found(result.getDevice(), record == null ? null : record.getDeviceName());
            }));
        }
        @Override public void onScanFailed(int error) {
            main.post(() -> guarded(KtPairSession.this::classic));
        }
    };

    private void scan() {
        main.removeCallbacks(tick);
        phase = Phase.SCAN;
        screen.progress("KT 리모컨 검색 중", "리모컨을 TV 가까이에 두세요.");
        main.postDelayed(expireScan, 18_000);
        scanner = radio.getBluetoothLeScanner();
        if (scanner == null) {
            classic();
            return;
        }
        try {
            ScanSettings settings = new ScanSettings.Builder()
                    .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build();
            scanner.startScan(null, settings, le);
            main.postDelayed(fallback, 6_000);
        } catch (IllegalStateException | IllegalArgumentException e) {
            classic();
        }
    }

    private final Runnable fallback = () -> guarded(this::classic);
    private final Runnable expireScan = () -> guarded(() -> {
        if (phase == Phase.SCAN) decide();
    });
    private final Runnable settle = () -> guarded(this::decide);

    private void stopLe() {
        main.removeCallbacks(fallback);
        BluetoothLeScanner current = scanner;
        scanner = null;
        if (current != null) {
            try { current.stopScan(le); } catch (IllegalStateException | SecurityException ignored) {}
        }
    }

    private void classic() {
        if (phase != Phase.SCAN || !candidates.isEmpty() || ownDiscovery) return;
        stopLe();
        // Some remotes only appear through the same Android discovery used in Settings.
        if (radio.isDiscovering()) return;
        ownDiscovery = radio.startDiscovery();
        if (!ownDiscovery) fail("블루투스 검색을 시작할 수 없습니다.");
    }

    private void found(BluetoothDevice device, String advertised) {
        if (phase != Phase.SCAN || device == null) return;
        String known = device.getName();
        if (known != null && !known.trim().isEmpty() && !KtRemote.matches(known)) return;
        if (advertised != null && !advertised.trim().isEmpty() && !KtRemote.matches(advertised)) return;
        if (!KtRemote.matches(known) && !KtRemote.matches(advertised)) return;
        if (candidates.add(device) && candidates.size() == 1) {
            // Allow other matching remotes to be seen before choosing automatically.
            main.removeCallbacks(expireScan);
            main.postDelayed(settle, 1_800);
        }
    }

    private void stopSearch() {
        seen.clear();
        main.removeCallbacks(settle);
        main.removeCallbacks(expireScan);
        stopLe();
        if (ownDiscovery) {
            ownDiscovery = false;
            try { radio.cancelDiscovery(); } catch (IllegalStateException | SecurityException ignored) {}
        }
    }

    private void decide() {
        if (phase != Phase.SCAN) return;
        stopSearch();
        if (candidates.isEmpty()) {
            fail("호환 리모컨을 찾지 못했습니다. 홈과 확인을 동시에 3초간 눌러 주세요.");
            return;
        }
        phase = Phase.CHOOSE;
        if (candidates.size() == 1) select(candidates.iterator().next());
        else screen.choose(new ArrayList<>(candidates));
    }

    void select(BluetoothDevice device) {
        guarded(() -> {
            if (phase != Phase.CHOOSE || !candidates.contains(device)) return;
            String name = device.getName();
            if (!radio.isEnabled() || (name != null && !name.isEmpty() && !KtRemote.matches(name))) {
                fail("리모컨 정보를 다시 확인해 주세요.");
                return;
            }
            target = device;
            phase = Phase.BOND;
            ticks = 0;
            screen.progress("리모컨 등록 중", "확인 요청이 나타나면 화면의 안내를 따라 주세요.");
            int state = target.getBondState();
            if (state == BluetoothDevice.BOND_BONDED) {
                startHid();
                return;
            }
            sawBonding = state == BluetoothDevice.BOND_BONDING;
            if (!sawBonding && !target.createBond()
                    && target.getBondState() == BluetoothDevice.BOND_NONE) {
                fail("페어링을 시작하지 못했습니다.");
                return;
            }
            main.postDelayed(tick, 500);
        });
    }

    private void bondState(boolean broadcast) {
        int state = target.getBondState();
        if (state == BluetoothDevice.BOND_BONDED) startHid();
        else if (state == BluetoothDevice.BOND_BONDING) sawBonding = true;
        else if (broadcast || sawBonding) fail("리모컨 등록이 취소되었거나 실패했습니다.");
    }

    private void startHid() {
        main.removeCallbacks(tick);
        phase = Phase.HID;
        ticks = 0;
        screen.progress("입력 연결 중", "등록된 리모컨의 버튼 연결을 확인하고 있어요.");
        main.postDelayed(tick, 500);
    }

    private final Runnable tick = () -> guarded(this::poll);

    private void poll() {
        ticks++;
        if (phase == Phase.ENABLE) {
            if (radio.isEnabled()) scan();
            else if (ticks >= 20) fail("블루투스를 켜는 시간이 초과되었습니다.");
            else main.postDelayed(tick, 500);
            return;
        }
        if (!radio.isEnabled()) {
            fail("블루투스가 꺼졌습니다.");
            return;
        }
        if (phase == Phase.BOND) {
            bondState(false);
            if (phase != Phase.BOND) return;
            if (ticks >= 90) {
                fail("등록을 확인할 수 없습니다. 블루투스 설정에서 등록 상태를 확인해 주세요.");
                return;
            }
        } else if (phase == Phase.HID) {
            if (target.getBondState() != BluetoothDevice.BOND_BONDED) {
                fail("리모컨 등록이 해제되었습니다.");
                return;
            }
            CachedBluetoothDevice cached = KtRemote.cached(context, target, true);
            if (cached != null && KtRemote.bonded(target)) {
                if (cached.isConnectedProfile(KtRemote.HID_HOST)) {
                    close();
                    screen.connected(target);
                    return;
                }
                // The normal SettingsLib bond listener may already be connecting this device.
                if (ticks >= 5 && !requestedHid && !cached.isBusy() && target.equals(cached.getDevice())
                        && KtRemote.bonded(target)) {
                    requestedHid = true;
                    cached.connect();
                }
            }
            if (ticks >= 40) {
                fail("등록은 되었지만 버튼 연결을 확인하지 못했습니다. 등록된 기기에서 다시 연결해 주세요.");
                return;
            }
        } else return;
        main.postDelayed(tick, 500);
    }

    boolean waitingForBond() { return phase == Phase.BOND; }

    void close() {
        if (phase == Phase.FINISHED) return;
        phase = Phase.FINISHED;
        main.removeCallbacks(tick);
        stopSearch();
        if (registered) {
            registered = false;
            context.unregisterReceiver(events);
        }
    }

    private void fail(String explanation) {
        close();
        screen.failed(explanation);
    }
}
