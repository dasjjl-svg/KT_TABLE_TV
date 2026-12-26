package net.quber.afactorymode;

public final class BootReadinessProvenancePolicyTest {
    private static int checks;
    private static final String ID = "0123456789abcdef0123456789abcdef";
    private static void accept(Object id, Object wall, Object uptime, Object continuity) {
        BootReadinessProvenancePolicy.require(id, wall, uptime, continuity); checks++;
    }
    private static void reject(Object id, Object wall, Object uptime, Object continuity) {
        checks++;
        try { BootReadinessProvenancePolicy.require(id, wall, uptime, continuity); }
        catch (IllegalArgumentException expected) { return; }
        throw new AssertionError("accepted invalid provenance " + checks);
    }
    public static void main(String[] args) {
        accept(ID, 0, 0, "unverified");
        accept(ID, 1794576572000L, 50000L, "unverified");
        accept(ID, BootReadinessProvenancePolicy.MAX_UNIX_MS, BootReadinessProvenancePolicy.MAX_UPTIME_MS, "unverified");
        for (Object id : new Object[] {null, true, 1, "", ID.toUpperCase(java.util.Locale.US), ID + "0", "0123-secret"})
            reject(id, 0, 0, "unverified");
        for (Object n : new Object[] {null, true, "0", 0.0, -1, -1L}) {
            reject(ID, n, 0, "unverified"); reject(ID, 0, n, "unverified");
        }
        reject(ID, BootReadinessProvenancePolicy.MAX_UNIX_MS + 1, 0, "unverified");
        reject(ID, 0, BootReadinessProvenancePolicy.MAX_UPTIME_MS + 1, "unverified");
        for (Object state : new Object[] {null, true, "same_boot", "verified", ""}) reject(ID, 0, 0, state);
        System.out.println("Boot readiness provenance checks=" + checks);
    }
}
