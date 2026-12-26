package org.ct1105.homepanel.tv;

import android.os.Build;
import android.service.dreams.DreamService;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowManager;

/** System screensaver. Android consumes the first input and returns to the previous screen. */
public final class PanelClockDreamService extends DreamService {
    @Override public void onAttachedToWindow() {
        super.onAttachedToWindow();
        setInteractive(false);
        setFullscreen(true);
        setScreenBright(false);
        Window window = getWindow();
        WindowManager.LayoutParams params = window.getAttributes();
        params.screenBrightness = GenieCommandPolicy.IDLE_SCREEN_BRIGHTNESS;
        window.setAttributes(params);
        setContentView(new StandbyClockView(window.getContext(), "방향키를 누르면 이전 화면으로 돌아갑니다"));
        if (Build.VERSION.SDK_INT >= 30) {
            window.getInsetsController().hide(WindowInsets.Type.systemBars());
        } else {
            window.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LOW_PROFILE
                    | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION);
        }
    }
}
