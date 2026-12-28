package org.ct1105.input.tv;

import android.app.BroadcastOptions;
import android.content.Intent;
import android.inputmethodservice.InputMethodService;
import android.os.Build;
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
    private final NavigationRepeat navigation = new NavigationRepeat();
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

    // Non-focusable accessibility windows on the TV can miss the IME inset.
    // Send only window visibility, never key events, text or editor metadata.
    private void reportWindow(boolean visible) {
        if (Build.VERSION.SDK_INT < 34) return;
        Intent state = new Intent("org.ct1105.input.tv.action.WINDOW_VISIBILITY")
                .setPackage("org.ct1105.remotekeys.tv")
                .addFlags(Intent.FLAG_RECEIVER_FOREGROUND | Intent.FLAG_RECEIVER_REGISTERED_ONLY)
                .putExtra("visible", visible);
        sendBroadcast(state, null, BroadcastOptions.makeBasic().setShareIdentityEnabled(true).toBundle());
    }

    @Override public void onWindowShown() {
        super.onWindowShown();
        reportWindow(true);
    }

    @Override public void onWindowHidden() {
        reportWindow(false);
        super.onWindowHidden();
    }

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
        navigation.reset();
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
        model.setKeypadFocused(isInputViewShown());
        refresh();
    }

    @Override
    public void onStartInputView(EditorInfo info, boolean restarting) {
        super.onStartInputView(info, restarting);
        model.setKeypadFocused(true);
        refresh();
    }

    @Override
    public void onFinishInputView(boolean finishingInput) {
        navigation.reset();
        model.setKeypadFocused(false);
        session.finish();
        super.onFinishInputView(finishingInput);
    }

    @Override
    public void onFinishInput() {
        navigation.reset();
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

    static boolean usesCharacterKeyboard(int deviceId, int keyboardType, int source) {
        // A keyboard can advertise both KEYBOARD and DPAD. Only an event explicitly
        // sent as DPAD should override the alphabetic/virtual keyboard identity.
        return source != InputDevice.SOURCE_DPAD
                && (keyboardType == InputDevice.KEYBOARD_TYPE_ALPHABETIC
                        || deviceId == KeyCharacterMap.VIRTUAL_KEYBOARD);
    }

    // While the keyboard is open, prevent the remote's number pad from reaching
    // the editor or triggering application shortcuts. Real keyboards still type.
    static boolean ignoreRemotePad(int code, boolean visible, boolean characterKeyboard) {
        return visible && !characterKeyboard && (
                (code >= KeyEvent.KEYCODE_0 && code <= KeyEvent.KEYCODE_9)
                || (code >= KeyEvent.KEYCODE_NUMPAD_0 && code <= KeyEvent.KEYCODE_NUMPAD_9)
                || code == KeyEvent.KEYCODE_STAR || code == KeyEvent.KEYCODE_POUND);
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
                return NavDecision.ENTERED_KEYPAD;
            }
            return NavDecision.PASS_THROUGH;
        }
        return NavDecision.NONE;
    }

    static boolean isArrow(int code) {
        return code == KeyEvent.KEYCODE_DPAD_LEFT || code == KeyEvent.KEYCODE_DPAD_RIGHT
                || code == KeyEvent.KEYCODE_DPAD_UP || code == KeyEvent.KEYCODE_DPAD_DOWN;
    }

    // Use incoming repeat events only. Keep the first few moves precise, then
    // speed up sideways travel across the long rows. Never replay missed steps.
    static final class NavigationRepeat {
        private static final long HOLD_MS = 320;
        private static final long NORMAL_MS = 120;
        private static final long FAST_MS = 90;
        private static final long MIN_RENDER_GAP_MS = 80;
        private static final long MAX_AGE_MS = 120;
        private int device, direction, steps;
        private long started, lastSignal, lastStep;

        void reset() { direction = 0; }

        void start(int deviceId, int code, long downTime, long now) {
            device = deviceId;
            direction = code;
            started = lastSignal = downTime;
            lastStep = now;
            steps = 0;
        }

        private boolean matches(int deviceId, int code, long downTime) {
            return direction == code && device == deviceId && started == downTime;
        }

        void release(int deviceId, int code, long downTime) {
            if (matches(deviceId, code, downTime)) reset();
        }

        boolean canMove(KeyboardModel model, int deviceId, int code, long downTime,
                        long eventTime, long now) {
            if (!matches(deviceId, code, downTime) || !model.isKeypadFocused()) return false;
            boolean sideways = code == KeyEvent.KEYCODE_DPAD_LEFT || code == KeyEvent.KEYCODE_DPAD_RIGHT;
            long interval = sideways && steps >= 3 ? FAST_MS : NORMAL_MS;
            // Signal time gives a steady cadence even when dispatch jitters.
            // Also bound actual movement when delayed events arrive together.
            if (eventTime - started < HOLD_MS || eventTime - lastSignal < interval
                    || now < eventTime || now - eventTime > MAX_AGE_MS
                    || now - lastStep < MIN_RENDER_GAP_MS) return false;
            if (code == KeyEvent.KEYCODE_DPAD_LEFT && model.column() == 0
                    || code == KeyEvent.KEYCODE_DPAD_RIGHT && model.column() + 1 == model.columnCount(model.row())
                    || code == KeyEvent.KEYCODE_DPAD_UP && model.row() == 0
                    || code == KeyEvent.KEYCODE_DPAD_DOWN && model.row() + 1 == model.rowCount()) return false;
            lastSignal = eventTime;
            lastStep = now;
            steps++;
            return true;
        }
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

        boolean held(int deviceId, int code, long downTime) {
            Long original = downTimes.get(key(deviceId, code));
            return original != null && original.longValue() == downTime;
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
        int deviceId = event.getDeviceId();
        long down = event.getDownTime();
        if (event.getAction() == KeyEvent.ACTION_UP) {
            navigation.release(deviceId, code, down);
            return handledKeys.release(deviceId, code, down);
        }
        boolean held = handledKeys.held(deviceId, code, down);
        if (held && (activatesCell(code, false) || ignoreRemotePad(code, true, false))) return true;
        if (isArrow(code) && (held || event.getRepeatCount() > 0)) {
            // A late repeat must not reclaim a released key or replace the
            // downTime of a newer press. Only a fresh DOWN owns a direction.
            if (!held) return isInputViewShown() && model.isKeypadFocused();
            if (event.getRepeatCount() > 0 && !event.isCanceled() && isInputViewShown()
                    && navigation.canMove(model, deviceId, code, down,
                            event.getEventTime(), SystemClock.uptimeMillis())) {
                routeKeypadNavigation(code, false, model);
                refresh();
            }
            return true;
        }
        if (!isEditableInputConnected()) {
            return false;
        }
        InputDevice device = event.getDevice();
        boolean characterKeyboard = usesCharacterKeyboard(event.getDeviceId(),
                device == null ? InputDevice.KEYBOARD_TYPE_NONE : device.getKeyboardType(),
                event.getSource());
        if (!isInputViewShown() && !characterKeyboard) return false;
        navigation.reset();
        if (!handleKey(code, event, characterKeyboard)) return false;
        if (isArrow(code)) navigation.start(deviceId, code, down, SystemClock.uptimeMillis());
        handledKeys.remember(deviceId, code, down);
        return true;
    }

    private boolean handleKey(int code, KeyEvent event, boolean characterKeyboard) {
        if (event.isCtrlPressed() || event.isAltPressed() || event.isMetaPressed()) {
            edit(session::finish);
            return false;
        }

        if (ignoreRemotePad(code, isInputViewShown(), characterKeyboard)) return true;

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

        // The top and bottom edges allow leaving the keyboard for a dialog.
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

        // Hardware USB/Bluetooth QWERTY keyboard fallback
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
        navigation.reset();
        switch (key.action) {
            case TEXT:
                edit(() -> session.text(key.codePoint, model.mode() == KeyboardModel.Mode.KOREAN));
                if (model.shifted() && Character.isLetter(key.codePoint)) model.toggleShift();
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
            case CURSOR_LEFT:
            case CURSOR_RIGHT:
                edit(session::finish);
                sendDownUpKeyEvents(key.action == KeyboardModel.Action.CURSOR_LEFT
                        ? KeyEvent.KEYCODE_DPAD_LEFT : KeyEvent.KEYCODE_DPAD_RIGHT);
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
        // Use the editor's own Next/Go/Done action. Some web fields only accept Enter.
        if (info.actionLabel != null && info.actionId != 0 && c.performEditorAction(info.actionId)) return;
        int action = info.imeOptions & EditorInfo.IME_MASK_ACTION;
        if (action != EditorInfo.IME_ACTION_NONE && action != EditorInfo.IME_ACTION_UNSPECIFIED
                && c.performEditorAction(action)) return;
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
