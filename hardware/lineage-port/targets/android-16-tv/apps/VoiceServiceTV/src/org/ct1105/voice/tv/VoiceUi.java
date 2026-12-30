package org.ct1105.voice.tv;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.view.animation.DecelerateInterpolator;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Shared dark TV surfaces. Keep keyboard focus distinct from a persistent on/off state. */
final class VoiceUi {
    static final int CANVAS=0xff151922, CARD=0xff202632, SUB=0xffb0bbce, TEXT=0xfff4f6fc,
            ACCENT=0xff9bc3ff, BLUE=0xff3979e6, DARK=0xff102444, BUTTON=0xff353d50;
    private static final int[][] STATES = {{android.R.attr.state_pressed},
            {android.R.attr.state_focused}, {}};
    private VoiceUi() {}

    static int dp(Context c, int n) {
        return Math.round(c.getResources().getDisplayMetrics().density*n);
    }
    static GradientDrawable shape(Context c, int color, int radiusDp) {
        GradientDrawable g=new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(c,radiusDp));
        return g;
    }
    static ColorStateList ink(int normal, int active) {
        return new ColorStateList(STATES,new int[]{active,active,normal});
    }
    static StateListDrawable surface(Context c, int base, int radius) {
        StateListDrawable bg=new StateListDrawable();
        int[] colors={0xffcaddff,TEXT,base};
        for (int i=0;i<3;i++) bg.addState(STATES[i],shape(c,colors[i],radius));
        return bg;
    }
    static TextView text(Context c, CharSequence s, float sp, int color, boolean bold) {
        TextView t=new TextView(c);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setTypeface(Typeface.create(bold ? "sans-serif-medium" : "sans-serif",
                bold ? Typeface.BOLD : Typeface.NORMAL));
        t.setLetterSpacing(-0.015f);
        t.setIncludeFontPadding(false);
        t.setBreakStrategy(android.text.Layout.BREAK_STRATEGY_SIMPLE);
        return t;
    }
    static void styleButton(Button b, boolean primary) {
        Context c=b.getContext();
        b.setAllCaps(false);
        b.setSingleLine();
        b.setEllipsize(TextUtils.TruncateAt.END);
        b.setGravity(Gravity.CENTER);
        b.setTypeface(Typeface.create("sans-serif-medium",Typeface.BOLD));
        b.setTextSize(15);
        b.setMinWidth(0);
        b.setMinimumWidth(0);
        b.setMinHeight(dp(c,48));
        b.setMinimumHeight(dp(c,48));
        b.setPadding(dp(c,16),0,dp(c,16),0);
        b.setStateListAnimator(null);
        b.setBackgroundTintList(null);
        b.setBackground(surface(c,primary ? BLUE : BUTTON,30));
        b.setTextColor(ink(0xffffffff,DARK));
        b.setDefaultFocusHighlightEnabled(false);
        b.setFocusable(true);
        b.setOnFocusChangeListener((v,on) -> v.animate().scaleX(on ? 1.018f : 1f)
                .scaleY(on ? 1.025f : 1f).setDuration(on ? 145 : 120)
                .setInterpolator(new DecelerateInterpolator()).start());
    }
    static void styleField(EditText e) {
        Context c=e.getContext();
        GradientDrawable hi=shape(c,0xff202d45,15);
        hi.setStroke(dp(c,2),ACCENT);
        StateListDrawable states=new StateListDrawable();
        states.addState(STATES[1],hi);
        states.addState(STATES[2],shape(c,0xff10131a,15));
        e.setBackgroundTintList(null);
        e.setBackground(states);
        e.setSingleLine(true);
        e.setTextSize(16);
        e.setTextColor(TEXT);
        e.setHintTextColor(SUB);
        e.setMinimumHeight(dp(c,48));
        e.setPadding(dp(c,16),dp(c,9),dp(c,16),dp(c,9));
    }

    static final int MIC=0, WAVE=1, REMOTE=2, ENGINE=3, PC=4, MESSAGE=5, BACK=6, NEXT=7;
    /** Stroke icons use the same optical grid for the list and the detail headers. */
    static class Glyph extends View {
        final int kind;
        private final Paint pen = new Paint(Paint.ANTI_ALIAS_FLAG);
        Glyph(Context c,int kind) {
            super(c);
            this.kind=kind;
            setDuplicateParentStateEnabled(true);
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            pen.setStrokeCap(Paint.Cap.ROUND);
            pen.setStrokeJoin(Paint.Join.ROUND);
            pen.setStyle(Paint.Style.STROKE);
        }
        @Override protected void onDraw(Canvas c) {
            float unit=Math.min(getWidth(),getHeight())/24f;
            c.save();
            c.translate((getWidth()-unit*24)/2f,(getHeight()-unit*24)/2f);
            c.scale(unit,unit);
            boolean on=((View)getParent()).hasFocus() || ((View)getParent()).isPressed();
            pen.setStrokeWidth(1.85f);
            pen.setColor(kind==NEXT || kind==BACK ? (on ? DARK : kind==NEXT ? 0xff9ba8c0 : TEXT) : 0xffffffff);
            switch(kind) {
                case MIC:
                    c.drawRoundRect(9,2.5f,15,14,3,3,pen);
                    c.drawArc(5,4,19,18,0,180,false,pen);
                    c.drawLine(12,18,12,21.5f,pen);
                    break;
                case WAVE:
                    int[] h={2,6,9,4,2};
                    for(int i=0;i<5;i++) c.drawLine(4+i*4,12-h[i],4+i*4,12+h[i],pen);
                    break;
                case REMOTE:
                    c.drawRoundRect(6.5f,2,17.5f,22,5,5,pen);
                    c.drawCircle(12,8,2.2f,pen);
                    c.drawLine(10.5f,14,13.5f,14,pen);
                    c.drawPoint(12,17.5f,pen);
                    break;
                case ENGINE:
                    for(int i=0;i<2;i++) {
                        int y=8+i*8, x=8+i*8;
                        c.drawLine(3,y,x-2.5f,y,pen);
                        c.drawLine(x+2.5f,y,21,y,pen);
                        c.drawCircle(x,y,2.5f,pen);
                    }
                    break;
                case PC:
                    c.drawRoundRect(2.5f,4,21.5f,17,2,2,pen);
                    c.drawLine(12,17,12,20.5f,pen);
                    c.drawLine(8,20.5f,16,20.5f,pen);
                    break;
                case MESSAGE:
                    c.drawRoundRect(2.5f,4,21.5f,18,6,6,pen);
                    c.drawLine(9,18,6,21,pen);
                    for(int i=0;i<3;i++) c.drawPoint(8+i*4,11,pen);
                    break;
                case BACK: case NEXT:
                    if (kind==NEXT) c.scale(-1,1,12,12);
                    c.drawLine(15.5f,5,8.5f,12,pen);
                    c.drawLine(8.5f,12,15.5f,19,pen);
            }
            c.restore();
        }
    }
    static class Row extends LinearLayout {
        private final TextView title, hint;
        private static final int[] HIGHLIGHTS={0xff58c4ff,0xffb48cff,0xff39c9ac,0xff92a9c8,0xff6dadef,0xffab84fe};
        private static final int[] COLORS={0xff367bea,0xff8458dc,0xff168670,0xff52667f,0xff3865ca,0xff7449c6};
        Row(Context c,int icon,String name,String subtitle,Runnable action) {
            super(c);
            setOrientation(HORIZONTAL);
            setId(View.generateViewId());
            setGravity(Gravity.CENTER_VERTICAL);
            setMinimumHeight(dp(c,60));
            setPadding(dp(c,16),dp(c,6),dp(c,15),dp(c,6));
            setBackground(surface(c,0x00000000,18));
            setFocusable(true);
            setDefaultFocusHighlightEnabled(false);
            setOnClickListener(v -> action.run());
            Glyph g=new Glyph(c,icon);
            LinearLayout disk=new LinearLayout(c);
            disk.setGravity(Gravity.CENTER);
            GradientDrawable tile = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                    new int[]{HIGHLIGHTS[icon], COLORS[icon]});
            tile.setCornerRadius(dp(c,12));
            disk.setBackground(tile);
            disk.addView(g,new LayoutParams(dp(c,21),dp(c,21)));
            addView(disk,new LayoutParams(dp(c,34),dp(c,34)));
            LinearLayout words=new LinearLayout(c);
            words.setOrientation(VERTICAL);
            words.setDuplicateParentStateEnabled(true);
            words.setPadding(dp(c,14),0,dp(c,10),0);
            title=text(c,name,16.5f,TEXT,true);
            hint=text(c,subtitle,13,SUB,false);
            for(TextView v:new TextView[]{title,hint}) {
                v.setDuplicateParentStateEnabled(true);
                v.setSingleLine(true);
                v.setEllipsize(TextUtils.TruncateAt.END);
                v.setTextColor(ink(v==title?TEXT:SUB,v==title?DARK:0xff425774));
                words.addView(v);
            }
            hint.setPadding(0,dp(c,2),0,0);
            addView(words,new LayoutParams(0,-2,1));
            addView(new Glyph(c,NEXT),new LayoutParams(dp(c,18),dp(c,18)));
        }
        void note(String value) {
            if (!value.contentEquals(hint.getText())) hint.setText(value);
        }
        @Override public CharSequence getAccessibilityClassName() { return Button.class.getName(); }
    }

    /** Static artwork, deliberately independent of measured microphone levels. */
    static final class VoiceMark extends View {
        private final Paint pen=new Paint(Paint.ANTI_ALIAS_FLAG);
        private boolean on;
        VoiceMark(Context c) {
            super(c);
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            pen.setStrokeCap(Paint.Cap.ROUND);
        }
        void active(boolean value) {
            if (on!=value) { on=value; invalidate(); }
        }
        @Override protected void onDraw(Canvas c) {
            float scale=Math.min(getWidth()/310f,getHeight()/155f);
            c.save();
            c.translate(getWidth()/2f,getHeight()/2f);
            c.scale(scale,scale);
            pen.setStyle(Paint.Style.FILL);
            pen.setShader(new RadialGradient(0,0,78,on?0x963b77eb:0x443f5069,0x003667e9,Shader.TileMode.CLAMP));
            c.drawCircle(0,0,78,pen);
            pen.setShader(null);
            int[] amplitude={9,23,15,33,17,7,12,4};
            for(int side:new int[]{-1,1}) {
                pen.setStrokeWidth(4);
                for(int i=0;i<amplitude.length;i++) {
                    int x=side*(59+i*10);
                    int h=amplitude[i];
                    pen.setColor(on?(side==1?0xffa696ff:0xff6edafa):0xff64738a);
                    pen.setAlpha(230-i*22);
                    c.drawLine(x,-h,x,h,pen);
                }
            }
            pen.setAlpha(255);
            pen.setColor(0xffffffff);
            if (on) pen.setShader(new LinearGradient(-32,-40,34,42,
                    new int[]{0xff45cafa,0xff3e7eff,0xff9965ed}, null,Shader.TileMode.CLAMP));
            else pen.setColor(0xff40506b);
            c.drawCircle(0,0,44,pen);
            pen.setShader(null);
            pen.setColor(0xffffffff);
            pen.setStyle(Paint.Style.STROKE);
            pen.setStrokeWidth(4.3f);
            c.drawRoundRect(-8,-23,8,6,8,8,pen);
            c.drawArc(-17,-19,17,15,0,180,false,pen);
            c.drawLine(0,15,0,23,pen);
            c.restore();
        }
    }
}
