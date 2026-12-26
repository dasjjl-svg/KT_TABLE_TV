package net.quber.afactorymode;

public final class FactoryOverlayAttemptPolicyTest {
    private static void expect(FactoryOverlayAttemptPolicy.Action expected, boolean managed, int version,
                               boolean attempted, boolean cached, boolean delivered) {
        if (FactoryOverlayAttemptPolicy.next(managed, version, attempted, cached, delivered) != expected)
            throw new AssertionError("overlay_attempt_state");
    }
    public static void main(String[] args) {
        expect(FactoryOverlayAttemptPolicy.Action.RUN_ONCE, true, 52, false, false, false);
        expect(FactoryOverlayAttemptPolicy.Action.REPORT_INTERRUPTED, true, 52, true, false, false);
        expect(FactoryOverlayAttemptPolicy.Action.REPORT, true, 52, true, true, false);
        expect(FactoryOverlayAttemptPolicy.Action.SKIP, true, 52, true, true, true);
        for (int i = 0; i < 20; i++)
            expect(FactoryOverlayAttemptPolicy.Action.REPORT, true, 52, true, true, false);
        for (int version : new int[]{0, 45, 49, 50, 51, Integer.MAX_VALUE})
            expect(FactoryOverlayAttemptPolicy.Action.SKIP, true, version, false, false, false);
        expect(FactoryOverlayAttemptPolicy.Action.SKIP, false, 52, false, false, false);
        expect(FactoryOverlayAttemptPolicy.Action.REPORT, true, 52, false, true, false);
        expect(FactoryOverlayAttemptPolicy.Action.SKIP, true, 52, false, false, true);
        System.out.println("FactoryOverlayAttemptPolicyTest passed: single attempt, interrupted recovery, report retries and version isolation");
    }
}
