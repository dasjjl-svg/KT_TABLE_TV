package com.android.tv.settings.ct1105;

import android.Manifest;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothA2dp;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.UserManager;
import android.provider.Settings;
import android.util.AttributeSet;
import androidx.preference.Preference;
import androidx.preference.PreferenceCategory;
import androidx.preference.PreferenceManager;
import androidx.preference.PreferenceScreen;
import com.android.settingslib.bluetooth.CachedBluetoothDevice;
import com.android.tv.settings.accessories.AccessoryUtils;
import com.android.tv.settings.accessories.BluetoothAccessoryActivity;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** Keep the existing overlay class name. Opening a preview never starts discovery. */
public final class InlineBluetoothPreference extends Preference {
    private static final long SEARCH_MS = 60_000;
    private static final String BATTERY_CHANGED = "android.bluetooth.device.action.BATTERY_LEVEL_CHANGED";
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Map<BluetoothDevice, Preference> nearby = new HashMap<>();
    private final Map<BluetoothDevice, Preference> saved = new HashMap<>();
    private final Map<BluetoothDevice, Preference> retries = new HashMap<>();
    private final Map<BluetoothDevice, RemoteRow> remotes = new HashMap<>();
    private final Set<BluetoothDevice> unnamed = new HashSet<>();
    private final int icon;
    private BluetoothAdapter adapter;
    private BluetoothDevice pairing, connecting;
    private Preference localName, search, unnamedToggle;
    private boolean showUnnamed;
    private PreferenceCategory registered;
    private boolean receiving, scanning, ownScan, enableRequested;
    private PreferenceScreen devices;
    private BluetoothPane pane;

    public InlineBluetoothPreference(Context context, AttributeSet attrs) {
        super(context, attrs);
        icon = context.getResources().getIdentifier("ic_bluetooth", "drawable", context.getPackageName());
        setPersistent(false);
        // TwoPanel maps Right to a click for rows with both a preview fragment and an intent.
        // The click listener handles both Right and OK before AndroidX dispatches the fallback.
        setIntent(new Intent(Settings.ACTION_BLUETOOTH_SETTINGS));
        setOnPreferenceClickListener(pref -> {
            if (pane == null) openPane();
            return true;
        });
    }

    private void openPane() {
        // A separate hierarchy keeps discovery updates out of the network list and its focus order.
        devices = new PreferenceManager(getContext()).createPreferenceScreen(getContext());
        localName = row("local", "이 기기의 이름");
        localName.setSelectable(false);
        devices.addPreference(localName);
        search = row("scan", "페어링 가능한 기기");
        search.setOnPreferenceClickListener(pref -> {
            guarded(this::searchOrEnable);
            return true;
        });
        devices.addPreference(search);
        // Keep the toggle above the changing results so the next OK still targets the toggle.
        unnamedToggle = row("unnamed", "이름 없는 기기 보기");
        unnamedToggle.setVisible(false);
        unnamedToggle.setOnPreferenceClickListener(pref -> {
            if (pref == unnamedToggle && !unnamed.isEmpty()) {
                showUnnamed = !showUnnamed;
                updateVisibility();
            }
            return true;
        });
        devices.addPreference(unnamedToggle);
        registered = new PreferenceCategory(getContext(), null);
        registered.setTitle("등록된 기기");
        registered.setKey("ct1105_bt_registered");
        registered.setOrder(Integer.MAX_VALUE - 1); // Leave discovery results above saved devices.
        registered.setVisible(false);
        devices.addPreference(registered);
        pane = new BluetoothPane(devices, this::leavePanel, this::closePane);
        pane.show();
        guarded(this::start);
    }

    private void start() {
        String restriction = restriction();
        if (restriction == null) {
            BluetoothManager manager = getContext().getSystemService(BluetoothManager.class);
            adapter = manager == null ? null : manager.getAdapter();
        }
        showLocalName();
        if (restriction != null || adapter == null) {
            unavailable(restriction != null ? restriction : "블루투스 어댑터를 찾을 수 없습니다");
            return;
        }
        IntentFilter filter = new IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED);
        filter.addAction(BluetoothAdapter.ACTION_LOCAL_NAME_CHANGED);
        filter.addAction(BluetoothAdapter.ACTION_DISCOVERY_FINISHED);
        filter.addAction(BluetoothDevice.ACTION_FOUND);
        filter.addAction(BluetoothDevice.ACTION_BOND_STATE_CHANGED);
        filter.addAction(BluetoothDevice.ACTION_ALIAS_CHANGED);
        filter.addAction(BluetoothDevice.ACTION_NAME_CHANGED);
        filter.addAction(BluetoothDevice.ACTION_ACL_CONNECTED);
        filter.addAction(BluetoothDevice.ACTION_ACL_DISCONNECTED);
        filter.addAction(BluetoothAdapter.ACTION_CONNECTION_STATE_CHANGED);
        filter.addAction(BluetoothA2dp.ACTION_CONNECTION_STATE_CHANGED);
        filter.addAction(KtRemote.HID_STATE);
        filter.addAction(BATTERY_CHANGED);
        // Bluetooth broadcasts come from the privileged Bluetooth process, not the app UID.
        getContext().registerReceiver(events, filter, Manifest.permission.BLUETOOTH_PRIVILEGED,
                null, Context.RECEIVER_EXPORTED);
        receiving = true;
        adapterChanged(true);
    }

    private Preference row(String key, String title) {
        Preference pref = new Preference(getContext(), null);
        pref.setKey("ct1105_bt_" + key);
        pref.setPersistent(false);
        pref.setTitle(title);
        return pref;
    }

    private String restriction() {
        UserManager users = getContext().getSystemService(UserManager.class);
        if (users == null) return "사용자 설정을 확인할 수 없습니다";
        if (users.hasUserRestriction(UserManager.DISALLOW_BLUETOOTH)) {
            return "시스템 정책으로 블루투스 사용이 제한되어 있습니다";
        }
        if (users.hasUserRestriction(UserManager.DISALLOW_CONFIG_BLUETOOTH)) {
            return "관리자가 블루투스 설정 변경을 제한했습니다";
        }
        return null;
    }

    private void showLocalName() {
        String name = Settings.Global.getString(getContext().getContentResolver(), Settings.Global.DEVICE_NAME);
        localName.setSummary(blank(name) ? Build.MODEL : name.trim());
        if (adapter != null) {
            String bluetoothName = adapter.getName();
            if (!blank(bluetoothName)) localName.setSummary(bluetoothName.trim());
        }
    }

    private static boolean blank(String text) {
        return text == null || text.trim().isEmpty();
    }

    private void adapterChanged(boolean scan) {
        int state = adapter.getState();
        if (state != BluetoothAdapter.STATE_ON) {
            stopScan();
            clearDevices();
            boolean off = state == BluetoothAdapter.STATE_OFF;
            if (off) enableRequested = false;
            search.setTitle(off ? "블루투스 켜기" : "블루투스 전환 중…");
            search.setSummary(off ? "켜면 주변 기기를 검색합니다" : null);
            return;
        }
        enableRequested = false;
        showLocalName();
        search.setTitle("페어링 가능한 기기");
        for (BluetoothDevice device : adapter.getBondedDevices()) showDevice(device, null);
        if (scan) startScan();
        else showSearchStatus();
    }

    @SuppressWarnings("deprecation") // Platform TvSettings can enable the radio without another activity.
    private void searchOrEnable() {
        if (!receiving || pairing != null || connecting != null) return;
        if (adapter.getState() == BluetoothAdapter.STATE_OFF) {
            if (enableRequested) return;
            enableRequested = adapter.enable();
            search.setSummary(enableRequested ? "켜는 중…" : "켜지 못했습니다. 다시 시도하세요");
        } else if (adapter.isEnabled()) {
            if (scanning) stopScan();
            else startScan();
        }
    }

    private void startScan() {
        if (scanning || pairing != null || connecting != null) return;
        for (Preference pref : nearby.values()) devices.removePreference(pref);
        unnamed.removeAll(nearby.keySet());
        nearby.clear();
        showUnnamed = false;
        updateVisibility();
        // Reuse another client's discovery without acquiring the right to cancel it.
        boolean running = adapter.isDiscovering();
        ownScan = !running && adapter.startDiscovery();
        scanning = running || ownScan;
        if (!scanning) {
            search.setSummary("검색을 시작하지 못했습니다. 다시 시도하세요");
            return;
        }
        showSearchStatus();
        handler.postDelayed(timeout, SEARCH_MS);
    }

    private final Runnable timeout = this::stopScan;
    // Classic discovery finishes in shorter rounds. Keep the original deadline,
    // device rows, focus and visibility filter across those rounds.
    private final Runnable nextRound = () -> guarded(this::continueScan);

    private void continueScan() {
        if (!receiving || !scanning || ownScan || adapter.isDiscovering()) return;
        if (!adapter.isEnabled()) {
            adapterChanged(false);
            return;
        }
        ownScan = adapter.startDiscovery();
        // The Bluetooth service may still be finishing its previous inquiry.
        if (!ownScan) handler.postDelayed(nextRound, 1_000);
    }

    private void stopScan() {
        if (!scanning) return;
        boolean cancel = ownScan;
        finishScan();
        if (cancel) {
            try {
                adapter.cancelDiscovery();
            } catch (SecurityException ignored) {
                // Permission can be revoked while leaving Settings.
            }
        }
    }

    private void finishScan() {
        handler.removeCallbacks(timeout);
        handler.removeCallbacks(nextRound);
        scanning = ownScan = false;
        showSearchStatus();
    }

    private void showSearchStatus() {
        if (pairing != null) search.setSummary("페어링 중…");
        else if (connecting != null) search.setSummary("연결 중…");
        else if (scanning) search.setSummary("검색 중… · 선택하면 중지");
        else if (nearby.isEmpty()) search.setSummary("찾은 기기가 없습니다 · 다시 검색");
        else search.setSummary("다시 검색");
    }

    private boolean visible(BluetoothDevice device) {
        return showUnnamed || !unnamed.contains(device);
    }

    private void updateVisibility() {
        if (unnamed.isEmpty()) showUnnamed = false;
        unnamedToggle.setVisible(!unnamed.isEmpty());
        unnamedToggle.setTitle((showUnnamed ? "이름 없는 기기 숨기기" : "이름 없는 기기 보기")
                + " (" + unnamed.size() + ")");
        for (Map.Entry<BluetoothDevice, Preference> entry : nearby.entrySet()) {
            entry.getValue().setVisible(visible(entry.getKey()));
        }
        boolean anySaved = false;
        for (Map.Entry<BluetoothDevice, Preference> entry : saved.entrySet()) {
            BluetoothDevice device = entry.getKey();
            boolean show = visible(device);
            anySaved |= show;
            entry.getValue().setVisible(show);
            Preference retry = retries.get(device);
            if (retry != null) retry.setVisible(show);
            RemoteRow remote = remotes.get(device);
            if (remote != null) remote.action.setVisible(show);
        }
        registered.setVisible(anySaved);
    }

    private void showDevice(BluetoothDevice device, String advertised) {
        boolean bonded = device.getBondState() == BluetoothDevice.BOND_BONDED;
        String label = device.getAlias();
        if (blank(label)) label = device.getName();
        if (blank(label)) label = advertised;
        boolean missing = blank(label);
        boolean changed = missing ? unnamed.add(device) : unnamed.remove(device);
        if (missing) {
            String address = device.getAddress();
            label = "이름 없는 기기 · " + address.substring(Math.max(0, address.length() - 5));
        }
        label = label.trim().replace('\n', ' ').replace('\r', ' ');
        if (bonded) {
            Preference candidate = nearby.remove(device);
            if (candidate != null) devices.removePreference(candidate);
            Preference pref = saved.get(device);
            if (pref == null) {
                pref = row(device.getAddress(), label);
                saved.put(device, pref);
                registered.addPreference(pref);
            }
            // The left fragment still owns the preview, so open the native details host directly.
            pref.setIntent(new Intent(getContext(), BluetoothAccessoryActivity.class)
                    .putExtras(BluetoothAccessoryActivity.getArguments(device.getAddress(), label, icon)));
            pref.setTitle(label);
            showConnection(device, label, pref);
            if (KtRemote.bonded(device)) {
                RemoteRow remote = remotes.get(device);
                if (remote == null) {
                    remote = new RemoteRow(device, label);
                    remotes.put(device, remote);
                    remote.client.read();
                } else remote.rename(label);
            } else removeRemote(device);
            updateVisibility();
            return;
        }
        // Repeated discovery/name broadcasts update the same row without resetting D-pad focus.
        Preference pref = nearby.get(device);
        if (pref == null) {
            pref = row(device.getAddress(), label);
            pref.setOnPreferenceClickListener(clicked -> {
                guarded(() -> pair(device, clicked));
                return true;
            });
            nearby.put(device, pref);
            devices.addPreference(pref);
        }
        pref.setTitle(label);
        if (device.equals(pairing)) pref.setSummary("페어링 중…");
        if (changed) updateVisibility();
    }

    private final class RemoteRow implements KtRemoteGatt.Listener {
        final Preference action;
        final KtRemoteGatt client;
        private String name;
        private boolean finding;

        RemoteRow(BluetoothDevice device, String label) {
            action = row("locate_" + device.getAddress(), "리모컨 찾기");
            client = new KtRemoteGatt(getContext(), device, this);
            rename(label);
            action.setOnPreferenceClickListener(clicked -> {
                guarded(() -> {
                    if (!receiving || remotes.get(device) != this || !adapter.isEnabled()) return;
                    if (!finding && (pairing != null || connecting != null)) {
                        action.setSummary("연결을 마친 후 다시 시도하세요");
                        return;
                    }
                    stopScan();
                    for (RemoteRow other : remotes.values()) {
                        if (other != this && other.finding) other.client.stopFind();
                    }
                    client.toggleFind();
                });
                return true;
            });
            registered.addPreference(action);
        }

        void rename(String label) {
            name = label;
            action.setTitle((finding ? "찾기 중지" : "리모컨 찾기") + " · " + name);
        }

        @Override public void changed(int percent, boolean active, String message) {
            finding = active;
            rename(name);
            String battery = percent >= 0 ? "배터리 " + percent + "%" : "";
            action.setSummary(message.isEmpty() ? (battery.isEmpty() ? "배터리 정보 없음" : battery)
                    : (battery.isEmpty() ? message : battery + " · " + message));
        }
    }

    private void removeRemote(BluetoothDevice device) {
        RemoteRow removed = remotes.remove(device);
        if (removed != null) {
            removed.client.close();
            registered.removePreference(removed.action);
        }
    }

    private static String connectedProfile(CachedBluetoothDevice cached) {
        if (cached == null) return null;
        if (cached.isConnectedProfile(KtRemote.HID_HOST)) return "입력 기기 연결됨";
        if (cached.isConnectedProfile(BluetoothProfile.A2DP)) return "오디오 연결됨";
        return null;
    }

    private void showConnection(BluetoothDevice device, String label, Preference pref) {
        String profile = connectedProfile(KtRemote.cached(getContext(), device, false));
        if (profile != null) {
            pref.setSummary(profile);
            removeRetry(device);
            return;
        }
        // A BLE link used for battery reporting alone does not confirm HID input.
        pref.setSummary(AccessoryUtils.isConnected(device) ? "블루투스 링크 연결됨" : "페어링됨");
        Preference retry = retries.get(device);
        if (retry == null) {
            retry = row("retry_" + device.getAddress(), label);
            retry.setOnPreferenceClickListener(clicked -> {
                guarded(() -> reconnect(device, clicked));
                return true;
            });
            retries.put(device, retry);
            registered.addPreference(retry);
        }
        retry.setTitle(label + " 다시 연결");
        retry.setSummary(device.equals(connecting) ? "연결 중…" : null);
    }

    private void reconnect(BluetoothDevice device, Preference retry) {
        if (!receiving || !visible(device) || retry != retries.get(device) || pairing != null || connecting != null
                || !adapter.isEnabled() || device.getBondState() != BluetoothDevice.BOND_BONDED) return;
        CachedBluetoothDevice cached = KtRemote.cached(getContext(), device, true);
        if (cached == null) {
            retry.setSummary("기기 정보를 확인할 수 없습니다");
            return;
        }
        if (connectedProfile(cached) != null) {
            showDevice(device, null);
            return;
        }
        stopScan();
        // SettingsLib may already be connecting a locally bonded device.
        boolean busy = cached.isBusy();
        if (!adapter.isEnabled() || device.getBondState() != BluetoothDevice.BOND_BONDED
                || !device.equals(cached.getDevice())) return;
        connecting = device;
        retry.setSummary("연결 중…");
        showSearchStatus();
        handler.postDelayed(connectionTimeout, 15_000);
        if (!busy) cached.connect();
    }

    private void removeRetry(BluetoothDevice device) {
        if (device.equals(connecting)) {
            handler.removeCallbacks(connectionTimeout);
            connecting = null;
            showSearchStatus();
        }
        Preference retry = retries.remove(device);
        if (retry != null) registered.removePreference(retry);
    }

    private final Runnable connectionTimeout = () -> guarded(() -> {
        BluetoothDevice device = connecting;
        if (!receiving || device == null) return;
        connecting = null;
        if (!adapter.isEnabled()) adapterChanged(false);
        else {
            showSearchStatus();
            bondChanged(device);
            Preference retry = retries.get(device);
            if (retry != null) retry.setSummary("연결을 확인하지 못했습니다 · 다시 시도");
        }
    });

    private void pair(BluetoothDevice device, Preference pref) {
        if (!visible(device) || nearby.get(device) != pref || pairing != null || connecting != null || !adapter.isEnabled()) return;
        if (device.getBondState() != BluetoothDevice.BOND_NONE) return;
        stopScan();
        // The existing SettingsLib bond listener connects supported locally paired profiles.
        AccessoryUtils.getLocalBluetoothManager(getContext());
        if (device.createBond()) {
            pairing = device;
            pref.setSummary("페어링 중…");
            showSearchStatus();
            handler.postDelayed(bondTimeout, 45_000);
        } else {
            pref.setSummary("페어링 실패 · 다시 시도");
        }
    }

    // Recover the UI if a terminal broadcast is lost. Never remove or cancel a bond.
    private final Runnable bondTimeout = () -> guarded(() -> {
        BluetoothDevice device = pairing;
        if (!receiving || device == null) return;
        pairing = null;
        if (!adapter.isEnabled()) adapterChanged(false);
        else if (device.getBondState() == BluetoothDevice.BOND_BONDING) {
            Preference pref = nearby.get(device);
            if (pref != null) pref.setSummary("페어링 확인 대기 중 · 다시 검색 가능");
            showSearchStatus();
        } else bondChanged(device);
    });

    private void bondChanged(BluetoothDevice device) {
        int state = device.getBondState();
        if (state == BluetoothDevice.BOND_BONDING) return;
        if (device.equals(pairing)) {
            handler.removeCallbacks(bondTimeout);
            pairing = null;
        }
        if (state == BluetoothDevice.BOND_BONDED) {
            showDevice(device, null);
        } else {
            removeRetry(device);
            removeRemote(device);
            Preference removed = saved.remove(device);
            if (removed != null) registered.removePreference(removed);
            Preference pref = nearby.get(device);
            if (pref != null) pref.setSummary("페어링 실패 · 다시 시도");
            else unnamed.remove(device);
            updateVisibility();
        }
        showSearchStatus();
    }

    private final BroadcastReceiver events = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (receiving) guarded(() -> receive(intent));
        }
    };

    private void receive(Intent intent) {
        String action = intent.getAction();
        if (BluetoothAdapter.ACTION_STATE_CHANGED.equals(action)) {
            adapterChanged(enableRequested);
        } else if (BluetoothAdapter.ACTION_LOCAL_NAME_CHANGED.equals(action)) {
            showLocalName();
        } else if (BluetoothAdapter.ACTION_DISCOVERY_FINISHED.equals(action)) {
            if (scanning && !adapter.isDiscovering()) {
                ownScan = false;
                handler.removeCallbacks(nextRound);
                handler.postDelayed(nextRound, 350);
            }
        } else {
            BluetoothDevice device = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE, BluetoothDevice.class);
            if (device == null || !adapter.isEnabled()) return;
            if (BluetoothDevice.ACTION_FOUND.equals(action)) {
                if (scanning) showDevice(device, intent.getStringExtra(BluetoothDevice.EXTRA_NAME));
            } else if (BluetoothDevice.ACTION_BOND_STATE_CHANGED.equals(action)) {
                bondChanged(device);
            } else if ((device.equals(pairing) && device.getBondState() == BluetoothDevice.BOND_BONDED)
                    || (saved.containsKey(device) && device.getBondState() == BluetoothDevice.BOND_NONE)) {
                // A name or profile event can arrive before, or instead of, the terminal bond event.
                bondChanged(device);
            } else if (nearby.containsKey(device) || saved.containsKey(device)) {
                showDevice(device, intent.getStringExtra(BluetoothDevice.EXTRA_NAME));
                RemoteRow remote = remotes.get(device);
                if (remote != null && (KtRemote.HID_STATE.equals(action) || BATTERY_CHANGED.equals(action))
                        && pane != null && pane.hasWindowFocus()) remote.client.read();
            }
        }
    }

    private void guarded(Runnable action) {
        try {
            String reason = receiving ? restriction() : null;
            if (reason != null) unavailable(reason);
            else action.run();
        } catch (SecurityException e) {
            unavailable("블루투스 권한을 확인하세요");
        }
    }

    private void unavailable(String reason) {
        if (receiving) getContext().unregisterReceiver(events);
        receiving = false;
        stopScan();
        clearDevices();
        search.setTitle("페어링 가능한 기기");
        search.setSummary(reason);
        search.setSelectable(false);
    }

    private void leavePanel() {
        enableRequested = false;
        stopScan();
        for (RemoteRow remote : remotes.values()) remote.client.stopFind();
    }

    private void clearDevices() {
        for (RemoteRow remote : remotes.values()) remote.client.close();
        remotes.clear();
        for (Preference pref : nearby.values()) devices.removePreference(pref);
        nearby.clear();
        unnamed.clear();
        showUnnamed = false;
        unnamedToggle.setVisible(false);
        registered.removeAll();
        registered.setVisible(false);
        saved.clear();
        retries.clear();
        handler.removeCallbacks(bondTimeout);
        handler.removeCallbacks(connectionTimeout);
        pairing = connecting = null;
    }

    private void closePane() {
        if (receiving) getContext().unregisterReceiver(events);
        receiving = false;
        leavePanel();
        clearDevices();
        devices.removeAll();
        devices = null;
        pane = null;
        adapter = null;
        search = localName = unnamedToggle = null;
        registered = null;
    }

    @Override public void onDetached() {
        if (pane != null) pane.dismiss();
        super.onDetached();
    }
}
