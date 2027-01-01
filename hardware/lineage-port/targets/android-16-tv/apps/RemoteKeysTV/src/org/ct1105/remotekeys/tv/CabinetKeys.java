package org.ct1105.remotekeys.tv;

import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.media.AudioManager;
import android.os.Handler;
import android.util.Log;
import android.view.InputDevice;
import android.view.KeyEvent;

/** The three dedicated rear keys. VolumeKeys shares the physical device check. */
final class CabinetKeys {
    private static final String HOME = "org.ct1105.homepanel.tv";
    private static final String SETTINGS = "com.android.tv.settings";
    private static final int SCREEN = 241, MICROPHONE = 248, PAIR = 237;
    private static final String MIC_ERROR = "마이크 음소거 상태를 변경할 수 없습니다";
    private final RemoteKeysService service;
    private final Handler main;
    private final Runnable checkMute = this::reportMute;
    private boolean requestedMute;

    CabinetKeys(RemoteKeysService service, Handler main) {
        this.service = service;
        this.main = main;
    }

    void cancel() { main.removeCallbacks(checkMute); }

    private static boolean matches(KeyEvent event) {
        // Require both the board-specific key layout and the physical input device.
        switch (event.getScanCode()) {
            case SCREEN:
                if (event.getKeyCode() != KeyEvent.KEYCODE_F9) return false;
                break;
            case MICROPHONE:
                if (event.getKeyCode() != KeyEvent.KEYCODE_F10) return false;
                break;
            case PAIR:
                if (event.getKeyCode() != KeyEvent.KEYCODE_F11) return false;
                break;
            default: return false;
        }
        return isCabinetDevice(event, event.getDevice());
    }

    static boolean isCabinetDevice(KeyEvent event, InputDevice device) {
        return device != null && !device.isVirtual() && !device.isExternal()
                && device.getId() == event.getDeviceId() && device.getId() >= 0
                && device.getVendorId() == 1 && device.getProductId() == 0x1105
                && "ct1105-keys".equals(device.getName())
                && (event.getFlags() & (KeyEvent.FLAG_FALLBACK | KeyEvent.FLAG_VIRTUAL_HARD_KEY)) == 0;
    }

    boolean key(KeyEvent event) {
        if (!matches(event)) return false;
        // Consume the whole press. Never pass a carrier F-key through to an app.
        if (event.getAction() != KeyEvent.ACTION_DOWN || event.getRepeatCount() != 0
                || event.isCanceled() || !service.isUnlocked()) return true;
        service.prepareCabinetKey();
        cancel();
        int scan = event.getScanCode();
        try {
            if (scan == MICROPHONE) {
                AudioManager audio = service.getSystemService(AudioManager.class);
                if (audio == null) {
                    service.showStatus(MIC_ERROR);
                    return true;
                }
                requestedMute = !audio.isMicrophoneMute();
                audio.setMicrophoneMute(requestedMute);
                // A policy restriction or hardware switch may keep the mic muted.
                main.postDelayed(checkMute, 200);
                return true;
            }
            Intent intent;
            if (scan == SCREEN) {
                intent = new Intent(HOME + ".action.HDMI")
                        .setClassName(HOME, HOME + ".HomeSettingsActivity");
            } else {
                if (service.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)
                        != PackageManager.PERMISSION_GRANTED) {
                    service.showStatus("테이블 TV 리모컨 앱의 주변 기기 권한을 허용해 주세요");
                    return true;
                }
                intent = new Intent("com.google.android.intent.action.CONNECT_INPUT")
                        .setClassName(SETTINGS, SETTINGS + ".accessories.AddAccessoryActivity");
            }
            service.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                    | Intent.FLAG_ACTIVITY_CLEAR_TOP));
        } catch (RuntimeException unavailable) {
            Log.w("RemoteKeysTV", "Cabinet button unavailable", unavailable);
            service.showStatus(scan == MICROPHONE ? MIC_ERROR : scan == SCREEN
                    ? "화면 출력 설정을 열 수 없습니다" : "블루투스 연결 화면을 열 수 없습니다");
        }
        return true;
    }

    private void reportMute() {
        if (!service.isUnlocked()) return;
        try {
            AudioManager audio = service.getSystemService(AudioManager.class);
            if (audio != null && audio.isMicrophoneMute() == requestedMute) {
                service.showStatus(requestedMute ? "마이크 음소거" : "마이크 음소거 해제");
                return;
            }
        } catch (RuntimeException unavailable) {
            Log.w("RemoteKeysTV", "Microphone state unavailable", unavailable);
        }
        service.showStatus(MIC_ERROR);
    }
}
