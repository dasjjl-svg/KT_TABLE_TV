package org.ct1105.homepanel.tv;

import android.graphics.Bitmap;
import android.graphics.Typeface;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.widget.CheckedTextView;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.EnumMap;
import org.ct1105.homepanel.tv.HomeWallpaper.Style;

/** The left side is a draft. Only an explicit selection changes the launcher. */
final class WallpaperSettings {
    private final HomeSettingsActivity host;
    private final SettingsPane pane;
    private final View preview;
    private final TextView caption;
    private final EnumMap<Style, CheckedTextView> rows = new EnumMap<>(Style.class);
    private Style current, focused;
    private Bitmap photo;
    private boolean saving;

    WallpaperSettings(HomeSettingsActivity host) {
        this.host = host;
        current = HomeWallpaper.selected(host);
        pane = new SettingsPane(host, "배경화면");
        pane.detail.setText("위아래로 미리 보고 확인을 눌러 적용하세요.");
        pane.detail.setTextColor(0xff9dc5ff);

        LinearLayout left = new LinearLayout(host);
        left.setOrientation(LinearLayout.VERTICAL);
        left.setGravity(Gravity.CENTER_VERTICAL);
        left.setPadding(host.dp(48), 0, host.dp(38), 0);
        left.setBackgroundColor(0xff151922);
        caption = new TextView(host);
        caption.setTextSize(20);
        caption.setTypeface(Typeface.DEFAULT_BOLD);
        caption.setTextColor(0xffffffff);
        caption.setPadding(0, 0, 0, host.dp(16));
        left.addView(caption, -1, -2);
        preview = new View(host) {
            @Override protected void onMeasure(int w, int h) {
                int width = MeasureSpec.getSize(w);
                setMeasuredDimension(width, resolveSize(Math.round(width * 9f / 16), h));
            }
        };
        preview.setOutlineProvider(new android.view.ViewOutlineProvider() {
            @Override public void getOutline(View view, android.graphics.Outline outline) {
                outline.setRoundRect(0, 0, view.getWidth(), view.getHeight(), host.dp(16));
            }
        });
        preview.setClipToOutline(true);
        left.addView(preview, -1, -2);
        pane.setPreview(left);

        TypedValue marker = new TypedValue();
        host.getTheme().resolveAttribute(android.R.attr.listChoiceIndicatorSingle, marker, true);
        for (Style style : Style.values()) {
            if (style == Style.PHOTO && !HomeWallpaper.hasPhoto(host)) continue;
            CheckedTextView row = new CheckedTextView(host);
            row.setText(style.label);
            row.setCheckMarkDrawable(marker.resourceId);
            row.setChecked(style == current);
            pane.styleRow(row);
            row.setOnFocusChangeListener((view, hasFocus) -> {
                if (hasFocus) preview(style);
            });
            row.setOnClickListener(v -> apply(style));
            pane.addRow(row);
            rows.put(style, row);
        }
        TextView gallery = pane.action("사진 앱에서 선택", () -> {
            if (!saving) host.pickWallpaper();
        });
        gallery.setOnFocusChangeListener((view, hasFocus) -> {
            if (hasFocus) {
                preview(current);
                pane.detail.setText("사진을 선택하고 미리보기에서 설정을 누르세요.");
            }
        });
    }

    void show() {
        pane.show();
        if (!rows.containsKey(current)) current = Style.DEFAULT;
        rows.get(current).requestFocus();
        preview(current);
        if (rows.containsKey(Style.PHOTO)) {
            HomeWallpaper.loadPhoto(host.getApplicationContext(), image -> {
                if (!pane.isShowing()) return;
                photo = image;
                if (image == null) rows.get(Style.PHOTO).setText("저장한 사진을 읽을 수 없습니다");
                if (focused == Style.PHOTO) preview(focused);
            });
        }
    }

    private void preview(Style style) {
        focused = style;
        caption.setText(style.label + (style == current ? "  ·  현재 배경" : "  ·  미리보기"));
        preview.setBackground(style.drawable(photo));
        pane.detail.setText("위아래로 미리 보고 확인을 눌러 적용하세요.");
    }

    private void apply(Style style) {
        if (saving || !pane.isShowing() || style == Style.PHOTO && photo == null) return;
        preview(style);
        if (style == current) return;
        saving = true;
        HomeWallpaper.apply(host, style, photo, success -> {
            saving = false;
            if (!success || !pane.isShowing()) return;
            current = style;
            for (Style option : rows.keySet()) rows.get(option).setChecked(option == current);
            preview(focused);
        });
    }
}
