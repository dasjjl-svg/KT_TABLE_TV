package org.ct1105.remotekeys.tv;

import android.media.AudioManager;
import android.os.Handler;
import android.view.InputDevice;
import android.view.KeyEvent;

/** The accessibility filter can receive just DOWN and UP, even for a long IR press. */
final class VolumeKeys {
    private static final int HOLD_MS = 400, STEP_MS = 110;
    private static final int STREAM = AudioManager.STREAM_MUSIC;
    private final RemoteKeysService service;
    private final Handler main;
    private final AudioManager audio;
    private final VolumeHud hud;
    private final Runnable repeat = this::repeat;
    private int heldDevice, heldKey, lastRepeat;
    private boolean heldCabinet;
    private long heldDown = -1;
    private int previousLevel;

    VolumeKeys(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
        audio = service.getSystemService(AudioManager.class);
        hud = new VolumeHud(service, main);
    }

    private static boolean cabinetVolume(KeyEvent event, InputDevice device) {
        return ((event.getScanCode() == 115 && event.getKeyCode() == KeyEvent.KEYCODE_VOLUME_UP)
                || (event.getScanCode() == 114 && event.getKeyCode() == KeyEvent.KEYCODE_VOLUME_DOWN))
                && CabinetKeys.isCabinetDevice(event, device);
    }

    boolean key(KeyEvent event) {
        int key = event.getKeyCode();
        boolean down = event.getAction() == KeyEvent.ACTION_DOWN && !event.isCanceled();
        if (heldDown != -1 && event.getDeviceId() == heldDevice) {
            if (heldKey == key && heldDown == event.getDownTime()) {
                if (heldCabinet && !cabinetVolume(event, event.getDevice())) return false;
                if (!down) cancel();
                else if (heldCabinet && event.getRepeatCount() > lastRepeat) {
                    // A lost cabinet UP must never leave a volume timer running.
                    lastRepeat = adjust(key, true) ? event.getRepeatCount() : Integer.MAX_VALUE;
                }
                return true;
            }
            if (down && event.getRepeatCount() == 0) cancel();
        }
        if (key != KeyEvent.KEYCODE_VOLUME_UP && key != KeyEvent.KEYCODE_VOLUME_DOWN
                && key != KeyEvent.KEYCODE_VOLUME_MUTE) return false;
        InputDevice device = event.getDevice();
        if (device == null || audio == null) return false;
        boolean cabinet = cabinetVolume(event, device);
        if (!cabinet && !"hix5hd2-ir".equals(device.getName())) return false;
        // Leave a cabinet sequence to Android if we did not accept its first DOWN.
        if (!down || event.getRepeatCount() != 0) return !cabinet;
        cancel();
        if (!adjust(key, false)) return false;
        heldDevice = event.getDeviceId();
        heldKey = key;
        heldDown = event.getDownTime();
        heldCabinet = cabinet;
        lastRepeat = 0;
        if (!cabinet && key != KeyEvent.KEYCODE_VOLUME_MUTE) main.postDelayed(repeat, HOLD_MS);
        return true;
    }

    private void repeat() {
        if (heldDown == -1 || !adjust(heldKey, true)) {
            cancel();
            return;
        }
        main.postDelayed(repeat, STEP_MS);
    }

    private boolean adjust(int key, boolean repeating) {
        try {
            if (!service.isUnlocked() || audio.isVolumeFixed()
                    || audio.getMode() != AudioManager.MODE_NORMAL) return false;
            int direction = key == KeyEvent.KEYCODE_VOLUME_MUTE ? AudioManager.ADJUST_TOGGLE_MUTE
                    : key == KeyEvent.KEYCODE_VOLUME_UP ? AudioManager.ADJUST_RAISE : AudioManager.ADJUST_LOWER;
            int level = audio.getStreamVolume(STREAM);
            if (repeating) {
                // Also stop if the output disappeared or ignored the previous step.
                if (InputDevice.getDevice(heldDevice) == null || level == previousLevel) return false;
                if (direction == AudioManager.ADJUST_RAISE ? level >= audio.getStreamMaxVolume(STREAM)
                        : level <= audio.getStreamMinVolume(STREAM)) return false;
            }
            audio.adjustStreamVolume(STREAM, direction, 0);
            previousLevel = level;
        } catch (RuntimeException unavailable) {
            return false;
        }
        hud.changed();
        return true;
    }

    private void cancel() {
        main.removeCallbacks(repeat);
        heldDown = -1;
    }

    void hide() {
        cancel();
        hud.hide();
    }
}
