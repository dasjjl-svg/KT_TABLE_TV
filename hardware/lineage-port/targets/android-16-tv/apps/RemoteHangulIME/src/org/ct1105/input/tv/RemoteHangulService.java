package org.ct1105.input.tv;

import android.inputmethodservice.InputMethodService;
import android.os.SystemClock;
import android.text.InputType;
import android.view.InputDevice;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputMethodManager;
import android.view.inputmethod.InputMethodSubtype;

import java.util.HashMap;
import java.util.Locale;

public final class RemoteHangulService extends InputMethodService {
    enum NavDecision {
        NONE,
        PASS_THROUGH,
        ENTERED_KEYPAD,
        MOVED_KEYPAD,
        ACTIVATE_CELL
    }

    private final KeyboardModel model = new KeyboardModel();
    private RemoteKeyboardView keyboard;
    private final HandledKeys handledKeys = new HandledKeys();
    private final InputSession session = new InputSession(new InputSession.Editor() {
        @Override public void commit(String text) {
            InputConnection c = getCurrentInputConnection();
            if (c != null) c.commitText(text, 1);
        }
        @Override public void composing(String text) {
            InputConnection c = getCurrentInputConnection();
            if (c != null) c.setComposingText(text, 1);
        }
        @Override public void finish() {
            InputConnection c = getCurrentInputConnection();
            if (c != null) c.finishComposingText();
        }
        @Override public void deleteOneCodePoint() {
            InputConnection c = getCurrentInputConnection();
            if (c == null) return;
            CharSequence selected = c.getSelectedText(0);
            if (selected != null && selected.length() > 0) c.commitText("", 1);
            else c.deleteSurroundingTextInCodePoints(1, 0);
        }
    });

    @Override public boolean onEvaluateFullscreenMode() { return false; }
    @Override public boolean onEvaluateInputViewShown() { return true; }

    @Override
    public View onCreateInputView() {
        keyboard = new RemoteKeyboardView(this, model, this::press, this::routeKeyEvent);
        return keyboard;
    }

    private boolean isEditableInputConnected() {
        EditorInfo info = getCurrentInputEditorInfo();
        InputConnection ic = getCurrentInputConnection();
        if (info == null || ic == null) return false;
        return (info.inputType & InputType.TYPE_MASK_CLASS) != InputType.TYPE_NULL;
    }

    static boolean looksLikeUrlMetadata(CharSequence value) {
        if (value == null) return false;
        String lower = value.toString().toLowerCase(Locale.US);
        return lower.contains("url") || lower.contains("uri")
                || lower.contains("http://") || lower.contains("https://");
    }

    static KeyboardModel.Mode initialModeForEditor(int inputType, CharSequence hintText,
                                                   CharSequence fieldName, CharSequence label,
                                                   String subtypeLocale) {
        int kind = inputType & InputType.TYPE_MASK_CLASS;
        int variation = inputType & InputType.TYPE_MASK_VARIATION;
        if (kind == InputType.TYPE_CLASS_NUMBER
                || kind == InputType.TYPE_CLASS_PHONE
                || kind == InputType.TYPE_CLASS_DATETIME) {
            return KeyboardModel.Mode.SYMBOLS;
        }
        if (kind == InputType.TYPE_CLASS_TEXT) {
            if (variation == InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
                    || variation == InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS
                    || variation == InputType.TYPE_TEXT_VARIATION_URI
                    || variation == InputType.TYPE_TEXT_VARIATION_PASSWORD
                    || variation == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
                    || variation == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD) {
                return KeyboardModel.Mode.ENGLISH;
            }
            if (variation == InputType.TYPE_TEXT_VARIATION_WEB_EDIT_TEXT
                    && (looksLikeUrlMetadata(hintText)
                            || looksLikeUrlMetadata(fieldName)
                            || looksLikeUrlMetadata(label))) {
                return KeyboardModel.Mode.ENGLISH;
            }
        }
        return subtypeLocale != null && subtypeLocale.startsWith("en")
                ? KeyboardModel.Mode.ENGLISH : KeyboardModel.Mode.KOREAN;
    }

    @Override
    public void onStartInput(EditorInfo attribute, boolean restarting) {
        super.onStartInput(attribute, restarting);
        session.reset();
        if (!restarting) {
            model.setKeypadFocused(false);
        }
        if (attribute == null || (attribute.inputType & InputType.TYPE_MASK_CLASS) == InputType.TYPE_NULL) {
            model.setKeypadFocused(false);
            refresh();
            return;
        }
        InputMethodManager manager = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
        InputMethodSubtype subtype = manager == null ? null : manager.getCurrentInputMethodSubtype();
        String locale = subtype == null ? null : subtype.getLocale();
        model.setMode(initialModeForEditor(
                attribute.inputType, attribute.hintText, attribute.fieldName, attribute.label, locale));
        model.select(0, 0);
        refresh();
    }

    @Override
    public void onStartInputView(EditorInfo info, boolean restarting) {
        super.onStartInputView(info, restarting);
        if (!restarting) {
            model.setKeypadFocused(false);
        }
        if (keyboard != null) {
            refresh();
        }
    }

    @Override
    public void onFinishInputView(boolean finishingInput) {
        model.setKeypadFocused(false);
        session.finish();
        super.onFinishInputView(finishingInput);
    }

    @Override
    public void onFinishInput() {
        session.reset();
        super.onFinishInput();
    }

    @Override
    public void onUpdateSelection(int oldStart, int oldEnd, int newStart, int newEnd,
                                  int candidatesStart, int candidatesEnd) {
        super.onUpdateSelection(oldStart, oldEnd, newStart, newEnd, candidatesStart, candidatesEnd);
        if (session.isComposing() && candidatesEnd >= 0 && (newStart != newEnd || newEnd != candidatesEnd)) {
            session.selectionMoved();
        }
    }

    private static int digitFromKeyCode(int code) {
        if (code >= KeyEvent.KEYCODE_0 && code <= KeyEvent.KEYCODE_9) {
            return code - KeyEvent.KEYCODE_0;
        }
        if (code >= KeyEvent.KEYCODE_NUMPAD_0 && code <= KeyEvent.KEYCODE_NUMPAD_9) {
            return code - KeyEvent.KEYCODE_NUMPAD_0;
        }
        return -1;
    }

    private static boolean isDirectRemotePadKey(int code) {
        return digitFromKeyCode(code) >= 0
                || code == KeyEvent.KEYCODE_STAR
                || code == KeyEvent.KEYCODE_POUND
                || code == KeyEvent.KEYCODE_LANGUAGE_SWITCH
                || code == KeyEvent.KEYCODE_DEL
                || code == KeyEvent.KEYCODE_CLEAR;
    }

    static boolean usesCharacterKeyboard(int deviceId, int keyboardType, int source) {
        // A keyboard can advertise both KEYBOARD and DPAD. Only an event explicitly
        // sent as DPAD should override the alphabetic/virtual keyboard identity.
        return source != InputDevice.SOURCE_DPAD
                && (keyboardType == InputDevice.KEYBOARD_TYPE_ALPHABETIC
                        || deviceId == KeyCharacterMap.VIRTUAL_KEYBOARD);
    }

    static int multiTapDigit(int code, boolean characterKeyboard, boolean shifted) {
        return multiTapDigit(code, characterKeyboard, shifted, KeyboardModel.Mode.ENGLISH);
    }

    static int multiTapDigit(int code, boolean characterKeyboard, boolean shifted, KeyboardModel.Mode mode) {
        if (shifted) return -1;
        if (mode == KeyboardModel.Mode.KOREAN || !characterKeyboard) {
            return digitFromKeyCode(code);
        }
        return -1;
    }

    static boolean isDirectStarOrPound(int code, boolean shifted) {
        return !shifted && (code == KeyEvent.KEYCODE_STAR || code == KeyEvent.KEYCODE_POUND);
    }

    static boolean activatesCell(int code, boolean characterKeyboard) {
        return code == KeyEvent.KEYCODE_DPAD_CENTER || (!characterKeyboard
                && (code == KeyEvent.KEYCODE_ENTER || code == KeyEvent.KEYCODE_NUMPAD_ENTER));
    }

    static NavDecision routeKeypadNavigation(int code, boolean characterKeyboard, KeyboardModel model) {
        if (code == KeyEvent.KEYCODE_DPAD_UP) {
            if (!model.isKeypadFocused()) return NavDecision.PASS_THROUGH;
            if (model.row() == 0) {
                model.setKeypadFocused(false);
                return NavDecision.PASS_THROUGH;
            }
            model.move(KeyboardModel.Direction.UP);
            return NavDecision.MOVED_KEYPAD;
        }
        if (code == KeyEvent.KEYCODE_DPAD_DOWN) {
            if (!model.isKeypadFocused()) return NavDecision.PASS_THROUGH;
            if (model.row() >= model.rowCount() - 1) {
                model.setKeypadFocused(false);
                return NavDecision.PASS_THROUGH;
            }
            model.move(KeyboardModel.Direction.DOWN);
            return NavDecision.MOVED_KEYPAD;
        }
        if (code == KeyEvent.KEYCODE_DPAD_LEFT || code == KeyEvent.KEYCODE_DPAD_RIGHT) {
            if (!model.isKeypadFocused()) return NavDecision.PASS_THROUGH;
            model.move(code == KeyEvent.KEYCODE_DPAD_LEFT
                    ? KeyboardModel.Direction.LEFT : KeyboardModel.Direction.RIGHT);
            return NavDecision.MOVED_KEYPAD;
        }
        if (activatesCell(code, characterKeyboard)) {
            if (model.isKeypadFocused()) return NavDecision.ACTIVATE_CELL;
            if (code == KeyEvent.KEYCODE_DPAD_CENTER) {
                model.setKeypadFocused(true);
                model.select(0, 0);
                return NavDecision.ENTERED_KEYPAD;
            }
            return NavDecision.PASS_THROUGH;
        }
        return NavDecision.NONE;
    }

    // A release belongs to the same device and press, even when focus, Shift or
    // the visible keyboard changes before key-up. Independent keys can overlap.
    static final class HandledKeys {
        private final HashMap<Long, Long> downTimes = new HashMap<>();

        private long key(int deviceId, int code) {
            return ((long) deviceId << 32) | (code & 0xffffffffL);
        }

        void remember(int deviceId, int code, long downTime) {
            downTimes.put(key(deviceId, code), downTime);
        }

        boolean release(int deviceId, int code, long downTime) {
            return downTimes.remove(key(deviceId, code), downTime);
        }
    }

    @Override
    public boolean onKeyDown(int code, KeyEvent event) {
        return routeKeyEvent(code, event) || super.onKeyDown(code, event);
    }

    @Override
    public boolean onKeyUp(int code, KeyEvent event) {
        return routeKeyEvent(code, event) || super.onKeyUp(code, event);
    }

    private boolean routeKeyEvent(int code, KeyEvent event) {
        if (event.getAction() == KeyEvent.ACTION_UP) {
            return handledKeys.release(event.getDeviceId(), code, event.getDownTime());
        }
        if (!isEditableInputConnected()) {
            return false;
        }
        InputDevice device = event.getDevice();
        boolean characterKeyboard = usesCharacterKeyboard(event.getDeviceId(),
                device == null ? InputDevice.KEYBOARD_TYPE_NONE : device.getKeyboardType(),
                event.getSource());
        if (!isInputViewShown()) {
            boolean directPad = multiTapDigit(code, characterKeyboard, event.isShiftPressed(), model.mode()) >= 0
                    || isDirectStarOrPound(code, event.isShiftPressed())
                    || code == KeyEvent.KEYCODE_LANGUAGE_SWITCH
                    || (!characterKeyboard && (code == KeyEvent.KEYCODE_DEL || code == KeyEvent.KEYCODE_CLEAR));
            if (!directPad || event.isCtrlPressed() || event.isAltPressed() || event.isMetaPressed()) {
                return false;
            }
            requestShowSelf(0);
        }
        if (!handleKey(code, event, characterKeyboard)) return false;
        handledKeys.remember(event.getDeviceId(), code, event.getDownTime());
        return true;
    }

    private boolean handleKey(int code, KeyEvent event, boolean characterKeyboard) {
        if (event.isCtrlPressed() || event.isAltPressed() || event.isMetaPressed()) {
            edit(session::finish);
            return false;
        }

        // 1. Direct KT remote numeric pad (0..9, *, #, 한/영, 지우기) -> Chunjiin / ABC / 123
        int digit = multiTapDigit(code, characterKeyboard, event.isShiftPressed(), model.mode());
        if (digit >= 0) {
            if (event.getRepeatCount() == 0) {
                long now = SystemClock.uptimeMillis();
                model.selectDigitCell(digit);
                edit(() -> session.chunjiinDigit(digit, model.mode(), model.shifted(), now));
                refresh();
            }
            return true;
        }
        if (code == KeyEvent.KEYCODE_STAR && !event.isShiftPressed()) {
            if (event.getRepeatCount() == 0) {
                long now = SystemClock.uptimeMillis();
                model.select(3, 0);
                edit(() -> session.starKey(model.mode(), now));
                refresh();
            }
            return true;
        }
        if (code == KeyEvent.KEYCODE_POUND && !event.isShiftPressed()) {
            if (event.getRepeatCount() == 0) {
                model.select(3, 2);
                edit(session::finish);
                model.cycleMode();
                refresh();
            }
            return true;
        }
        if (code == KeyEvent.KEYCODE_LANGUAGE_SWITCH) {
            if (event.getRepeatCount() == 0) {
                edit(session::finish);
                model.toggleLanguage();
                refresh();
            }
            return true;
        }
        if (code == KeyEvent.KEYCODE_DEL || code == KeyEvent.KEYCODE_CLEAR) {
            edit(session::delete);
            refresh();
            return true;
        }

        // 2. D-pad navigation & OK on on-screen Chunjiin keypad (never traps dialog forms unless explicitly entered)
        if (isInputViewShown()) {
            NavDecision nav = routeKeypadNavigation(code, characterKeyboard, model);
            if (nav == NavDecision.PASS_THROUGH) {
                edit(session::finish);
                refresh();
                return false;
            }
            if (nav == NavDecision.ENTERED_KEYPAD || nav == NavDecision.MOVED_KEYPAD) {
                refresh();
                return true;
            }
            if (nav == NavDecision.ACTIVATE_CELL) {
                if (event.getRepeatCount() == 0) press(model.selected());
                return true;
            }
        }

        if (code == KeyEvent.KEYCODE_SPACE) {
            edit(() -> session.text(' ', false));
            return true;
        }

        // 3. Hardware USB/Bluetooth QWERTY keyboard fallback
        if (event.isPrintingKey()) {
            int unicode = event.getUnicodeChar();
            if (unicode != 0 && (unicode & KeyCharacterMap.COMBINING_ACCENT) == 0) {
                int value = model.mode() == KeyboardModel.Mode.KOREAN
                        ? KeyboardModel.koreanForLatin(unicode) : unicode;
                edit(() -> session.text(value, model.mode() == KeyboardModel.Mode.KOREAN));
                return true;
            }
        }
        return false;
    }

    private void edit(Runnable operation) {
        InputConnection connection = getCurrentInputConnection();
        if (connection == null) return;
        connection.beginBatchEdit();
        try {
            operation.run();
        } finally {
            connection.endBatchEdit();
        }
    }

    void press(KeyboardModel.Key key) {
        long now = SystemClock.uptimeMillis();
        switch (key.action) {
            case CHUNJIIN_DIGIT:
                edit(() -> session.chunjiinDigit(key.codePoint, model.mode(), model.shifted(), now));
                break;
            case STAR:
                edit(() -> session.starKey(model.mode(), now));
                break;
            case CYCLE_MODE:
                edit(session::finish);
                model.cycleMode();
                break;
            case TEXT:
                edit(() -> session.text(key.codePoint, false));
                break;
            case DELETE:
                edit(session::delete);
                break;
            case SPACE:
                edit(() -> session.text(' ', false));
                break;
            case LANGUAGE:
                edit(session::finish);
                model.toggleLanguage();
                break;
            case SYMBOLS:
                edit(session::finish);
                model.toggleSymbols();
                break;
            case SHIFT:
                model.toggleShift();
                break;
            case ENTER:
                edit(session::finish);
                enter();
                break;
            case HIDE:
                model.setKeypadFocused(false);
                edit(session::finish);
                requestHideSelf(0);
                break;
        }
        refresh();
    }

    private void enter() {
        InputConnection c = getCurrentInputConnection();
        EditorInfo info = getCurrentInputEditorInfo();
        if (c == null || info == null) return;
        if (sendDefaultEditorAction(true)) return;
        if ((info.inputType & InputType.TYPE_TEXT_FLAG_MULTI_LINE) != 0) {
            c.commitText("\n", 1);
        } else {
            c.sendKeyEvent(new KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_ENTER));
            c.sendKeyEvent(new KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_ENTER));
        }
    }

    private void refresh() {
        if (keyboard != null) keyboard.refresh();
    }
}
