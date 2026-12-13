package org.ct1105.input.tv;

import android.view.InputDevice;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;

public final class KeyRoutingTest {
    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) {
        int sources = InputDevice.SOURCE_KEYBOARD | InputDevice.SOURCE_DPAD;
        boolean usb = RemoteHangulService.usesCharacterKeyboard(8,
                InputDevice.KEYBOARD_TYPE_ALPHABETIC, sources);
        boolean virtual = RemoteHangulService.usesCharacterKeyboard(KeyCharacterMap.VIRTUAL_KEYBOARD,
                InputDevice.KEYBOARD_TYPE_NONE, InputDevice.SOURCE_KEYBOARD);
        boolean remote = RemoteHangulService.usesCharacterKeyboard(2,
                InputDevice.KEYBOARD_TYPE_NON_ALPHABETIC, sources);
        boolean explicitDpad = RemoteHangulService.usesCharacterKeyboard(KeyCharacterMap.VIRTUAL_KEYBOARD,
                InputDevice.KEYBOARD_TYPE_ALPHABETIC, InputDevice.SOURCE_DPAD);
        check(usb && virtual && !remote && !explicitDpad, "keyboard and DPAD identification");
        for (int digit = 0; digit <= 9; digit++) {
            for (int base : new int[]{KeyEvent.KEYCODE_0, KeyEvent.KEYCODE_NUMPAD_0}) {
                int code = base + digit;
                check(RemoteHangulService.multiTapDigit(code, usb, false) == -1, "USB literal");
                check(RemoteHangulService.multiTapDigit(code, virtual, false) == -1, "virtual literal");
                check(RemoteHangulService.multiTapDigit(code, usb, true) == -1, "shifted symbol");
                check(RemoteHangulService.multiTapDigit(code, remote, false) == digit, "remote digit");
                check(RemoteHangulService.multiTapDigit(code, remote, true) == -1, "shifted remote");
            }
        }
        check(RemoteHangulService.activatesCell(KeyEvent.KEYCODE_DPAD_CENTER, true), "remote OK");
        check(RemoteHangulService.activatesCell(KeyEvent.KEYCODE_ENTER, remote), "remote enter");
        check(!RemoteHangulService.activatesCell(KeyEvent.KEYCODE_ENTER, usb), "keyboard enter");
        check(!RemoteHangulService.activatesCell(KeyEvent.KEYCODE_NUMPAD_ENTER, virtual), "numpad enter");

        RemoteHangulService.HandledKeys keys = new RemoteHangulService.HandledKeys();
        keys.remember(2, KeyEvent.KEYCODE_3, 100L);
        keys.remember(-1, KeyEvent.KEYCODE_3, 101L);
        keys.remember(-1, KeyEvent.KEYCODE_4, 102L);
        check(!keys.release(-1, KeyEvent.KEYCODE_3, 100L), "another device's key-up");
        check(!keys.release(-1, KeyEvent.KEYCODE_3, 120L), "unhandled or stale key-up");
        check(keys.release(-1, KeyEvent.KEYCODE_3, 101L), "matched press");
        check(!keys.release(-1, KeyEvent.KEYCODE_3, 101L), "one release only");
        check(keys.release(2, KeyEvent.KEYCODE_3, 100L), "overlapping remote key");
        check(keys.release(-1, KeyEvent.KEYCODE_4, 102L), "overlapping keyboard key");
        System.out.println("Keyboard, virtual input, shifted keys, remote pad and matched key-up passed");
    }
}
