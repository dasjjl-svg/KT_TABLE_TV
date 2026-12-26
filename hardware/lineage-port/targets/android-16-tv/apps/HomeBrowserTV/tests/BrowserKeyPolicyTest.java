import org.ct1105.homebrowser.tv.BrowserKeyPolicy;
import org.ct1105.homebrowser.tv.BrowserKeyPolicy.Command;
import org.ct1105.homebrowser.tv.BrowserKeyPolicy.Decision;
import org.ct1105.homebrowser.tv.BrowserKeyPolicy.Route;
import org.ct1105.homebrowser.tv.BrowserKeyPolicy.Router;
import org.ct1105.homebrowser.tv.BrowserUrlPolicy;
import org.ct1105.homebrowser.tv.BrowserUrlPolicy.OttMediaAction;

public final class BrowserKeyPolicyTest {
    private static int checks;

    /* State bits: Web view, Page focused, Toolbar focused, Cursor mode, Immersive app mode, Fullscreen,
       fullscreen Video, Editable, error card. Neither P nor T: the tab bar (or nothing) has the focus. */
    private static final int W = BrowserKeyPolicy.STATE_WEB;
    private static final int P = BrowserKeyPolicy.STATE_PAGE_FOCUSED;
    private static final int T = BrowserKeyPolicy.STATE_TOOLBAR_FOCUSED;
    private static final int C = BrowserKeyPolicy.STATE_CURSOR_MODE;
    private static final int I = BrowserKeyPolicy.STATE_IMMERSIVE;
    private static final int F = BrowserKeyPolicy.STATE_FULLSCREEN;
    private static final int V = BrowserKeyPolicy.STATE_FULLSCREEN_VIDEO;
    private static final int E = BrowserKeyPolicy.STATE_EDITABLE;
    private static final int X = BrowserKeyPolicy.STATE_ERROR_OVERLAY;

    private static final int DOWN = BrowserKeyPolicy.ACTION_DOWN;
    private static final int UP = BrowserKeyPolicy.ACTION_UP;

    private static final int K0 = BrowserKeyPolicy.KEY_0;
    private static final int K1 = 8;
    private static final int K4 = BrowserUrlPolicy.KEY_4;
    private static final int K5 = BrowserUrlPolicy.KEY_5;
    private static final int K6 = BrowserUrlPolicy.KEY_6;
    private static final int K7 = BrowserUrlPolicy.KEY_7;
    private static final int K8 = BrowserUrlPolicy.KEY_8;
    private static final int K9 = BrowserUrlPolicy.KEY_9;
    private static final int STAR = BrowserKeyPolicy.KEY_STAR;
    private static final int POUND = BrowserKeyPolicy.KEY_POUND;
    private static final int DPAD_UP = BrowserKeyPolicy.KEY_DPAD_UP;
    private static final int DPAD_DOWN = BrowserKeyPolicy.KEY_DPAD_DOWN;
    private static final int LEFT = BrowserUrlPolicy.KEY_DPAD_LEFT;
    private static final int RIGHT = BrowserUrlPolicy.KEY_DPAD_RIGHT;
    private static final int OK = BrowserUrlPolicy.KEY_DPAD_CENTER;
    private static final int ENTER = BrowserUrlPolicy.KEY_ENTER;
    private static final int NUMPAD_ENTER = BrowserUrlPolicy.KEY_NUMPAD_ENTER;
    private static final int SPACE = BrowserUrlPolicy.KEY_SPACE;
    private static final int MENU = BrowserKeyPolicy.KEY_MENU;
    private static final int BOOKMARK = BrowserKeyPolicy.KEY_BOOKMARK;
    private static final int SEARCH = BrowserKeyPolicy.KEY_SEARCH;
    private static final int PAGE_UP = BrowserKeyPolicy.KEY_PAGE_UP;
    private static final int PAGE_DOWN = BrowserKeyPolicy.KEY_PAGE_DOWN;
    private static final int CHANNEL_UP = BrowserKeyPolicy.KEY_CHANNEL_UP;
    private static final int CHANNEL_DOWN = BrowserKeyPolicy.KEY_CHANNEL_DOWN;
    private static final int RED = BrowserKeyPolicy.KEY_PROG_RED;
    private static final int GREEN = BrowserKeyPolicy.KEY_PROG_GREEN;
    private static final int YELLOW = BrowserUrlPolicy.KEY_PROG_YELLOW;
    private static final int BLUE = BrowserKeyPolicy.KEY_PROG_BLUE;
    private static final int INFO = BrowserUrlPolicy.KEY_INFO;
    private static final int PLAY_PAUSE = BrowserUrlPolicy.KEY_MEDIA_PLAY_PAUSE;
    private static final int REWIND = BrowserUrlPolicy.KEY_MEDIA_REWIND;
    private static final int MEDIA_NEXT = BrowserUrlPolicy.KEY_MEDIA_NEXT;
    private static final int MEDIA_PREVIOUS = BrowserUrlPolicy.KEY_MEDIA_PREVIOUS;
    private static final int BACK = 4;
    private static final int VOLUME_UP = 24;
    private static final int VOLUME_DOWN = 25;
    private static final int VOLUME_MUTE = 164;
    private static final int DEL = 67;
    private static final int LETTER_A = 29;

    private static void same(String what, Decision actual, Route route, Command command, OttMediaAction media) {
        checks++;
        if (actual.route != route || actual.command != command || actual.media != media) {
            throw new AssertionError(what + ": expected " + route + "/" + command + "/" + media
                    + ", got " + actual.route + "/" + actual.command + "/" + actual.media);
        }
    }

    private static String name(int keyCode, int repeat, int state) {
        return "key " + keyCode + " repeat " + repeat + " state 0x" + Integer.toHexString(state);
    }

    /** The activity runs a command and the view hierarchy does not see the event. */
    private static void runs(Command command, int state, int repeat, int... keyCodes) {
        for (int keyCode : keyCodes) {
            same(name(keyCode, repeat, state), BrowserKeyPolicy.press(keyCode, repeat, state),
                    Route.CONSUME, command, OttMediaAction.NONE);
        }
    }

    private static void plays(OttMediaAction action, int state, int repeat, int... keyCodes) {
        for (int keyCode : keyCodes) {
            same(name(keyCode, repeat, state), BrowserKeyPolicy.press(keyCode, repeat, state),
                    Route.CONSUME, Command.MEDIA, action);
        }
    }

    /** The key goes on to the focused view because that view needs it. */
    private static void toView(int state, int repeat, int... keyCodes) {
        for (int keyCode : keyCodes) {
            same(name(keyCode, repeat, state), BrowserKeyPolicy.press(keyCode, repeat, state),
                    Route.VIEW, Command.NONE, OttMediaAction.NONE);
        }
    }

    /** The policy has no rule for the key in this state. */
    private static void untouched(int state, int repeat, int... keyCodes) {
        for (int keyCode : keyCodes) {
            same(name(keyCode, repeat, state), BrowserKeyPolicy.press(keyCode, repeat, state),
                    Route.DEFAULT, Command.NONE, OttMediaAction.NONE);
        }
    }

    private static void step(String what, Router router, int keyCode, int action, int repeat, long downTime,
                             boolean canceled, int state, Route route, Command command, OttMediaAction media) {
        same(what, router.route(keyCode, action, repeat, downTime, canceled, state), route, command, media);
    }

    private static void step(String what, Router router, int keyCode, int action, int repeat, long downTime,
                             int state, Route route, Command command) {
        step(what, router, keyCode, action, repeat, downTime, false, state, route, command, OttMediaAction.NONE);
    }

    private static void pressTable() {
        // --- The page has focus: shortcuts no longer wait behind the WebView ---------------------------------
        for (int state : new int[]{W | P | C, W | P}) {
            runs(Command.FOCUS_TOOLBAR, state, 0, MENU, BOOKMARK, RED);
            runs(Command.EDIT_ADDRESS, state, 0, K0, BrowserKeyPolicy.KEY_NUMPAD_0, SEARCH);
            untouched(state, 0, BrowserKeyPolicy.KEY_ASSIST, BrowserKeyPolicy.KEY_VOICE_ASSIST);
            runs(Command.TOGGLE_CURSOR, state, 0, STAR);
            runs(Command.TOGGLE_DESKTOP, state, 0, POUND, BLUE);
            runs(Command.RELOAD, state, 0, GREEN);
            runs(Command.NEW_TAB, state, 0, YELLOW);
            runs(Command.PAGE_UP, state, 0, CHANNEL_UP);
            runs(Command.PAGE_DOWN, state, 0, CHANNEL_DOWN);
            // The WebView pages natively (inner scrollers, text areas), exactly as before
            toView(state, 0, PAGE_UP, PAGE_DOWN);
            plays(OttMediaAction.TOGGLE_PLAY_PAUSE, state, 0, PLAY_PAUSE);
            plays(OttMediaAction.PLAY, state, 0, BrowserUrlPolicy.KEY_MEDIA_PLAY);
            plays(OttMediaAction.PAUSE, state, 0, BrowserUrlPolicy.KEY_MEDIA_PAUSE);
            plays(OttMediaAction.SEEK_BACK_10, state, 0, REWIND);
            plays(OttMediaAction.SEEK_FORWARD_10, state, 0, BrowserUrlPolicy.KEY_MEDIA_FAST_FORWARD);
            plays(OttMediaAction.TOGGLE_CAPTIONS, state, 0, BrowserUrlPolicy.KEY_CAPTIONS);
            // Outside OTT app mode the other digits, space and INFO belong to the page
            untouched(state, 0, K1, K4, K5, K6, K7, K8, K9, BrowserUrlPolicy.KEY_NUMPAD_4, SPACE, INFO);
            untouched(state, 0, BACK, VOLUME_UP, VOLUME_DOWN, VOLUME_MUTE, DEL, LETTER_A, 86 /* MEDIA_STOP */);
        }
        // The unfocused web frame: the page keys scroll the page from here, and MENU/BOOKMARK opens address entry
        for (int state : new int[]{W | C, W}) {
            runs(Command.PAGE_UP, state, 0, PAGE_UP, CHANNEL_UP);
            runs(Command.PAGE_DOWN, state, 0, PAGE_DOWN, CHANNEL_DOWN);
            runs(Command.EDIT_ADDRESS, state, 0, K0, MENU, BOOKMARK, RED);
            untouched(state, 0, K4, SPACE, BACK);
        }

        // --- OTT app mode (Netflix, Coupang Play): number and yellow shortcuts wherever the focus is ----------
        for (int state : new int[]{W | P | C | I, W | P | I, W | T | C | I, W | I}) {
            plays(OttMediaAction.SEEK_BACK_10, state, 0, K4, BrowserUrlPolicy.KEY_NUMPAD_4);
            plays(OttMediaAction.TOGGLE_FULLSCREEN, state, 0, K5, BrowserUrlPolicy.KEY_NUMPAD_5);
            plays(OttMediaAction.SEEK_FORWARD_10, state, 0, K6, BrowserUrlPolicy.KEY_NUMPAD_6);
            plays(OttMediaAction.TOGGLE_CAPTIONS, state, 0, K7, BrowserUrlPolicy.KEY_NUMPAD_7);
            plays(OttMediaAction.SKIP_INTRO_OR_NEXT, state, 0, K8, BrowserUrlPolicy.KEY_NUMPAD_8, YELLOW);
            plays(OttMediaAction.SHOW_SHORTCUT_GUIDE, state, 0, K9, BrowserUrlPolicy.KEY_NUMPAD_9, INFO);
            plays(OttMediaAction.TOGGLE_PLAY_PAUSE, state, 0, SPACE, PLAY_PAUSE);
            runs((state & T) != 0 ? Command.EDIT_ADDRESS : Command.FOCUS_TOOLBAR, state, 0, MENU, BOOKMARK, RED);
            runs(Command.TOGGLE_CURSOR, state, 0, STAR);
            runs(Command.TOGGLE_DESKTOP, state, 0, POUND, BLUE);
            runs(Command.RELOAD, state, 0, GREEN);
            // 0 is not an address shortcut in OTT app mode
            untouched(state, 0, K0, BrowserKeyPolicy.KEY_NUMPAD_0, K1, BACK, VOLUME_UP);
        }

        // --- Remote mouse cursor and D-pad: the cursor owns the D-pad unless the toolbar has the focus -----------
        for (int state : new int[]{W | P | C, W | C, W | P | C | I, W | P | C | E, W | P | C | I | E}) {
            for (int repeat : new int[]{0, 1, 7}) {
                runs(Command.POINTER_MOVE, state, repeat, DPAD_UP, DPAD_DOWN, LEFT, RIGHT);
            }
            runs(Command.POINTER_CLICK, state, 0, OK);
        }
        runs(Command.POINTER_CLICK, W | P | C, 0, ENTER, NUMPAD_ENTER);
        runs(Command.POINTER_CLICK, W | C, 0, ENTER, NUMPAD_ENTER);
        // Cell navigation is explicit even on sites without native WebView focus handling.
        for (int state : new int[]{W | P, W | P | I}) {
            runs(Command.CELL_MOVE, state, 0, DPAD_UP, DPAD_DOWN, LEFT, RIGHT);
            runs(Command.NONE, state, 1, DPAD_UP, DPAD_DOWN, LEFT, RIGHT);
            runs(Command.CELL_MOVE, state, 3, DPAD_UP, DPAD_DOWN, LEFT, RIGHT);
            runs(Command.CELL_CLICK, state, 0, OK, ENTER, NUMPAD_ENTER);
        }
        toView(W | P | E, 0, DPAD_UP, DPAD_DOWN, LEFT, RIGHT, OK, ENTER, NUMPAD_ENTER);
        int dismissedKeyboard = W | P | E | BrowserKeyPolicy.STATE_IME_HIDDEN;
        runs(Command.CELL_MOVE, dismissedKeyboard, 0, DPAD_UP, DPAD_DOWN);
        toView(dismissedKeyboard, 0, LEFT, RIGHT, OK, ENTER, NUMPAD_ENTER, K0, STAR, POUND);
        runs(Command.POINTER_MOVE, dismissedKeyboard | C, 0, DPAD_UP, DPAD_DOWN);
        toView(W, 0, DPAD_UP, DPAD_DOWN, LEFT, RIGHT, OK, ENTER, NUMPAD_ENTER);
        toView(W | P | I | E, 0, DPAD_UP, DPAD_DOWN, LEFT, RIGHT, OK, ENTER);

        // --- Text entry: an editable element of the focused page ------------------------------------------------
        for (int state : new int[]{W | P | C | E, W | P | E, W | P | C | I | E, W | C | F | E, W | P | C | F | E,
                W | C | F | V | E, W | P | I | F | V | E}) {
            // Keys that can type are never taken as shortcuts
            toView(state, 0, K0, K1, K4, K5, K6, K7, K8, K9, BrowserKeyPolicy.KEY_NUMPAD_0, BrowserUrlPolicy.KEY_NUMPAD_4,
                    BrowserUrlPolicy.KEY_NUMPAD_9, STAR, POUND, SPACE);
            toView(state, 3, K0, K4, STAR, POUND, SPACE);
            untouched(state, 0, DEL, LETTER_A, BACK, VOLUME_UP);
            // Keys that cannot type keep working
            runs(Command.FOCUS_TOOLBAR, state, 0, MENU, BOOKMARK, RED);
            runs(Command.EDIT_ADDRESS, state, 0, SEARCH);
            // ... except reload, desktop mode and new tab, which would drop the typed text
            toView(state, 0, GREEN, BLUE);
            toView(state, 3, GREEN, BLUE);
            plays(OttMediaAction.TOGGLE_PLAY_PAUSE, state, 0, PLAY_PAUSE);
            plays(OttMediaAction.SEEK_BACK_10, state, 0, REWIND);
            toView(state, 0, PAGE_UP, PAGE_DOWN);
        }
        // Enter is typed into the field, the remote's OK key stays the cursor button
        toView(W | P | C | E, 0, ENTER, NUMPAD_ENTER);
        runs(Command.POINTER_CLICK, W | P | C | E, 0, OK);
        // Yellow and INFO cannot type: OTT app mode keeps them; outside it yellow (new tab) stays with the field
        plays(OttMediaAction.SKIP_INTRO_OR_NEXT, W | P | C | I | E, 0, YELLOW);
        plays(OttMediaAction.SHOW_SHORTCUT_GUIDE, W | P | C | I | E, 0, INFO);
        toView(W | P | C | E, 0, YELLOW);
        toView(W | P | E, 0, YELLOW);
        // Without a focused field the colour keys are shortcuts again
        runs(Command.NEW_TAB, W | P | C, 0, YELLOW);
        runs(Command.RELOAD, W | P | C, 0, GREEN);
        runs(Command.TOGGLE_DESKTOP, W | P | C, 0, BLUE);
        untouched(W | P | C | E, 0, INFO);
        // The editable bit only counts while the page has the focus
        runs(Command.EDIT_ADDRESS, W | T | C | E, 0, K0);
        runs(Command.TOGGLE_CURSOR, W | T | C | E, 0, STAR);
        plays(OttMediaAction.SEEK_BACK_10, W | T | C | I | E, 0, K4);
        runs(Command.EDIT_ADDRESS, W | C | E, 0, K0);
        runs(Command.POINTER_CLICK, W | C | E, 0, ENTER);
        runs(Command.EDIT_ADDRESS, W | P | C | E | X, 0, K0);

        // --- Toolbar or multi-tab bar has focus (STATE_TOOLBAR_FOCUSED) -----------------------------------------
        for (int state : new int[]{W | T | C, W | T, W | T | C | I}) {
            toView(state, 0, DPAD_UP, LEFT, RIGHT, OK, ENTER, NUMPAD_ENTER);
            runs(Command.FOCUS_PAGE, state, 0, DPAD_DOWN);
            runs(Command.NONE, state, 1, DPAD_DOWN);
            runs(Command.PAGE_UP, state, 0, PAGE_UP, CHANNEL_UP);
            runs(Command.PAGE_DOWN, state, 0, PAGE_DOWN, CHANNEL_DOWN);
            runs(Command.PAGE_DOWN, state, 5, PAGE_DOWN, CHANNEL_DOWN);
            runs(Command.EDIT_ADDRESS, state, 0, MENU, BOOKMARK, RED);
            plays(OttMediaAction.TOGGLE_PLAY_PAUSE, state, 0, PLAY_PAUSE);
        }
        runs(Command.EDIT_ADDRESS, W | T | C, 0, K0);
        runs(Command.NEW_TAB, W | T | C, 0, YELLOW);

        // --- Empty tab: no WebView, the start card or the toolbar has focus ---------------------------------------------
        for (int state : new int[]{0, C, T | C, C | I}) {
            toView(state, 0, DPAD_UP, DPAD_DOWN, LEFT, RIGHT, OK, ENTER);
            runs((state & I) != 0 && (state & T) == 0 ? Command.FOCUS_TOOLBAR : Command.EDIT_ADDRESS,
                    state, 0, MENU, BOOKMARK, RED);
            runs(Command.EDIT_ADDRESS, state, 0, SEARCH);
            runs(Command.TOGGLE_CURSOR, state, 0, STAR);
            runs(Command.TOGGLE_DESKTOP, state, 0, POUND, BLUE);
            runs(Command.RELOAD, state, 0, GREEN);
            untouched(state, 0, PAGE_UP, PAGE_DOWN, CHANNEL_UP, CHANNEL_DOWN, PLAY_PAUSE, REWIND, K4, K9, SPACE, BACK);
        }
        runs(Command.EDIT_ADDRESS, C, 0, K0);
        runs(Command.NEW_TAB, C, 0, YELLOW);
        untouched(C | I, 0, K0, YELLOW);

        // --- Error card covers the page: its buttons get D-pad and OK, the page gets nothing ---------------------------
        for (int state : new int[]{W | C | X, W | X, C | X, W | C | I | X, W | C | E | X, W | P | C | E | X}) {
            toView(state, 0, DPAD_UP, DPAD_DOWN, LEFT, RIGHT, OK, ENTER);
            runs((state & I) != 0 && (state & T) == 0 ? Command.FOCUS_TOOLBAR : Command.EDIT_ADDRESS,
                    state, 0, MENU, BOOKMARK, RED);
            runs(Command.RELOAD, state, 0, GREEN);
            runs(Command.TOGGLE_CURSOR, state, 0, STAR);
            untouched(state, 0, PAGE_UP, PAGE_DOWN, CHANNEL_UP, CHANNEL_DOWN, PLAY_PAUSE, REWIND, K4, K5, SPACE);
        }
        toView(W | T | C | X, 0, DPAD_DOWN);
        runs(Command.EDIT_ADDRESS, W | C | X, 0, K0);
        untouched(W | C | I | X, 0, K0, YELLOW);

        // --- Fullscreen video of the top document: D-pad transport and the number shortcuts ----------------------
        for (int state : new int[]{W | C | F | V, W | F | V, W | C | I | F | V, W | P | F | V, W | T | F | V}) {
            plays(OttMediaAction.SEEK_BACK_10, state, 0, LEFT, K4, REWIND);
            plays(OttMediaAction.SEEK_FORWARD_10, state, 0, RIGHT, K6);
            plays(OttMediaAction.TOGGLE_PLAY_PAUSE, state, 0, OK, ENTER, NUMPAD_ENTER, SPACE, PLAY_PAUSE);
            plays(OttMediaAction.TOGGLE_FULLSCREEN, state, 0, K5);
            plays(OttMediaAction.TOGGLE_CAPTIONS, state, 0, K7);
            plays(OttMediaAction.SKIP_INTRO_OR_NEXT, state, 0, K8, YELLOW);
            plays(OttMediaAction.SHOW_SHORTCUT_GUIDE, state, 0, K9, INFO);
            // Up and down stay with the page, the remote mouse cursor is never used in fullscreen
            toView(state, 0, DPAD_UP, DPAD_DOWN, PAGE_UP, PAGE_DOWN);
            runs(Command.FOCUS_TOOLBAR, state, 0, MENU, BOOKMARK, RED);
            untouched(state, 0, K0, K1, BACK, VOLUME_UP);
        }
        // The D-pad transport of a fullscreen video does not yield to an editable element
        plays(OttMediaAction.SEEK_BACK_10, W | C | F | V | E, 0, LEFT);
        plays(OttMediaAction.SEEK_FORWARD_10, W | C | F | V | E, 0, RIGHT);
        plays(OttMediaAction.TOGGLE_PLAY_PAUSE, W | C | F | V | E, 0, OK, ENTER, NUMPAD_ENTER);

        // --- Any other fullscreen content (cross-origin player, game, slides) keeps its keys --------------------------
        for (int state : new int[]{W | C | F, W | F, W | C | F | E, W | P | F}) {
            toView(state, 0, DPAD_UP, DPAD_DOWN, LEFT, RIGHT, OK, ENTER, NUMPAD_ENTER, PAGE_UP, PAGE_DOWN);
            toView(state, 4, LEFT, RIGHT, OK);
            runs(Command.FOCUS_TOOLBAR, state, 0, MENU, BOOKMARK, RED);
            if ((state & E) == 0) {
                runs(Command.RELOAD, state, 0, GREEN);
                untouched(state, 0, YELLOW);
            } else {
                // A focused field keeps the colour keys (reload would drop the typed text)
                toView(state, 0, GREEN, YELLOW);
            }
            plays(OttMediaAction.TOGGLE_PLAY_PAUSE, state, 0, PLAY_PAUSE);
            plays(OttMediaAction.SEEK_BACK_10, state, 0, REWIND);
            untouched(state, 0, INFO, BACK, VOLUME_UP);
        }
        untouched(W | C | F, 0, K0, K1, K4, K5, K6, K7, K8, K9, SPACE);
        runs(Command.TOGGLE_CURSOR, W | C | F, 0, STAR);
        // OTT app mode keeps its number shortcuts there, but not the D-pad transport
        plays(OttMediaAction.SEEK_BACK_10, W | C | I | F, 0, K4);
        plays(OttMediaAction.TOGGLE_FULLSCREEN, W | C | I | F, 0, K5);
        toView(W | C | I | F, 0, LEFT, RIGHT, OK, DPAD_UP, DPAD_DOWN);
        // The video bit means nothing without a fullscreen view
        runs(Command.POINTER_MOVE, W | P | C | V, 0, LEFT, RIGHT);
        runs(Command.POINTER_CLICK, W | P | C | V, 0, OK);
        untouched(W | P | C | V, 0, K4, K5);
        runs(Command.CELL_MOVE, W | P | V, 0, LEFT, RIGHT);
        runs(Command.CELL_CLICK, W | P | V, 0, OK);

        // --- Held keys --------------------------------------------------------------------------------------------------
        // One-shot shortcuts run once; the held key stays consumed without running again
        for (int repeat : new int[]{1, 2, 8, 40}) {
            runs(Command.NONE, W | P | C, repeat, MENU, BOOKMARK, RED, K0, SEARCH, STAR, POUND, BLUE, GREEN, YELLOW, PLAY_PAUSE);
            runs(Command.NONE, W | P | C | I, repeat, K5, K7, K8, K9, YELLOW, INFO, SPACE);
            runs(Command.NONE, W | C | F | V, repeat, OK, ENTER, K5);
            runs(Command.PAGE_DOWN, W | P | C, repeat, CHANNEL_DOWN);
            runs(Command.PAGE_UP, W | T | C, repeat, PAGE_UP, CHANNEL_UP);
        }
        // A held seek key steps on every eighth repeat instead of seeking 30 s on each one
        for (int repeat = 1; repeat <= 40; repeat++) {
            if (repeat % BrowserKeyPolicy.SEEK_REPEAT_STEP == 0) {
                plays(OttMediaAction.SEEK_BACK_30, W | C | F | V, repeat, LEFT, K4, REWIND);
                plays(OttMediaAction.SEEK_FORWARD_30, W | C | F | V, repeat, RIGHT, K6);
                plays(OttMediaAction.SEEK_BACK_30, W | P | C | I, repeat, K4, REWIND, MEDIA_PREVIOUS);
                plays(OttMediaAction.SEEK_FORWARD_30, W | P | C | I, repeat, K6, MEDIA_NEXT);
            } else {
                runs(Command.NONE, W | C | F | V, repeat, LEFT, RIGHT, K4, K6, REWIND);
                runs(Command.NONE, W | P | C | I, repeat, K4, K6, REWIND, MEDIA_PREVIOUS, MEDIA_NEXT);
            }
        }
        plays(OttMediaAction.SEEK_BACK_30, W | P | C, 0, MEDIA_PREVIOUS);
        plays(OttMediaAction.SKIP_INTRO_OR_NEXT, W | P | C, 0, MEDIA_NEXT);

        checks++;
        if (!BrowserKeyPolicy.isFullscreenTransportKey(LEFT) || !BrowserKeyPolicy.isFullscreenTransportKey(RIGHT)
                || !BrowserKeyPolicy.isFullscreenTransportKey(OK) || !BrowserKeyPolicy.isFullscreenTransportKey(ENTER)
                || !BrowserKeyPolicy.isFullscreenTransportKey(NUMPAD_ENTER)
                || BrowserKeyPolicy.isFullscreenTransportKey(DPAD_UP) || BrowserKeyPolicy.isFullscreenTransportKey(DPAD_DOWN)
                || BrowserKeyPolicy.isFullscreenTransportKey(K4) || BrowserKeyPolicy.isFullscreenTransportKey(SPACE)) {
            throw new AssertionError("Fullscreen transport keys are D-pad left/right and OK/Enter only");
        }
    }

    private static void pressConsistency() {
        // A press taken as a shortcut: the page sees neither the down, nor a repeat, nor the up
        Router router = new Router();
        step("ott down", router, K4, DOWN, 0, 100L, false, W | P | C | I, Route.CONSUME, Command.MEDIA, OttMediaAction.SEEK_BACK_10);
        step("ott repeat", router, K4, DOWN, 1, 100L, W | P | C | I, Route.CONSUME, Command.NONE);
        step("ott up", router, K4, UP, 0, 100L, W | P | C | I, Route.CONSUME, Command.NONE);
        step("menu down on page focuses toolbar", router, MENU, DOWN, 0, 110L, W | P | C, Route.CONSUME, Command.FOCUS_TOOLBAR);
        step("menu up on toolbar", router, MENU, UP, 0, 110L, W | T | C, Route.CONSUME, Command.NONE);
        step("second menu down on toolbar/tabBar opens address dialog", router, MENU, DOWN, 0, 112L, W | T | C,
                Route.CONSUME, Command.EDIT_ADDRESS);
        // The address dialog took the window focus: the framework cancels the press
        step("menu canceled up", router, MENU, UP, 0, 112L, true, W | T | C, Route.CONSUME, Command.NONE, OttMediaAction.NONE);
        step("bookmark down on page focuses toolbar", router, BOOKMARK, DOWN, 0, 114L, W | P | C,
                Route.CONSUME, Command.FOCUS_TOOLBAR);
        step("bookmark up on toolbar", router, BOOKMARK, UP, 0, 114L, W | T | C, Route.CONSUME, Command.NONE);
        step("bookmark down on toolbar opens address dialog", router, BOOKMARK, DOWN, 0, 116L, W | T | C,
                Route.CONSUME, Command.EDIT_ADDRESS);
        step("bookmark up", router, BOOKMARK, UP, 0, 116L, W | T | C, Route.CONSUME, Command.NONE);

        // It stays consumed when the state changes while the key is held
        router = new Router();
        step("star down", router, STAR, DOWN, 0, 200L, W | P | C, Route.CONSUME, Command.TOGGLE_CURSOR);
        step("star repeat, field focused meanwhile", router, STAR, DOWN, 1, 200L, W | P | C | E, Route.CONSUME, Command.NONE);
        step("star up, field focused meanwhile", router, STAR, UP, 0, 200L, W | P | C | E, Route.CONSUME, Command.NONE);

        // A press that went to the view keeps going there, whatever the state becomes
        router = new Router();
        step("digit typed down", router, K4, DOWN, 0, 300L, W | P | C | I | E, Route.VIEW, Command.NONE);
        step("digit typed repeat", router, K4, DOWN, 1, 300L, W | P | C | I, Route.VIEW, Command.NONE);
        step("digit typed up", router, K4, UP, 0, 300L, W | P | C | I, Route.VIEW, Command.NONE);
        step("next press is a shortcut again", router, K4, DOWN, 0, 310L, false, W | P | C | I,
                Route.CONSUME, Command.MEDIA, OttMediaAction.SEEK_BACK_10);
        step("its up", router, K4, UP, 0, 310L, W | P | C | I, Route.CONSUME, Command.NONE);
        step("enter typed down", router, ENTER, DOWN, 0, 315L, W | P | C | E, Route.VIEW, Command.NONE);
        step("enter typed up, field left meanwhile", router, ENTER, UP, 0, 315L, W | P | C, Route.VIEW, Command.NONE);
        step("back down", router, BACK, DOWN, 0, 320L, W | P | C, Route.DEFAULT, Command.NONE);
        step("back up", router, BACK, UP, 0, 320L, W | C | F | V, Route.DEFAULT, Command.NONE);
        step("toolbar left down", router, LEFT, DOWN, 0, 330L, W | T | C, Route.VIEW, Command.NONE);
        step("toolbar left repeat after focus moved to the page", router, LEFT, DOWN, 1, 330L, W | P | C, Route.VIEW, Command.NONE);
        step("toolbar left up", router, LEFT, UP, 0, 330L, W | P | C, Route.VIEW, Command.NONE);

        // Toolbar -> tabBar -> page: holding DPAD_DOWN after landing on tabBar (still W | T | C) does not overshoot into web
        router = new Router();
        step("toolbar down to tabBar", router, DPAD_DOWN, DOWN, 0, 410L, W | T | C, Route.CONSUME, Command.FOCUS_PAGE);
        step("held on tabBar does not overshoot", router, DPAD_DOWN, DOWN, 1, 410L, W | T | C, Route.CONSUME, Command.NONE);
        step("released on tabBar", router, DPAD_DOWN, UP, 0, 410L, W | T | C, Route.CONSUME, Command.NONE);
        step("tabBar left goes to tab button, not cursor", router, LEFT, DOWN, 0, 412L, W | T | C, Route.VIEW, Command.NONE);
        step("tabBar left up", router, LEFT, UP, 0, 412L, W | T | C, Route.VIEW, Command.NONE);
        step("tabBar ok clicks tab button, not cursor", router, OK, DOWN, 0, 414L, W | T | C, Route.VIEW, Command.NONE);
        step("tabBar ok up", router, OK, UP, 0, 414L, W | T | C, Route.VIEW, Command.NONE);
        step("tabBar down to page", router, DPAD_DOWN, DOWN, 0, 416L, W | T | C, Route.CONSUME, Command.FOCUS_PAGE);
        step("tabBar down up", router, DPAD_DOWN, UP, 0, 416L, W | P | C, Route.CONSUME, Command.NONE);
        router = new Router();
        step("toolbar down", router, DPAD_DOWN, DOWN, 0, 400L, W | T | C, Route.CONSUME, Command.FOCUS_PAGE);
        step("held, cursor on", router, DPAD_DOWN, DOWN, 1, 400L, W | P | C, Route.CONSUME, Command.POINTER_MOVE);
        step("held, cursor off", router, DPAD_DOWN, DOWN, 2, 400L, W | P, Route.CONSUME, Command.NONE);
        step("released", router, DPAD_DOWN, UP, 0, 400L, W | P, Route.CONSUME, Command.NONE);

        // Cursor at the top edge hands the focus to the toolbar; the held key does not walk the toolbar
        router = new Router();
        step("cursor up", router, DPAD_UP, DOWN, 0, 450L, W | P | C, Route.CONSUME, Command.POINTER_MOVE);
        step("held on the toolbar", router, DPAD_UP, DOWN, 1, 450L, W | T | C, Route.CONSUME, Command.NONE);
        step("released on the toolbar", router, DPAD_UP, UP, 0, 450L, W | T | C, Route.CONSUME, Command.NONE);

        // The cursor clicks when OK is released
        router = new Router();
        step("ok down", router, OK, DOWN, 0, 500L, W | P | C, Route.CONSUME, Command.NONE);
        step("ok held", router, OK, DOWN, 1, 500L, W | P | C, Route.CONSUME, Command.NONE);
        step("ok up", router, OK, UP, 0, 500L, W | P | C, Route.CONSUME, Command.POINTER_CLICK);
        step("ok down", router, OK, DOWN, 0, 510L, W | P | C, Route.CONSUME, Command.NONE);
        step("canceled ok up", router, OK, UP, 0, 510L, true, W | P | C, Route.CONSUME, Command.NONE, OttMediaAction.NONE);
        step("ok down", router, OK, DOWN, 0, 520L, W | P | C, Route.CONSUME, Command.NONE);
        step("ok up after the error card appeared", router, OK, UP, 0, 520L, W | C | X, Route.CONSUME, Command.NONE);
        step("ok down", router, OK, DOWN, 0, 530L, W | P | C, Route.CONSUME, Command.NONE);
        step("ok up after a fullscreen view appeared", router, OK, UP, 0, 530L, W | C | F | V, Route.CONSUME, Command.NONE);
        step("ok down", router, OK, DOWN, 0, 540L, W | P | C, Route.CONSUME, Command.NONE);
        step("ok up after the cursor was switched off", router, OK, UP, 0, 540L, W | P, Route.CONSUME, Command.NONE);
        step("cell ok down", router, OK, DOWN, 0, 541L, W | P, Route.CONSUME, Command.NONE);
        step("held cell ok", router, OK, DOWN, 2, 541L, W | P, Route.CONSUME, Command.NONE);
        step("cell ok up", router, OK, UP, 0, 541L, W | P, Route.CONSUME, Command.CELL_CLICK);
        for (int state : new int[]{W | P | C, W | T, W | X, W | P | F | V, W | P | E}) {
            step("cell ok down", router, OK, DOWN, 0, 542L, W | P, Route.CONSUME, Command.NONE);
            step("cell ok up after focus or mode change", router, OK, UP, 0, 542L, state, Route.CONSUME, Command.NONE);
        }
        step("cell ok down", router, OK, DOWN, 0, 543L, W | P, Route.CONSUME, Command.NONE);
        step("canceled cell ok up", router, OK, UP, 0, 543L, true, W | P, Route.CONSUME, Command.NONE, OttMediaAction.NONE);
        step("ok down", router, OK, DOWN, 0, 545L, W | P | C, Route.CONSUME, Command.NONE);
        step("ok up with the toolbar focused", router, OK, UP, 0, 545L, W | T | C, Route.CONSUME, Command.NONE);
        step("enter down", router, ENTER, DOWN, 0, 550L, W | P | C, Route.CONSUME, Command.NONE);
        step("enter up", router, ENTER, UP, 0, 550L, W | P | C, Route.CONSUME, Command.POINTER_CLICK);
        // An OK press that started as playback control never turns into a click
        step("fullscreen ok down", router, OK, DOWN, 0, 560L, false, W | C | F | V,
                Route.CONSUME, Command.MEDIA, OttMediaAction.TOGGLE_PLAY_PAUSE);
        step("fullscreen ok up after fullscreen ended", router, OK, UP, 0, 560L, W | P | C, Route.CONSUME, Command.NONE);

        // A key-up without its key-down (dialog closed, IME hidden, other window) is never acted on
        router = new Router();
        step("stray ok up", router, OK, UP, 0, 600L, W | P | C, Route.DEFAULT, Command.NONE);
        step("stray menu up", router, MENU, UP, 0, 601L, W | P | C, Route.DEFAULT, Command.NONE);
        step("ok down", router, OK, DOWN, 0, 610L, W | P | C, Route.CONSUME, Command.NONE);
        step("ok up of another press", router, OK, UP, 0, 611L, W | P | C, Route.DEFAULT, Command.NONE);
        step("ok up", router, OK, UP, 0, 610L, W | P | C, Route.CONSUME, Command.POINTER_CLICK);
        step("second up of the same press", router, OK, UP, 0, 610L, W | P | C, Route.DEFAULT, Command.NONE);

        // A key already held when the window got the focus runs no one-shot shortcut and no click
        router = new Router();
        step("menu held from a dialog", router, MENU, DOWN, 3, 700L, W | P | C, Route.CONSUME, Command.NONE);
        step("menu up", router, MENU, UP, 0, 700L, W | P | C, Route.CONSUME, Command.NONE);
        step("ok held from a dialog", router, OK, DOWN, 2, 710L, W | P | C, Route.CONSUME, Command.NONE);
        step("ok up", router, OK, UP, 0, 710L, W | P | C, Route.CONSUME, Command.NONE);
        step("left held from a dialog still drives the cursor", router, LEFT, DOWN, 2, 720L, W | P | C,
                Route.CONSUME, Command.POINTER_MOVE);
        step("left up", router, LEFT, UP, 0, 720L, W | P | C, Route.CONSUME, Command.NONE);

        // Holding a fullscreen seek key: one step at once, then one step per eighth repeat
        router = new Router();
        int seeks = 0;
        for (int repeat = 0; repeat <= 24; repeat++) {
            Decision decision = router.route(LEFT, DOWN, repeat, 800L, false, W | C | F | V);
            checks++;
            if (decision.route != Route.CONSUME) throw new AssertionError("Held seek key reached the page at repeat " + repeat);
            if (decision.command == Command.MEDIA) seeks++;
        }
        checks++;
        if (seeks != 4) throw new AssertionError("Expected 4 seek steps for 24 repeats, got " + seeks);
        step("seek up", router, LEFT, UP, 0, 800L, W | C | F | V, Route.CONSUME, Command.NONE);
        // The probe found no video while the key was held: the held press stays consumed, the next one passes
        step("seek down", router, RIGHT, DOWN, 0, 810L, false, W | C | F | V,
                Route.CONSUME, Command.MEDIA, OttMediaAction.SEEK_FORWARD_10);
        step("held, not a video after all", router, RIGHT, DOWN, 8, 810L, W | C | F, Route.CONSUME, Command.NONE);
        step("released", router, RIGHT, UP, 0, 810L, W | C | F, Route.CONSUME, Command.NONE);
        step("next press goes to the page", router, RIGHT, DOWN, 0, 820L, W | C | F, Route.VIEW, Command.NONE);
        step("and its up", router, RIGHT, UP, 0, 820L, W | C | F, Route.VIEW, Command.NONE);

        // Anything but down and up is left alone
        step("ACTION_MULTIPLE", router, K4, 2, 0, 900L, W | P | C | I, Route.DEFAULT, Command.NONE);
    }

    public static void main(String[] args) {
        pressTable();
        pressConsistency();
        System.out.println("Browser key policy: " + checks + " checks passed");
    }
}
