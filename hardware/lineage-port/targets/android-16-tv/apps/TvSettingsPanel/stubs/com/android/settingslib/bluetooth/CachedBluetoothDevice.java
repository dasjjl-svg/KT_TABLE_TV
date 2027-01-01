package com.android.settingslib.bluetooth;

import android.bluetooth.BluetoothDevice;

public class CachedBluetoothDevice {
    public BluetoothDevice getDevice() { throw new AssertionError(); }
    public boolean isBusy() { throw new AssertionError(); }
    public boolean isConnectedProfile(int profileId) { throw new AssertionError(); }
    public void connect() { throw new AssertionError(); }
}
