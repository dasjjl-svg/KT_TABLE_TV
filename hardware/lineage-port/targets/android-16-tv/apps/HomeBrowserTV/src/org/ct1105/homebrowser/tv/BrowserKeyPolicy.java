package org.ct1105.homebrowser.tv;

import java.util.HashMap;

/**
 * Remote key routing for BrowserActivity. The activity asks this policy in dispatchKeyEvent, before the
 * view hierarchy sees a key: a focused WebView consumes nearly every key, so a shortcut left to
 * Activity.onKeyDown never runs while the page has the focus.
 * Pure Java on int key codes so that the decision table runs in the plain-JVM unit test.
 */
public final class BrowserKeyPolicy {
    /* Android KeyEvent integer codes mirrored for pure-JVM unit testing (the OTT keys live in BrowserUrlPolicy) */
    public static final int ACTION_DOWN = 0;
    public static final int ACTION_UP = 1;
    public static final int KEY_0 = 7;
    public static final int KEY_STAR = 17;
    public static final int KEY_POUND = 18;
    public static final int KEY_DPAD_UP = 19;
    public static final int KEY_DPAD_DOWN = 20;
    public static final int KEY_MENU = 82;
    public static final int KEY_SEARCH = 84;
    public static final int KEY_PAGE_UP = 92;
    public static final int KEY_PAGE_DOWN = 93;
    public static final int KEY_NUMPAD_0 = 144;
    public static final int KEY_CHANNEL_UP = 166;
    public static final int KEY_CHANNEL_DOWN = 167;
    public static final int KEY_BOOKMARK = 174;
    public static final int KEY_PROG_RED = 183;
    public static final int KEY_PROG_GREEN = 184;
    public static final int KEY_PROG_BLUE = 186;
    public static final int KEY_ASSIST = 219;
    public static final int KEY_VOICE_ASSIST = 231;

    /* What BrowserActivity looks like at the moment a key arrives */
    public static final int STATE_WEB = 1;                    // the selected tab has a WebView
    public static final int STATE_PAGE_FOCUSED = 1 << 1;      // the focus is in the WebView (or in the fullscreen view)
    public static final int STATE_TOOLBAR_FOCUSED = 1 << 2;   // the focus is in the visible toolbar
    public static final int STATE_CURSOR_MODE = 1 << 3;       // remote mouse cursor is on
    public static final int STATE_IMMERSIVE = 1 << 4;         // OTT app mode (top bar hidden until MENU)
    public static final int STATE_FULLSCREEN = 1 << 5;        // a WebChromeClient custom view covers the window
    public static final int STATE_FULLSCREEN_VIDEO = 1 << 6;  // ... and it shows a video of the top document
    public static final int STATE_EDITABLE = 1 << 7;          // an editable element of the page (any frame) has the focus
    public static final int STATE_ERROR_OVERLAY = 1 << 8;     // the error card covers the page
    public static final int STATE_IME_HIDDEN = 1 << 9;        // page field still has focus after dismissing its keyboard

    /** A held seek key acts on every n-th auto-repeat event only (0.4 s apart at the framework's 50 ms repeat). */
    public static final int SEEK_REPEAT_STEP = 8;

    /** DEFAULT and VIEW both continue with the framework's own dispatch; they differ in the reason. */
    public enum Route {
        /** No rule for this key here (BACK, volume, letters, ...). */
        DEFAULT,
        /** The focused view needs the key: focus navigation, page keys, typing into a field. */
        VIEW,
        /** The activity handles the press; the view hierarchy sees neither its down nor its up. */
        CONSUME
    }

    public enum Command {
        NONE,
        FOCUS_TOOLBAR,
        EDIT_ADDRESS,
        TOGGLE_CURSOR,
        TOGGLE_DESKTOP,
        RELOAD,
        NEW_TAB,
        PAGE_UP,
        PAGE_DOWN,
        POINTER_MOVE,
        CELL_MOVE,
        /** Runs when the key is released, see {@link Router}. */
        POINTER_CLICK,
        CELL_CLICK,
        FOCUS_PAGE,
        MEDIA
    }

    public static final class Decision {
        public final Route route;
        public final Command command;
        public final BrowserUrlPolicy.OttMediaAction media;

        private Decision(Route route, Command command, BrowserUrlPolicy.OttMediaAction media) {
            this.route = route;
            this.command = command;
            this.media = media;
        }
    }

    private static final Decision DEFAULT =
            new Decision(Route.DEFAULT, Command.NONE, BrowserUrlPolicy.OttMediaAction.NONE);
    private static final Decision VIEW =
            new Decision(Route.VIEW, Command.NONE, BrowserUrlPolicy.OttMediaAction.NONE);

    private static Decision consume(Command command) {
        return new Decision(Route.CONSUME, command, BrowserUrlPolicy.OttMediaAction.NONE);
    }

    private static Decision media(BrowserUrlPolicy.OttMediaAction action) {
        return new Decision(Route.CONSUME, Command.MEDIA, action);
    }

    private static boolean has(int state, int bit) {
        return (state & bit) != 0;
    }

    private static boolean isSeek(BrowserUrlPolicy.OttMediaAction action) {
        return action == BrowserUrlPolicy.OttMediaAction.SEEK_BACK_10
                || action == BrowserUrlPolicy.OttMediaAction.SEEK_BACK_30
                || action == BrowserUrlPolicy.OttMediaAction.SEEK_FORWARD_10
                || action == BrowserUrlPolicy.OttMediaAction.SEEK_FORWARD_30;
    }

    private static boolean isDigit(int keyCode) {
        return (keyCode >= KEY_0 && keyCode <= BrowserUrlPolicy.KEY_9)
                || (keyCode >= KEY_NUMPAD_0 && keyCode <= BrowserUrlPolicy.KEY_NUMPAD_9);
    }

    /** Keys that type or edit text in a page field: they always go to the field (or to the IME before it). */
    private static boolean canType(int keyCode) {
        return isDigit(keyCode) || keyCode == KEY_STAR || keyCode == KEY_POUND || keyCode == BrowserUrlPolicy.KEY_SPACE;
    }

    /** The keys that seek and play/pause a fullscreen video of the top document. */
    public static boolean isFullscreenTransportKey(int keyCode) {
        return keyCode == BrowserUrlPolicy.KEY_DPAD_LEFT || keyCode == BrowserUrlPolicy.KEY_DPAD_RIGHT
                || keyCode == BrowserUrlPolicy.KEY_DPAD_CENTER || keyCode == BrowserUrlPolicy.KEY_ENTER
                || keyCode == BrowserUrlPolicy.KEY_NUMPAD_ENTER;
    }

    /**
     * Routing of one ACTION_DOWN event; repeatCount > 0 while the key is held. A one-shot command
     * is returned for the first event only, the held key then stays consumed with Command.NONE.
     */
    public static Decision press(int keyCode, int repeatCount, int state) {
        boolean web = has(state, STATE_WEB);
        boolean fullscreen = web && has(state, STATE_FULLSCREEN);
        // The fullscreen view covers the toolbar and the error card
        boolean overlay = has(state, STATE_ERROR_OVERLAY) && !fullscreen;
        boolean toolbar = has(state, STATE_TOOLBAR_FOCUSED) && !fullscreen;
        boolean immersive = has(state, STATE_IMMERSIVE);
        // The key is addressed to the page while the WebView has the focus; in fullscreen nothing else is on screen
        boolean page = web && (fullscreen || (has(state, STATE_PAGE_FOCUSED) && !overlay));
        boolean videoKeys = fullscreen && has(state, STATE_FULLSCREEN_VIDEO);
        // As before, the cursor owns the D-pad wherever the focus is, except in the toolbar
        boolean pointer = web && !fullscreen && !toolbar && !overlay && has(state, STATE_CURSOR_MODE);
        boolean typing = page && has(state, STATE_EDITABLE);
        boolean fieldExit = has(state, STATE_IME_HIDDEN) && (keyCode == KEY_DPAD_UP || keyCode == KEY_DPAD_DOWN);
        boolean cells = page && !toolbar && !fullscreen && !pointer && (!typing || fieldExit);
        boolean first = repeatCount == 0;

        // 1. Menu / bookmark / red key: jump to top toolbar from the page (or unhide it in OTT app mode),
        //    and open the address input dialog when toolbar/tabBar already has focus (or on start/error cards).
        if (keyCode == KEY_MENU || keyCode == KEY_BOOKMARK || keyCode == KEY_PROG_RED) {
            if (!first) return consume(Command.NONE);
            return consume((page || (immersive && !toolbar)) ? Command.FOCUS_TOOLBAR : Command.EDIT_ADDRESS);
        }

        // 2. Playback keys and OTT shortcuts. The number shortcuts need OTT app mode or a fullscreen video,
        //    the D-pad transport a fullscreen video; any other fullscreen content keeps these keys.
        if (web && !overlay) {
            // Digits and space type into a focused field. The D-pad transport of a fullscreen video does not
            // yield: it was never typing, and a field shown with the video has the IME, which sees keys first.
            boolean yields = typing && canType(keyCode);
            BrowserUrlPolicy.OttMediaAction action =
                    BrowserUrlPolicy.resolveOttMediaAction(keyCode, 0, immersive, videoKeys, yields);
            if (action != BrowserUrlPolicy.OttMediaAction.NONE) {
                if (first) return media(action);
                BrowserUrlPolicy.OttMediaAction held =
                        BrowserUrlPolicy.resolveOttMediaAction(keyCode, repeatCount, immersive, videoKeys, yields);
                return isSeek(held) && repeatCount % SEEK_REPEAT_STEP == 0 ? media(held) : consume(Command.NONE);
            }
        }

        // 3. Two page modes. Keep text editing and fullscreen player navigation native.
        if (keyCode == KEY_DPAD_UP || keyCode == KEY_DPAD_DOWN
                || keyCode == BrowserUrlPolicy.KEY_DPAD_LEFT || keyCode == BrowserUrlPolicy.KEY_DPAD_RIGHT) {
            if (pointer) return consume(Command.POINTER_MOVE);
            if (cells) return consume(repeatCount % 3 == 0 ? Command.CELL_MOVE : Command.NONE);
            if (keyCode == KEY_DPAD_DOWN && toolbar && web && !overlay) {
                return consume(first ? Command.FOCUS_PAGE : Command.NONE);
            }
            return VIEW;
        }
        if (keyCode == BrowserUrlPolicy.KEY_DPAD_CENTER || keyCode == BrowserUrlPolicy.KEY_ENTER
                || keyCode == BrowserUrlPolicy.KEY_NUMPAD_ENTER) {
            // Enter typed into a page field is text entry; the remote's OK key stays the cursor button
            if (pointer && (keyCode == BrowserUrlPolicy.KEY_DPAD_CENTER || !typing)) {
                return consume(Command.POINTER_CLICK);
            }
            if (cells) return consume(Command.CELL_CLICK);
            return VIEW;
        }

        // 4. Browser shortcuts. Keys that can type are withheld while an editable element has the focus,
        //    and so are reload, desktop mode (which reloads) and new tab: they would drop the typed text.
        if (typing && canType(keyCode)) return VIEW;
        if (typing && (keyCode == KEY_PROG_GREEN || keyCode == KEY_PROG_BLUE
                || keyCode == BrowserUrlPolicy.KEY_PROG_YELLOW)) {
            return VIEW;
        }
        if (keyCode == KEY_0 || keyCode == KEY_NUMPAD_0) {
            if (immersive || fullscreen) return DEFAULT;
            return consume(first ? Command.EDIT_ADDRESS : Command.NONE);
        }
        if (keyCode == KEY_SEARCH) {
            return consume(first ? Command.EDIT_ADDRESS : Command.NONE);
        }
        if (keyCode == KEY_STAR) {
            return consume(first ? Command.TOGGLE_CURSOR : Command.NONE);
        }
        if (keyCode == KEY_POUND || keyCode == KEY_PROG_BLUE) {
            return consume(first ? Command.TOGGLE_DESKTOP : Command.NONE);
        }
        if (keyCode == KEY_PROG_GREEN) {
            return consume(first ? Command.RELOAD : Command.NONE);
        }
        if (keyCode == BrowserUrlPolicy.KEY_PROG_YELLOW) {
            if (immersive || fullscreen) return DEFAULT;
            return consume(first ? Command.NEW_TAB : Command.NONE);
        }
        if (keyCode == KEY_PAGE_UP || keyCode == KEY_PAGE_DOWN) {
            if (!web || overlay) return DEFAULT;
            // A focused WebView pages by itself, inner scrollers and text areas included
            if (page) return VIEW;
            return consume(keyCode == KEY_PAGE_UP ? Command.PAGE_UP : Command.PAGE_DOWN);
        }
        if (keyCode == KEY_CHANNEL_UP || keyCode == KEY_CHANNEL_DOWN) {
            if (!web || overlay) return DEFAULT;
            return consume(keyCode == KEY_CHANNEL_UP ? Command.PAGE_UP : Command.PAGE_DOWN);
        }
        return DEFAULT;
    }

    /**
     * Keeps a key press consistent from down through its repeats to up. A press the activity took
     * stays consumed even when focus or mode changes before the key is released, and a press that
     * went to the view keeps going there. A release belongs to a press only when its down time
     * matches, so a stray key-up from a dialog or the IME is never acted on.
     */
    public static final class Router {
        private static final int PASSED_DEFAULT = 0;
        private static final int PASSED_VIEW = 1;
        private static final int OWNED = 2;
        private static final int POINTER_PRESS = 3;
        private static final int CELL_PRESS = 4;

        private final HashMap<Integer, long[]> presses = new HashMap<>();

        public Decision route(int keyCode, int action, int repeatCount, long downTime, boolean canceled, int state) {
            long[] press = presses.get(keyCode);
            boolean known = press != null && press[0] == downTime;
            if (action == ACTION_DOWN) {
                if (known && press[1] < OWNED) return press[1] == PASSED_VIEW ? VIEW : DEFAULT;
                Decision decision = press(keyCode, repeatCount, state);
                boolean click = decision.command == Command.POINTER_CLICK || decision.command == Command.CELL_CLICK;
                if (known) {
                    // Held key the activity already took: act on what the state says now, never hand it back
                    if (press[1] >= POINTER_PRESS || click || decision.route != Route.CONSUME) return consume(Command.NONE);
                    return decision;
                }
                // A key that was already held when the window got the focus is taken without a click
                int kind = decision.route != Route.CONSUME
                        ? (decision.route == Route.VIEW ? PASSED_VIEW : PASSED_DEFAULT)
                        : (click && repeatCount == 0 ? (decision.command == Command.CELL_CLICK ? CELL_PRESS : POINTER_PRESS) : OWNED);
                presses.put(keyCode, new long[]{downTime, kind});
                return click ? consume(Command.NONE) : decision;
            }
            if (action != ACTION_UP || !known) return DEFAULT;
            presses.remove(keyCode);
            if (press[1] < OWNED) return press[1] == PASSED_VIEW ? VIEW : DEFAULT;
            Command click = press[1] == CELL_PRESS ? Command.CELL_CLICK : Command.POINTER_CLICK;
            if (press[1] >= POINTER_PRESS && !canceled && press(keyCode, 0, state).command == click) {
                return consume(click);
            }
            return consume(Command.NONE);
        }
    }

    private BrowserKeyPolicy() {}
}
