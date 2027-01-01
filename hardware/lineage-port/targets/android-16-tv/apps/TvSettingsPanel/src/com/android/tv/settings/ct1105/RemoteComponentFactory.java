package com.android.tv.settings.ct1105;

import android.app.KeyguardManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.PowerManager;
import android.os.UserManager;
import android.view.InputDevice;
import android.view.KeyEvent;
import androidx.core.app.CoreComponentFactory;
import com.android.tv.settings.GlobalKeyReceiver;

/** Retain the platform global-key component and the original factory for every other component. */
public final class RemoteComponentFactory extends CoreComponentFactory {
    @Override public BroadcastReceiver instantiateReceiver(ClassLoader loader, String name, Intent intent)
            throws InstantiationException, IllegalAccessException, ClassNotFoundException {
        if (GlobalKeyReceiver.class.getName().equals(name)) return new PairingKey();
        return super.instantiateReceiver(loader, name, intent);
    }

    static final class PairingKey extends GlobalKeyReceiver {
        @Override public void onReceive(Context context, Intent intent) {
            if (!"android.intent.action.GLOBAL_BUTTON".equals(intent.getAction())) return;
            KeyEvent event = intent.getParcelableExtra(Intent.EXTRA_KEY_EVENT, KeyEvent.class);
            if (event == null || event.getKeyCode() != KeyEvent.KEYCODE_PAIRING) return;
            InputDevice input = event.getDevice();
            if (event.getScanCode() != 237 || input == null || !"hix5hd2-ir".equals(input.getName())) {
                super.onReceive(context, intent);
                return;
            }
            // The physical remote holds Home + OK for 3s and emits a dedicated NEC command.
            // Consume repeats and UP too, otherwise the generic picker also opens.
            if (event.getAction() != KeyEvent.ACTION_DOWN || event.getRepeatCount() != 0
                    || event.isCanceled() || input.isVirtual() || input.getId() != event.getDeviceId()
                    || (event.getFlags() & (KeyEvent.FLAG_FALLBACK | KeyEvent.FLAG_VIRTUAL_HARD_KEY)) != 0) return;
            PowerManager power = context.getSystemService(PowerManager.class);
            KeyguardManager keys = context.getSystemService(KeyguardManager.class);
            UserManager user = context.getSystemService(UserManager.class);
            if (power == null || !power.isInteractive() || keys == null || keys.isKeyguardLocked()
                    || user == null || !user.isUserUnlocked()) return;
            context.startActivity(new Intent(context, KtPairActivity.class)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP));
        }
    }
}
