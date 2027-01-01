package com.android.tv.settings.ct1105;

import android.bluetooth.BluetoothDevice;
import android.content.Context;
import android.os.UserManager;
import com.android.settingslib.bluetooth.CachedBluetoothDevice;
import com.android.settingslib.bluetooth.CachedBluetoothDeviceManager;
import com.android.settingslib.bluetooth.LocalBluetoothManager;
import com.android.tv.settings.accessories.AccessoryUtils;

final class KtRemote {
    static final int HID_HOST = 4;
    static final String HID_STATE = "android.bluetooth.input.profile.action.CONNECTION_STATE_CHANGED";

    private KtRemote() {}

    static boolean matches(String name) {
        return name != null && ("KT-GBOX-OH".equalsIgnoreCase(name.trim())
                || "GBOX BT RCU".equalsIgnoreCase(name.trim()));
    }

    static boolean bonded(BluetoothDevice device) {
        // Never route a GATT write based on the editable display alias.
        return device.getBondState() == BluetoothDevice.BOND_BONDED && matches(device.getName());
    }

    static boolean allowed(Context context) {
        UserManager users = context.getSystemService(UserManager.class);
        return users != null && users.isUserUnlocked()
                && !users.hasUserRestriction(UserManager.DISALLOW_BLUETOOTH)
                && !users.hasUserRestriction(UserManager.DISALLOW_CONFIG_BLUETOOTH);
    }

    static CachedBluetoothDevice cached(Context context, BluetoothDevice device, boolean add) {
        LocalBluetoothManager manager = AccessoryUtils.getLocalBluetoothManager(context);
        if (manager == null) return null;
        CachedBluetoothDeviceManager cache = manager.getCachedDeviceManager();
        if (cache == null) return null;
        CachedBluetoothDevice cached = cache.findDevice(device);
        if (cached == null && add) cached = cache.addDevice(device);
        return cached != null && device.equals(cached.getDevice()) ? cached : null;
    }
}
