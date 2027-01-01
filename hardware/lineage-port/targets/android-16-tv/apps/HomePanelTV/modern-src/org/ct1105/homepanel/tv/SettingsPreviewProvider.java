package org.ct1105.homepanel.tv;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.Looper;
import java.util.ArrayList;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** Snapshot of the options displayed by the Settings preview. No setter or raw preferences. */
public final class SettingsPreviewProvider extends ContentProvider {
    private CompletableFuture<HdmiClient.State> pendingHdmi;

    @Override public boolean onCreate() { return true; }

    @Override public Bundle call(String method, String action, Bundle extras) {
        // ContentProvider.call has no inherent read/write semantics. Check the caller here too.
        getContext().enforceCallingPermission("android.permission.WRITE_SECURE_SETTINGS",
                "TV Settings permission required");
        if (!"preview".equals(method) || action == null) return Bundle.EMPTY;
        HomePanelApp app = (HomePanelApp) getContext().getApplicationContext();
        if (app == null) return Bundle.EMPTY;
        switch (action) {
            case "WALLPAPER":
                ArrayList<String> backgrounds = new ArrayList<>();
                HomeWallpaper.Style active = HomeWallpaper.selected(app);
                for (HomeWallpaper.Style style : HomeWallpaper.Style.values()) {
                    if (style != HomeWallpaper.Style.PHOTO || HomeWallpaper.hasPhoto(app))
                        backgrounds.add(style.label);
                }
                backgrounds.add("사진 앱에서 선택");
                return modes(backgrounds, backgrounds.indexOf(active.label), "확인을 눌러 홈 배경을 미리 보세요.");
            case "PICTURE_MODE":
            case "EYE_CARE":
                if (app.pqTuner() == null) return Bundle.EMPTY;
                PqTuner.Result pq = app.pqTuner().previewSnapshot();
                boolean picture = "PICTURE_MODE".equals(action);
                ArrayList<String> options = new ArrayList<>();
                if (picture) {
                    for (PqTuner.Preset p : PqTuner.Preset.values()) options.add(p.label);
                } else {
                    for (PqTuner.EyeCare e : PqTuner.EyeCare.values()) options.add(e.label);
                }
                String detail = pq.warning;
                if (!picture && detail == null) detail = "사용 중  ·  " + pq.eyeCare.label;
                return modes(options, picture ? pq.preset.ordinal() : pq.eyeCare.ordinal(), detail);
            case "SOUND_MODE":
                if (app.soundTuner() == null) return Bundle.EMPTY;
                SoundTuner.Result sound = app.soundTuner().previewSnapshot();
                ArrayList<String> soundOptions = new ArrayList<>();
                for (SoundTuner.Mode mode : SoundTuner.Mode.values()) soundOptions.add(mode.label);
                return modes(soundOptions, sound.mode.ordinal(), sound.warning);
            case "HDMI":
                return hdmi(readHdmi());
            case "IR_REMOTE":
                return result(-1, "확인을 눌러 가전·TV 적외선 리모컨을 여세요.",
                        "삼성 공기청정기 · 풍량 올림 (AX85)",
                        "TV 전원 · 볼륨 · 외부입력 제어",
                        "3회 반복(순정) · 연속 유지 · 반송파 설정");
            default:
                return Bundle.EMPTY;
        }
    }

    private static Bundle modes(ArrayList<String> options, int selected, String detail) {
        return result(selected, detail == null ? "" : detail, options.toArray(new String[0]));
    }

    private static Bundle result(int selected, String detail, String... labels) {
        Bundle out = new Bundle();
        out.putStringArray("labels", labels);
        out.putInt("selected", selected);
        out.putString("detail", detail);
        return out;
    }

    // Share a slow read between callers so scrolling never queues commands ahead of the editor.
    private synchronized CompletableFuture<HdmiClient.State> hdmiRequest() {
        if (pendingHdmi == null || pendingHdmi.isDone()) {
            pendingHdmi = new CompletableFuture<>();
            HdmiClient.request('?', 0, pendingHdmi::complete);
        }
        return pendingHdmi;
    }

    private HdmiClient.State readHdmi() {
        // HdmiClient delivers results on the home process's main looper.
        if (Looper.myLooper() == Looper.getMainLooper()) return null;
        try {
            return hdmiRequest().get(400, TimeUnit.MILLISECONDS);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        } catch (ExecutionException | TimeoutException unavailable) {
            // Keep the preview responsive even when the HDMI helper is offline.
        }
        return null;
    }

    private static Bundle hdmi(HdmiClient.State state) {
        if (state == null) return result(-1, "HDMI 상태를 확인할 수 없습니다.", "다시 확인", "닫기");
        if (state.trial != 0) return result(-1, HdmiSettings.mode(state.vic),
                "이 화면 유지", "내장 LCD로 복귀");
        if (state.vic == 0) {
            if (state.reason == -5) return result(-1, "화면 출력 확인 필요",
                    "내장 LCD로 복귀", "외부 TV로 전환   ·   자동", "닫기");
            return result(-1, "사용 중  ·  내장 LCD", "외부 TV로 전환   ·   자동", "닫기");
        }
        String detail = "외부 TV   ·   " + HdmiSettings.mode(state.vic);
        String resolution = "해상도   ·   " + (state.automatic ? "자동" : "직접 선택");
        if (!state.cec) return result(-1, detail, resolution, "내장 LCD로 전환", "닫기");
        return result(-1, detail, resolution, "내장 LCD로 전환",
                "HDMI-CEC 전원 동기화   ·   " + (state.sync ? "켜짐" : "꺼짐"),
                "TV 켜고 이 입력 선택", "이 입력 선택", "TV 대기 모드", "닫기");
    }

    @Override public String getType(Uri uri) { return null; }
    @Override public Cursor query(Uri uri, String[] projection, String selection,
            String[] selectionArgs, String sortOrder) { return null; }
    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException();
    }
    @Override public int delete(Uri uri, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException();
    }
}
