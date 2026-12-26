package org.ct1105.remotekeys.tv;

import static org.ct1105.remotekeys.tv.QuickPolicy.*;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.text.TextPaint;
import android.text.TextUtils;
import android.view.View;

import java.util.List;

/** Fixed-ratio D-pad surface. Only the space outside the rounded panel is clear. */
final class QuickSurface extends View {
    static final int WIDTH = 704, HEIGHT = 396;
    private static final int BASE = 0xff090b10, CARD = 0xff191c24, BUTTON = 0xff252a35;
    private static final int WHITE = 0xfff7f9ff, MUTED = 0xffaab3c4, BLUE = 0xff83b4ff;
    private static final int INK = 0xff102444, FOCUS = 0xffffffff, FILL = 0xff336ec3;
    private final TextPaint p = new TextPaint(Paint.ANTI_ALIAS_FLAG);
    private final Path path = new Path();
    private final QuickPolicy policy;
    private final List<Notice> notices;
    int brightness, volume, maxVolume, page;
    String wifi, bluetooth, noticeStatus, noticeHint, feedback;
    boolean muted, details;

    static final class Notice {
        final String name, time;
        Notice(String name, String time) {
            this.name = name;
            this.time = time;
        }
    }

    QuickSurface(Context context, QuickPolicy policy, List<Notice> notices) {
        super(context);
        this.policy = policy;
        this.notices = notices;
        p.setStrokeCap(Paint.Cap.ROUND);
        p.setStrokeJoin(Paint.Join.ROUND);
    }

    @Override protected void onDraw(Canvas c) {
        c.scale(getWidth() / (float) WIDTH, getHeight() / (float) HEIGHT);
        box(c, 0, 0, WIDTH, HEIGHT, 28, BASE);
        pen(0xff353b48, 1);
        c.drawRoundRect(.5f, .5f, WIDTH - .5f, HEIGHT - .5f, 28, 28, p);
        if (details) {
            allNotices(c);
            return;
        }
        text(c, "빠른 설정", 26, 39, 25, WHITE, true, false);
        circle(c, 611, 38, 19, policy.focus == SETTINGS ? FOCUS : BUTTON);
        gear(c, 611, 38, foreground(SETTINGS));
        circle(c, 662, 38, 19, policy.focus == CLOSE ? FOCUS : BUTTON);
        pen(foreground(CLOSE), 2);
        c.drawLine(656, 32, 668, 44, p);
        c.drawLine(656, 44, 668, 32, p);

        connection(c, WIFI, 22, "Wi-Fi", wifi);
        connection(c, BLUETOOTH, 198, "블루투스", bluetooth);
        slider(c, BRIGHTNESS, 168, "밝기", brightness, 100);
        slider(c, VOLUME, 256, "음량", muted ? 0 : volume, maxVolume);
        notices(c);
        if (feedback != null) {
            text(c, feedback, 26, 364, 14, BLUE, true, false);
        } else if (policy.focus == BRIGHTNESS || policy.focus == VOLUME) {
            keyHint(c, 22, "◀  ▶", "조절", BLUE);
            keyHint(c, 140, "확인", "완료", WHITE);
        } else {
            String action;
            switch (policy.focus) {
                case SETTINGS: action = "전체 설정 열기"; break;
                case CLOSE: action = "빠른 설정 닫기"; break;
                case WIFI:
                case BLUETOOTH: action = "네트워크 및 인터넷 열기"; break;
                default: action = noticeStatus;
            }
            keyHint(c, 22, policy.focus == SETTINGS ? "확인·≡" : "확인", action, BLUE);
        }
        if (policy.focus != SETTINGS) keyHint(c, 440, "≡", "전체 설정", MUTED);
        keyHint(c, 589, "뒤로", "닫기", MUTED);
    }

    private void keyHint(Canvas c, int x, String key, String label, int color) {
        box(c, x, 351, 46, 26, 10, BUTTON);
        center(c, key, x + 23, 364, 13, color);
        text(c, label, x + 56, 364, 14, color, true, false);
    }

    private void connection(Canvas c, int id, float x, String label, String status) {
        boolean focused = policy.focus == id;
        box(c, x, 74, 164, 82, 21, focused ? FOCUS : CARD);
        boolean on = "연결됨".equals(status) || "켜짐".equals(status);
        circle(c, x + 34, 115, 20, on ? (focused ? FILL : BLUE) : focused ? 0xffe3e9f3 : BUTTON);
        int glyph = on ? (focused ? FOCUS : INK) : focused ? INK : MUTED;
        if (id == WIFI) wifi(c, x + 34, 115, glyph);
        else bluetooth(c, x + 34, 115, glyph);
        text(c, label, x + 65, 103, 17, foreground(id), true, false);
        text(c, status, x + 65, 128, 13, focused ? 0xff49627f : on ? BLUE : MUTED, false, false);
    }

    private void slider(Canvas c, int id, float y, String label, int value, int max) {
        boolean focused = policy.focus == id;
        int color = foreground(id);
        box(c, 22, y, 340, 76, 21, focused ? FOCUS : CARD);
        if (id == BRIGHTNESS) sun(c, 54, y + 38, color);
        else speaker(c, 54, y + 38, color, value == 0);
        text(c, label, 83, y + 24, 16, color, true, false);
        String amount = id == BRIGHTNESS ? value + "%"
                : muted ? "음소거" : value + " / " + max;
        text(c, amount, 341, y + 24, 15, focused ? INK : BLUE, true, true);
        float length = 258 * (float) value / Math.max(max, 1);
        box(c, 83, y + 45, 258, 11, 5.5f, focused ? 0xffdce4f1 : 0xff393f4c);
        if (length > 0) box(c, 83, y + 45, length, 11, 5.5f, focused ? FILL : BLUE);
        if (focused) {
            circle(c, 83 + length, y + 50.5f, 8, FILL);
            circle(c, 83 + length, y + 50.5f, 3, FOCUS);
        }
    }

    private void notices(Canvas c) {
        boolean selected = policy.focus == NOTICES;
        int ink = foreground(NOTICES);
        int accent = selected ? FILL : BLUE;
        box(c, 376, 74, 306, 258, 21, selected ? FOCUS : CARD);
        text(c, "알림", 398, 104, 19, ink, true, false);
        if (notices.isEmpty()) {
            emptyBell(c, 529, 169, selected);
            center(c, noticeHint, 529, 234, 14, selected ? 0xff49627f : MUTED);
        } else {
            text(c, notices.size() + "개", 660, 104, 15, accent, true, true);
            for (int i = 0; i < Math.min(3, notices.size()); i++) {
                if (i > 0) box(c, 415, 128 + 43 * i, 244, 1, 0, selected ? 0xffdde7f4 : 0xff303540);
                notice(c, notices.get(i), 400, 658, 150 + 43 * i, selected);
            }
        }
        box(c, 395, 271, 268, 43, 22, selected ? FILL : BUTTON);
        center(c, noticeStatus, 529, 292, 15, selected ? WHITE : BLUE);
        chevron(c, 642, 292, selected ? WHITE : BLUE);
    }

    private void emptyBell(Canvas c, float x, float y, boolean selected) {
        int line = selected ? FILL : BLUE;
        circle(c, x, y, 40, selected ? 0xffeaf2ff : 0xff223149);
        pen(line, 3.1f);
        path.rewind();
        path.moveTo(x - 17, y + 11);
        path.quadTo(x - 13, y + 6, x - 13, y - 3);
        path.cubicTo(x - 13, y - 22, x + 13, y - 22, x + 13, y - 3);
        path.quadTo(x + 13, y + 6, x + 17, y + 11);
        path.close();
        c.drawPath(path, p);
        c.drawLine(x, y - 20, x, y - 18, p);
        c.drawArc(x - 4, y + 12, x + 4, y + 20, 20, 140, false, p);
        pen(line, 2.4f);
        c.drawArc(x - 21, y - 23, x + 21, y + 19, 186, 39, false, p);
        c.drawArc(x - 21, y - 23, x + 21, y + 19, 315, 39, false, p);
    }

    private void notice(Canvas c, Notice item, float left, float right, float y, boolean focused) {
        circle(c, left, y, 3, focused ? FILL : BLUE);
        p.setTypeface(Typeface.DEFAULT_BOLD);
        p.setTextSize(15);
        String name = TextUtils.ellipsize(item.name, p, right - left - 110, TextUtils.TruncateAt.END).toString();
        text(c, name, left + 15, y, 15, focused ? INK : WHITE, true, false);
        text(c, item.time, right, y, 13, focused ? 0xff49627f : MUTED, false, true);
    }

    private void allNotices(Canvas c) {
        text(c, "알림", 26, 39, 25, WHITE, true, false);
        int pages = Math.max(1, (notices.size() + 5) / 6);
        text(c, (page + 1) + " / " + pages, 678, 39, 16, BLUE, true, true);
        box(c, 22, 74, 398, 258, 21, CARD);
        if (notices.isEmpty()) center(c, noticeHint, 221, 203, 16, MUTED);
        for (int i = 0; i < 6 && page * 6 + i < notices.size(); i++) {
            float y = 103 + i * 40;
            if (i > 0) box(c, 60, y - 20, 338, 1, 0, 0xff303540);
            notice(c, notices.get(page * 6 + i), 45, 398, y, false);
        }
        box(c, 434, 74, 248, 258, 21, CARD);
        emptyBell(c, 558, 147, false);
        center(c, "앱 이름과 수신 시각만", 558, 215, 15, WHITE);
        center(c, "표시합니다.", 558, 237, 15, WHITE);
        box(c, 452, 271, 212, 43, 22, FOCUS);
        center(c, "알림 접근 설정", 558, 292, 15, INK);
        chevron(c, 645, 292, INK);
        if (pages > 1) keyHint(c, 22, "◀  ▶", "페이지 이동", BLUE);
        keyHint(c, 548, "뒤로", "빠른 설정", MUTED);
    }

    private int foreground(int id) { return id == policy.focus ? INK : WHITE; }

    private void box(Canvas c, float x, float y, float width, float height, float radius, int color) {
        p.setColor(color);
        p.setStyle(Paint.Style.FILL);
        c.drawRoundRect(x, y, x + width, y + height, radius, radius, p);
    }

    private void text(Canvas c, String value, float x, float y, float size, int color, boolean bold, boolean right) {
        p.setStyle(Paint.Style.FILL);
        p.setColor(color);
        p.setTextAlign(right ? Paint.Align.RIGHT : Paint.Align.LEFT);
        p.setTextSize(size);
        p.setTypeface(bold ? Typeface.DEFAULT_BOLD : Typeface.DEFAULT);
        c.drawText(value, x, y - (p.ascent() + p.descent()) / 2, p);
    }

    private void center(Canvas c, String value, float x, float y, float size, int color) {
        p.setTextSize(size);
        p.setTypeface(Typeface.DEFAULT);
        text(c, value, x - p.measureText(value) / 2, y, size, color, false, false);
    }

    private void circle(Canvas c, float x, float y, float radius, int color) {
        p.setStyle(Paint.Style.FILL);
        p.setColor(color);
        c.drawCircle(x, y, radius, p);
    }

    private void pen(int color, float width) {
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeWidth(width);
        p.setColor(color);
    }

    private void sun(Canvas c, float x, float y, int color) {
        pen(color, 2);
        c.drawCircle(x, y, 5, p);
        c.save();
        for (int i = 0; i < 8; i++) {
            c.drawLine(x, y - 9, x, y - 11, p);
            c.rotate(45, x, y);
        }
        c.restore();
    }

    private void gear(Canvas c, float x, float y, int color) {
        pen(color, 2);
        c.drawCircle(x, y, 3, p);
        c.drawCircle(x, y, 8, p);
        pen(color, 3.5f);
        c.save();
        for (int i = 0; i < 8; i++) {
            c.drawLine(x, y - 8, x, y - 9.5f, p);
            c.rotate(45, x, y);
        }
        c.restore();
    }

    private void bluetooth(Canvas c, float x, float y, int color) {
        pen(color, 2);
        path.rewind();
        path.moveTo(x - 7, y - 6);
        path.lineTo(x + 6, y + 5);
        path.lineTo(x, y + 10);
        path.lineTo(x, y - 10);
        path.lineTo(x + 6, y - 5);
        path.lineTo(x - 7, y + 6);
        c.drawPath(path, p);
    }

    private void wifi(Canvas c, float x, float y, int color) {
        pen(color, 2.3f);
        for (int r = 7; r <= 15; r += 4) {
            c.drawArc(x - r, y + 7 - r, x + r, y + 7 + r, 226, 88, false, p);
        }
        circle(c, x, y + 6, 1.8f, color);
    }

    private void chevron(Canvas c, float x, float y, int color) {
        pen(color, 1.7f);
        c.drawLine(x - 2, y - 4, x + 2, y, p);
        c.drawLine(x + 2, y, x - 2, y + 4, p);
    }

    private void speaker(Canvas c, float x, float y, int color, boolean silent) {
        pen(color, 2);
        path.rewind();
        path.moveTo(x - 10, y - 3);
        path.lineTo(x - 6, y - 3);
        path.lineTo(x - 1, y - 8);
        path.lineTo(x - 1, y + 8);
        path.lineTo(x - 6, y + 3);
        path.lineTo(x - 10, y + 3);
        path.close();
        c.drawPath(path, p);
        if (silent) {
            c.drawLine(x + 4, y - 3, x + 10, y + 3, p);
            c.drawLine(x + 4, y + 3, x + 10, y - 3, p);
        } else {
            for (int r = 6; r <= 11; r += 5) {
                c.drawArc(x - r, y - r, x + r, y + r, -39, 78, false, p);
            }
        }
    }
}
