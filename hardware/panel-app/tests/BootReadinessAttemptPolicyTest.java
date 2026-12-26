package net.quber.afactorymode;

public final class BootReadinessAttemptPolicyTest {
    private static int checks;
    private static void check(BootReadinessAttemptPolicy.Action expected, boolean managed, int version,
                              boolean attempted, boolean cached, boolean delivered, int deliveries,
                              BootReadinessAttemptPolicy.Phase phase) {
        checks++;
        if (BootReadinessAttemptPolicy.next(managed, version, attempted, cached, delivered, deliveries, phase) != expected)
            throw new AssertionError("snapshot attempt policy " + checks);
    }
    public static void main(String[] args) {
        BootReadinessAttemptPolicy.Phase before = BootReadinessAttemptPolicy.Phase.BEFORE_ROOT;
        BootReadinessAttemptPolicy.Phase after = BootReadinessAttemptPolicy.Phase.AFTER_ROOT;
        for (BootReadinessAttemptPolicy.Phase phase : BootReadinessAttemptPolicy.Phase.values()) {
            for (int version : new int[] {0, 53, 54, 56})
                check(BootReadinessAttemptPolicy.Action.SKIP, true, version, false, false, false, 0, phase);
            check(BootReadinessAttemptPolicy.Action.SKIP, false, 55, false, false, false, 0, phase);
            for (int count : new int[] {-1, 3, Integer.MAX_VALUE})
                check(BootReadinessAttemptPolicy.Action.SKIP, true, 55, true, true, false, count, phase);
            check(BootReadinessAttemptPolicy.Action.SKIP, true, 55, true, true, true, 1, phase);
            check(BootReadinessAttemptPolicy.Action.SKIP, true, 55, false, true, false, 0, phase);
        }
        check(BootReadinessAttemptPolicy.Action.SKIP, true, 55, false, false, false, 0, before);
        check(BootReadinessAttemptPolicy.Action.COLLECT, true, 55, false, false, false, 0, after);
        check(BootReadinessAttemptPolicy.Action.INTERRUPTED, true, 55, true, false, false, 0, before);
        check(BootReadinessAttemptPolicy.Action.SKIP, true, 55, true, false, false, 0, after);
        for (int count = 0; count < 3; count++) {
            check(BootReadinessAttemptPolicy.Action.SEND_CACHED, true, 55, true, true, false, count, before);
            check(BootReadinessAttemptPolicy.Action.SKIP, true, 55, true, true, false, count, after);
        }
        check(BootReadinessAttemptPolicy.Action.SKIP, true, 55, false, false, false, 0, null);
        System.out.println("Boot readiness attempt policy checks=" + checks);
    }
}
