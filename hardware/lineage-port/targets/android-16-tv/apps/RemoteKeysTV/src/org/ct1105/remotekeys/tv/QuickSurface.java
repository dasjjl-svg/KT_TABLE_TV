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

/** Fixed-ratio D-pad surface. Only the space outside the rounded panel is clear. */
final class QuickSurface extends View {
    static final int WIDTH = 704, HEIGHT = 396;
    private static final int BASE = 0xff151922, CARD = 0xff202632, BUTTON = 0xff353d4c;
    private static final int WHITE = 0xfff4f6fc, MUTED = 0xffb0bbce, BLUE = 0xff9bc3ff;
    private static final int INK = 0xff102444, FOCUS = 0xffffffff, FILL = 0xff336ec3;
    private final TextPaint p = new TextPaint(Paint.ANTI_ALIAS_FLAG);
    private final Path path = new Path();
    private final QuickPolicy policy;
    int brightness, volume, maxVolume, rssi;
    String wifi, bluetooth, feedback;
    String sound = "음향 모드", picture = "화질 모드";
    boolean muted;

    QuickSurface(Context context, QuickPolicy policy) {
        super(context);
        this.policy = policy;
        p.setStrokeCap(Paint.Cap.ROUND);
        p.setStrokeJoin(Paint.Join.ROUND);
    }

    @Override protected void onDraw(Canvas c) {
        c.scale(getWidth() / (float) WIDTH, getHeight() / (float) HEIGHT);
        box(c, 0, 0, WIDTH, HEIGHT, 28, BASE);
        pen(0xff353b48, 1);
        c.drawRoundRect(.5f, .5f, WIDTH - .5f, HEIGHT - .5f, 28, 28, p);
        text(c, "빠른 설정", 26, 39, 25, WHITE, true, false);
        signal(c);
        circle(c, 611, 38, 19, policy.focus == SETTINGS ? FOCUS : BUTTON);
        gear(c, 611, 38, foreground(SETTINGS));
        circle(c, 662, 38, 19, policy.focus == CLOSE ? FOCUS : BUTTON);
        pen(foreground(CLOSE), 2);
        c.drawLine(656, 32, 668, 44, p);
        c.drawLine(656, 44, 668, 32, p);

        tile(c, WIFI, "Wi-Fi", wifi, "연결됨".equals(wifi) ? FILL : BUTTON);
        tile(c, BLUETOOTH, "블루투스", bluetooth, "켜짐".equals(bluetooth) ? FILL : BUTTON);
        tile(c, SOUND, "음질 설정", sound, 0xff7057be);
        tile(c, PICTURE, "화면 설정", picture, 0xff137e77);
        slider(c, BRIGHTNESS, 204, "밝기", brightness, 100);
        slider(c, VOLUME, 274, "음량", muted ? 0 : volume, maxVolume);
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
                case SOUND: action = "음향 모드 열기"; break;
                case PICTURE: action = "화질 모드 열기"; break;
                default: return;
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

    private void signal(Canvas c) {
        int bars = signalBars(rssi);
        String status;
        switch (bars) {
            case 4: status = "매우 강함"; break;
            case 3: status = "강함"; break;
            case 2: status = "보통"; break;
            case 1: status = "약함"; break;
            default: status = "연결됨".equals(wifi) ? "신호 확인 불가" : wifi;
        }
        String label = "Wi-Fi  " + status;
        if (bars > 0) label += "   " + rssi + " dBm";
        text(c, label, 567, 38, 14, bars > 0 ? WHITE : MUTED, false, true);
        float x = 567 - p.measureText(label) - 22;
        wifi(c, x, 38, bars, BLUE, bars == 0 ? BUTTON : 0xff48576b);
    }

    private void tile(Canvas c, int id, String label, String status, int accent) {
        float x = 22 + (id - WIFI) * 168;
        boolean focused = policy.focus == id;
        box(c, x, 74, 156, 118, 21, focused ? FOCUS : CARD);
        box(c, x + 16, 88, 38, 38, 13, accent);
        float cx = x + 35;
        switch (id) {
            case WIFI: wifi(c, cx, 107, 4, WHITE, WHITE); break;
            case BLUETOOTH: bluetooth(c, cx, 107, WHITE); break;
            case SOUND:
                pen(WHITE, 2.5f);
                for (int i = -2; i <= 2; ++i) {
                    int h = 10 - 3 * Math.abs(i);
                    c.drawLine(cx + 5 * i, 107 - h, cx + 5 * i, 107 + h, p);
                }
                break;
            case PICTURE:
                pen(WHITE, 2);
                c.drawRoundRect(cx - 11, 98, cx + 11, 113, 3, 3, p);
                c.drawLine(cx - 5, 117, cx + 5, 117, p);
                break;
        }
        chevron(c, x + 135, 107, focused ? FILL : MUTED);
        text(c, label, x + 16, 148, 18, foreground(id), true, false);
        p.setTextSize(13);
        p.setTypeface(Typeface.DEFAULT);
        String subtitle = TextUtils.ellipsize(status, p, 128, TextUtils.TruncateAt.END).toString();
        text(c, subtitle, x + 16, 171, 13, focused ? 0xff49627f : accent == BUTTON ? MUTED : BLUE,
                false, false);
    }

    private void slider(Canvas c, int id, float top, String label, int value, int max) {
        boolean focused = policy.focus == id;
        int color = foreground(id);
        float y = top + 29;
        box(c, 22, top, 660, 58, 19, focused ? FOCUS : CARD);
        if (id == BRIGHTNESS) sun(c, 56, y, color);
        else speaker(c, 56, y, color, value == 0);
        text(c, label, 82, y, 16, color, true, false);
        String amount = id == BRIGHTNESS ? value + "%"
                : muted ? "음소거" : value + " / " + max;
        text(c, amount, 662, y, 15, focused ? INK : BLUE, true, true);
        float length = 427f * value / Math.max(max, 1);
        box(c, 137, y - 5, 427, 10, 5, focused ? 0xffdce4f1 : 0xff393f4c);
        if (length > 0) box(c, 137, y - 5, length, 10, 5, focused ? FILL : BLUE);
        if (focused) {
            circle(c, 137 + length, y, 8, FILL);
            circle(c, 137 + length, y, 3, FOCUS);
        }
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
        pen(color, 5);
        c.drawCircle(x, y, 7.2f, p);
        c.save();
        for (int i = 0; i < 8; i++) {
            c.drawLine(x, y - 8, x, y - 10.5f, p);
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

    private void wifi(Canvas c, float x, float y, int bars, int color, int inactive) {
        for (int i = 1; i <= 3; i++) {
            int r = 3 + 4 * i;
            pen(bars > i ? color : inactive, 2.3f);
            c.drawArc(x - r, y + 7 - r, x + r, y + 7 + r, 226, 88, false, p);
        }
        circle(c, x, y + 6, 1.8f, bars > 0 ? color : inactive);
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
