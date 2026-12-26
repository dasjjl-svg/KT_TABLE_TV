package com.android.tv.settings.accessories;

import android.bluetooth.BluetoothDevice;
import android.content.Context;
import com.android.settingslib.bluetooth.LocalBluetoothManager;

public abstract class AccessoryUtils {
    public static boolean isConnected(BluetoothDevice device) { throw new AssertionError(); }
    public static LocalBluetoothManager getLocalBluetoothManager(Context context) { throw new AssertionError(); }
}
