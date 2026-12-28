package org.ct1105.remotekeys.tv;

import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.media.VolumeShaper;

import java.lang.reflect.Method;
import java.util.LinkedHashMap;
import java.util.Map;

/** A short, renewable gain envelope for one app's live media. No stream volume writes. */
final class LiveAudio {
    private static final int SHAPE_ID = 0x43541105;
    private final Map<Integer,Object> players = new LinkedHashMap<>();
    private final Method client, state, id, proxy, apply;
    private final VolumeShaper.Configuration mute, handle;
    private final VolumeShaper.Operation remove, renew;

    // The standalone build uses the public SDK. These platform calls are provided
    // by this ROM's framework.jar for the signed service, with MODIFY_AUDIO_ROUTING.
    LiveAudio() throws ReflectiveOperationException {
        Class<?> config = AudioPlaybackConfiguration.class;
        client = config.getMethod("getClientUid");
        state = config.getMethod("getPlayerState");
        id = config.getMethod("getPlayerInterfaceId");
        proxy = config.getMethod("getPlayerProxy");
        apply = proxy.getReturnType().getMethod("applyVolumeShaper",
                VolumeShaper.Configuration.class, VolumeShaper.Operation.class);
        VolumeShaper.Configuration.Builder shape = new VolumeShaper.Configuration.Builder()
                .setCurve(new float[]{0, .95f, 1}, new float[]{0, 0, 1})
                .setInterpolatorType(VolumeShaper.Configuration.INTERPOLATOR_TYPE_LINEAR)
                .setDuration(3200);
        shape.getClass().getMethod("setId", int.class).invoke(shape, SHAPE_ID);
        shape.getClass().getMethod("setOptionFlags", int.class).invoke(shape, 2); // CLOCK_TIME
        mute = shape.build();
        handle = VolumeShaper.Configuration.class.getConstructor(int.class).newInstance(SHAPE_ID);
        Class<?> b = Class.forName("android.media.VolumeShaper$Operation$Builder");
        Object end = b.getConstructor().newInstance();
        b.getMethod("terminate").invoke(end);
        remove = (VolumeShaper.Operation)b.getMethod("build").invoke(end);
        Object next = b.getConstructor().newInstance();
        b.getMethod("replace", int.class, boolean.class).invoke(next, SHAPE_ID, false);
        renew = (VolumeShaper.Operation)b.getMethod("build").invoke(next);
    }

    boolean sync(AudioManager manager, int uid, boolean quiet) throws ReflectiveOperationException {
        if (uid < 10000) return false;
        Map<Integer,Object> active = new LinkedHashMap<>();
        for (AudioPlaybackConfiguration track : manager.getActivePlaybackConfigurations()) {
            if ((Integer)client.invoke(track) != uid || (Integer)state.invoke(track) != 2
                    || track.getAudioAttributes().getUsage() != AudioAttributes.USAGE_MEDIA) continue;
            Object p = proxy.invoke(track);
            if (p == null) return false;
            active.put((Integer)id.invoke(track), p);
        }
        if (quiet) {
            for (Map.Entry<Integer,Object> entry : active.entrySet()) {
                Object old = players.put(entry.getKey(), entry.getValue());
                apply.invoke(entry.getValue(), mute, old == null ? VolumeShaper.Operation.PLAY : renew);
            }
            for (Integer key : new java.util.ArrayList<>(players.keySet()))
                if (!active.containsKey(key)) restore(players.remove(key));
        }
        return !active.isEmpty();
    }

    private void restore(Object p) {
        try { apply.invoke(p, handle, remove); }
        catch (ReflectiveOperationException | RuntimeException closed) {
            // If the player is gone, or the service dies, gain returns to normal by itself.
        }
    }

    void release() {
        for (Object p : players.values()) restore(p);
        players.clear();
    }
}
