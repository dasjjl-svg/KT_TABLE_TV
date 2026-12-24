package org.ct1105.input.tv;

import android.text.InputType;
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
                // In Hangul mode, even KEYBOARD_TYPE_ALPHABETIC / VIRTUAL_KEYBOARD remotes compose Chunjiin digits
                check(RemoteHangulService.multiTapDigit(code, usb, false, KeyboardModel.Mode.KOREAN) == digit,
                        "alphabetic Hangul Chunjiin digit");
                check(RemoteHangulService.multiTapDigit(code, virtual, false, KeyboardModel.Mode.KOREAN) == digit,
                        "virtual Hangul Chunjiin digit");
                check(RemoteHangulService.multiTapDigit(code, remote, false, KeyboardModel.Mode.KOREAN) == digit,
                        "remote Hangul Chunjiin digit");
                check(RemoteHangulService.multiTapDigit(code, usb, true, KeyboardModel.Mode.KOREAN) == -1,
                        "shifted symbol in Hangul mode");
                // In English mode, physical/virtual character keyboards type literal digits while remotes multi-tap
                check(RemoteHangulService.multiTapDigit(code, usb, false, KeyboardModel.Mode.ENGLISH) == -1, "USB literal");
                check(RemoteHangulService.multiTapDigit(code, virtual, false, KeyboardModel.Mode.ENGLISH) == -1, "virtual literal");
                check(RemoteHangulService.multiTapDigit(code, usb, true, KeyboardModel.Mode.ENGLISH) == -1, "shifted symbol");
                check(RemoteHangulService.multiTapDigit(code, remote, false, KeyboardModel.Mode.ENGLISH) == digit, "remote digit");
                check(RemoteHangulService.multiTapDigit(code, remote, true, KeyboardModel.Mode.ENGLISH) == -1, "shifted remote");
            }
        }
        check(RemoteHangulService.isDirectStarOrPound(KeyEvent.KEYCODE_STAR, false), "star key unshifted");
        check(RemoteHangulService.isDirectStarOrPound(KeyEvent.KEYCODE_POUND, false), "pound key unshifted");
        check(!RemoteHangulService.isDirectStarOrPound(KeyEvent.KEYCODE_STAR, true), "star key shifted");

        // Initial editor mode defaults to ENGLISH for URI/URL/email/password and KOREAN for normal text
        check(RemoteHangulService.initialModeForEditor(
                InputType.TYPE_CLASS_TEXT, null, null, null, "ko_KR") == KeyboardModel.Mode.KOREAN, "normal text Korean");
        check(RemoteHangulService.initialModeForEditor(
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI, null, null, null, "ko_KR")
                == KeyboardModel.Mode.ENGLISH, "URI defaults to English");
        check(RemoteHangulService.initialModeForEditor(
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD, null, null, null, "ko_KR")
                == KeyboardModel.Mode.ENGLISH, "password defaults to English");
        check(RemoteHangulService.initialModeForEditor(
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD, null, null, null, "ko_KR")
                == KeyboardModel.Mode.ENGLISH, "visible password defaults to English");
        check(RemoteHangulService.initialModeForEditor(
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS, null, null, null, "ko_KR")
                == KeyboardModel.Mode.ENGLISH, "email defaults to English");
        check(RemoteHangulService.initialModeForEditor(
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_WEB_EDIT_TEXT,
                "https://example.com", null, null, "ko_KR") == KeyboardModel.Mode.ENGLISH,
                "web URL field defaults to English");
        check(RemoteHangulService.initialModeForEditor(
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_WEB_EDIT_TEXT,
                "검색어를 입력하세요", null, null, "ko_KR") == KeyboardModel.Mode.KOREAN,
                "web search field stays Korean");
        check(RemoteHangulService.initialModeForEditor(
                InputType.TYPE_CLASS_NUMBER, null, null, null, "ko_KR") == KeyboardModel.Mode.SYMBOLS,
                "number field defaults to Symbols");

        // Dialog D-pad focus-trap prevention: passive keypad does not trap UP/DOWN/LEFT/RIGHT/ENTER
        KeyboardModel navModel = new KeyboardModel();
        check(!navModel.isKeypadFocused(), "passive keypad starts unfocused");
        check(RemoteHangulService.routeKeypadNavigation(KeyEvent.KEYCODE_DPAD_DOWN, false, navModel)
                == RemoteHangulService.NavDecision.PASS_THROUGH, "passive DPAD_DOWN passes to dialog buttons");
        check(RemoteHangulService.routeKeypadNavigation(KeyEvent.KEYCODE_DPAD_UP, false, navModel)
                == RemoteHangulService.NavDecision.PASS_THROUGH, "passive DPAD_UP passes to previous field");
        check(RemoteHangulService.routeKeypadNavigation(KeyEvent.KEYCODE_ENTER, false, navModel)
                == RemoteHangulService.NavDecision.PASS_THROUGH, "passive ENTER submits editor action");
        // Pressing OK enters keypad navigation mode; moving inside stays in keypad, moving past top/bottom exits
        check(RemoteHangulService.routeKeypadNavigation(KeyEvent.KEYCODE_DPAD_CENTER, false, navModel)
                == RemoteHangulService.NavDecision.ENTERED_KEYPAD && navModel.isKeypadFocused(),
                "DPAD_CENTER enters keypad navigation mode");
        check(RemoteHangulService.routeKeypadNavigation(KeyEvent.KEYCODE_DPAD_CENTER, false, navModel)
                == RemoteHangulService.NavDecision.ACTIVATE_CELL, "second DPAD_CENTER clicks selected key");
        check(RemoteHangulService.routeKeypadNavigation(KeyEvent.KEYCODE_DPAD_UP, false, navModel)
                == RemoteHangulService.NavDecision.PASS_THROUGH && !navModel.isKeypadFocused(),
                "DPAD_UP from top row exits keypad back to dialog");
        RemoteHangulService.routeKeypadNavigation(KeyEvent.KEYCODE_DPAD_CENTER, false, navModel);
        navModel.select(navModel.rowCount() - 1, 1);
        check(RemoteHangulService.routeKeypadNavigation(KeyEvent.KEYCODE_DPAD_DOWN, false, navModel)
                == RemoteHangulService.NavDecision.PASS_THROUGH && !navModel.isKeypadFocused(),
                "DPAD_DOWN from bottom row exits keypad to dialog buttons");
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
