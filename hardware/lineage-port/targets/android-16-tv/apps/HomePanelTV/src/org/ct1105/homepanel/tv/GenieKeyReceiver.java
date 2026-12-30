package org.ct1105.homepanel.tv;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.provider.Settings;
import android.util.Log;
import android.view.KeyEvent;
import android.widget.Toast;

public final class GenieKeyReceiver extends BroadcastReceiver {
    @Override
    @SuppressWarnings("deprecation")
    public void onReceive(Context context, Intent intent) {
        if (intent == null || !"android.intent.action.GLOBAL_BUTTON".equals(intent.getAction())) return;
        KeyEvent event = intent.getParcelableExtra(Intent.EXTRA_KEY_EVENT);
        if (!GenieKeyPolicy.isShortcutPress(event)) return;
        GenieKeyPolicy.Target shortcut = GenieKeyPolicy.target(event.getScanCode());
        try {
            Intent target;
            if (shortcut == GenieKeyPolicy.Target.VOICE) {
                HomeActivity home = ((HomePanelApp) context.getApplicationContext()).resumedHome;
                if (home != null && home.hasWindowFocus()) {
                    home.showVoice();
                    return;
                }
                // Other apps keep their normal Android speech intent.
                target = new Intent(Intent.ACTION_VOICE_COMMAND).setClassName(
                        "org.ct1105.voice.tv", "org.ct1105.voice.tv.VoicePromptActivity");
            } else if (shortcut == GenieKeyPolicy.Target.CLOCK) {
                target = new Intent(context, HomeActivity.class).setAction(HomeActivity.ACTION_STANDBY);
            } else {
                target = new Intent(Settings.ACTION_SETTINGS);
            }
            context.startActivity(target.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP));
        } catch (RuntimeException ex) {
            Log.w("HomePanelTV", "Cannot open TV shortcut", ex);
            if (shortcut == GenieKeyPolicy.Target.VOICE) {
                Toast.makeText(context, "음성인식을 열 수 없습니다. 음성 서비스 설치 상태를 확인해 주세요.",
                        Toast.LENGTH_LONG).show();
            }
        }
    }
}
