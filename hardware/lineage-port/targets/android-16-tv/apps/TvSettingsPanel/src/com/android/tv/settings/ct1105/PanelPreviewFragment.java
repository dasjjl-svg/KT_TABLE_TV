package com.android.tv.settings.ct1105;

import android.content.ContentResolver;
import android.content.Context;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.TextView;
import com.android.tv.twopanelsettings.slices.InfoFragment;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** Native focus preview. The left list retains all keyboard and accessibility focus. */
public final class PanelPreviewFragment extends InfoFragment {
    private static final Uri SOURCE = Uri.parse("content://org.ct1105.homepanel.tv.settingspreview");
    private static final ExecutorService READS = Executors.newFixedThreadPool(2);
    private final Handler main = new Handler(Looper.getMainLooper());
    private LinearLayout panel, rows;
    private TextView detail;
    private String action;
    private int generation;
    private Future<?> pending;
    private boolean resumed, dynamic;

    private int dp(int value) {
        return Math.round(value * panel.getResources().getDisplayMetrics().density);
    }

    private TextView text(String label, int size, int color) {
        TextView v = new TextView(panel.getContext());
        v.setText(label);
        v.setTextColor(color);
        v.setTextSize(size);
        return v;
    }

    @Override public View onCreateView(LayoutInflater inflater, ViewGroup parent, Bundle state) {
        Context context = inflater.getContext();
        Bundle args = getArguments();
        action = args.getString("ct1105_preview", "");
        panel = new LinearLayout(context);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setDescendantFocusability(ViewGroup.FOCUS_BLOCK_DESCENDANTS);
        panel.setPadding(dp(48), dp(30), dp(38), dp(16));
        TextView heading = text(args.getString("ct1105_title", ""), 30, 0xffffffff);
        heading.setAccessibilityHeading(true);
        heading.setTypeface(Typeface.DEFAULT_BOLD);
        panel.addView(heading, -1, -2);
        detail = text("", 15, 0xff9dc5ff);
        detail.setPadding(0, dp(4), 0, dp(7));
        panel.addView(detail, -1, -2);
        rows = new LinearLayout(context);
        rows.setOrientation(LinearLayout.VERTICAL);
        panel.addView(rows, new LinearLayout.LayoutParams(-1, 0, 1));
        dynamic = false;
        // Never open a network connection, run refresh, start pairing or expose user input on focus.
        switch (action) {
            case "PANEL_ADDRESS":
                options("확인을 눌러 주소를 입력하세요.", -1, "홈패널 서버 주소", "기기 인증 토큰 (선택)",
                        "저장", "취소", "기본 설정 복원");
                break;
            case "CONNECTION_STATUS":
                options("확인을 누르면 연결 상태를 확인합니다.", -1, "홈패널 연결 상태", "설치된 미디어 앱", "패널 주소 설정");
                break;
            case "REFRESH_PANEL":
                options("확인을 누르면 홈패널의 최신 정보를 가져옵니다.", -1, "실시간 데이터 새로고침");
                break;
            case "BLUETOOTH":
                options("확인 또는 ▶ 버튼으로 기기 목록을 여세요.", -1, "이 기기의 이름", "페어링 가능한 기기", "등록된 기기");
                break;
            default:
                dynamic = true;
                fallback();
        }
        return panel;
    }

    private void fallback() {
        final String hint = "확인을 눌러 설정하세요.";
        switch (action) {
            case "PICTURE_MODE":
                options("", -1, "표준", "또렷한 화면", "선명한 화면", "부드러운 화면");
                break;
            case "EYE_CARE":
                options(hint, -1, "꺼짐", "약하게", "순정 시력 보호", "강하게 · 야간 독서");
                break;
            case "SOUND_MODE":
                options("", -1, "원음", "표준", "음악", "보컬 강화", "저음 강화", "야간 모드", "사용자 조절");
                break;
            case "WALLPAPER":
                options("확인을 눌러 홈 배경을 미리 보세요.", -1, "기본 배경", "숲빛", "노을", "밤하늘", "사진 앱에서 선택");
                break;
            case "HDMI":
                options("연결 상태에 따라 선택할 수 있는 항목이 달라집니다.", -1, "화면 출력 전환",
                        "외부 TV 해상도", "HDMI-CEC 전원 동기화");
                break;
        }
    }

    private void options(String hint, int selected, String... labels) {
        detail.setText(hint);
        detail.setVisibility(hint.isEmpty() ? View.GONE : View.VISIBLE);
        rows.removeAllViews();
        boolean radio = selected >= 0 && selected < labels.length;
        for (int i = 0; i < labels.length; ++i) {
            boolean checked = selected == i;
            LinearLayout card = new LinearLayout(panel.getContext());
            card.setGravity(Gravity.CENTER_VERTICAL);
            card.setPadding(dp(25), 0, dp(17), 0);
            GradientDrawable shape = new GradientDrawable();
            shape.setColor(checked ? 0xff234f9b : 0xff1a1d24);
            shape.setCornerRadius(dp(16));
            card.setBackground(shape);
            TextView label = text(labels[i], 16, 0xfff6f8ff);
            label.setMaxLines(2);
            if (checked) {
                label.setTypeface(Typeface.DEFAULT_BOLD);
                label.setStateDescription("사용 중");
            }
            card.addView(label, new LinearLayout.LayoutParams(0, -2, 1));
            if (radio) {
                TextView mark = text(checked ? "✓" : "○", 20, checked ? 0xffffffff : 0xffbac3d5);
                mark.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
                card.addView(mark, dp(23), -2);
            }
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, dp(labels.length > 6 ? 48 : 56));
            lp.topMargin = dp(8);
            rows.addView(card, lp);
        }
    }

    @Override public void onResume() {
        super.onResume();
        resumed = true;
        updateInfoFragment();
    }

    @Override public void updateInfoFragment() {
        if (!resumed || panel == null || !dynamic) return;
        cancel();
        int ticket = generation;
        ContentResolver resolver = panel.getContext().getContentResolver();
        String key = action;
        pending = READS.submit(() -> {
            Bundle result;
            try {
                result = resolver.call(SOURCE, "preview", key, null);
            } catch (RuntimeException missingHomePanel) {
                return;
            }
            if (result == null) return;
            main.post(() -> {
                if (!resumed || panel == null || ticket != generation) return;
                String[] labels = result.getStringArray("labels");
                if (labels == null || labels.length == 0) return;
                options(result.getString("detail", ""), result.getInt("selected", -1), labels);
            });
        });
    }

    private void cancel() {
        ++generation;
        if (pending != null) pending.cancel(false);
        pending = null;
    }

    @Override public void onPause() {
        resumed = false;
        cancel();
        super.onPause();
    }

    @Override public void onDestroyView() {
        cancel();
        panel = rows = null;
        detail = null;
        super.onDestroyView();
    }
}
