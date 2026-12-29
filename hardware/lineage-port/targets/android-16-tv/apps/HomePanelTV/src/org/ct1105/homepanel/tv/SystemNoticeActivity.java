package org.ct1105.homepanel.tv;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.os.Bundle;
import android.provider.Settings;

/** Information for Settings actions for which this TV has no external provider. */
public final class SystemNoticeActivity extends PanelActivity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        String action = getIntent().getAction();
        String title = "안내";
        String body = "이 기기에서는 해당 기능을 사용할 수 없습니다.";
        if ("com.google.android.gms.settings.ADS_PRIVACY".equals(action)) {
            title = "광고 개인 정보 보호";
            body = "이 기기에서는 Google 광고 ID 설정을 지원하지 않습니다.";
        } else if ("com.google.android.settings.USAGE_AND_DIAGNOSTICS_SETTING".equals(action)) {
            title = "사용 및 진단";
            body = "이 기기에서는 사용 및 진단 정보 전송 설정을 지원하지 않습니다.";
        } else if ("android.settings.SYSTEM_UPDATE_SETTINGS".equals(action)) {
            title = "시스템 업데이트";
            body = "시스템 업데이트는 설치용 USB에서 진행하세요.";
        }
        showNotice(title, body);
    }

    @Override void openIntent(Intent intent) {
        try { startActivity(intent); }
        catch (ActivityNotFoundException | SecurityException unavailable) {
            showActionToast("이 기능을 실행할 앱을 찾지 못했어요.");
        }
    }

    @Override void onRemoteShortcut(HomeRemotePolicy shortcut) {
        Intent intent = shortcut == HomeRemotePolicy.HOME
                ? new Intent(this, HomeActivity.class).setAction(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
                : new Intent(Settings.ACTION_SETTINGS);
        openIntent(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP));
        finish();
    }

    @Override void onPaneClosed() { finish(); }
}
