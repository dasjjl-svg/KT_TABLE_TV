package org.ct1105.voice.tv;

import android.app.Activity;
import android.content.Intent;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.LayerDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ResultReceiver;
import android.os.SystemClock;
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
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.net.URLEncoder;
import java.util.ArrayList;

import static android.view.ViewGroup.LayoutParams.MATCH_PARENT;
import static android.view.ViewGroup.LayoutParams.WRAP_CONTENT;

/** Shared view and user actions for the launcher and external speech intents. */
public final class VoicePopup {
    public static final int LISTEN = 1, STOP = 2, ASK = 3, CANCEL = 4;
    static final int EXAMPLE = 5;
    static final int READY = 10, SPEAKING = 11, METER = 12, PROCESSING = 13,
            TRANSCRIPT = 14, ERROR = 15, NO_PERMISSION = 16, ANSWER = 17, ANSWER_ERROR = 18;
    static final String TEXT = "text", LEVEL = "level", ACCOUNT = "account";
    public static final String REPLY = "reply";

    public interface Driver {
        void action(int what, ResultReceiver reply);
    }

    private final Activity host;
    private final Intent request;
    private final boolean inline;
    private final Runnable dismiss;
    private final Driver driver;
    private ResultReceiver reply;
    private String account;
    private boolean asking;
    private static final int STATE_IDLE_RETRY = 0;
    private static final int STATE_LISTENING = 1;
    private static final int STATE_PROCESSING = 2;

    private static final int WARNING = 0xffffcc94;

    private TextView title, statusView;
    private String promptTitle;
    private TextView sourceView;
    private Button searchBtn, askBtn, cancelBtn;
    private ScrollView textScroll;
    private LinearLayout box, header, actions;
    private VoiceOrb orb;
    private String sourceLabel = "";
    private String pendingQuery;
    private Button primaryBtn;
    private int uiState = STATE_IDLE_RETRY;
    private boolean example;
    private long lastPrimaryActionMs;

    public VoicePopup(Activity host, Intent request, Driver driver, Runnable dismiss) {
        this.host = host;
        inline = request == null;
        this.request = inline ? new Intent(Intent.ACTION_VOICE_COMMAND) : request;
        this.driver = driver;
        this.dismiss = dismiss;
        box = new LinearLayout(host);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(10), dp(10), dp(18), dp(10));
        box.setBackground(popupSurface());
        box.setClipChildren(false);
        header = new LinearLayout(host);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setClipChildren(false);
        orb = new VoiceOrb(host);
        header.addView(orb, dp(72), dp(72));
        LinearLayout words = new LinearLayout(host);
        words.setOrientation(LinearLayout.VERTICAL);
        words.setPadding(dp(6), dp(6), dp(10), dp(6));
        LinearLayout headings = new LinearLayout(host);
        headings.setGravity(Gravity.CENTER_VERTICAL);
        String prompt = this.request.getStringExtra(RecognizerIntent.EXTRA_PROMPT);
        boolean web = RecognizerIntent.ACTION_WEB_SEARCH.equals(this.request.getAction());
        promptTitle = prompt == null || prompt.trim().isEmpty()
                ? (web ? "음성 검색" : "음성 인식") : prompt.trim();
        title = VoiceUi.text(host, promptTitle, 14f, VoiceUi.ACCENT, true);
        title.setSingleLine();
        title.setMaxWidth(dp(190));
        title.setEllipsize(TextUtils.TruncateAt.END);
        headings.addView(title);
        sourceView = VoiceUi.text(host, "", 13f, VoiceUi.SUB, false);
        sourceView.setSingleLine();
        sourceView.setEllipsize(TextUtils.TruncateAt.END);
        sourceView.setPadding(dp(10), 0, 0, 0);
        sourceView.setVisibility(View.GONE);
        headings.addView(sourceView, new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1));
        words.addView(headings);
        header.addView(words, new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1));
        box.addView(header, MATCH_PARENT, WRAP_CONTENT);

        statusView = VoiceUi.text(host, "마이크 준비 중…", 20f, VoiceUi.TEXT, false);
        statusView.setLineSpacing(dp(3), 1f);
        statusView.setPadding(0, dp(4), dp(6), 0);
        statusView.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        textScroll = new ScrollView(host) {
            @Override protected void onMeasure(int widthSpec, int heightSpec) {
                // Keep the title and actions visible even for a full-length answer.
                int limit = Math.min(dp(204), host.getResources().getDisplayMetrics().heightPixels / 3);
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
        words.addView(textScroll, MATCH_PARENT, WRAP_CONTENT);

        TextView scrollHint = VoiceUi.text(host, "위아래 방향키로 읽기", 13f, VoiceUi.SUB, false);
        scrollHint.setPadding(0, dp(8), 0, 0);
        scrollHint.setVisibility(View.GONE);
        words.addView(scrollHint);
        textScroll.addOnLayoutChangeListener((view, l, t, r, b, oldL, oldT, oldR, oldB) ->
                scrollHint.setVisibility(statusView.getMeasuredHeight() > b - t ? View.VISIBLE : View.GONE));

        actions = new LinearLayout(host);
        actions.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        actions.setClipToPadding(false);
        actions.setClipChildren(false);

        primaryBtn = actionButton("말하기 완료", true, this::handlePrimaryClick);
        cancelBtn = actionButton("취소", false, dismiss);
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
        placeActions(false);
    }

    public View view() { return box; }
    public int width() {
        return Math.min(dp(568), host.getResources().getDisplayMetrics().widthPixels - dp(28));
    }

    public void start(boolean demo) {
        example = demo;
        if (example) {
            title.setText("내 AI 연결 확인");
            sourceLabel = "예시 질문";
            setSource(sourceLabel);
            primaryBtn.setVisibility(View.GONE);
            cancelBtn.setText("닫기");
            cancelBtn.requestFocus();
            begin(EXAMPLE);
        } else {
            primaryBtn.requestFocus();
            beginRecognition();
        }
    }

    private void begin(int action) {
        reply = new ResultReceiver(new Handler(Looper.getMainLooper())) {
            @Override protected void onReceiveResult(int event, Bundle data) {
                if (this != reply || host.isFinishing() || host.isDestroyed()) return;
                update(event, data);
            }
        };
        driver.action(action, reply);
    }

    public void release() {
        ResultReceiver old = reply;
        reply = null;
        if (old != null) driver.action(CANCEL, old);
    }

    void permissionDenied() {
        setUiState(STATE_IDLE_RETRY, "한국어 음성인식 앱에서 마이크 권한을 허용해 주세요.", WARNING);
    }

    public void unavailable() {
        // A delayed transcript must not run a command after the connection is lost.
        reply = null;
        account = null;
        askBtn.setVisibility(View.GONE);
        if (asking) {
            finishQuestion(pendingQuery, "음성 서비스 연결이 끊겼어요.", false);
            askBtn.setVisibility(View.GONE);
            return;
        }
        pendingQuery = null;
        searchBtn.setVisibility(View.GONE);
        title.setText(promptTitle);
        setSource("");
        setUiState(STATE_IDLE_RETRY, "음성 서비스에 연결할 수 없어요. 다시 시도해 주세요.", WARNING);
    }

    private void update(int event, Bundle data) {
        String text = data.getString(TEXT);
        switch (event) {
            case READY:
                if (uiState != STATE_LISTENING) return;
                sourceLabel = text;
                setSource(text);
                setUiState(STATE_LISTENING, "지금 말씀해 주세요", VoiceUi.TEXT);
                break;
            case SPEAKING:
                if (uiState == STATE_LISTENING) setUiState(STATE_LISTENING, "듣고 있어요…", VoiceUi.TEXT);
                break;
            case METER:
                if (uiState == STATE_LISTENING) orb.level(data.getFloat(LEVEL));
                break;
            case PROCESSING:
                setUiState(STATE_PROCESSING, "음성을 인식하고 있어요…", VoiceUi.ACCENT);
                break;
            case ERROR:
                setUiState(STATE_IDLE_RETRY, text, WARNING);
                break;
            case NO_PERMISSION:
                permissionDenied();
                break;
            case TRANSCRIPT:
                account = data.getString(ACCOUNT);
                if (example) showQuestion(text, true);
                else deliverTranscript(text);
                break;
            case ANSWER:
            case ANSWER_ERROR:
                if (asking) finishQuestion(pendingQuery, text, event == ANSWER);
                break;
        }
    }

    private Drawable popupSurface() {
        GradientDrawable edge = new GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT,
                new int[]{0xff5acdfb, 0xff598bfe, 0xffbd92ff});
        edge.setCornerRadius(dp(34));
        GradientDrawable fill = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{0xff192b45, 0xff151922, 0xff27233f});
        fill.setCornerRadius(dp(33));
        LayerDrawable layers = new LayerDrawable(new Drawable[]{edge, fill});
        layers.setLayerInset(1, dp(1), dp(1), dp(1), dp(1));
        return layers;
    }

    // Keep the picture visible while listening. Make room below the transcript for all actions.
    private void placeActions(boolean listening) {
        boolean compact = listening && host.getResources().getConfiguration().screenWidthDp >= 550
                && host.getResources().getConfiguration().fontScale <= 1.2f;
        LinearLayout parent = compact ? header : box;
        if (actions.getParent() == parent) return;
        View focused = actions.findFocus();
        if (actions.getParent() != null) ((LinearLayout) actions.getParent()).removeView(actions);
        int gap = compact ? 0 : dp(8);
        actions.setPadding(gap, gap, 0, gap);
        parent.addView(actions, compact ? WRAP_CONTENT : MATCH_PARENT, WRAP_CONTENT);
        if (focused != null) focused.requestFocus();
    }

    public boolean scroll(KeyEvent event) {
        // Keep horizontal focus on the actions while reading the text above them.
        int key = event.getKeyCode();
        if ((key == KeyEvent.KEYCODE_DPAD_UP || key == KeyEvent.KEYCODE_DPAD_DOWN)
                && (textScroll.canScrollVertically(1) || textScroll.canScrollVertically(-1))) {
            if (event.getAction() == KeyEvent.ACTION_DOWN) {
                int line = statusView.getLineHeight();
                int step = Math.min(line * 3, Math.max(line, textScroll.getHeight() - line));
                textScroll.smoothScrollBy(0, key == KeyEvent.KEYCODE_DPAD_UP ? -step : step);
            }
            return true;
        }
        return false;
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
            setUiState(STATE_PROCESSING, "음성을 분석하는 중…", VoiceUi.ACCENT);
            driver.action(STOP, reply);
        } else if (uiState == STATE_IDLE_RETRY) {
            beginRecognition();
        }
    }

    private void setUiState(int state, CharSequence statusMessage, int statusColor) {
        uiState = state;
        statusView.setText(statusMessage);
        statusView.setTextColor(statusColor);
        textScroll.scrollTo(0, 0);
        orb.state(state == STATE_PROCESSING);
        placeActions(state != STATE_IDLE_RETRY && !asking);
        statusView.setTextSize(state == STATE_IDLE_RETRY ? 18f : 20f);
        primaryBtn.setAlpha(state == STATE_PROCESSING ? .70f : 1f);
        primaryBtn.setText(state == STATE_LISTENING ? "말하기 완료"
                : state == STATE_PROCESSING ? "변환 중…" : "다시 말하기");
        if (state == STATE_IDLE_RETRY && primaryBtn.getVisibility() == View.VISIBLE) {
            primaryBtn.requestFocus();
        }
    }

    private int dp(int v) {
        return VoiceUi.dp(host, v);
    }

    private Button actionButton(String label, boolean primary, Runnable onClick) {
        Button b = new Button(host);
        b.setText(label);
        VoiceUi.styleButton(b, primary);
        b.setMinHeight(dp(43));
        b.setMinimumHeight(dp(43));
        b.setMinWidth(dp(68));
        b.setPadding(dp(14), 0, dp(14), 0);
        b.setOnClickListener(v -> onClick.run());
        // Use Button's native key handling so an orphaned key-up cannot submit a new question.
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, 1f);
        lp.setMargins(dp(4), 0, dp(4), 0);
        b.setLayoutParams(lp);
        return b;
    }

    private void beginRecognition() {
        account = null;
        pendingQuery = null;
        sourceLabel = "";
        title.setText(promptTitle);
        setSource("");
        cancelBtn.setText("취소");
        askBtn.setVisibility(View.GONE);
        searchBtn.setVisibility(View.GONE);
        setUiState(STATE_LISTENING, "마이크 준비 중…", VoiceUi.SUB);

        begin(LISTEN);
    }

    private void deliverTranscript(String text) {
        String action = request.getAction();
        boolean returnToCaller = !inline && host.getCallingActivity() != null
                && !RecognizerIntent.ACTION_WEB_SEARCH.equals(action);
        if (returnToCaller) {
            Intent data = new Intent();
            ArrayList<String> items = new ArrayList<>();
            items.add(text);
            data.putStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS, items);
            data.putExtra(RecognizerIntent.EXTRA_CONFIDENCE_SCORES, new float[]{-1.0f});
            host.setResult(Activity.RESULT_OK, data);
            dismiss.run();
            return;
        }
        if (RecognizerIntent.ACTION_WEB_SEARCH.equals(action)) {
            openSearch(text);
            return;
        }
        if (Intent.ACTION_VOICE_COMMAND.equals(action) && VoiceCommands.launchIfKnown(host, text)) {
            if (!inline) host.setResult(Activity.RESULT_OK);
            dismiss.run();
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
        if (allowAi && account != null) {
            setSource(sourceLabel.isEmpty() ? account : sourceLabel + "  ·  " + account);
            askBtn.setVisibility(View.VISIBLE);
            askBtn.requestFocus();
        }
    }

    private void askOwner() {
        if (pendingQuery == null || asking || account == null) return;
        asking = true;
        if (!example) title.setText("내 AI에 질문");
        setSource("내 AI  ·  " + account);
        setUiState(STATE_PROCESSING, "답변을 기다리고 있어요…", VoiceUi.ACCENT);
        askBtn.setVisibility(View.GONE);
        searchBtn.setVisibility(View.GONE);
        primaryBtn.setVisibility(View.GONE);
        cancelBtn.requestFocus();
        driver.action(ASK, reply);
    }

    private void finishQuestion(String question, String answer, boolean ok) {
        asking = false;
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
            host.startActivity(view);
        } catch (Exception unavailable) {
            setUiState(STATE_IDLE_RETRY, "검색을 열 수 없어요.", WARNING);
            return;
        }
        if (!inline) host.setResult(Activity.RESULT_OK);
        dismiss.run();
    }
}
