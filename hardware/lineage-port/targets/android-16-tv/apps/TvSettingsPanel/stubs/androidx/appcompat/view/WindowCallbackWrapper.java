package androidx.appcompat.view;

import android.view.*;
import android.view.accessibility.AccessibilityEvent;

// Compile-only signatures. The host supplies AndroidX's forwarding implementation.
public abstract class WindowCallbackWrapper implements Window.Callback {
    public WindowCallbackWrapper(Window.Callback wrapped) {}
    public final Window.Callback getWrapped() { throw new AssertionError(); }
    public boolean dispatchKeyEvent(KeyEvent event) { return false; }
    public boolean dispatchTouchEvent(MotionEvent event) { return false; }
    public boolean dispatchGenericMotionEvent(MotionEvent event) { return false; }
    public boolean dispatchKeyShortcutEvent(KeyEvent event) { return false; }
    public boolean dispatchPopulateAccessibilityEvent(AccessibilityEvent event) { return false; }
    public boolean dispatchTrackballEvent(MotionEvent event) { return false; }
    public void onActionModeFinished(ActionMode mode) {}
    public void onActionModeStarted(ActionMode mode) {}
    public void onAttachedToWindow() {}
    public boolean onCreatePanelMenu(int id, Menu menu) { return false; }
    public View onCreatePanelView(int id) { return null; }
    public void onDetachedFromWindow() {}
    public boolean onMenuItemSelected(int id, MenuItem item) { return false; }
    public boolean onMenuOpened(int id, Menu menu) { return false; }
    public void onPanelClosed(int id, Menu menu) {}
    public boolean onPreparePanel(int id, View view, Menu menu) { return false; }
    public boolean onSearchRequested() { return false; }
    public boolean onSearchRequested(SearchEvent event) { return false; }
    public void onWindowAttributesChanged(WindowManager.LayoutParams params) {}
    public void onWindowFocusChanged(boolean focus) {}
    public ActionMode onWindowStartingActionMode(ActionMode.Callback callback) { return null; }
    public ActionMode onWindowStartingActionMode(ActionMode.Callback callback, int type) { return null; }
}
