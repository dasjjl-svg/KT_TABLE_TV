package org.ct1105.voice.tv;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.drawable.ColorDrawable;
import android.os.Bundle;
import android.os.ResultReceiver;
import android.speech.RecognizerIntent;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.WindowManager;

/** External Android speech intents still return their result to the calling activity. */
public final class VoicePromptActivity extends Activity {
    static final String EXAMPLE = "org.ct1105.voice.tv.EXAMPLE";
    private VoicePopup popup;
    private VoiceSession session;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        getWindow().setGravity(Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        getWindow().setDimAmount(.18f);
        WindowManager.LayoutParams window = getWindow().getAttributes();
        window.y = VoiceUi.dp(this, 22);
        getWindow().setAttributes(window);

        Intent request = getIntent();
        boolean command = Intent.ACTION_VOICE_COMMAND.equals(request.getAction());
        session = new VoiceSession(this, command, request.getStringExtra(RecognizerIntent.EXTRA_LANGUAGE));
        popup = new VoicePopup(this, request, this::action, this::finish);
        setContentView(popup.view());
        getWindow().setLayout(popup.width(), WindowManager.LayoutParams.WRAP_CONTENT);
        popup.start(command && request.getBooleanExtra(EXAMPLE, false));
    }

    private void action(int what, ResultReceiver receiver) {
        if (what == VoicePopup.LISTEN
                && checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 10);
        } else {
            session.action(what, receiver);
        }
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        if (code == 10 && !isFinishing()) {
            if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) popup.start(false);
            else popup.permissionDenied();
        }
    }

    @Override public boolean dispatchKeyEvent(KeyEvent event) {
        return popup != null && popup.scroll(event) || super.dispatchKeyEvent(event);
    }

    @Override protected void onStop() {
        popup.release();
        super.onStop();
        if (!isFinishing()) finish();
    }
}
