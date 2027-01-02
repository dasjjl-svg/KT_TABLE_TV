package net.quber.afactorymode;

/** Only stock USB backup and installation use this model list. */
final class UsbInstallerModels {
    /**
     * Names the KT software reports. A name only lets the checks start; what is written is decided by
     * BoardProfiles. native/spi_identity.c has the same list and build.py compares the two.
     */
    private static final String[] NAMES = {
        "CT1105", "CT1105_SB", "CT1105-SB", "CT1105_LW", "CT1105-LW",
        "CT1105_BW", "CT1105-BW", "CT1105_BB", "CT1105-BB"
    };

    private UsbInstallerModels() {}

    static boolean supportsBackup(String model, boolean usbInstaller) {
        return usbInstaller ? supports(model) : "CT1105_SB".equals(model);
    }

    static boolean supports(String model) {
        // Earlier KT software reports just the family name. Match whole values only.
        for (String name : NAMES) if (name.equals(model)) return true;
        return false;
    }
}
