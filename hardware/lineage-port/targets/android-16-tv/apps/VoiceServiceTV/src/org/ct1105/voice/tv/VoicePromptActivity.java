package org.ct1105.voice.tv;

import android.Manifest;
import android.app.Activity;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.drawable.ClipDrawable;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.LayerDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.TextUtils;
import android.text.style.ForegroundColorSpan;
import android.text.style.RelativeSizeSpan;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import java.net.URLEncoder;
import java.util.ArrayList;

import static android.view.ViewGroup.LayoutParams.MATCH_PARENT;
import static android.view.ViewGroup.LayoutParams.WRAP_CONTENT;

public final class VoicePromptActivity extends Activity {
    static final String EXAMPLE = "org.ct1105.voice.tv.EXAMPLE";
    private static final int STATE_IDLE_RETRY = 0;
    private static final int STATE_LISTENING = 1;
    private static final int STATE_PROCESSING = 2;

    private SpeechRecognizer recognizer;
    private static final int WARNING = 0xffffcc94;

    private TextView title, statusView;
    private String promptTitle;
    private TextView sourceView;
    private Button searchBtn, askBtn, cancelBtn;
    private PersonalAi activeQuestion;
    private ScrollView textScroll;
    private LinearLayout levelRow;
    private String sourceLabel = "";
    private String pendingQuery;
    private ProgressBar levelBar;
    private Button primaryBtn;
    private int uiState = STATE_IDLE_RETRY;
    private boolean example;
    private long lastPrimaryActionMs;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        getWindow().setDimAmount(.62f);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(24), dp(22), dp(24), dp(20));
        box.setBackground(VoiceUi.shape(this, VoiceUi.CARD, 28));
        box.setClipChildren(false);

        LinearLayout header = new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        ImageView mic = new ImageView(this);
        mic.setImageResource(getApplicationInfo().icon);
        mic.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        header.addView(mic, new LinearLayout.LayoutParams(dp(52), dp(52)));
        LinearLayout headings = new LinearLayout(this);
        headings.setOrientation(LinearLayout.VERTICAL);
        headings.setPadding(dp(14), 0, 0, 0);
        String prompt = getIntent() == null ? null : getIntent().getStringExtra(RecognizerIntent.EXTRA_PROMPT);
        boolean web = getIntent() != null && RecognizerIntent.ACTION_WEB_SEARCH.equals(getIntent().getAction());
        promptTitle = prompt == null || prompt.trim().isEmpty()
                ? (web ? "음성 검색" : "음성 인식") : prompt.trim();
        title = VoiceUi.text(this, promptTitle, 26f, VoiceUi.TEXT, true);
        title.setMaxLines(2);
        title.setEllipsize(TextUtils.TruncateAt.END);
        headings.addView(title);
        sourceView = VoiceUi.text(this, "", 14f, VoiceUi.SUB, false);
        sourceView.setSingleLine();
        sourceView.setEllipsize(TextUtils.TruncateAt.END);
        sourceView.setVisibility(View.GONE);
        headings.addView(sourceView);
        header.addView(headings, new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f));
        box.addView(header);

        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setBackground(VoiceUi.shape(this, 0xff10141c, 18));
        body.setPadding(dp(18), dp(16), dp(18), dp(16));
        LinearLayout.LayoutParams bodyParams = new LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, 1f);
        bodyParams.topMargin = dp(18);
        box.addView(body, bodyParams);

        statusView = VoiceUi.text(this, "마이크 준비 중…", 19f, VoiceUi.TEXT, false);
        statusView.setLineSpacing(dp(3), 1f);
        statusView.setPadding(0, 0, dp(8), 0);
        statusView.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        textScroll = new ScrollView(this) {
            @Override protected void onMeasure(int widthSpec, int heightSpec) {
                // Keep the title and actions visible even for a full-length answer.
                int limit = dp(220);
                if (MeasureSpec.getMode(heightSpec) != MeasureSpec.UNSPECIFIED) {
                    limit = Math.min(limit, MeasureSpec.getSize(heightSpec));
                }
                super.onMeasure(widthSpec, MeasureSpec.makeMeasureSpec(limit, MeasureSpec.AT_MOST));
            }
        };
        textScroll.setFocusable(false);
        textScroll.setDescendantFocusability(ScrollView.FOCUS_BLOCK_DESCENDANTS);
        textScroll.setVerticalScrollBarEnabled(true);
        textScroll.setScrollbarFadingEnabled(false);
        textScroll.addView(statusView, MATCH_PARENT, WRAP_CONTENT);
        body.addView(textScroll, new LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, 1f));

        TextView scrollHint = VoiceUi.text(this, "위아래 방향키로 읽기", 13f, VoiceUi.SUB, false);
        scrollHint.setPadding(0, dp(8), 0, 0);
        scrollHint.setVisibility(View.GONE);
        body.addView(scrollHint);
        textScroll.addOnLayoutChangeListener((view, l, t, r, b, oldL, oldT, oldR, oldB) ->
                scrollHint.setVisibility(view.canScrollVertically(1) || view.canScrollVertically(-1)
                        ? View.VISIBLE : View.GONE));

        levelRow = new LinearLayout(this);
        levelRow.setGravity(Gravity.CENTER_VERTICAL);
        levelRow.setPadding(0, dp(12), 0, 0);
        levelRow.setVisibility(View.GONE);
        TextView levelLabel = VoiceUi.text(this, "입력 음량", 13.5f, VoiceUi.SUB, false);
        levelRow.addView(levelLabel);
        levelBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        levelBar.setIndeterminate(false);
        levelBar.setMax(140);
        levelBar.setContentDescription(levelLabel.getText());
        LayerDrawable track = new LayerDrawable(new Drawable[]{
                VoiceUi.shape(this, VoiceUi.BUTTON, 5),
                new ClipDrawable(VoiceUi.shape(this, VoiceUi.ACCENT, 5), Gravity.START, ClipDrawable.HORIZONTAL)
        });
        track.setId(0, android.R.id.background);
        track.setId(1, android.R.id.progress);
        levelBar.setProgressDrawable(track);
        LinearLayout.LayoutParams levelParams = new LinearLayout.LayoutParams(0, dp(9), 1f);
        levelParams.setMarginStart(dp(14));
        levelRow.addView(levelBar, levelParams);
        body.addView(levelRow);

        LinearLayout actions = new LinearLayout(this);
        actions.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        actions.setPadding(0, dp(18), 0, dp(2));
        actions.setClipToPadding(false);
        actions.setClipChildren(false);

        primaryBtn = actionButton("말하기 완료", true, this::handlePrimaryClick);
        cancelBtn = actionButton("취소", false, () -> {
            setResult(RESULT_CANCELED);
            finish();
        });
        searchBtn = actionButton("웹 검색", false, () -> {
            if (pendingQuery != null) openSearch(pendingQuery);
        });
        searchBtn.setVisibility(View.GONE);
        askBtn = actionButton("내 AI에 질문", true, this::askOwner);
        askBtn.setVisibility(View.GONE);
        actions.addView(primaryBtn);
        actions.addView(askBtn);
        actions.addView(searchBtn);
        actions.addView(cancelBtn);
        box.addView(actions);
        setContentView(box);
        getWindow().setLayout(Math.min(dp(640), getResources().getDisplayMetrics().widthPixels - dp(48)),
                WindowManager.LayoutParams.WRAP_CONTENT);
        primaryBtn.requestFocus();

        // Always use a fixed local example. No microphone or network request on entry.
        if (getIntent() != null && Intent.ACTION_VOICE_COMMAND.equals(getIntent().getAction())
                && getIntent().getBooleanExtra(EXAMPLE, false)) {
            example = true;
            title.setText("내 AI 연결 확인");
            sourceLabel = "예시 질문";
            setSource(sourceLabel);
            primaryBtn.setVisibility(View.GONE);
            cancelBtn.setText("닫기");
            cancelBtn.requestFocus();
            showQuestion("대한민국 수도 이름을 알려주세요.", true);
        } else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 10);
        } else {
            beginRecognition();
        }
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        // Keep horizontal focus on the actions while reading the text above them.
        int key = event.getKeyCode();
        if (textScroll != null && (key == KeyEvent.KEYCODE_DPAD_UP || key == KeyEvent.KEYCODE_DPAD_DOWN)
                && (textScroll.canScrollVertically(1) || textScroll.canScrollVertically(-1))) {
            if (event.getAction() == KeyEvent.ACTION_DOWN) {
                int line = statusView.getLineHeight();
                int step = Math.min(line * 3, Math.max(line, textScroll.getHeight() - line));
                textScroll.smoothScrollBy(0, key == KeyEvent.KEYCODE_DPAD_UP ? -step : step);
            }
            return true;
        }
        return super.dispatchKeyEvent(event);
    }

    private void setSource(String source) {
        sourceView.setText(source);
        sourceView.setVisibility(TextUtils.isEmpty(source) ? View.GONE : View.VISIBLE);
    }

    private void handlePrimaryClick() {
        long now = SystemClock.elapsedRealtime();
        if (now - lastPrimaryActionMs < 350L) return;
        lastPrimaryActionMs = now;

        if (uiState == STATE_LISTENING) {
            if (recognizer != null) {
                setUiState(STATE_PROCESSING, "음성을 분석하는 중…", VoiceUi.ACCENT);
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

    private void setUiState(int state, CharSequence statusMessage, int statusColor) {
        uiState = state;
        statusView.setText(statusMessage);
        statusView.setTextColor(statusColor);
        textScroll.scrollTo(0, 0);
        levelRow.setVisibility(state == STATE_LISTENING ? View.VISIBLE : View.GONE);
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
                if (primaryBtn.getVisibility() == View.VISIBLE) primaryBtn.requestFocus();
            }
        }
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private Button actionButton(String label, boolean primary, Runnable onClick) {
        Button b = new Button(this);
        b.setText(label);
        VoiceUi.styleButton(b, primary);
        b.setOnClickListener(v -> onClick.run());
        // Use Button's native key handling so an orphaned key-up cannot submit a new question.
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, 1f);
        lp.setMargins(dp(4), 0, dp(4), 0);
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
        pendingQuery = null;
        sourceLabel = "";
        title.setText(promptTitle);
        setSource("");
        cancelBtn.setText("취소");
        askBtn.setVisibility(View.GONE);
        searchBtn.setVisibility(View.GONE);
        levelBar.setProgress(0);
        setUiState(STATE_LISTENING, "마이크 준비 중…", VoiceUi.SUB);

        recognizer = SpeechRecognizer.createSpeechRecognizer(
                this, new ComponentName(this, VoiceRecognitionService.class));
        recognizer.setRecognitionListener(new RecognitionListener() {
            @Override
            public void onReadyForSpeech(Bundle params) {
                String source = params == null ? "마이크" : params.getString(VoiceRecognitionService.INPUT, "마이크");
                String engine = params == null ? "" : params.getString(VoiceRecognitionService.ENGINE, "");
                sourceLabel = engine.isEmpty() ? source : source + "  ·  " + engine;
                setSource(sourceLabel);
                setUiState(STATE_LISTENING, "지금 말씀해 주세요…", VoiceUi.ACCENT);
            }

            @Override
            public void onBeginningOfSpeech() {
                setUiState(STATE_LISTENING, "듣고 있어요…", VoiceUi.ACCENT);
            }

            @Override
            public void onRmsChanged(float rmsdB) {
                if (uiState != STATE_LISTENING) return;
                // VoicePolicy.rmsToDb reports relative input levels from -2 to 12.
                int v = Math.max(0, Math.min(140, Math.round((rmsdB + 2.0f) * 10.0f)));
                levelBar.setProgress(v);
            }

            @Override public void onBufferReceived(byte[] buffer) {}

            @Override
            public void onEndOfSpeech() {
                levelBar.setProgress(0);
                setUiState(STATE_PROCESSING, "음성을 인식하고 있어요…", VoiceUi.ACCENT);
            }

            @Override
            public void onError(int error) {
                levelBar.setProgress(0);
                destroyRecognizer();
                String msg = (error == SpeechRecognizer.ERROR_AUDIO)
                        ? "내장 마이크 또는 리모컨 마이크를 사용할 수 없어요. 마이크 상태를 확인해 주세요."
                        : (error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT || error == SpeechRecognizer.ERROR_NO_MATCH)
                        ? "음성이 감지되지 않았어요. '다시 말하기'를 눌러 말씀해 주세요."
                        : (error == SpeechRecognizer.ERROR_SERVER)
                        ? "음성인식 엔진이 응답하지 않아요. 음성인식 설정을 확인해 주세요."
                        : "음성인식 오류가 발생했어요 (코드 " + error + "). 다시 시도해 주세요.";
                setUiState(STATE_IDLE_RETRY, msg, WARNING);
            }

            @Override
            public void onResults(Bundle results) {
                levelBar.setProgress(0);
                ArrayList<String> list = results == null ? null
                        : results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                if (list == null || list.isEmpty() || list.get(0).trim().isEmpty()) {
                    destroyRecognizer();
                    setUiState(STATE_IDLE_RETRY, "인식된 문장이 없어요. '다시 말하기'를 눌러 말씀해 주세요.", WARNING);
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
        req.putExtra(VoiceRecognitionService.TV_COMMAND, getIntent() != null
                && Intent.ACTION_VOICE_COMMAND.equals(getIntent().getAction()));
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
            data.putExtra(RecognizerIntent.EXTRA_CONFIDENCE_SCORES, new float[]{-1.0f});
            setResult(Activity.RESULT_OK, data);
            finish();
            return;
        }
        destroyRecognizer();
        if (RecognizerIntent.ACTION_WEB_SEARCH.equals(action)) {
            openSearch(text);
            return;
        }
        if (Intent.ACTION_VOICE_COMMAND.equals(action) && VoiceCommands.launchIfKnown(this, text)) {
            setResult(Activity.RESULT_OK);
            finish();
            return;
        }
        showQuestion(text, Intent.ACTION_VOICE_COMMAND.equals(action));
    }

    private void showQuestion(String text, boolean allowAi) {
        // Nothing leaves the TV unless the user selects an action.
        pendingQuery = text;
        if (!example) {
            title.setText("인식한 내용");
            searchBtn.setVisibility(View.VISIBLE);
        }
        setUiState(STATE_IDLE_RETRY, "“" + text + "”", VoiceUi.TEXT);
        if (allowAi && PersonalAi.paired(this)) {
            setSource(sourceLabel + "  ·  " + PersonalAi.label(this));
            askBtn.setVisibility(View.VISIBLE);
            askBtn.requestFocus();
        }
    }

    private void askOwner() {
        if (pendingQuery == null || activeQuestion != null || !PersonalAi.paired(this)) return;
        final String question = pendingQuery;
        final PersonalAi ai = new PersonalAi(this);
        activeQuestion = ai;
        if (!example) title.setText("내 AI에 질문");
        setSource("내 AI  ·  " + PersonalAi.label(this));
        setUiState(STATE_PROCESSING, "답변을 기다리고 있어요…", VoiceUi.ACCENT);
        askBtn.setVisibility(View.GONE);
        searchBtn.setVisibility(View.GONE);
        primaryBtn.setVisibility(View.GONE);
        cancelBtn.requestFocus();
        new Thread(() -> {
            try {
                String answer = ai.ask(question);
                runOnUiThread(() -> finishQuestion(ai, question, answer, true));
            } catch (java.io.IOException error) {
                runOnUiThread(() -> finishQuestion(ai, question, error.getMessage(), false));
            } catch (RuntimeException error) {
                runOnUiThread(() -> finishQuestion(ai, question,
                        "PC 연결과 모델 상태를 확인해 주세요.", false));
            }
        }, "owner-voice-question").start();
    }

    private void finishQuestion(PersonalAi ai, String question, String answer, boolean ok) {
        if (activeQuestion != ai || isFinishing() || isDestroyed()) return;
        activeQuestion = null;
        if (!example) primaryBtn.setVisibility(View.VISIBLE);
        if (!ok) {
            askBtn.setVisibility(View.VISIBLE);
            if (!example) searchBtn.setVisibility(View.VISIBLE);
            else askBtn.requestFocus();
        }
        // AI output is untrusted plain text. Never route it into command handling.
        title.setText(ok ? "내 AI의 답변" : "답변을 받지 못했어요");
        cancelBtn.setText("닫기");
        SpannableStringBuilder result = new SpannableStringBuilder("“" + question + "”");
        result.setSpan(new ForegroundColorSpan(VoiceUi.ACCENT), 0, result.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        result.setSpan(new RelativeSizeSpan(.88f), 0, result.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        result.append("\n\n").append(answer == null ? "응답 내용을 확인할 수 없어요." : answer);
        setUiState(STATE_IDLE_RETRY, result, ok ? VoiceUi.TEXT : WARNING);
    }

    private void openSearch(String text) {
        try {
            String url = "https://www.google.com/search?q=" + URLEncoder.encode(text, "UTF-8");
            Intent view = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            view.addCategory(Intent.CATEGORY_BROWSABLE);
            view.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(view);
        } catch (Exception unavailable) {
            setUiState(STATE_IDLE_RETRY, "검색을 열 수 없어요.", WARNING);
            return;
        }
        setResult(Activity.RESULT_OK);
        finish();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 10 && grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            beginRecognition();
        } else {
            setUiState(STATE_IDLE_RETRY, "마이크 권한이 필요합니다. 권한을 허용한 뒤 다시 시도해 주세요.", WARNING);
        }
    }

    @Override
    protected void onStop() {
        PersonalAi ai = activeQuestion;
        activeQuestion = null;
        if (ai != null) ai.cancel();
        destroyRecognizer();
        super.onStop();
        if (!isFinishing()) finish();
    }

    @Override
    protected void onDestroy() {
        destroyRecognizer();
        super.onDestroy();
    }
}
