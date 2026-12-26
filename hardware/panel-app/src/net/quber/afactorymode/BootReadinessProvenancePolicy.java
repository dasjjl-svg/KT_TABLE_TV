package net.quber.afactorymode;

final class BootReadinessProvenancePolicy {
    static final long MAX_UNIX_MS = 253402300799999L;
    static final long MAX_UPTIME_MS = 9007199254740991L;
    private BootReadinessProvenancePolicy() { }

    static void require(Object id, Object unixMs, Object uptimeMs, Object continuity) {
        if (!(id instanceof String) || !((String)id).matches("[0-9a-f]{32}")
                || !"unverified".equals(continuity)) throw new IllegalArgumentException("snapshot_provenance");
        integer(unixMs, MAX_UNIX_MS); integer(uptimeMs, MAX_UPTIME_MS);
    }

    private static void integer(Object value, long maximum) {
        if (!(value instanceof Integer) && !(value instanceof Long)) throw new IllegalArgumentException("snapshot_provenance_integer");
        long number = ((Number)value).longValue();
        if (number < 0 || number > maximum) throw new IllegalArgumentException("snapshot_provenance_range");
    }
}
