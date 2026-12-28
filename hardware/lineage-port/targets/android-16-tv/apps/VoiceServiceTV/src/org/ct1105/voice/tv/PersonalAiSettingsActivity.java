package org.ct1105.voice.tv;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Build;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.InputType;
import android.text.method.PasswordTransformationMethod;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.IOException;

/** Remote-control setup for the current Android user's PC. No recording or automatic requests. */
public final class PersonalAiSettingsActivity extends Activity {
    private TextView status, feedback, model, savedAddress, helpTitle, help;
    private LinearLayout fields, details;
    private EditText address, code;
    private Button action, done;
    private PersonalAi pending;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN
                | WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(VoiceUi.CANVAS);
        LinearLayout page = column();
        page.setPadding(dp(44), dp(34), dp(44), dp(28));
        scroll.addView(page);
        LinearLayout header = new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        page.addView(header);
        TextView title = VoiceUi.text(this, "내 PC의 AI 연결", 34, VoiceUi.TEXT, true);
        title.setAccessibilityHeading(true);
        header.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        status = VoiceUi.text(this, "", 15, VoiceUi.ACCENT, true);
        status.setPadding(dp(16), dp(8), dp(16), dp(8));
        header.addView(status);

        LinearLayout cards = new LinearLayout(this);
        page.addView(cards, spaced(26));
        LinearLayout main = card(cards, 56, 0);

        fields = column();
        main.addView(fields);
        address = field("PC 주소", "기본 주소 또는 HTTPS 주소", false);
        address.setText(PersonalAi.address(this));
        address.setSelectAllOnFocus(true);
        code = field("일회용 연결 코드", "숫자 8자리", true);

        details = column();
        main.addView(details);
        text(details, "PC에서 선택한 AI", 15, VoiceUi.ACCENT, true, 0);
        model = text(details, "", 23, VoiceUi.TEXT, true, 6);
        text(details, "PC 주소", 15, VoiceUi.SUB, true, 24);
        savedAddress = text(details, "", 17, VoiceUi.TEXT, false, 6);
        savedAddress.setTextDirection(View.TEXT_DIRECTION_LTR);

        feedback = text(main, "", 15, VoiceUi.ACCENT, false, 14);
        feedback.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        main.addView(new View(this), new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        main.addView(row, spaced(24));
        action = button(row, "PC 연결", 0);
        done = button(row, "닫기", 12);

        LinearLayout guide = card(cards, 44, 18);
        helpTitle = text(guide, "", 19, VoiceUi.TEXT, true, 0);
        helpTitle.setAccessibilityHeading(true);
        help = text(guide, "", 15, VoiceUi.SUB, false, 8);
        help.setLineSpacing(dp(3), 1);
        text(guide, "질문과 개인정보", 19, VoiceUi.TEXT, true, 22).setAccessibilityHeading(true);
        TextView privacy = text(guide, "호출 대기를 켜면 신호음 뒤의 질문을 글로 바꿔 PC에 보냅니다. "
                + "녹음은 TV 밖으로 보내지 않습니다. 선택한 모델에 따라 질문이 외부 AI 서비스에 전달될 수 있습니다.",
                15, VoiceUi.SUB, false, 8);
        privacy.setLineSpacing(dp(3), 1);
        address.setNextFocusDownId(code.getId());
        code.setNextFocusUpId(address.getId());
        code.setNextFocusDownId(action.getId());
        action.setNextFocusRightId(done.getId());
        done.setNextFocusLeftId(action.getId());
        address.setOnEditorActionListener((v, id, event) -> {
            if (id != EditorInfo.IME_ACTION_NEXT) return false;
            code.requestFocus();
            return true;
        });
        code.setOnEditorActionListener((v, id, event) -> {
            if (id != EditorInfo.IME_ACTION_DONE) return false;
            if (pending == null) connect();
            return true;
        });
        action.setOnClickListener(v -> {
            if (pending != null) {
                cancelPair();
                refresh("연결을 취소했습니다.", false);
            } else if (PersonalAi.paired(this)) {
                confirmForget();
            } else {
                connect();
            }
        });
        done.setOnClickListener(v -> {
            cancelPair();
            finish();
        });
        setContentView(scroll);
        refresh("", false);
    }

    private void connect() {
        if (pending != null || PersonalAi.paired(this)) return;
        String origin;
        try {
            origin = PersonalAi.validateOrigin(address.getText().toString().trim());
        } catch (IOException invalid) {
            refresh(invalid.getMessage(), true);
            address.requestFocus();
            return;
        }
        String digits = code.getText().toString();
        if (!digits.matches("[0-9]{8}")) {
            refresh("PC에 표시된 숫자 8자리를 입력해 주세요.", true);
            return;
        }
        InputMethodManager ime = getSystemService(InputMethodManager.class);
        if (ime != null) ime.hideSoftInputFromWindow(code.getWindowToken(), 0);
        code.getText().clear();
        PersonalAi client = new PersonalAi(this);
        pending = client;
        refresh("PC에서 연결 코드를 확인하고 있습니다…", false);
        new Thread(() -> {
            String error = null;
            try {
                client.pair(origin, digits);
            } catch (IOException failure) {
                error = failure.getMessage();
            } catch (RuntimeException failure) {
                error = "PC에 연결하지 못했습니다. 주소와 코드를 확인해 주세요.";
            }
            final String message = error;
            runOnUiThread(() -> {
                if (pending != client || isFinishing() || isDestroyed()) return;
                pending = null;
                refresh(message == null ? "연결했습니다. 이제 질문을 보낼 수 있습니다." : message,
                        message != null);
            });
        }, "AiPair").start();
    }

    private void confirmForget() {
        new AlertDialog.Builder(this)
                .setTitle("이 TV에서 연결을 해제할까요?")
                .setMessage("호출 대기가 꺼지고 이 TV에 저장한 연결 정보가 삭제됩니다. 다시 연결하려면 PC에서 새 코드가 필요합니다.")
                .setNegativeButton("취소", null)
                .setPositiveButton("연결 해제", (dialog, which) -> {
                    PersonalAi.forget(this);
                    address.setText(PersonalAi.DEFAULT_ORIGIN);
                    code.getText().clear();
                    refresh("이 TV에서 PC 연결을 해제했습니다.", false);
                }).show();
    }

    private void refresh(String message, boolean error) {
        boolean linked = PersonalAi.paired(this);
        boolean busy = pending != null;
        // The saved pairing is local state. Opening this screen does not ping the PC.
        status.setText(busy ? "코드 확인 중" : linked ? "연결 정보 저장됨" : "연결 안 됨");
        status.setBackground(VoiceUi.shape(this, linked || busy ? VoiceUi.DARK : VoiceUi.CARD, 22));
        status.setTextColor(linked || busy ? VoiceUi.ACCENT : VoiceUi.SUB);
        fields.setVisibility(linked ? View.GONE : View.VISIBLE);
        details.setVisibility(linked ? View.VISIBLE : View.GONE);
        model.setText(linked ? PersonalAi.label(this) : "");
        savedAddress.setText(linked ? PersonalAi.address(this) : "");
        helpTitle.setText(linked ? "AI에 질문하려면" : "PC에서 준비하기");
        help.setText(linked
                ? "PC에서 연결 프로그램을 실행해 두세요. 기가지니 버튼으로 질문한 뒤 ‘내 AI에 질문’을 선택하세요."
                : "PC에서 연결 프로그램을 실행하고 표시된 코드를 입력하세요. API 키는 PC에서만 설정합니다.\n"
                  + "기본 주소는 ADB reverse용입니다. 다른 주소는 유효한 HTTPS 인증서가 필요합니다.");
        address.setEnabled(!busy);
        code.setEnabled(!busy);
        action.setText(busy ? "취소" : linked ? "이 TV에서 연결 해제" : "PC 연결");
        VoiceUi.styleButton(action, !linked);
        VoiceUi.styleButton(done, linked);
        int above = linked || busy ? View.NO_ID : code.getId();
        action.setNextFocusUpId(above);
        done.setNextFocusUpId(above);
        feedback.setTextColor(error ? 0xffffbcac : VoiceUi.ACCENT);
        feedback.setText(message);
        feedback.setVisibility(message.isEmpty() ? View.GONE : View.VISIBLE);
        if (linked) done.requestFocus();
        else if (busy) action.requestFocus();
        else code.requestFocus();
    }

    private void cancelPair() {
        PersonalAi client = pending;
        pending = null;
        if (client != null) client.cancel();
    }

    @Override
    protected void onStop() {
        boolean busy = pending != null;
        cancelPair();
        code.getText().clear();
        if (busy) refresh("", false);
        super.onStop();
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }

    private LinearLayout column() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        return box;
    }

    private LinearLayout.LayoutParams spaced(int top) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(top);
        return lp;
    }

    private LinearLayout card(LinearLayout parent, int weight, int gap) {
        LinearLayout panel = column();
        panel.setBackground(VoiceUi.shape(this, VoiceUi.CARD, 22));
        panel.setPadding(dp(24), dp(24), dp(24), dp(24));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, -1, weight);
        lp.setMarginStart(dp(gap));
        parent.addView(panel, lp);
        return panel;
    }

    private TextView text(LinearLayout parent, String content, int size, int color, boolean bold, int top) {
        TextView label = VoiceUi.text(this, content, size, color, bold);
        parent.addView(label, spaced(top));
        return label;
    }

    private EditText field(String name, String hint, boolean secret) {
        TextView label = text(fields, name, 15, VoiceUi.TEXT, true, secret ? 18 : 0);
        EditText edit = new EditText(this);
        edit.setId(View.generateViewId());
        label.setLabelFor(edit.getId());
        edit.setHint(hint);
        edit.setTextSize(17);
        edit.setTextDirection(View.TEXT_DIRECTION_LTR);
        edit.setSingleLine(true);
        edit.setInputType(secret ? InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_VARIATION_PASSWORD
                : InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        edit.setImeOptions((secret ? EditorInfo.IME_ACTION_DONE : EditorInfo.IME_ACTION_NEXT)
                | EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING | EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        edit.setSaveEnabled(false);
        edit.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        if (Build.VERSION.SDK_INT >= 29) {
            edit.setImportantForContentCapture(View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS);
        }
        if (secret) edit.setTransformationMethod(PasswordTransformationMethod.getInstance());
        edit.setFilters(new InputFilter[]{new InputFilter.LengthFilter(secret ? 8 : 512)});
        VoiceUi.styleField(edit);
        fields.addView(edit, spaced(8));
        return edit;
    }

    private Button button(LinearLayout parent, String title, int gap) {
        Button b = new Button(this);
        b.setId(View.generateViewId());
        b.setText(title);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, -2, 1);
        params.setMarginStart(dp(gap));
        parent.addView(b, params);
        return b;
    }
}
