package net.quber.afactorymode;

/**
 * Stock libhisysmanagerservice.so builds and the transaction number of setProperty(key, value) in each.
 *
 * The number moves between KT builds, and the wrong one runs another command: 38 is setProperty in
 * the CT1105-BW build but reloadMAC, which changes the MAC address, in the SB build. So the number
 * is taken only from a file whose size and SHA-256 both match. Add a build here after its command
 * table has been read; never accept one by model name or size.
 */
final class HiSysManagerBuilds {
    static final String LIBRARY = "/system/lib/libhisysmanagerservice.so";
    /** A larger file is not hashed at all. */
    static final long MAX_BYTES = 4L * 1024L * 1024L;

    static final class Build {
        final String name;
        final long bytes;
        final String sha256;
        final int setProperty;

        private Build(String name, long bytes, String sha256, int setProperty) {
            this.name = name;
            this.bytes = bytes;
            this.sha256 = sha256;
            this.setProperty = setProperty;
        }
    }

    static final Build SB = new Build("sb", 111864L,
            "f8af347fbc807748b185d9fa1ce74e3bd04ab0a85b4171594f1b2a45df9f263b", 42);
    /** Same code as SB: only two log strings and the two offsets that point to them differ. */
    static final Build CT1105_20200914 = new Build("ct1105_20200914", 111864L,
            "b4b359ab844d882f77ecd3af0af7bd1d19f4cbf8d69917c0a294a26858370ead", 42);
    static final Build BW_1_0_2160 = new Build("bw_1.0.2160", 103672L,
            "cc2ee2574b96f8903067734c82951329e3654f14dce734a669343ef25a358f6e", 38);

    private static final Build[] KNOWN = {SB, CT1105_20200914, BW_1_0_2160};

    /** A service library that is not in the table. What was measured is what the owner has to report. */
    static final class UnknownBuild extends Exception {
        final String measured;

        UnknownBuild(long bytes, String sha256) {
            super("service_build_unknown");
            measured = "service_library_bytes=" + bytes + "\nservice_library_sha256=" + sha256 + "\n";
        }
    }

    private HiSysManagerBuilds() {}

    /** The reviewed build, or null for every other file. */
    static Build find(long bytes, String sha256) {
        for (Build build : KNOWN) if (build.bytes == bytes && build.sha256.equals(sha256)) return build;
        return null;
    }
}
