package org.ct1105.homepanel.tv;

import android.app.AlertDialog;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import static org.ct1105.homepanel.tv.PanelActivity.*;

/** One dialog, including the timed preview. Rebuilding a dialog would dismiss its host. */
final class HdmiSettings {
    private final PanelActivity host;
    private final AlertDialog dialog;
    private final TextView heading, detail;
    private final LinearLayout rows;
    private final ScrollView scroll;
    private final Runnable refresh = () -> run('?', 0);
    private HdmiClient.State state;
    private boolean choosing, busy, revert;
    private String feedback;

    HdmiSettings(PanelActivity host) {
        this.host = host;
        LinearLayout panel = new LinearLayout(host);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackground(host.rounded(CARD, 19));
        panel.setPadding(dp(22), dp(17), dp(22), dp(18));
        heading = text(22, WHITE);
        heading.setTypeface(Typeface.DEFAULT_BOLD);
        panel.addView(heading);
        detail = text(15, 0xffc1cadd);
        detail.setPadding(0, dp(7), 0, dp(7));
        panel.addView(detail);
        scroll = new ScrollView(host);
        scroll.setVerticalScrollBarEnabled(false);
        rows = new LinearLayout(host);
        rows.setOrientation(LinearLayout.VERTICAL);
        scroll.addView(rows);
        panel.addView(scroll, new LinearLayout.LayoutParams(-1, -2, 1));
        dialog = new AlertDialog.Builder(host).setView(panel).create();
        dialog.setCanceledOnTouchOutside(false);
    }

    void show() {
        host.showHomeDialog(dialog, () -> {
            host.handler.removeCallbacks(refresh);
            if (revert) HdmiClient.request('L', 0, null);
        });
        Window window = dialog.getWindow();
        window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        window.setLayout(Math.min(dp(466), host.getResources().getDisplayMetrics().widthPixels - dp(32)), -2);
        window.setDimAmount(.64f);
        dialog.setOnCancelListener(ignored -> host.handler.removeCallbacks(refresh));
        heading.setText("화면 출력 및 HDMI");
        detail.setText("출력 상태를 확인하고 있습니다…");
        run('?', 0);
    }

    private int dp(int n) { return host.dp(n); }

    private TextView text(int size, int color) {
        TextView t = new TextView(host);
        t.setTextColor(color);
        t.setTextSize(size);
        return t;
    }

    private void button(String label, Runnable action) {
        TextView row = text(16, WHITE);
        row.setText(label);
        row.setTextColor(host.focusText(WHITE));
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(dp(14), dp(8), dp(14), dp(8));
        row.setMinHeight(dp(42));
        row.setFocusable(true);
        host.styleButton(row, KEY, 11, 1f);
        row.setOnClickListener(v -> { if (!busy) action.run(); });
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(6);
        rows.addView(row, lp);
    }

    private static String mode(int vic) {
        switch (vic) {
            case 16: return "1920 × 1080   ·   60 Hz";
            case 31: return "1920 × 1080   ·   50 Hz";
            case 4: return "1280 × 720   ·   60 Hz";
            case 19: return "1280 × 720   ·   50 Hz";
            default: return "자동";
        }
    }

    private static String error(int code) {
        switch (code) {
            case -67: return "TV 연결이 끊겼습니다. HDMI 케이블과 TV 입력을 확인해 주세요.";
            case -110: return "확인 시간이 지났거나 TV가 응답하지 않았습니다.";
            case -95: return "TV와 기기가 함께 지원하는 해상도가 없습니다.";
            case -74: case -7: case -6: return "TV의 화면 정보를 읽지 못했습니다. 케이블을 확인해 주세요.";
            case -16: return "다른 작업이 진행 중입니다. 잠시 후 다시 시도해 주세요.";
            case -116: return "미리보기가 끝났습니다. 다시 선택해 주세요.";
            case -5: return "출력 상태를 확인하지 못했습니다. 내장 LCD 복귀를 다시 시도해 주세요.";
            default: return "화면 출력을 변경할 수 없습니다. 오류 " + (-code);
        }
    }

    private void run(char cmd, int arg) {
        if (busy) return;
        busy = true;
        host.handler.removeCallbacks(refresh);
        if (cmd == 'T') {
            revert = true;
            detail.setText("TV가 지원하는 해상도를 확인하고 있습니다…");
        }
        if (cmd == 'K') revert = false;
        if (cmd == 'S' || cmd == 'B' || cmd == 'W' || cmd == 'A')
            detail.setText("HDMI-CEC 응답을 기다리고 있습니다…");
        HdmiClient.request(cmd, arg, result -> {
            busy = false;
            if (!dialog.isShowing()) return;
            HdmiClient.State old = state;
            state = result;
            if (state == null) {
                render();
                return;
            }
            revert = state.trial != 0;
            if (cmd != '?' || old == null || old.vic != state.vic || old.sync != state.sync) {
                feedback = null;
                choosing = false;
                if (state.error != 0) {
                    feedback = "SWBA".indexOf(cmd) >= 0
                            ? "CEC 명령이 실패했습니다. TV의 HDMI-CEC 설정을 확인해 주세요."
                            : error(state.error);
                } else if (cmd == 'W' || cmd == 'B' || cmd == 'A') {
                    feedback = "TV에 명령을 보냈습니다.";
                }
            }
            boolean same = cmd == '?' && old != null && old.vic == state.vic
                    && old.sync == state.sync && old.trial == state.trial && old.reason == state.reason;
            if (!same) render();
            else if (revert) countdown();
            if (state.vic != 0)
                host.handler.postDelayed(refresh, revert ? 400 : 1500);
        });
    }

    private void countdown() {
        detail.setText(mode(state.vic) + "\n" + state.seconds + "초 안에 확인하지 않으면 내장 LCD로 돌아갑니다.");
    }

    private void render() {
        int focus = 0;
        rows.removeAllViews();
        heading.setText("화면 출력 및 HDMI");
        if (state == null) {
            detail.setText("HDMI 제어 서비스에 연결할 수 없습니다.");
            button("다시 확인", () -> run('?', 0));
            button("닫기", dialog::dismiss);
        } else if (state.trial != 0) {
            heading.setText("TV에 화면이 잘 보이나요?");
            countdown();
            button("이 화면 유지", () -> run('K', state.trial));
            button("내장 LCD로 복귀", () -> run('L', 0));
        } else if (state.vic == 0) {
            detail.setText(feedback != null ? feedback : state.reason != 0 ? error(state.reason)
                    : "현재 내장 LCD를 사용 중입니다. 후면 HDMI에 TV를 연결하고 TV에서 해당 입력을 선택해 주세요.");
            if (state.reason == -5) button("내장 LCD로 복귀", () -> run('L', 0));
            button("외부 TV로 전환   ·   자동", () -> run('T', 0));
            button("닫기", dialog::dismiss);
        } else if (choosing) {
            heading.setText("외부 TV 해상도");
            detail.setText("현재 " + mode(state.vic) + "\nTV와 기기가 함께 지원하는 모드만 표시합니다.");
            for (int vic : new int[]{0, 16, 31, 4, 19}) {
                if (vic != 0 && (state.supported & (1 << vic)) == 0) continue;
                boolean selected = state.automatic ? vic == 0 : vic == state.vic;
                if (selected) focus = rows.getChildCount();
                button(mode(vic) + (selected ? "    ✓" : ""), () -> {
                    if (selected) { choosing = false; render(); }
                    else run('T', vic);
                });
            }
            button("취소", () -> { choosing = false; render(); });
        } else {
            detail.setText("외부 TV   ·   " + mode(state.vic) + "\n" + (feedback != null ? feedback
                    : !state.cec ? "이 TV에서 CEC 주소를 확인할 수 없습니다."
                    : state.sync ? "리모컨의 대기와 복귀에 맞춰 TV 전원을 제어합니다."
                    : "전원 동기화는 현재 HDMI 연결에만 적용됩니다."));
            button("해상도   ·   " + (state.automatic ? "자동" : "직접 선택"),
                    () -> { choosing = true; render(); });
            button("내장 LCD로 전환", () -> run('L', 0));
            if (state.cec) {
                button("HDMI-CEC 전원 동기화   ·   " + (state.sync ? "켜짐" : "꺼짐"),
                        () -> run('S', state.sync ? 0 : 1));
                button("TV 켜고 이 입력 선택", () -> run('W', 0));
                button("이 입력 선택", () -> run('A', 0));
                button("TV 대기 모드", () -> run('B', 0));
            }
            button("닫기", dialog::dismiss);
        }
        rows.getChildAt(focus).requestFocus();
        scroll.scrollTo(0, 0);
    }
}
