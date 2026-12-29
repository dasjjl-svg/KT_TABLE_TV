package com.android.tv.settings.ct1105;

import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.util.AttributeSet;
import android.widget.Toast;
import androidx.preference.Preference;

/** TvSettings uses the fragment for focus and the explicit HomePanel intent for activation. */
public final class PanelPreviewPreference extends Preference {
    public PanelPreviewPreference(Context context, AttributeSet attrs) {
        super(context, attrs);
        // Without a click listener AndroidX consumes the intent as fragment navigation.
        // Retaining the XML intent also enables TvSettings' right-arrow -> click path.
        setOnPreferenceClickListener(row -> {
            Intent intent = row.getIntent();
            if (intent == null) return false;
            try {
                context.startActivity(intent);
            } catch (ActivityNotFoundException | SecurityException unavailable) {
                Toast.makeText(context, "홈패널 설정을 열 수 없습니다.", Toast.LENGTH_SHORT).show();
            }
            return true;
        });
    }
}
