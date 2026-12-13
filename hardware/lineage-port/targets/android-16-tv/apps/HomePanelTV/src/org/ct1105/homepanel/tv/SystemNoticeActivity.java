package org.ct1105.homepanel.tv;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.widget.Button;

/**
 * Prevents TvSettings ActivityNotFoundException crashes on GMS-less Android TV builds
 * when legacy system preferences (Ads Privacy / Usage & Diagnostics / OTA Update) are invoked.
 */
public final class SystemNoticeActivity extends Activity {
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        String action = getIntent() != null ? getIntent().getAction() : "";
        String title = "안내";
        String body = "이 기기에서는 해당 기능을 사용하지 않습니다.";
        if ("com.google.android.gms.settings.ADS_PRIVACY".equals(action)) {
            title = "광고 추적 차단됨";
            body = "이 기기는 Google 광고 ID 및 맞춤형 광고 추적이 완전히 제거되어 있습니다.";
        } else if ("com.google.android.settings.USAGE_AND_DIAGNOSTICS_SETTING".equals(action)) {
            title = "진단 정보 수집 비활성화됨";
            body = "외부 서버로 사용량 및 진단 데이터를 전송하지 않습니다.";
        } else if ("android.settings.SYSTEM_UPDATE_SETTINGS".equals(action)) {
            title = "시스템 업데이트";
            body = "외장 Live-USB 모드로 구동 중이며 내장 플래시는 읽기 전용으로 보호됩니다.";
        }
        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle(title)
                .setMessage(body)
                .setPositiveButton("확인", (d, w) -> finish())
                .setOnCancelListener(d -> finish())
                .create();
        dialog.setOnShowListener(d -> {
            Button ok = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
            if (ok != null) ok.requestFocus();
        });
        dialog.show();
    }
}
