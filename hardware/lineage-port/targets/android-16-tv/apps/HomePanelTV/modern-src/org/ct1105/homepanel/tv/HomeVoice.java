package org.ct1105.homepanel.tv;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.os.IBinder;
import android.os.Message;
import android.os.Parcel;
import android.os.Messenger;
import android.os.RemoteException;
import android.os.ResultReceiver;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.FrameLayout;

import org.ct1105.voice.tv.VoicePopup;

/** The Genie key adds a child to the existing home content. Nothing takes window focus. */
final class HomeVoice implements ServiceConnection {
    private final HomeActivity home;
    private final View previousFocus;
    private final ViewGroup content;
    private final FrameLayout layer;
    private final VoicePopup popup;
    private Messenger service;
    private ResultReceiver waiting;
    private boolean bound, closed, stopWhenReady;
    private final Runnable timeout = this::unavailable;

    HomeVoice(HomeActivity home) {
        this.home = home;
        previousFocus = home.getCurrentFocus();
        content = home.findViewById(android.R.id.content);
        layer = new FrameLayout(home);
        layer.setBackgroundColor(0x2e000000);
        layer.setOnClickListener(v -> home.dismissVoice());
        popup = new VoicePopup(home, null, this::send, home::dismissVoice);
        popup.view().setClickable(true);
        popup.view().setFocusable(false);
        FrameLayout.LayoutParams params = new FrameLayout.LayoutParams(
                popup.width(), ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        params.bottomMargin = home.dp(22);
        layer.addView(popup.view(), params);
        layer.setAccessibilityPaneTitle("음성 인식");
        content.addView(layer, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT);
        popup.start(false);
    }

    private void send(int action, ResultReceiver reply) {
        if (closed) return;
        if (service == null) {
            if (action == VoicePopup.STOP && waiting != null) stopWhenReady = true;
            if (action != VoicePopup.LISTEN) return;
            waiting = reply;
            Intent target = new Intent().setClassName("org.ct1105.voice.tv", "org.ct1105.voice.tv.HomeVoiceService");
            try {
                bound = home.bindService(target, this, Context.BIND_AUTO_CREATE);
            } catch (SecurityException denied) {
                bound = false;
            }
            if (!bound) unavailable();
            else layer.postDelayed(timeout, 3500);
            return;
        }
        Message request = Message.obtain(null, action);
        // Only send the framework ResultReceiver across processes. The anonymous
        // UI callback belongs to Home's class loader, not the remote message bundle.
        Parcel parcel = Parcel.obtain();
        try {
            reply.writeToParcel(parcel, 0);
            parcel.setDataPosition(0);
            request.getData().putParcelable(VoicePopup.REPLY, ResultReceiver.CREATOR.createFromParcel(parcel));
        } finally {
            parcel.recycle();
        }
        try {
            service.send(request);
        } catch (RemoteException disconnected) {
            if (action != VoicePopup.CANCEL) unavailable();
        }
    }

    @Override public void onServiceConnected(ComponentName name, IBinder binder) {
        if (!bound || closed || waiting == null) return;
        layer.removeCallbacks(timeout);
        service = new Messenger(binder);
        ResultReceiver receiver = waiting;
        waiting = null;
        send(VoicePopup.LISTEN, receiver);
        if (stopWhenReady) send(VoicePopup.STOP, receiver);
    }

    @Override public void onNullBinding(ComponentName name) { unavailable(); }
    @Override public void onBindingDied(ComponentName name) { unavailable(); }
    @Override public void onServiceDisconnected(ComponentName name) { unavailable(); }

    private void disconnect() {
        layer.removeCallbacks(timeout);
        if (bound) {
            bound = false;
            home.unbindService(this);
        }
        stopWhenReady = false;
        waiting = null;
        service = null;
    }

    private void unavailable() {
        if (closed) return;
        disconnect();
        popup.unavailable();
    }

    void close() {
        popup.release();
        closed = true;
        disconnect();
        content.removeView(layer);
        if (previousFocus != null && previousFocus.isShown()) previousFocus.requestFocus();
    }

    boolean key(KeyEvent event) {
        int code = event.getKeyCode();
        if (code == KeyEvent.KEYCODE_VOLUME_UP || code == KeyEvent.KEYCODE_VOLUME_DOWN
                || code == KeyEvent.KEYCODE_VOLUME_MUTE || KeyEvent.isMediaSessionKey(code)) return false;
        if (code == KeyEvent.KEYCODE_BACK || code == KeyEvent.KEYCODE_ESCAPE) {
            if (event.getAction() == KeyEvent.ACTION_UP && !event.isCanceled()) home.dismissVoice();
        } else if (code == KeyEvent.KEYCODE_DPAD_LEFT || code == KeyEvent.KEYCODE_DPAD_RIGHT) {
            if (event.getAction() == KeyEvent.ACTION_DOWN) {
                View button = layer.findFocus();
                if (button == null) layer.requestFocus();
                else {
                    View next = button.focusSearch(code == KeyEvent.KEYCODE_DPAD_LEFT ? View.FOCUS_LEFT : View.FOCUS_RIGHT);
                    if (next != null && next.getParent() == button.getParent()) next.requestFocus();
                }
            }
        } else if (!popup.scroll(event)) {
            // Let Button consume both halves of OK. Never pass an unmatched release to a home tile.
            layer.dispatchKeyEvent(event);
        }
        return true;
    }
}
