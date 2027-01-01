package org.ct1105.homepanel.tv;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.os.Bundle;
import android.provider.Settings;

/** Presents one action above TvSettings without bringing the singleTask launcher forward. */
public final class HomeSettingsActivity extends PanelActivity {
    private static final String PREFIX = "org.ct1105.homepanel.tv.action.";
    private static final int PICK_WALLPAPER = 43;
    private boolean choosingPhoto;
    private Thread request;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        registerHomeBack(() -> {
            if (activePane() == null) finish();
            else activePane().navigateBack();
        });
        String action = getIntent().getAction();
        if ((PREFIX + "PANEL_ADDRESS").equals(action)) {
            configurePanel();
        } else if ((PREFIX + "BRIGHTNESS").equals(action)) {
            openBrightnessPane();
        } else if ((PREFIX + "HDMI").equals(action)) {
            new HdmiSettings(this).show();
        } else if ((PREFIX + "PICTURE_MODE").equals(action)) {
            PqSettings.pictureMode(this, ((HomePanelApp) getApplication()).pqTuner()).show();
        } else if ((PREFIX + "WALLPAPER").equals(action)) {
            new WallpaperSettings(this).show();
        } else if ((PREFIX + "EYE_CARE").equals(action)) {
            PqSettings.eyeCare(this, ((HomePanelApp) getApplication()).pqTuner()).show();
        } else if ((PREFIX + "SOUND_MODE").equals(action)) {
            new SoundSettings(this, ((HomePanelApp) getApplication()).soundTuner()).show();
        } else if ((PREFIX + "IR_REMOTE").equals(action)) {
            new IrSettings(this).show();
        } else if ((PREFIX + "CONNECTION_STATUS").equals(action)) {
            checkPanel(false);
        } else if ((PREFIX + "REFRESH_PANEL").equals(action)) {
            checkPanel(true);
        } else {
            finish();
        }
    }

    private void checkPanel(boolean refresh) {
        PanelApiClient.Config config = activePanelConfig();
        if (config == null) {
            showConnectionStatus("패널 주소를 설정해 주세요");
            return;
        }
        SettingsPane page;
        if (refresh) {
            page = new SettingsPane(this, "실시간 데이터 새로고침");
            page.detail.setText("홈패널에서 최신 상태를 가져오는 중입니다.");
            page.action("닫기", page::dismiss);
            page.show();
        } else {
            page = showConnectionStatus("확인 중…");
        }
        // Settings also works before the launcher has a snapshot, or over a media app.
        request = new Thread(() -> {
            PanelApiClient.PanelSnapshot result = new PanelApiClient().fetchSnapshot(config, refresh);
            handler.post(() -> {
                if (isFinishing() || isDestroyed() || !page.isShowing()) return;
                if (refresh) {
                    page.detail.setText(result.connected ? "실시간 상태를 새로고침했어요."
                            : "새로고침하지 못했어요. 패널 주소와 네트워크를 확인해 주세요.");
                } else {
                    page.detail.setText(connectionReport(result.connected ? "연결됨" : "연결 확인 필요"));
                }
            });
        }, "PanelSettingsCheck");
        request.start();
    }

    void pickWallpaper() {
        if (choosingPhoto) return;
        choosingPhoto = true;
        try {
            startActivityForResult(PhotoGalleryActivity.intent(this, true), PICK_WALLPAPER);
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            choosingPhoto = false;
            showActionToast("사진 앱을 열 수 없습니다.");
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == PICK_WALLPAPER) {
            choosingPhoto = false;
            if (resultCode == RESULT_OK) new WallpaperSettings(this).show();
        }
    }

    @Override
    void openIntent(Intent intent) {
        try {
            startActivity(intent);
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            showActionToast("이 기능을 실행할 앱을 찾지 못했어요.");
        }
    }

    @Override
    void onRemoteShortcut(HomeRemotePolicy shortcut) {
        Intent target = shortcut == HomeRemotePolicy.HOME
                ? new Intent(this, HomeActivity.class).setAction(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
                : new Intent(Settings.ACTION_SETTINGS);
        openIntent(target.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP));
        finish();
    }

    @Override
    void onPaneClosed() {
        finish();
    }

    @Override
    protected void onStop() {
        // TV-screen and Genie can switch tasks without sending Back to the pane.
        if (!choosingPhoto && !isChangingConfigurations()) finish();
        super.onStop();
    }

    @Override
    protected void onDestroy() {
        unregisterHomeBack();
        if (request != null) request.interrupt();
        super.onDestroy();
    }
}
