package org.ct1105.remotekeys.tv;

import static org.ct1105.remotekeys.tv.NetflixTransport.*;

public final class NetflixTransportTest {
    public static void main(String[] args) {
        assert TOGGLE.resolve(true) == PAUSE;
        assert TOGGLE.resolve(false) == PLAY;
        assert PLAY.resolve(true) == null;
        assert PAUSE.resolve(false) == null;
        assert PLAY.resolve(false) == PLAY && PAUSE.resolve(true) == PAUSE;
        assert BACKWARD.resolve(false) == BACKWARD && FORWARD.resolve(true) == FORWARD;
        assert PLAY.seekTarget(1, 2, false, 1f, 0, 1) == -1;
        assert BACKWARD.seekTarget(-1, 60_000, true, 1f, 10, 50) == -1;
        assert BACKWARD.seekTarget(15_000, 60_000, true, 1.5f, 1000, 3000) == 8000;
        assert BACKWARD.seekTarget(15_000, 60_000, false, 1f, 1000, 3000) == 5000;
        assert BACKWARD.seekTarget(5000, 60_000, true, 1f, 1000, 3000) == 0;
        assert FORWARD.seekTarget(55_000, 60_000, true, 1f, 1000, 3000) == 60_000;
        assert FORWARD.seekTarget(60_000, 60_000, false, 0f, 1, 100) == -1;
        assert BACKWARD.seekTarget(0, 60_000, false, 0f, 1, 100) == -1;
        assert FORWARD.seekTarget(1000, -1, true, 1f, 0, 1000) == 11_000;
        assert FORWARD.seekTarget(1000, 0, true, 1f, 2000, 1000) == 11_000;
        assert FORWARD.seekTarget(1000, 0, true, Float.NaN, 1, 1000) == 11_000;
        assert FORWARD.seekTarget(Long.MAX_VALUE - 1, 0, false, 1f, 0, 0) == Long.MAX_VALUE;
        assert BACKWARD.seekTarget(50_000, 60_000, true, 1f, 1, Long.MAX_VALUE) == 50_000;
        assert positionAt(-1, 60000, true, 1f, 1000, 4000) == -1;
        assert positionAt(40000, 60000, false, 1f, 1000, 4000) == 40000;
        assert paused(40000, 50000, 50000, 60000) == -1;
        assert paused(40000, 50000, 49960, 60000) == -1;
        assert paused(40000, 50000, 49800, 60000) == 50200;
        assert paused(40000, 50000, 51000, 60000) == 49000;
        assert paused(40000, 30000, 27500, 60000) == 32500;
        assert paused(40000, 50000, 40000, 60000) == -1;
        assert paused(40000, 50000, 43999, 60000) == -1;
        assert paused(40000, 50000, -1, 60000) == -1;
        assert paused(5000, 0, 1300, 60000) == -1;
        assert paused(55000, 60000, 57000, 60000) == -1;
        assert paused(49000, 59000, 57000, 60000) == -1;
        assert paused(11000, 1000, 3000, 60000) == -1;
        assert paused(Long.MAX_VALUE-10100, Long.MAX_VALUE-100, Long.MAX_VALUE-400, 0) == -1;

        // Same landing twice with no better remaining interval.
        Refinement flat = new Refinement();
        assert flat.next(123206,133206,132632,0,133206,132632,133206,true,false)==133780;
        assert flat.next(123206,133206,132632,0,133780,132632,133206,true,false)==-1;
        assert flat.finished();
        // The second landing crosses the target. Test the midpoint, then restore
        // the best request if it still misses. No more probes after restoration.
        Refinement cross = new Refinement();
        assert cross.next(30000,40000,38000,0,40000,38000,40000,true,false)==42000;
        assert cross.next(30000,40000,40800,0,42000,40800,40000,true,false)==41000;
        assert cross.next(30000,40000,38000,0,41000,38000,40000,true,false)==42000;
        assert cross.next(30000,40000,40800,0,42000,40800,40000,true,false)==-1;
        assert cross.finished();
        // Additional correction on wide plateaus is bounded by the best error.
        Refinement wide = new Refinement();
        assert wide.next(70000,60000,55000,0,60000,55000,60000,true,false)==62500;
        assert wide.next(70000,60000,55000,0,62500,55000,60000,true,false)==65000;
        assert wide.next(70000,60000,60000,0,65000,60000,60000,true,false)==-1;
        assert wide.finished();
        // Do not replay a settled segment if a second buffer costs more than its drift.
        assert new Refinement().next(30000,40000,39700,0,40000,39600,40320,false,false)==-1;
        // TV: 288.042 was acknowledged but landed only 1.195 s ahead.
        Refinement confirmed = new Refinement();
        assert confirmed.next(278042,288042,279237,0,288042,279237,288042,true,false)==-1;
        assert confirmed.next(278042,288042,279237,0,288042,279237,288042,true,true)==290542;
        assert confirmed.next(278042,288042,279237,0,290542,279237,288042,true,true)==296847;
        assert confirmed.next(278042,288042,279237,0,296847,279237,288042,true,true)==-1;
        assert confirmed.finished();
        // A confirmed short miss must not spend another buffer on the same frame.
        Refinement playing = new Refinement();
        assert playing.next(40000,50000,48639,0,49639,48639,50300,false,true)==-1;
        assert playing.finished();
        Landings frames = new Landings();
        frames.record(489597,487778);
        frames.record(491416,487778);
        assert frames.lookup(487778)==-1 && frames.lookup(487779)==487778;
        assert frames.lookup(491416)==487778 && frames.lookup(491417)==-1;
        Refinement same = new Refinement(frames);
        assert same.next(479597,489597,487778,0,489597,487778,489597,true,true)==-1;
        assert same.finished();
        Refinement near = new Refinement(frames);
        assert near.next(476893,486893,484567,0,486893,484567,486893,true,true)==487779;
        assert near.next(476893,486893,487778,0,487779,487778,486893,true,true)==487336;
        // A discontinuity invalidates conflicting intervals.
        frames.record(489399,489001);
        assert frames.lookup(491416)==-1;
        assert frames.lookup(489399)==489001;
        Refinement bad = new Refinement();
        assert bad.next(30000,40000,38000,0,40000,38000,40000,true,true)==42000;
        assert bad.next(30000,40000,28000,0,42000,28000,40000,true,true)==40000;
        assert bad.finished();
        System.out.println("Netflix transport and bounded seek tests passed");
    }

    static long paused(long origin, long goal, long actual, long duration) {
        return new Refinement().next(origin,goal,actual,duration,goal,actual,goal,true,false);
    }
}
