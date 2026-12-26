package com.android.tv.settings.ct1105;

import android.Manifest;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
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
import android.view.View;
import android.view.ViewTreeObserver;
import androidx.fragment.app.Fragment;
import androidx.preference.Preference;
import androidx.preference.PreferenceCategory;
import androidx.preference.PreferenceGroup;
import com.android.tv.settings.accessories.AccessoryUtils;
import com.android.tv.settings.accessories.BluetoothAccessoryFragment;
import java.util.HashMap;
import java.util.Map;

/** An expandable row in NetworkFragment. Opening a preview never starts discovery. */
public final class InlineBluetoothPreference extends PreferenceGroup {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Map<BluetoothDevice, Preference> nearby = new HashMap<>();
    private final Map<BluetoothDevice, Preference> saved = new HashMap<>();
    private final int icon;
    private BluetoothAdapter adapter;
    private BluetoothDevice pairing;
    private Preference localName, search;
    private PreferenceCategory registered;
    private boolean receiving, scanning, ownScan, enableRequested;
    private View panel;

    public InlineBluetoothPreference(Context context, AttributeSet attrs) {
        super(context, attrs, context.getResources().getIdentifier(
                "preferenceStyle", "attr", context.getPackageName()));
        icon = context.getResources().getIdentifier("ic_bluetooth", "drawable", context.getPackageName());
        setPersistent(false);
        setOnPreferenceClickListener(pref -> {
            if (search == null) guarded(this::expand);
            else collapse();
            return true;
        });
    }

    private void expand() {
        setSummary("접기");
        localName = row("local", "이 기기의 이름");
        localName.setSelectable(false);
        addPreference(localName);
        search = row("scan", "페어링 가능한 기기");
        search.setOnPreferenceClickListener(pref -> {
            guarded(this::searchOrEnable);
            return true;
        });
        addPreference(search);
        registered = new PreferenceCategory(getContext(), null);
        registered.setTitle("등록된 기기");
        registered.setKey("ct1105_bt_registered");
        registered.setOrder(Integer.MAX_VALUE - 1); // Leave discovery results above saved devices.
        registered.setVisible(false);
        addPreference(registered);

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
        // TwoPanel can keep NetworkFragment attached as a preview after Back.
        Object host = getPreferenceManager().getOnPreferenceTreeClickListener();
        if (host instanceof Fragment) panel = ((Fragment) host).getView();
        if (panel != null) {
            panel.getViewTreeObserver().addOnGlobalFocusChangeListener(focus);
            panel.getViewTreeObserver().addOnWindowFocusChangeListener(window);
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
        if (!receiving || pairing != null) return;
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
        if (scanning || pairing != null) return;
        for (Preference pref : nearby.values()) removePreference(pref);
        nearby.clear();
        // Reuse another client's discovery without acquiring the right to cancel it.
        boolean running = adapter.isDiscovering();
        ownScan = !running && adapter.startDiscovery();
        scanning = running || ownScan;
        if (!scanning) {
            search.setSummary("검색을 시작하지 못했습니다. 다시 시도하세요");
            return;
        }
        showSearchStatus();
        handler.postDelayed(timeout, 30_000);
    }

    private final Runnable timeout = this::stopScan;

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
        scanning = ownScan = false;
        showSearchStatus();
    }

    private void showSearchStatus() {
        if (scanning) search.setSummary("검색 중… · 선택하면 중지");
        else if (nearby.isEmpty()) search.setSummary("찾은 기기가 없습니다 · 다시 검색");
        else search.setSummary("다시 검색");
    }

    private void showDevice(BluetoothDevice device, String advertised) {
        boolean bonded = device.getBondState() == BluetoothDevice.BOND_BONDED;
        String label = device.getAlias();
        if (blank(label)) label = device.getName();
        if (blank(label)) label = advertised;
        if (blank(label)) {
            String address = device.getAddress();
            label = "이름 없는 기기 · " + address.substring(Math.max(0, address.length() - 5));
        }
        label = label.trim().replace('\n', ' ').replace('\r', ' ');
        if (bonded) {
            Preference candidate = nearby.remove(device);
            if (candidate != null) removePreference(candidate);
            Preference pref = saved.get(device);
            if (pref == null) {
                pref = row(device.getAddress(), label);
                pref.setIcon(icon);
                pref.setFragment(BluetoothAccessoryFragment.class.getName());
                saved.put(device, pref);
                registered.addPreference(pref);
                registered.setVisible(true);
            }
            BluetoothAccessoryFragment.prepareArgs(pref.getExtras(), device.getAddress(), label, icon);
            pref.setTitle(label);
            pref.setSummary(AccessoryUtils.isConnected(device) ? "연결됨" : "페어링됨");
            return;
        }
        // Repeated discovery/name broadcasts update the same row without resetting D-pad focus.
        Preference pref = nearby.get(device);
        if (pref == null) {
            pref = row(device.getAddress(), label);
            pref.setIcon(icon);
            pref.setOnPreferenceClickListener(clicked -> {
                guarded(() -> pair(device, clicked));
                return true;
            });
            nearby.put(device, pref);
            addPreference(pref);
        }
        pref.setTitle(label);
        if (device.equals(pairing)) pref.setSummary("페어링 중…");
    }

    private void pair(BluetoothDevice device, Preference pref) {
        if (nearby.get(device) != pref || pairing != null || !adapter.isEnabled()) return;
        if (device.getBondState() != BluetoothDevice.BOND_NONE) return;
        stopScan();
        // The existing SettingsLib bond listener connects supported locally paired profiles.
        AccessoryUtils.getLocalBluetoothManager(getContext());
        if (device.createBond()) {
            pairing = device;
            pref.setSummary("페어링 중…");
        } else {
            pref.setSummary("페어링 실패 · 다시 시도");
        }
    }

    private void bondChanged(BluetoothDevice device) {
        int state = device.getBondState();
        if (state == BluetoothDevice.BOND_BONDING) return;
        if (device.equals(pairing)) pairing = null;
        if (state == BluetoothDevice.BOND_BONDED) {
            showDevice(device, null);
        } else {
            Preference removed = saved.remove(device);
            if (removed != null) registered.removePreference(removed);
            registered.setVisible(!saved.isEmpty());
            Preference pref = nearby.get(device);
            if (pref != null) pref.setSummary("페어링 실패 · 다시 시도");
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
            if (scanning) finishScan();
        } else {
            BluetoothDevice device = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE, BluetoothDevice.class);
            if (device == null || !adapter.isEnabled()) return;
            if (BluetoothDevice.ACTION_FOUND.equals(action)) {
                if (scanning) showDevice(device, intent.getStringExtra(BluetoothDevice.EXTRA_NAME));
            } else if (BluetoothDevice.ACTION_BOND_STATE_CHANGED.equals(action)) {
                bondChanged(device);
            } else if (nearby.containsKey(device) || saved.containsKey(device)) {
                showDevice(device, null);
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

    private final ViewTreeObserver.OnGlobalFocusChangeListener focus = (before, after) -> {
        if (after != null && panel != null && !panel.hasFocus()) leavePanel();
    };
    private final ViewTreeObserver.OnWindowFocusChangeListener window = focused -> {
        if (!focused) leavePanel();
    };

    private void leavePanel() {
        enableRequested = false;
        stopScan();
    }

    private void clearDevices() {
        for (Preference pref : nearby.values()) removePreference(pref);
        nearby.clear();
        registered.removeAll();
        registered.setVisible(false);
        saved.clear();
        pairing = null;
    }

    private void collapse() {
        if (receiving) getContext().unregisterReceiver(events);
        receiving = false;
        if (panel != null && panel.getViewTreeObserver().isAlive()) {
            panel.getViewTreeObserver().removeOnGlobalFocusChangeListener(focus);
            panel.getViewTreeObserver().removeOnWindowFocusChangeListener(window);
        }
        leavePanel();
        panel = null;
        clearDevices();
        removeAll();
        adapter = null;
        search = localName = null;
        registered = null;
        setSummary(null);
    }

    @Override public void onDetached() {
        if (search != null) collapse();
        super.onDetached();
    }
}
