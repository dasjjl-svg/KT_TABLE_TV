package org.ct1105.input.tv;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Bundle;
import android.provider.Settings;
import android.text.InputFilter;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.List;

public final class SetupActivity extends Activity {
    private TextView statusBadge;
    private TextView feedbackText;
    private EditText testInput;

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

    private Button tvButton(String label, boolean primary, Runnable action) {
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
        b.setOnClickListener(v -> action.run());
        b.setOnKeyListener((v, key, event) -> {
            if (key != KeyEvent.KEYCODE_DPAD_CENTER
                    && key != KeyEvent.KEYCODE_ENTER
                    && key != KeyEvent.KEYCODE_NUMPAD_ENTER) return false;
            if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0 && !event.isCanceled()) {
                v.performClick();
            }
            return true;
        });
        return b;
    }

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(0xFF07090E);
        getWindow().setNavigationBarColor(0xFF07090E);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN
                | WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);

        ScrollView scroller = new ScrollView(this);
        scroller.setFillViewport(true);
        scroller.setBackgroundColor(0xFF07090E);
        scroller.setVerticalScrollBarEnabled(true);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(28), dp(20), dp(28), dp(20));
        root.setBackgroundColor(0xFF07090E);

        // Header Row
        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPadding(0, 0, dp(28), dp(14));

        TextView title = new TextView(this);
        title.setText("리모컨 천지인 입력");
        title.setTextSize(23f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextColor(Color.WHITE);
        header.addView(title);

        statusBadge = new TextView(this);
        statusBadge.setTextSize(13f);
        statusBadge.setTypeface(Typeface.DEFAULT_BOLD);
        statusBadge.setPadding(dp(10), dp(4), dp(10), dp(4));
        LinearLayout.LayoutParams badgeLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        badgeLp.setMarginStart(dp(12));
        header.addView(statusBadge, badgeLp);

        View spacer = new View(this);
        header.addView(spacer, new LinearLayout.LayoutParams(0, 1, 1f));

        Button closeBtn = tvButton("← 닫기", false, this::finish);
        header.addView(closeBtn, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(40)));
        root.addView(header);

        // Guide + Controls Card
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable cardBg = new GradientDrawable();
        cardBg.setColor(0xFF111621);
        cardBg.setCornerRadius(dp(14));
        cardBg.setStroke(dp(1), 0xFF232C3F);
        card.setBackground(cardBg);
        card.setPadding(dp(20), dp(16), dp(20), dp(18));

        TextView help = new TextView(this);
        help.setText("리모컨 숫자패드(1:ㅣ · 2:ㆍ · 3:ㅡ · 4~9,0:자음 · *:확정/띄움 · #:한/영/123)로 바로 입력하거나 화면 키패드에서 방향키+확인으로 입력할 수 있습니다.");
        help.setTextSize(15f);
        help.setTextColor(0xFFCBD5E1);
        help.setLineSpacing(dp(3), 1.0f);
        card.addView(help);

        feedbackText = new TextView(this);
        feedbackText.setTextSize(14f);
        feedbackText.setTextColor(0xFF7DD3FC);
        feedbackText.setPadding(0, dp(8), 0, dp(10));
        feedbackText.setText("아래 입력 시험칸에서 확인(OK)을 누르면 천지인 키패드가 열리고, 뒤로가기를 누르면 닫힙니다.");
        card.addView(feedbackText);

        LinearLayout buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.HORIZONTAL);
        buttons.setPadding(0, 0, 0, dp(14));

        Button openKeypadBtn = tvButton("키패드 열기·시험", true, () -> {
            if (testInput != null) {
                testInput.requestFocus();
                scroller.post(() -> scroller.smoothScrollTo(0, scroller.getBottom()));
                InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
                if (imm != null) imm.showSoftInput(testInput, InputMethodManager.SHOW_FORCED);
            }
        });
        LinearLayout.LayoutParams b1Lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(44));
        b1Lp.setMarginEnd(dp(10));
        buttons.addView(openKeypadBtn, b1Lp);

        Button picker = tvButton("입력기 전환", false, () -> {
            InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
            if (imm != null) {
                imm.showInputMethodPicker();
            }
        });
        LinearLayout.LayoutParams b2Lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(44));
        b2Lp.setMarginEnd(dp(10));
        buttons.addView(picker, b2Lp);

        Button settings = tvButton("입력기 설정", false, () -> {
            try {
                startActivity(new Intent(Settings.ACTION_INPUT_METHOD_SETTINGS));
            } catch (android.content.ActivityNotFoundException e) {
                feedbackText.setTextColor(0xFFFBBF24);
                feedbackText.setText("이 기기에서는 별도 입력기 설정 화면을 제공하지 않으며 천지인 입력기가 기본 활성화되어 있습니다.");
            }
        });
        LinearLayout.LayoutParams b3Lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(44));
        b3Lp.setMarginEnd(dp(10));
        buttons.addView(settings, b3Lp);

        Button clearBtn = tvButton("입력 지우기", false, () -> {
            if (testInput != null) {
                testInput.setText("");
                feedbackText.setTextColor(0xFF86EFAC);
                feedbackText.setText("시험 입력 내용을 비웠습니다.");
            }
        });
        buttons.addView(clearBtn, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(44)));
        card.addView(buttons);

        TextView inputLabel = new TextView(this);
        inputLabel.setText("천지인 입력 시험칸 (최대 200자)");
        inputLabel.setTextSize(13.5f);
        inputLabel.setTypeface(Typeface.DEFAULT_BOLD);
        inputLabel.setTextColor(0xFF94A3B8);
        inputLabel.setPadding(0, 0, 0, dp(6));
        card.addView(inputLabel);

        testInput = new EditText(this);
        testInput.setId(View.generateViewId());
        testInput.setHint("확인(OK) 또는 숫자키를 눌러 한글·영문·숫자를 입력해 보세요");
        testInput.setTextColor(Color.WHITE);
        testInput.setHintTextColor(0xFF64748B);
        testInput.setTextSize(18f);
        testInput.setSingleLine(true);
        testInput.setFilters(new InputFilter[]{new InputFilter.LengthFilter(200)});
        testInput.setPadding(dp(14), dp(12), dp(14), dp(12));
        testInput.setBackground(focusSurface(0xFF0B0F17, 0xFF162033, 0xFF2D3B55, 10));
        testInput.setOnClickListener(v -> {
            InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
            if (imm != null) imm.showSoftInput(testInput, InputMethodManager.SHOW_IMPLICIT);
        });
        if (state != null) {
            testInput.setText(state.getString("draft_text", ""));
        }
        card.addView(testInput, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        root.addView(card, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        scroller.addView(root, new ScrollView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        scroller.addOnLayoutChangeListener((v, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom) -> {
            if (testInput != null && testInput.hasFocus() && (bottom - top) < (oldBottom - oldTop)) {
                scroller.post(() -> scroller.smoothScrollTo(0, scroller.getBottom()));
            }
        });

        setContentView(scroller);
        refreshStatusBadge();
        openKeypadBtn.requestFocus();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshStatusBadge();
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (testInput != null) {
            outState.putString("draft_text", testInput.getText().toString());
        }
    }

    private void refreshStatusBadge() {
        if (statusBadge == null) return;
        boolean enabled = false;
        InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
        if (imm != null) {
            List<InputMethodInfo> list = imm.getEnabledInputMethodList();
            if (list != null) {
                for (InputMethodInfo info : list) {
                    if (getPackageName().equals(info.getPackageName())) {
                        enabled = true;
                        break;
                    }
                }
            }
        }
        GradientDrawable pill = new GradientDrawable();
        pill.setCornerRadius(dp(999));
        if (enabled) {
            pill.setColor(0xFF0F2E22);
            pill.setStroke(dp(1), 0xFF22C55E);
            statusBadge.setTextColor(0xFF86EFAC);
            statusBadge.setText("● 천지인 입력기 활성");
        } else {
            pill.setColor(0xFF33240B);
            pill.setStroke(dp(1), 0xFFF59E0B);
            statusBadge.setTextColor(0xFFFCD34D);
            statusBadge.setText("● 입력기 설정에서 활성화 필요");
        }
        statusBadge.setBackground(pill);
    }
}
