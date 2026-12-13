package org.ct1105.voice.tv;

import android.Manifest;
import android.app.Activity;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.view.Gravity;
import android.view.KeyEvent;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import java.net.URLEncoder;
import java.util.ArrayList;

public final class VoicePromptActivity extends Activity {
    private static final int STATE_IDLE_RETRY = 0;
    private static final int STATE_LISTENING = 1;
    private static final int STATE_PROCESSING = 2;

    private SpeechRecognizer recognizer;
    private TextView statusView;
    private ProgressBar levelBar;
    private Button primaryBtn;
    private int uiState = STATE_IDLE_RETRY;
    private long lastPrimaryActionMs;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        int pad = dp(24);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(pad, pad, pad, pad);
        box.setMinimumWidth(dp(460));

        GradientDrawable card = new GradientDrawable();
        card.setColor(0xFF111621);
        card.setCornerRadius(dp(16));
        card.setStroke(dp(2), 0xFF2B3A55);
        box.setBackground(card);

        TextView title = new TextView(this);
        String prompt = getIntent() == null ? null : getIntent().getStringExtra(RecognizerIntent.EXTRA_PROMPT);
        title.setText(prompt == null || prompt.trim().isEmpty() ? "🎤 한국어·영어 음성 인식" : ("🎤 " + prompt.trim()));
        title.setTextColor(Color.WHITE);
        title.setTextSize(21f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        box.addView(title);

        statusView = new TextView(this);
        statusView.setText("마이크 준비 중…");
        statusView.setTextColor(0xFF93C5FD);
        statusView.setTextSize(16.5f);
        statusView.setTypeface(Typeface.DEFAULT_BOLD);
        statusView.setPadding(0, dp(10), 0, dp(12));
        box.addView(statusView);

        levelBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        levelBar.setMax(140);
        levelBar.setProgress(0);
        levelBar.setProgressTintList(ColorStateList.valueOf(0xFF38BDF8));
        levelBar.setProgressBackgroundTintList(ColorStateList.valueOf(0xFF1E293B));
        box.addView(levelBar, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(8)));

        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.HORIZONTAL);
        actions.setGravity(Gravity.END);
        actions.setPadding(0, dp(18), 0, 0);

        primaryBtn = actionButton("말하기 완료", true, this::handlePrimaryClick);
        Button cancelBtn = actionButton("취소", false, () -> {
            setResult(RESULT_CANCELED);
            finish();
        });
        actions.addView(primaryBtn);
        actions.addView(cancelBtn);
        box.addView(actions);
        setContentView(box);
        primaryBtn.requestFocus();

        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 10);
        } else {
            beginRecognition();
        }
    }

    private void handlePrimaryClick() {
        long now = SystemClock.elapsedRealtime();
        if (now - lastPrimaryActionMs < 350L) return;
        lastPrimaryActionMs = now;

        if (uiState == STATE_LISTENING) {
            if (recognizer != null) {
                setUiState(STATE_PROCESSING, "음성을 분석하는 중…", 0xFF7DD3FC);
                recognizer.stopListening();
            }
        } else if (uiState == STATE_IDLE_RETRY) {
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 10);
            } else {
                beginRecognition();
            }
        }
    }

    private void setUiState(int state, String statusMessage, int statusColor) {
        uiState = state;
        if (statusView != null) {
            statusView.setText(statusMessage);
            statusView.setTextColor(statusColor);
        }
        if (primaryBtn != null) {
            if (state == STATE_LISTENING) {
                primaryBtn.setEnabled(true);
                primaryBtn.setAlpha(1.0f);
                primaryBtn.setText("말하기 완료");
            } else if (state == STATE_PROCESSING) {
                primaryBtn.setEnabled(true);
                primaryBtn.setAlpha(0.70f);
                primaryBtn.setText("변환 중…");
            } else {
                primaryBtn.setEnabled(true);
                primaryBtn.setAlpha(1.0f);
                primaryBtn.setText("다시 말하기");
                primaryBtn.requestFocus();
            }
        }
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private Button actionButton(String label, boolean primary, Runnable onClick) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextColor(Color.WHITE);
        b.setTextSize(15.5f);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setPadding(dp(18), dp(6), dp(18), dp(6));

        GradientDrawable focused = new GradientDrawable();
        focused.setColor(primary ? 0xFF2B4C7E : 0xFF2E3B56);
        focused.setCornerRadius(dp(9));
        focused.setStroke(dp(2), Color.WHITE);

        GradientDrawable normal = new GradientDrawable();
        normal.setColor(primary ? 0xFF1D3557 : 0xFF1A2232);
        normal.setCornerRadius(dp(9));
        normal.setStroke(dp(1), primary ? 0xFF3B6EA5 : 0xFF34425E);

        StateListDrawable bg = new StateListDrawable();
        bg.addState(new int[]{android.R.attr.state_focused}, focused);
        bg.addState(new int[]{android.R.attr.state_pressed}, focused);
        bg.addState(new int[]{}, normal);
        b.setBackground(bg);

        b.setOnClickListener(v -> onClick.run());
        b.setOnKeyListener((v, key, event) -> {
            if (key != KeyEvent.KEYCODE_DPAD_CENTER
                    && key != KeyEvent.KEYCODE_ENTER
                    && key != KeyEvent.KEYCODE_NUMPAD_ENTER) return false;
            if (event.getAction() == KeyEvent.ACTION_UP) v.performClick();
            return true;
        });
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, dp(44));
        lp.setMargins(dp(10), 0, 0, 0);
        b.setLayoutParams(lp);
        return b;
    }

    private void destroyRecognizer() {
        if (recognizer != null) {
            try { recognizer.cancel(); } catch (RuntimeException ignored) {}
            try { recognizer.destroy(); } catch (RuntimeException ignored) {}
            recognizer = null;
        }
    }

    private void beginRecognition() {
        destroyRecognizer();
        levelBar.setProgress(0);
        setUiState(STATE_LISTENING, "마이크 준비 중…", 0xFF93C5FD);

        recognizer = SpeechRecognizer.createSpeechRecognizer(
                this, new ComponentName(this, VoiceRecognitionService.class));
        recognizer.setRecognitionListener(new RecognitionListener() {
            @Override
            public void onReadyForSpeech(Bundle params) {
                setUiState(STATE_LISTENING, "지금 말씀해 주세요…", 0xFF7DD3FC);
            }

            @Override
            public void onBeginningOfSpeech() {
                setUiState(STATE_LISTENING, "듣고 있어요…", 0xFF38BDF8);
            }

            @Override
            public void onRmsChanged(float rmsdB) {
                int v = Math.max(0, Math.min(140, Math.round((rmsdB + 2.0f) * 10.0f)));
                levelBar.setProgress(v);
            }

            @Override public void onBufferReceived(byte[] buffer) {}

            @Override
            public void onEndOfSpeech() {
                levelBar.setProgress(0);
                setUiState(STATE_PROCESSING, "온디바이스 음성인식 변환 중…", 0xFF7DD3FC);
            }

            @Override
            public void onError(int error) {
                levelBar.setProgress(0);
                destroyRecognizer();
                String msg = (error == SpeechRecognizer.ERROR_AUDIO)
                        ? "내장 마이크 또는 리모컨 마이크를 사용할 수 없어요. 마이크 상태를 확인해 주세요."
                        : (error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT || error == SpeechRecognizer.ERROR_NO_MATCH)
                        ? "음성이 감지되지 않았어요. '다시 말하기'를 눌러 말씀해 주세요."
                        : "음성인식 오류가 발생했어요 (코드 " + error + "). 다시 시도해 주세요.";
                setUiState(STATE_IDLE_RETRY, msg, 0xFFFBBF24);
            }

            @Override
            public void onResults(Bundle results) {
                levelBar.setProgress(0);
                ArrayList<String> list = results == null ? null
                        : results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                if (list == null || list.isEmpty() || list.get(0).trim().isEmpty()) {
                    destroyRecognizer();
                    setUiState(STATE_IDLE_RETRY, "인식된 문장이 없어요. '다시 말하기'를 눌러 말씀해 주세요.", 0xFFFBBF24);
                    return;
                }
                deliverTranscript(list.get(0).trim());
            }

            @Override public void onPartialResults(Bundle partialResults) {}
            @Override public void onEvent(int eventType, Bundle params) {}
        });

        Intent req = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        String lang = getIntent() == null ? null : getIntent().getStringExtra(RecognizerIntent.EXTRA_LANGUAGE);
        req.putExtra(RecognizerIntent.EXTRA_LANGUAGE, lang == null ? "ko-KR" : lang);
        req.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        req.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1);
        recognizer.startListening(req);
    }

    private void deliverTranscript(String text) {
        String action = getIntent() == null ? null : getIntent().getAction();
        boolean returnToCaller = getCallingActivity() != null
                && !RecognizerIntent.ACTION_WEB_SEARCH.equals(action);
        if (returnToCaller) {
            Intent data = new Intent();
            ArrayList<String> items = new ArrayList<>();
            items.add(text);
            data.putStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS, items);
            data.putExtra(RecognizerIntent.EXTRA_CONFIDENCE_SCORES, new float[]{1.0f});
            setResult(Activity.RESULT_OK, data);
            finish();
            return;
        }
        try {
            String url = "https://www.google.com/search?q=" + URLEncoder.encode(text, "UTF-8");
            Intent view = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            view.addCategory(Intent.CATEGORY_BROWSABLE);
            view.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(view);
        } catch (Exception ignored) {}
        setResult(Activity.RESULT_OK);
        finish();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 10 && grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            beginRecognition();
        } else {
            setUiState(STATE_IDLE_RETRY, "마이크 권한이 필요합니다. 권한을 허용한 뒤 다시 시도해 주세요.", 0xFFFCA5A5);
        }
    }

    @Override
    protected void onDestroy() {
        destroyRecognizer();
        super.onDestroy();
    }
}
