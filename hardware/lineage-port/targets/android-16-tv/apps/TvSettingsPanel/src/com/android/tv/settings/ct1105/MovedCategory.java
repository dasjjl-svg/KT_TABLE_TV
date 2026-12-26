package com.android.tv.settings.ct1105;

import android.content.Context;
import android.util.AttributeSet;
import androidx.preference.PreferenceCategory;

/** Keep AccessibilityFragment's required preference keys in its tree, off screen. */
public final class MovedCategory extends PreferenceCategory {
    public MovedCategory(Context context, AttributeSet attrs) {
        super(context, attrs);
        setVisible(false);
    }
}
