package org.ct1105.remotekeys.tv;

import android.media.session.MediaController;
import android.media.session.MediaSession;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.accessibility.AccessibilityNodeInfo;

import java.util.ArrayList;
import java.util.List;
import java.util.Random;
import java.util.function.Supplier;
import java.util.function.BooleanSupplier;

import org.ct1105.remotekeys.tv.ShufflePolicy.Snapshot;
import static org.ct1105.remotekeys.tv.MusicControls.*;

/**
 * Metrolist sometimes accepts Shuffle on an artist with no songs section and
 * does nothing. Give the app first refusal. Only on an unchanged queue and
 * the same artist, use the app's release menus to build a temporary queue.
 */
final class ArtistShuffle implements Runnable {
    private enum Step { NATIVE, ARTIST, ROW, ALBUM, MENU, SKIP, QUEUE, RETURN, PLAYER, ENABLE, VERIFY }
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final RemoteKeysService service;
    private final Supplier<AccessibilityNodeInfo> activeWindow;
    private final BooleanSupplier foreground;
    private final Runnable refresh;
    private final Random random = new Random();
    private Step step;
    private int window, artist, alias, salt, index, added;
    private boolean fromSearch, scrolled;
    private long deadline;
    private Snapshot baseline;
    private List<Integer> releases;

    ArtistShuffle(RemoteKeysService service, Supplier<AccessibilityNodeInfo> activeWindow,
                  BooleanSupplier foreground, Runnable refresh) {
        this.refresh = refresh;
        this.foreground = foreground;
        this.service = service;
        this.activeWindow = activeWindow;
    }

    boolean running() {
        return step != null;
    }

    boolean start(AccessibilityNodeInfo choice, AccessibilityNodeInfo card) {
        if (!valid(choice) || choice.isCheckable() || !choice.isClickable() || !has(choice, SHUFFLE)) return false;
        AccessibilityNodeInfo source = card != null ? card : choice.getParent();
        if (card != null ? !artistCard(source) : !artistHeader(source)) return false;
        salt = random.nextInt();
        artist = title(source, salt);
        if (artist == 0) return false;
        alias = ShufflePolicy.unaliased(line(source, 0), salt);
        window = choice.getWindowId();
        fromSearch = card != null;
        scrolled = false;
        index = added = 0;
        baseline = snapshot();
        boolean accepted = choice.performAction(AccessibilityNodeInfo.ACTION_CLICK);
        service.musicProgress("아티스트 셔플 준비 중  ·  뒤로가기로 중단");
        next(Step.NATIVE, accepted ? 2400 : 200);
        return true;
    }

    void cancel() {
        handler.removeCallbacks(this);
        if (step != null) {
            Log.d("RemoteKeysTV", "Shuffle end " + step);
            service.musicHint(null);
            refresh.run();
        }
        step = null;
        baseline = null;
        releases = null;
        salt = alias = artist = 0;
    }

    private void finish(String message) {
        cancel();
        if (message != null) service.musicHint(message);
    }

    private void next(Step target, int delay) {
        step = target;
        deadline = SystemClock.uptimeMillis() + delay + (step == Step.QUEUE ? 10000 : 4000);
        Log.d("RemoteKeysTV", "Shuffle " + step);
        handler.postDelayed(this, delay);
    }

    private void waitForUi() {
        if (SystemClock.uptimeMillis() < deadline) {
            handler.postDelayed(this, 225);
        } else {
            Log.w("RemoteKeysTV", "Shuffle timeout " + step);
            finish(added == 0 ? "셔플할 곡을 불러오지 못했습니다" : "추가한 곡까지만 재생합니다");
        }
    }

    private Snapshot snapshot() {
        for (MediaController c : service.getSystemService(MediaSessionManager.class).getActiveSessions(null)) {
            if (!"com.metrolist.music".equals(c.getPackageName())) continue;
            PlaybackState state = c.getPlaybackState();
            if (state == null) continue;
            List<MediaSession.QueueItem> queue = c.getQueue();
            int order = 0;
            if (queue != null) for (MediaSession.QueueItem q : queue) {
                String id = q.getDescription().getMediaId();
                order = order * 31 + (id == null ? Long.hashCode(q.getQueueId()) : id.hashCode());
            }
            return new Snapshot(queue == null ? 0 : queue.size(), state.getActiveQueueItemId(),
                    state.getPosition(), state.getState() == PlaybackState.STATE_PLAYING,
                    state.getState() == PlaybackState.STATE_BUFFERING, order);
        }
        return new Snapshot(0, -1, -1, false, false, 0);
    }

    @Override public void run() {
        if (step == null) return;
        try {
            AccessibilityNodeInfo root = activeWindow.get();
            if (root == null) {
                if (foreground.getAsBoolean()) waitForUi();
                else cancel();
                return;
            }
            if (step != Step.MENU && step != Step.QUEUE && root.getWindowId() != window) {
                cancel();
                return;
            }
            if (step == Step.QUEUE) {
                Snapshot now = snapshot();
                if (!now.playing || now.buffering || now.count == 0
                        || (added == 0 ? !now.changedFrom(baseline) : now.count <= baseline.count)
                        || root.getWindowId() != window) {
                    waitForUi();
                    return;
                }
            }
            advance(new MusicControls(root));
        } catch (RuntimeException stale) {
            Log.w("RemoteKeysTV", "Shuffle view unavailable at " + step);
            cancel();
        }
    }

    private void advance(MusicControls ui) {
        if (step == Step.NATIVE || step == Step.ARTIST || (step == Step.ROW && added == 0)) {
            Snapshot now = snapshot();
            if (now.changedFrom(baseline)) {
                finish(null);
                return;
            }
        }
        switch (step) {
            case NATIVE:
                if (fromSearch) {
                    for (AccessibilityNodeInfo n : ui.nodes) {
                        if (artistCard(n) && title(n, salt) == artist && click(n)) {
                            service.musicProgress("발매 앨범 확인 중  ·  뒤로가기로 중단");
                            next(Step.ARTIST, 470);
                            return;
                        }
                    }
                    finish("아티스트 셔플을 시작하지 못했습니다");
                    return;
                }
                // Fall through when the button was on the artist page.
            case ARTIST:
                AccessibilityNodeInfo shuffle = ui.button(SHUFFLE);
                AccessibilityNodeInfo header = shuffle == null ? null : shuffle.getParent();
                if (artistHeader(header) && title(header, salt) == artist) {
                    if (ui.releaseHeading() != null) {
                        step = Step.ROW;
                        selectRelease(ui);
                        return;
                    }
                    if (!scrolled && scroll(header)) return;
                }
                break;
            case ROW:
                selectRelease(ui);
                return;
            case ALBUM:
                if (click(ui.albumActions(releases.get(index), salt))) {
                    next(Step.MENU, 315);
                    return;
                }
                break;
            case MENU:
                AccessibilityNodeInfo add = ui.button(ADD);
                AccessibilityNodeInfo first = ui.button(SHUFFLE);
                if (add != null && first != null && valid(add.getParent())
                        && add.getParent().equals(first.getParent())
                        && title(add.getParent(), salt) == releases.get(index)) {
                    // An artist shelf can include soundtracks and multi-artist compilations.
                    // The shelf popup only supplies a year. The album page supplies credits.
                    int credit = ShufflePolicy.token(line(add.getParent(), 1), salt);
                    if (credit == 0 || (credit != artist && credit != alias)) {
                        if (foreground.getAsBoolean() && add.refresh() && has(add, ADD)
                                && service.performGlobalAction(RemoteKeysService.GLOBAL_ACTION_BACK)) {
                            next(Step.SKIP, 360);
                            return;
                        }
                        cancel();
                        return;
                    }
                    Snapshot current = snapshot();
                    if (added == 0 && current.changedFrom(baseline)) {
                        Log.d("RemoteKeysTV", "Playback already changed");
                        cancel();
                        return;
                    }
                    baseline = current;
                    if (click(added == 0 ? first : add)) {
                        next(Step.QUEUE, 350);
                        return;
                    }
                }
                break;
            case SKIP:
            case QUEUE:
                if (ui.albumActions(releases.get(index), salt) == null) break;
                if (click(ui.button("Back", "뒤로", "뒤로가기"))) {
                    if (step == Step.QUEUE) added++;
                    next(Step.RETURN, 410);
                    return;
                }
                break;
            case RETURN:
                if (ui.releaseHeading() == null) break;
                index++;
                if (index < releases.size()) {
                    service.musicProgress("앨범 확인  " + index + " / " + releases.size() + "  ·  뒤로가기로 중단");
                    step = Step.ROW;
                    deadline = SystemClock.uptimeMillis() + 3200;
                    selectRelease(ui);
                    return;
                }
                if (added == 0) {
                    finish("이 가수의 단독 앨범을 확인하지 못했습니다");
                    return;
                }
                if (added == 1) {
                    finish("앨범 셔플을 시작했습니다");
                    return;
                }
                if (click(ui.miniPlayer())) {
                    service.musicProgress("전체 재생 순서를 섞고 있습니다");
                    next(Step.PLAYER, 520);
                    return;
                }
                finish("곡을 추가했습니다. 재생 화면에서 셔플을 다시 켜 주세요");
                return;
            case PLAYER:
            case ENABLE:
            case VERIFY:
                AccessibilityNodeInfo toggle = ui.button(SHUFFLE);
                if (toggle == null || !toggle.isCheckable() || ui.button("대기열", "Queue") == null) break;
                // Added albums are appended in order even when shuffle was already on.
                if (step == Step.VERIFY) {
                    if (!toggle.isChecked()) break;
                    Snapshot result = snapshot();
                    if (!result.playing) break;
                    finish("셔플 재생  ·  " + result.count + "곡");
                    return;
                }
                if (step == Step.ENABLE && toggle.isChecked()) break;
                boolean wasOn = toggle.isChecked();
                if (click(toggle)) {
                    next(wasOn ? Step.ENABLE : Step.VERIFY, 240);
                    return;
                }
                break;
        }
        waitForUi();
    }

    private boolean scroll(AccessibilityNodeInfo body) {
        scrolled = true;
        if (!body.performAction(AccessibilityNodeInfo.ACTION_SCROLL_FORWARD)) return false;
        next(Step.ROW, 650);
        return true;
    }

    private void selectRelease(MusicControls ui) {
        AccessibilityNodeInfo heading = ui.releaseHeading();
        List<AccessibilityNodeInfo> visible = ui.releases(heading);
        if (releases == null) {
            List<Integer> ids = new ArrayList<>();
            for (AccessibilityNodeInfo release : visible) ids.add(title(release, salt));
            List<Integer> candidates = ShufflePolicy.choose(ids, random);
            if (candidates.isEmpty()) {
                if (!scrolled && heading != null && scroll(heading.getParent())) return;
                waitForUi();
                return;
            }
            releases = candidates;
            service.musicProgress("앨범 확인  0 / " + releases.size() + "  ·  뒤로가기로 중단");
        }
        for (AccessibilityNodeInfo n : visible) {
            if (title(n, salt) == releases.get(index)
                    && click(n)) {
                next(Step.ALBUM, 420);
                return;
            }
        }
        waitForUi();
    }

    private static boolean click(AccessibilityNodeInfo n) {
        return valid(n) && n.isClickable() && n.performAction(AccessibilityNodeInfo.ACTION_CLICK);
    }
}
