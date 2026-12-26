package net.quber.afactorymode;

public final class UartAttemptPolicyTest {
    private static void expect(UartAttemptPolicy.Action expected, boolean managed, int version,
                               boolean attempted, boolean cached, boolean delivered) {
        if (UartAttemptPolicy.next(managed, version, attempted, cached, delivered) != expected)
            throw new AssertionError("uart_attempt_state");
    }
    public static void main(String[] args) {
        expect(UartAttemptPolicy.Action.RUN_ONCE, true, 50, false, false, false);
        expect(UartAttemptPolicy.Action.REPORT_INTERRUPTED, true, 50, true, false, false);
        expect(UartAttemptPolicy.Action.REPORT, true, 50, true, true, false);
        expect(UartAttemptPolicy.Action.SKIP, true, 50, true, true, true);
        for (int i = 0; i < 20; i++)
            expect(UartAttemptPolicy.Action.REPORT, true, 50, true, true, false);
        for (int version : new int[]{0, 45, 47, 48, 49, 51, Integer.MAX_VALUE})
            expect(UartAttemptPolicy.Action.SKIP, true, version, false, false, false);
        expect(UartAttemptPolicy.Action.SKIP, false, 50, false, false, false);
        expect(UartAttemptPolicy.Action.REPORT, true, 50, false, true, false);
        expect(UartAttemptPolicy.Action.SKIP, true, 50, false, false, true);
        System.out.println("UartAttemptPolicyTest passed: one execution, interrupted recovery, report retries and version isolation");
    }
}
