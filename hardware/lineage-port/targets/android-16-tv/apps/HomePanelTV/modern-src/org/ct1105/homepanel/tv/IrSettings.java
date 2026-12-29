package org.ct1105.homepanel.tv;

import android.graphics.Typeface;
import android.view.KeyEvent;
import android.view.View;
import android.widget.TextView;
import java.util.Locale;

/**
 * Settings > 홈설정 > 가전 IR 리모컨 (Two-Panel SettingsPane).
 * Controls the UEI QuickSet Mini IR blaster via ct1105_ird with stock 3x repeat,
 * timed continuous hold + stopIR, carrier frequency tuning, opt-in stock Samsung TV
 * FDRA (T2051) installation, and custom learned appliance presets.
 */
final class IrSettings {
    private static final int[] CARRIERS = {38000, 37900, 36000, 40000};
    private static final int[] TV_CODES = {1860, 4150, 2051};

    private static final int[][] APPLIANCE_ROWS = {
            {IrClient.SLOT_AX85_FAN_UP, 0},
            {IrClient.SLOT_AIR_POWER, 1},
            {IrClient.SLOT_AIR_FAN_DOWN, 2},
            {IrClient.SLOT_AIR_MODE, 3},
            {IrClient.SLOT_AC_POWER, 4},
            {IrClient.SLOT_AC_TEMP_UP, 5},
            {IrClient.SLOT_AC_TEMP_DOWN, 6},
            {IrClient.SLOT_FAN_POWER, 7},
            {IrClient.SLOT_FAN_SPEED, 8},
    };
    private static final String[] APPLIANCE_LABELS = {
            "삼성 공기청정기 · 풍량 올림 (AX85)",
            "공기청정기 · 전원",
            "공기청정기 · 풍량 내림",
            "공기청정기 · 운전 모드",
            "에어컨 · 전원",
            "에어컨 · 온도 올림",
            "에어컨 · 온도 내림",
            "선풍기 · 전원",
            "선풍기 · 풍속 변경",
    };

    private final PanelActivity host;
    private final SettingsPane pane;
    private final TextView status;
    private IrClient.State state;
    private boolean busy;
    private String feedback;

    IrSettings(PanelActivity host) {
        this.host = host;
        pane = new SettingsPane(host, "가전 IR 리모컨");
        status = pane.detail;
        status.setTag("ir_status");
        status.setText("UEI 적외선 송신 칩 상태를 확인하고 있습니다…");
    }

    void show() {
        pane.show();
        send('?', 0, null, null);
    }

    private void addSectionHeader(String titleText) {
        TextView section = new TextView(host);
        section.setText(titleText);
        section.setTextSize(14);
        section.setTextColor(0xff9dc5ff);
        section.setTypeface(Typeface.DEFAULT_BOLD);
        section.setPadding(host.dp(4), host.dp(14), host.dp(4), host.dp(2));
        pane.addRow(section);
    }

    private void addStepperRow(String tag, String labelText, String valueText,
                               final Runnable onPrev, final Runnable onNext) {
        TextView row = pane.action(labelText + "      ◀  " + valueText + "  ▶", () -> {
            if (!busy) onNext.run();
        });
        row.setTag(tag);
        row.setFontFeatureSettings("tnum");
        row.setOnKeyListener((v, code, event) -> {
            final Runnable target;
            switch (code) {
                case KeyEvent.KEYCODE_DPAD_LEFT:
                case KeyEvent.KEYCODE_MINUS:
                case KeyEvent.KEYCODE_NUMPAD_SUBTRACT:
                    target = onPrev;
                    break;
                case KeyEvent.KEYCODE_DPAD_RIGHT:
                case KeyEvent.KEYCODE_PLUS:
                case KeyEvent.KEYCODE_EQUALS:
                case KeyEvent.KEYCODE_NUMPAD_ADD:
                    target = onNext;
                    break;
                default:
                    return false;
            }
            if (event.getAction() == KeyEvent.ACTION_DOWN && !busy) {
                target.run();
            }
            return true;
        });
    }

    private void addActionRow(String tag, String text, final Runnable action) {
        TextView btn = pane.action(text, () -> {
            if (!busy) action.run();
        });
        btn.setTag(tag);
    }

    private static int txModeIndex(IrClient.State s) {
        if (s.holdMs > 0) return 3;
        if (s.repeatCount <= 1) return 2;
        if (s.repeatCount == 2) return 1;
        return 0;
    }

    private static String txModeLabel(IrClient.State s) {
        if (s.holdMs > 0) return "연속 유지 " + s.holdMs + "ms";
        if (s.repeatCount == 3) return "3회 반복 (순정)";
        return s.repeatCount + "회 송신";
    }

    private static String carrierLabel(int hz) {
        if (hz == 38000) return "38.0 kHz (표준)";
        if (hz == 37900) return "37.9 kHz (삼성)";
        return String.format(Locale.US, "%.1f kHz", hz / 1000.0f);
    }

    private static String tvCodeLabel(IrClient.State s) {
        int c = s.activeTvCode;
        if (c == 1860) return "LG TV · T1860";
        if (c == 4150) return "TV · T4150";
        if (c == 2051) {
            return s.hasCodeset(2051) ? "삼성 TV · T2051" : "삼성 TV · T2051 (미설치)";
        }
        return "T" + c;
    }

    private void stepTxMode(int delta, final String focusTag) {
        if (state == null) return;
        int next = (txModeIndex(state) + delta + 4) % 4;
        if (next == 3) {
            busy = true;
            status.setText("연속 유지 송신 모드를 설정하고 있습니다…");
            IrClient.request('R', 1, first -> {
                if (first == null) {
                    busy = false;
                    state = null;
                    render(focusTag);
                    return;
                }
                IrClient.request('H', 220, second -> finishRequest(second, null, focusTag));
            });
        } else {
            final int repeats = (next == 0) ? 3 : (next == 1) ? 2 : 1;
            busy = true;
            status.setText("반복 송신 횟수를 설정하고 있습니다…");
            IrClient.request('H', 0, first -> {
                if (first == null) {
                    busy = false;
                    state = null;
                    render(focusTag);
                    return;
                }
                IrClient.request('R', repeats, second -> finishRequest(second, null, focusTag));
            });
        }
    }

    private void stepCarrier(int delta, String focusTag) {
        if (state == null) return;
        int idx = 0;
        for (int i = 0; i < CARRIERS.length; i++) {
            if (CARRIERS[i] == state.carrierHz) {
                idx = i;
                break;
            }
        }
        int nextHz = CARRIERS[(idx + delta + CARRIERS.length) % CARRIERS.length];
        send('C', nextHz, null, focusTag);
    }

    private void stepTvCode(int delta, String focusTag) {
        if (state == null) return;
        int idx = 0;
        for (int i = 0; i < TV_CODES.length; i++) {
            if (TV_CODES[i] == state.activeTvCode) {
                idx = i;
                break;
            }
        }
        int nextCode = TV_CODES[(idx + delta + TV_CODES.length) % TV_CODES.length];
        send('T', nextCode, null, focusTag);
    }

    private static String errorMessage(int code) {
        if (code <= -256) {
            return String.format(Locale.US, "UEI 컨트롤러가 요청을 거부했습니다 (상태 0x%02x).", (-code) - 256);
        }
        switch (code) {
            case -16: return "적외선 포트가 사용 중입니다. 잠시 후 다시 시도해 주세요.";
            case -19: case -6: return "내장 UEI 적외선 송신 칩(/dev/ttyAMA2)을 확인할 수 없습니다.";
            case -2: case -126: return "선택한 코드셋 또는 프리셋에서 이 버튼을 지원하지 않습니다.";
            case -110: return "적외선 송신 칩 응답 시간이 초과되었습니다.";
            default: return "적외선 명령을 처리하지 못했습니다 (오류 " + (-code) + ").";
        }
    }

    private void send(final char cmd, final int value, final String actionLabel, final String focusTag) {
        if (busy) return;
        busy = true;
        if (actionLabel != null) {
            status.setTextColor(0xff9dc5ff);
            status.setText(actionLabel + " 신호를 송신하고 있습니다…");
        }
        IrClient.request(cmd, value, result -> finishRequest(result, actionLabel, focusTag));
    }

    private void finishRequest(IrClient.State result, String actionLabel, String focusTag) {
        if (!pane.isShowing() || host.isFinishing() || host.isDestroyed()) return;
        busy = false;
        state = result;
        if (result == null) {
            feedback = null;
        } else if (result.status < 0) {
            feedback = errorMessage(result.status);
        } else if (actionLabel != null) {
            feedback = actionLabel + " 송신 완료  ·  칩 응답 " + result.lastAckMs
                    + "ms / 완료 " + result.lastTotalMs + "ms";
        } else {
            feedback = null;
        }
        render(focusTag);
    }

    private void render(String focusTag) {
        pane.rows.removeAllViews();
        if (state == null) {
            status.setTextColor(0xffffcd8a);
            status.setText("IR 송신 서비스(ct1105_ird)에 연결할 수 없습니다.");
            addActionRow("ir_refresh", "다시 확인", () -> send('?', 0, null, "ir_refresh"));
            addActionRow("ir_close", "닫기", pane::dismiss);
            focusByTag(focusTag);
            return;
        }

        if (feedback != null) {
            status.setTextColor(state.status < 0 ? 0xffffcd8a : 0xff9dc5ff);
            status.setText(feedback);
        } else if (!state.chipReady) {
            status.setTextColor(0xffffcd8a);
            status.setText("UEI 적외선 칩 응답을 확인하지 못했습니다. 포트 상태를 점검해 주세요.");
        } else {
            status.setTextColor(0xff9dc5ff);
            status.setText("UEI Mini 준비됨  ·  설치 코드셋 " + state.installedCount()
                    + "개  ·  " + txModeLabel(state));
        }

        addSectionHeader("송신 설정  ·  리모컨 좌우 버튼으로 조절하세요");
        addStepperRow("ir_stepper_mode", "송신 방식", txModeLabel(state),
                () -> stepTxMode(-1, "ir_stepper_mode"),
                () -> stepTxMode(1, "ir_stepper_mode"));
        addStepperRow("ir_stepper_carrier", "가전 반송파", carrierLabel(state.carrierHz),
                () -> stepCarrier(-1, "ir_stepper_carrier"),
                () -> stepCarrier(1, "ir_stepper_carrier"));
        addStepperRow("ir_stepper_tv", "대상 TV", tvCodeLabel(state),
                () -> stepTvCode(-1, "ir_stepper_tv"),
                () -> stepTvCode(1, "ir_stepper_tv"));

        if (state.activeTvCode == 2051 && !state.hasCodeset(2051)) {
            addActionRow("ir_install_t2051", "삼성 TV 순정 코드셋 (T2051) 칩에 설치",
                    () -> send('I', 2051, "삼성 TV 코드셋(T2051) 설치", "ir_tv_info"));
        }

        addSectionHeader("공기청정기 · 생활가전 제어");
        for (int i = 0; i < APPLIANCE_ROWS.length; i++) {
            final int slot = APPLIANCE_ROWS[i][0];
            final String label = APPLIANCE_LABELS[APPLIANCE_ROWS[i][1]];
            if (state.hasPreset(slot)) {
                final String tag = "ir_slot_" + slot;
                addActionRow(tag, label, () -> send('A', slot, label, tag));
            }
        }

        addSectionHeader("TV 적외선 제어 (" + tvCodeLabel(state) + ")");
        addActionRow("ir_tv_info", "TV 정보 표시 (안전 시험)",
                () -> send('K', IrClient.KEY_INFO, "TV 정보 표시", "ir_tv_info"));
        addActionRow("ir_tv_power", "TV 전원",
                () -> send('K', IrClient.KEY_POWER, "TV 전원", "ir_tv_power"));
        addActionRow("ir_tv_vol_up", "TV 볼륨 +",
                () -> send('K', IrClient.KEY_VOL_UP, "TV 볼륨 +", "ir_tv_vol_up"));
        addActionRow("ir_tv_vol_down", "TV 볼륨 −",
                () -> send('K', IrClient.KEY_VOL_DOWN, "TV 볼륨 −", "ir_tv_vol_down"));
        addActionRow("ir_tv_mute", "TV 음소거",
                () -> send('K', IrClient.KEY_MUTE, "TV 음소거", "ir_tv_mute"));
        addActionRow("ir_tv_input", "TV 외부입력",
                () -> send('K', IrClient.KEY_INPUT, "TV 외부입력", "ir_tv_input"));

        addSectionHeader("진단");
        addActionRow("ir_refresh", "칩 상태 새로고침", () -> send('?', 0, null, "ir_refresh"));
        addActionRow("ir_close", "닫기", pane::dismiss);

        focusByTag(focusTag);
    }

    private void focusByTag(String tag) {
        if (tag != null) {
            View target = pane.rows.findViewWithTag(tag);
            if (target != null) {
                target.requestFocus();
                return;
            }
        }
        for (int i = 0; i < pane.rows.getChildCount(); i++) {
            View child = pane.rows.getChildAt(i);
            if (child.isFocusable()) {
                child.requestFocus();
                return;
            }
        }
    }
}
