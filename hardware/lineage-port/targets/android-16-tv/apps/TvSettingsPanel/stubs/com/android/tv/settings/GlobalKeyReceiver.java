package com.android.tv.settings;

// Compile-only: keep the original non-KT pairing path.
public class GlobalKeyReceiver extends android.content.BroadcastReceiver {
    @Override public void onReceive(android.content.Context context, android.content.Intent intent) {
        throw new AssertionError();
    }
}
