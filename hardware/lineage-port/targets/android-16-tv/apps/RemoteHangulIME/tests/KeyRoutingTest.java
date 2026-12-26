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
        for (int code : new int[] { KeyEvent.KEYCODE_STAR, KeyEvent.KEYCODE_POUND,
                KeyEvent.KEYCODE_0, KeyEvent.KEYCODE_1, KeyEvent.KEYCODE_9, KeyEvent.KEYCODE_NUMPAD_0 }) {
            check(RemoteHangulService.ignoreRemotePad(code, true, remote), "remote shortcuts disabled");
            check(!RemoteHangulService.ignoreRemotePad(code, false, remote), "hidden IME leaves apps alone");
            check(!RemoteHangulService.ignoreRemotePad(code, true, usb), "hardware keyboard usable");
        }
        KeyboardModel grid = new KeyboardModel();
        for (KeyboardModel.Mode mode : KeyboardModel.Mode.values()) {
            grid.setMode(mode);
            StringBuilder actual = new StringBuilder();
            for (int r = 0; r < grid.rowCount(); ++r) {
                int width = 0;
                grid.select(r, 0);
                for (int c = 0; c < grid.columnCount(r); ++c) {
                    check(grid.column() == c, "horizontal D-pad");
                    KeyboardModel.Key cell = grid.selected();
                    width += cell.units;
                    if (cell.action == KeyboardModel.Action.TEXT) {
                        check(cell.label.equals(String.valueOf((char)cell.codePoint)), "label matches output");
                        actual.append(cell.label);
                    }
                    grid.move(KeyboardModel.Direction.RIGHT);
                }
                check(width == KeyboardModel.UNITS && grid.column() == 0, "row width and wrap");
            }
            check(actual.toString().startsWith("1234567890"), "literal digits including zero");
            check(actual.indexOf("!") >= 0 && actual.indexOf("@") >= 0, "quick symbols");
            check(grid.key(4, 5).action == KeyboardModel.Action.ENTER, "explicit enter key");
            if (mode == KeyboardModel.Mode.SYMBOLS) {
                for (int ch = 33; ch <= 126; ch++) {
                    if (!Character.isLetterOrDigit(ch)) {
                        check(actual.indexOf(String.valueOf((char) ch)) >= 0, "missing ASCII symbol " + ch);
                    }
                }
                check(actual.indexOf("₩") >= 0 && actual.length() == 43, "32 symbols, won, 10 digits");
            } else {
                check(actual.indexOf(mode == KeyboardModel.Mode.KOREAN ? "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔ"
                        : "qwertyuiop") >= 0, "QWERTY layout");
                grid.toggleShift();
                check(grid.key(1, 0).codePoint == (mode == KeyboardModel.Mode.KOREAN ? 'ㅃ' : 'Q'), "shift");
            }
            for (int c = 0; c < KeyboardModel.UNITS; ++c) {
                grid.select(3, c);
                grid.move(KeyboardModel.Direction.DOWN);
                grid.move(KeyboardModel.Direction.UP);
                check(grid.column() == c, "vertical D-pad preserves column");
            }
        }
        grid.setMode(KeyboardModel.Mode.ENGLISH);
        grid.toggleSymbols();
        check(grid.selected().codePoint == '!', "first symbol");
        grid.toggleSymbols();
        check(grid.mode() == KeyboardModel.Mode.ENGLISH, "symbols return to English");
        grid.toggleLanguage();
        grid.toggleSymbols();
        grid.toggleSymbols();
        check(grid.mode() == KeyboardModel.Mode.KOREAN, "symbols return to Korean");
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
        navModel.select(0, 0);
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

        RemoteHangulService.NavigationRepeat hold = new RemoteHangulService.NavigationRepeat();
        int right = KeyEvent.KEYCODE_DPAD_RIGHT;
        navModel.setKeypadFocused(true);
        navModel.select(1, 1);
        hold.start(2, right, 100L, 100L);
        check(!hold.canMove(navModel, 2, right, 100, 419, 419), "short tap does not repeat");
        check(hold.canMove(navModel, 2, right, 100, 420, 420), "accept first intentional repeat");
        check(!hold.canMove(navModel, 2, right, 100, 520, 520), "precise initial steps");
        check(hold.canMove(navModel, 2, right, 100, 540, 540), "second repeat");
        check(hold.canMove(navModel, 2, right, 100, 660, 660), "third repeat");
        check(hold.canMove(navModel, 2, right, 100, 760, 760), "accelerate across the row");
        check(!hold.canMove(navModel, 2, right, 100, 760, 850), "duplicate signal");
        check(!hold.canMove(navModel, 2, right, 100, 860, 990), "discard delayed repeats");
        check(hold.canMove(navModel, 2, right, 100, 900, 1000), "resume on a fresh event");
        check(!hold.canMove(navModel, 2, right, 100, 1000, 1005), "avoid catch-up burst");
        check(!hold.canMove(navModel, 3, right, 100, 1200, 1200), "different device");
        check(!hold.canMove(navModel, 2, right, 200, 1200, 1200), "different press");
        navModel.select(2, 10);
        check(!hold.canMove(navModel, 2, right, 100, 1300, 1300), "no repeat wrap");
        navModel.select(0, 0);
        hold.start(2, KeyEvent.KEYCODE_DPAD_UP, 2000, 2000);
        check(!hold.canMove(navModel, 2, KeyEvent.KEYCODE_DPAD_UP, 2000, 2600, 2600), "no repeat escape");
        navModel.select(1, 0);
        hold.reset();
        check(!hold.canMove(navModel, 2, KeyEvent.KEYCODE_DPAD_UP, 2000, 2700, 2700), "stop on reset");

        // Simulate Android's 400 ms delay and 50 ms repeat rate. Count the
        // original press as well as subsequent moves on the real grid.
        navModel.select(1, 0);
        RemoteHangulService.routeKeypadNavigation(right, false, navModel);
        hold.start(2, right, 3000, 3000);
        for (long t = 3400; t <= 4000; t += 50) {
            if (hold.canMove(navModel, 2, right, 3000, t, t + 5)) {
                RemoteHangulService.routeKeypadNavigation(right, false, navModel);
            }
        }
        check(navModel.column() == 7, "one second across a long row");
        hold.release(2, right, 3000);
        check(!hold.canMove(navModel, 2, right, 3000, 4100, 4100)
                && !hold.canMove(navModel, 2, right, 3000, 4200, 4200), "late repeats after UP");
        hold.start(2, right, 4020, 4020);
        hold.release(2, right, 3000);
        check(!hold.canMove(navModel, 2, right, 3000, 4400, 4400), "old press is stale");
        check(hold.canMove(navModel, 2, right, 4020, 4420, 4420), "old UP keeps new press");
        check(!hold.canMove(navModel, 2, right, 4020, 4520, 4520), "new press starts slowly");
        int left = KeyEvent.KEYCODE_DPAD_LEFT;
        hold.start(2, left, 4530, 4530);
        hold.release(2, right, 4020);
        check(!hold.canMove(navModel, 2, right, 4020, 4700, 4700), "old direction ignored");
        check(hold.canMove(navModel, 2, left, 4530, 4930, 4930), "reverse survives previous UP");
        int down = KeyEvent.KEYCODE_DPAD_DOWN;
        navModel.select(0, 0);
        hold.start(2, down, 5000, 5000);
        for (long t : new long[] {5400, 5550, 5700}) {
            check(hold.canMove(navModel, 2, down, 5000, t, t), "deliberate vertical step");
        }
        check(!hold.canMove(navModel, 2, down, 5000, 5800, 5800), "vertical travel stays precise");
        navModel.select(navModel.rowCount() - 1, 0);
        check(!hold.canMove(navModel, 2, down, 5000, 5900, 5900), "hold stays on last row");
        check(!hold.canMove(navModel, 2, down, 5000, 6000, 6000), "no bottom escape");

        RemoteHangulService.HandledKeys keys = new RemoteHangulService.HandledKeys();
        keys.remember(2, KeyEvent.KEYCODE_0, 20L);
        check(keys.held(2, KeyEvent.KEYCODE_0, 20L), "hold 0 across editor changes");
        check(!keys.held(2, KeyEvent.KEYCODE_0, 21L), "separate 0 press");
        check(keys.release(2, KeyEvent.KEYCODE_0, 20L) && !keys.held(2, KeyEvent.KEYCODE_0, 20L), "0 release");
        keys.remember(2, KeyEvent.KEYCODE_3, 100L);
        keys.remember(-1, KeyEvent.KEYCODE_3, 101L);
        keys.remember(-1, KeyEvent.KEYCODE_4, 102L);
        check(!keys.release(-1, KeyEvent.KEYCODE_3, 100L), "another device's key-up");
        check(!keys.release(-1, KeyEvent.KEYCODE_3, 120L), "unhandled or stale key-up");
        check(keys.release(-1, KeyEvent.KEYCODE_3, 101L), "matched press");
        check(!keys.release(-1, KeyEvent.KEYCODE_3, 101L), "one release only");
        check(keys.release(2, KeyEvent.KEYCODE_3, 100L), "overlapping remote key");
        check(keys.release(-1, KeyEvent.KEYCODE_4, 102L), "overlapping keyboard key");

        System.out.println("QWERTY layout, D-pad, 32 symbols + won, number pad blocking, held arrows, stale events and key-up passed");
    }
}
