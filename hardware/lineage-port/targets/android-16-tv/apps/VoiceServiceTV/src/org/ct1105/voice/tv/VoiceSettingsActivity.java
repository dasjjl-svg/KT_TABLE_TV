package org.ct1105.voice.tv;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.os.Bundle;
import android.os.SystemClock;
import android.speech.RecognizerIntent;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.ArrayList;

public final class VoiceSettingsActivity extends Activity {
    private SharedPreferences prefs;
    private EditText endpointInput;
    private EditText tokenInput;
    private CheckBox lanHttpCheck;
    private TextView statusSummaryText;
    private TextView feedbackBanner;
    private long lastTestClickMs;

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private StateListDrawable focusSurface(int normalColor, int focusedColor, int borderColor, int radiusDp) {
        GradientDrawable focused = new GradientDrawable();
        focused.setColor(focusedColor);
        focused.setCornerRadius(dp(radiusDp));
        focused.setStroke(dp(2), Color.WHITE);

        GradientDrawable normal = new GradientDrawable();
        normal.setColor(normalColor);
        normal.setCornerRadius(dp(radiusDp));
        normal.setStroke(dp(1), borderColor);

        StateListDrawable sld = new StateListDrawable();
        sld.addState(new int[]{android.R.attr.state_focused}, focused);
        sld.addState(new int[]{android.R.attr.state_pressed}, focused);
        sld.addState(new int[]{}, normal);
        return sld;
    }

    private Button tvButton(String label, boolean primary, Runnable onClick) {
        Button b = new Button(this);
        b.setId(View.generateViewId());
        b.setText(label);
        b.setAllCaps(false);
        b.setSingleLine(true);
        b.setTextColor(Color.WHITE);
        b.setTextSize(15f);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setPadding(dp(18), dp(8), dp(18), dp(8));
        b.setBackground(focusSurface(
                primary ? 0xFF1D3557 : 0xFF1A2232,
                primary ? 0xFF2B4C7E : 0xFF2E3B56,
                primary ? 0xFF3B6EA5 : 0xFF34425E,
                10));
        b.setOnClickListener(v -> onClick.run());
        b.setOnKeyListener((v, key, event) -> {
            if (key != KeyEvent.KEYCODE_DPAD_CENTER
                    && key != KeyEvent.KEYCODE_ENTER
                    && key != KeyEvent.KEYCODE_NUMPAD_ENTER) return false;
            if (event.getAction() == KeyEvent.ACTION_UP) v.performClick();
            return true;
        });
        return b;
    }

    private LinearLayout cardContainer() {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xFF111621);
        bg.setCornerRadius(dp(14));
        bg.setStroke(dp(1), 0xFF232C3F);
        card.setBackground(bg);
        card.setPadding(dp(20), dp(16), dp(20), dp(16));
        return card;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(0xFF07090E);
        getWindow().setNavigationBarColor(0xFF07090E);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN
                | WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        prefs = VoiceRecognitionService.preferences(this);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(0xFF07090E);
        scroll.setFillViewport(true);

        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(28), dp(18), dp(28), dp(22));
        scroll.addView(col);

        // Header Row
        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPadding(0, 0, dp(28), dp(12));

        LinearLayout titleBox = new LinearLayout(this);
        titleBox.setOrientation(LinearLayout.VERTICAL);
        TextView title = new TextView(this);
        title.setText("한국어·영어 음성인식 설정");
        title.setTextColor(Color.WHITE);
        title.setTextSize(22f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        titleBox.addView(title);

        TextView subtitle = new TextView(this);
        subtitle.setText("기본값으로 TV 내부 온디바이스 Whisper 엔진(127.0.0.1:18765)을 사용하며 외부 클라우드로 음성을 전송하지 않습니다.");
        subtitle.setTextColor(0xFF94A3B8);
        subtitle.setTextSize(13.5f);
        subtitle.setPadding(0, dp(3), 0, 0);
        titleBox.addView(subtitle);
        header.addView(titleBox, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        Button closeBtn = tvButton("← 닫기", false, this::finish);
        LinearLayout.LayoutParams closeLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(40));
        closeLp.setMarginStart(dp(12));
        header.addView(closeBtn, closeLp);
        col.addView(header);

        // Card 1: Status & Quick Actions
        LinearLayout statusCard = cardContainer();

        statusSummaryText = new TextView(this);
        statusSummaryText.setTextColor(0xFFE2E8F0);
        statusSummaryText.setTextSize(15f);
        statusSummaryText.setTypeface(Typeface.DEFAULT_BOLD);
        statusCard.addView(statusSummaryText);

        feedbackBanner = new TextView(this);
        feedbackBanner.setTextSize(14f);
        feedbackBanner.setTypeface(Typeface.DEFAULT_BOLD);
        feedbackBanner.setPadding(dp(12), dp(8), dp(12), dp(8));
        feedbackBanner.setVisibility(View.GONE);
        LinearLayout.LayoutParams fbLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        fbLp.setMargins(0, dp(10), 0, 0);
        statusCard.addView(feedbackBanner, fbLp);

        LinearLayout actionRow = new LinearLayout(this);
        actionRow.setOrientation(LinearLayout.HORIZONTAL);
        actionRow.setPadding(0, dp(14), 0, 0);

        Button testBtn = tvButton("🎤 음성인식 시험 시작", true, () -> {
            long now = SystemClock.elapsedRealtime();
            if (now - lastTestClickMs < 500L) return;
            lastTestClickMs = now;
            Intent intent = new Intent(this, VoicePromptActivity.class);
            intent.setAction(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
            intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ko-KR");
            startActivityForResult(intent, 200);
        });
        LinearLayout.LayoutParams a1Lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(44));
        a1Lp.setMarginEnd(dp(10));
        actionRow.addView(testBtn, a1Lp);

        Button resetLocalBtn = tvButton("기본 온디바이스 엔진 복원", false, () -> {
            prefs.edit()
                    .putString("endpoint", VoicePolicy.DEFAULT_LOCAL_ENDPOINT)
                    .putString("token", "")
                    .putBoolean("allow_lan_http", false)
                    .apply();
            endpointInput.setText(VoicePolicy.DEFAULT_LOCAL_ENDPOINT);
            tokenInput.setText("");
            lanHttpCheck.setChecked(false);
            refreshInfo("온디바이스 Whisper 엔진(127.0.0.1:18765)으로 복원했습니다.", false);
        });
        LinearLayout.LayoutParams a2Lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(44));
        a2Lp.setMarginEnd(dp(10));
        actionRow.addView(resetLocalBtn, a2Lp);

        Button permBtn = tvButton("마이크 권한 확인", false, () -> {
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                refreshInfo("마이크 권한이 이미 정상적으로 허용되어 있습니다.", false);
            } else {
                requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
            }
        });
        actionRow.addView(permBtn, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(44)));

        statusCard.addView(actionRow);
        LinearLayout.LayoutParams c1Lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        c1Lp.setMargins(0, 0, 0, dp(12));
        col.addView(statusCard, c1Lp);

        // Card 2: Custom Endpoint Configuration
        LinearLayout serverCard = cardContainer();

        TextView serverTitle = new TextView(this);
        serverTitle.setText("음성인식 엔진 서버 주소 (고급)");
        serverTitle.setTextColor(0xFFAEBDD1);
        serverTitle.setTextSize(15f);
        serverTitle.setTypeface(Typeface.DEFAULT_BOLD);
        serverTitle.setPadding(0, 0, 0, dp(8));
        serverCard.addView(serverTitle);

        endpointInput = makeInput(serverCard,
                "서버 주소 (기본값: " + VoicePolicy.DEFAULT_LOCAL_ENDPOINT + ")",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        endpointInput.setText(prefs.getString("endpoint", VoicePolicy.DEFAULT_LOCAL_ENDPOINT));

        tokenInput = makeInput(serverCard,
                "선택 사항: 외부 서버 Bearer 토큰 (32~256자, 온디바이스는 비워 둠)",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);

        lanHttpCheck = new CheckBox(this);
        lanHttpCheck.setId(View.generateViewId());
        lanHttpCheck.setText("  집 안 로컬 사설 IPv4 서버에 한해 암호화되지 않은 HTTP 허용");
        lanHttpCheck.setTextColor(0xFFE2E8F0);
        lanHttpCheck.setTextSize(14f);
        lanHttpCheck.setChecked(prefs.getBoolean("allow_lan_http", false));
        lanHttpCheck.setPadding(dp(12), dp(8), dp(12), dp(8));
        lanHttpCheck.setBackground(focusSurface(0xFF0B0F17, 0xFF1E293B, 0xFF28354D, 8));
        LinearLayout.LayoutParams cbLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        cbLp.setMargins(0, dp(4), 0, dp(12));
        serverCard.addView(lanHttpCheck, cbLp);

        LinearLayout saveRow = new LinearLayout(this);
        saveRow.setOrientation(LinearLayout.HORIZONTAL);
        Button saveBtn = tvButton("서버 설정 저장", true, this::saveCustomEndpoint);
        saveRow.addView(saveBtn, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(44)));
        serverCard.addView(saveRow);

        col.addView(serverCard, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        if (savedInstanceState != null) {
            endpointInput.setText(savedInstanceState.getString("draft_endpoint",
                    endpointInput.getText().toString()));
            lanHttpCheck.setChecked(savedInstanceState.getBoolean("draft_lan_http",
                    lanHttpCheck.isChecked()));
        }

        refreshInfo(null, false);
        setContentView(scroll);
        testBtn.requestFocus();
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (endpointInput != null) {
            outState.putString("draft_endpoint", endpointInput.getText().toString());
        }
        if (lanHttpCheck != null) {
            outState.putBoolean("draft_lan_http", lanHttpCheck.isChecked());
        }
    }

    private EditText makeInput(LinearLayout parent, String hint, int inputType) {
        EditText e = new EditText(this);
        e.setId(View.generateViewId());
        e.setSingleLine(true);
        e.setHint(hint);
        e.setTextColor(Color.WHITE);
        e.setHintTextColor(0xFF64748B);
        e.setTextSize(15.5f);
        e.setInputType(inputType);
        e.setTypeface(Typeface.SANS_SERIF);
        e.setFilters(new InputFilter[]{new InputFilter.LengthFilter(256)});
        e.setPadding(dp(14), dp(10), dp(14), dp(10));
        e.setBackground(focusSurface(0xFF0B0F17, 0xFF162033, 0xFF2D3B55, 9));
        e.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, 0, 0, dp(8));
        parent.addView(e, lp);
        return e;
    }

    private void saveCustomEndpoint() {
        try {
            String rawEndpoint = endpointInput.getText().toString().trim();
            String validated = VoicePolicy.validateEndpoint(rawEndpoint, lanHttpCheck.isChecked()).toString();
            String tok = tokenInput.getText().toString().trim();
            if (tok.isEmpty()) tok = prefs.getString("token", "");
            if (!VoicePolicy.validOptionalToken(tok)) {
                throw new IllegalArgumentException("토큰은 비워 두거나 32~256자 영문·숫자·-·_ 형식이어야 합니다.");
            }
            prefs.edit()
                    .putString("endpoint", validated)
                    .putString("token", tok)
                    .putBoolean("allow_lan_http", lanHttpCheck.isChecked())
                    .apply();
            endpointInput.setText(validated);
            tokenInput.setText("");
            refreshInfo("서버 설정을 저장했습니다: " + validated, false);
        } catch (IllegalArgumentException err) {
            refreshInfo("입력 확인 필요: " + err.getMessage(), true);
        }
    }

    private void refreshInfo(String note, boolean isError) {
        AudioManager am = (AudioManager) getSystemService(AUDIO_SERVICE);
        boolean hasBuiltin = false;
        boolean hasRemoteBt = false;
        if (am != null) {
            for (AudioDeviceInfo dev : am.getDevices(AudioManager.GET_DEVICES_INPUTS)) {
                if (!dev.isSource()) continue;
                int t = dev.getType();
                if (t == AudioDeviceInfo.TYPE_BUILTIN_MIC) hasBuiltin = true;
                if (t == AudioDeviceInfo.TYPE_BLUETOOTH_SCO || t == AudioDeviceInfo.TYPE_BLE_HEADSET) {
                    hasRemoteBt = true;
                }
            }
        }
        boolean perm = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
        String ep = prefs.getString("endpoint", VoicePolicy.DEFAULT_LOCAL_ENDPOINT);
        String micMode = hasRemoteBt ? "리모컨 마이크 우선 + 내장 원거리 마이크"
                : (hasBuiltin ? "내장 원거리 마이크 활성 (리모컨 연결 시 자동 우선)" : "마이크 대기 중");
        statusSummaryText.setText("● 현재 엔진: " + ep
                + "   ·   마이크 권한: " + (perm ? "정상 허용됨" : "권한 필요")
                + "\n● 입력 경로: " + micMode);

        if (note == null || note.isEmpty()) {
            feedbackBanner.setVisibility(View.GONE);
        } else {
            GradientDrawable pill = new GradientDrawable();
            pill.setCornerRadius(dp(8));
            if (isError) {
                pill.setColor(0xFF3B1219);
                pill.setStroke(dp(1), 0xFFEF4444);
                feedbackBanner.setTextColor(0xFFFCA5A5);
            } else {
                pill.setColor(0xFF0F2E22);
                pill.setStroke(dp(1), 0xFF22C55E);
                feedbackBanner.setTextColor(0xFF86EFAC);
            }
            feedbackBanner.setBackground(pill);
            feedbackBanner.setText(note);
            feedbackBanner.setVisibility(View.VISIBLE);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == 200 && resultCode == RESULT_OK && data != null) {
            ArrayList<String> res = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
            if (res != null && !res.isEmpty()) {
                refreshInfo("음성 인식 성공: \"" + res.get(0) + "\"", false);
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        boolean ok = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
        refreshInfo(ok ? "마이크 권한이 허용되었습니다." : "마이크 권한이 거부되어 음성인식을 사용할 수 없습니다.", !ok);
    }
}
