package org.ct1105.remotekeys.tv;

/** Timeline calculations for the foreground player's media session, in milliseconds. */
enum NetflixTransport {
    PLAY, PAUSE, TOGGLE, BACKWARD, FORWARD;

    static final long STEP_MS = 10_000L;
    static final long TOLERANCE_MS = 40L;
    private static final long MAX_CORRECTION_MS = 6_000L;

    NetflixTransport resolve(boolean playing) {
        if (this == TOGGLE) return playing ? PAUSE : PLAY;
        if ((this == PLAY && playing) || (this == PAUSE && !playing)) return null;
        return this;
    }

    static long positionAt(long position, long duration, boolean playing, float speed,
                           long updated, long now) {
        if (position < 0) return -1;
        // PlaybackState timestamps use elapsedRealtime. Paused sessions do not advance.
        if (playing && updated > 0 && now > updated && Float.isFinite(speed) && speed > 0) {
            position = Math.round(position + (now - updated) * (double) speed);
        }
        return duration > 0 ? Math.min(position, duration) : position;
    }

    long seekTarget(long position, long duration, boolean playing, float speed,
                    long updated, long now) {
        return stepFrom(positionAt(position, duration, playing, speed, updated, now), duration);
    }

    long stepFrom(long position, long duration) {
        if ((this != BACKWARD && this != FORWARD) || position < 0) return -1;
        long limit = duration > 0 ? duration : Long.MAX_VALUE;
        position = Math.min(position, limit);
        long target = this == BACKWARD ? Math.max(0, position - STEP_MS)
                : position + Math.min(STEP_MS, limit - position);
        return target == position ? -1 : target;
    }

    // Bounded observations of the local paused player. A keyframe at fractional
    // milliseconds is reported rounded down. Avoid inferring a hit at that
    // rounded-down millisecond itself. Never extrapolate outside a known span.
    static final class Landings {
        private final long[] frames = new long[12], ends = new long[12];
        private int count, index;

        void record(long request, long frame) {
            if (frame < 0 || request < frame || request - frame > STEP_MS) return;
            // A stream change or different rounding can invalidate old spans.
            for (int i = 0; i < count; i++) {
                if ((frames[i] < frame && frame <= ends[i])
                        || (frame < frames[i] && frames[i] <= request)) {
                    count = index = 0;
                    break;
                }
            }
            for (int i = 0; i < count; i++) {
                if (frames[i] == frame) {
                    ends[i] = Math.max(ends[i], request);
                    return;
                }
            }
            frames[index] = frame;
            ends[index] = request;
            index = (index + 1) % frames.length;
            count = Math.min(frames.length, count + 1);
        }

        long lookup(long request) {
            for (int i = 0; i < count; i++) {
                if (frames[i] < request && request <= ends[i]) return frames[i];
            }
            return -1;
        }

        long closerAbove(long goal, long gap) {
            long result = -1;
            for (int i = 0; i < count; i++) {
                long distance = frames[i] - goal;
                if (distance > 0 && distance < gap && ends[i] > frames[i]) {
                    gap = distance;
                    result = frames[i] + 1;
                }
            }
            return result;
        }
    }

    // One search per key. The session can return the same position for many
    // inputs. Only settled reports count as landings, never the requested time.
    static final class Refinement {
        private static final long PROBE_MS = 2500L;
        // In the CT1105 playing traces rebuffering small misses replayed the
        // same keyframe. This is a retry budget, not an accuracy threshold.
        private static final long PLAYING_REBUFFER_MS = 1500L;
        private final Landings observed;

        Refinement() { this(new Landings()); }
        Refinement(Landings observed) { this.observed = observed; }

        private long bestRequest = -1, bestError = Long.MAX_VALUE;
        private long previousRequest = -1, previousLanding = -1;
        private int probes;
        private boolean done;

        boolean finished() { return done; }

        private long finish(long request) {
            done = true;
            return request;
        }

        // Times are in the player's timeline. projected is the moving goal
        // at the predicted completion of the next seek. While paused it is goal.
        long next(long origin, long goal, long actual, long duration, long request,
                  long landing, long projected, boolean paused, boolean confirmed) {
            if (done || actual < 0 || origin < 0 || landing < 0) return -1;
            if (goal <= 0 || projected < goal || (duration > 0 && projected >= duration)
                    || Math.abs(goal - origin) != STEP_MS) return finish(-1);
            boolean wrongWay = goal > origin ? actual < origin : actual > origin;
            long error = goal - actual;
            long gap = Math.abs(error);
            // A long gap can leave us on the original frame. Require a
            // BUFFERING acknowledgement for this exact input before widening
            // the stale-report guard. Never search beyond one full step.
            if (wrongWay || gap > (confirmed ? STEP_MS : MAX_CORRECTION_MS)) {
                if (paused && confirmed && probes > 0 && bestRequest != request)
                    return finish(bestRequest);
                return -1;
            }
            if (paused && confirmed) observed.record(request, landing);
            long lag = projected - goal;
            if (gap <= TOLERANCE_MS || (!paused && (gap <= lag + TOLERANCE_MS
                    || (confirmed && gap <= PLAYING_REBUFFER_MS)))) {
                // A second buffer here can cost more than the measured drift.
                return finish(-1);
            }
            if (gap < bestError) {
                bestRequest = request;
                bestError = gap;
            }
            // Only a paused position can be restored from its old input.
            // A fresh playback has a moving clock and must not replay a segment.
            long restore = paused && gap > bestError && bestRequest != request ? bestRequest : -1;
            if (probes >= 2) return finish(restore);

            long limit = duration > 0 ? duration : Long.MAX_VALUE;
            long step = !paused && probes > 0 ? Math.min(gap, MAX_CORRECTION_MS)
                    : Math.min(gap, PROBE_MS);
            if (error > 0 ? step >= limit - projected : step >= projected) return finish(restore);
            long candidate = projected + (error > 0 ? step : -step);
            if (probes != 0) {
                if (!paused) {
                    // The moving clock can make a previously unreachable point
                    // useful, but never seek back over a just-played interval.
                    if (error <= 0 || gap <= PROBE_MS || candidate <= request
                            || (landing <= previousLanding + TOLERANCE_MS && !confirmed)) return finish(-1);
                } else if ((error > 0) != (request > previousRequest)) {
                    // Crossed the target. A distinct input between the two
                    // can uncover a closer landing before restoring the best.
                    if (Math.abs(request - previousRequest) < 2 * TOLERANCE_MS
                            || landing == previousLanding) return finish(restore);
                    candidate = previousRequest + (request - previousRequest) / 2;
                } else {
                    // Test the rest of the interval only if a closer position
                    // is still possible. Do not repeat an identical seek.
                    long span = Math.abs(request - goal);
                    if (span >= bestError || bestError >= (error > 0 ? limit-goal : goal))
                        return finish(restore);
                    candidate = goal + (error > 0 ? bestError : -bestError);
                }
            }
            if (paused && confirmed) {
                if (probes == 0 && error > 0) {
                    // The first request always targets exactly +/-10 s. If it
                    // misses, prefer a closer, previously reachable point.
                    long known = observed.closerAbove(goal, gap);
                    if (known >= 0) candidate = known;
                }
                long predicted = observed.lookup(candidate);
                if (predicted >= 0 && Math.abs(predicted - goal) >= bestError) {
                    // A midpoint above the upper keyframe just repeats it. A
                    // request immediately below it can reveal a nearer frame.
                    if (probes > 0 && landing > goal && landing - goal > TOLERANCE_MS) {
                        candidate = landing - 1;
                        predicted = observed.lookup(candidate);
                    }
                    if (predicted >= 0 && Math.abs(predicted - goal) >= bestError)
                        return finish(restore);
                }
            }
            if (candidate <= 0 || candidate >= limit || candidate == previousRequest
                    || candidate == request) return finish(restore);
            previousRequest = request;
            previousLanding = landing;
            probes++;
            return candidate;
        }
    }
}
