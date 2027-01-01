package net.quber.afactorymode;

/** Only stock USB backup and installation use this model list. */
final class UsbInstallerModels {
    private UsbInstallerModels() {}

    static boolean supportsBackup(String model, boolean usbInstaller) {
        return usbInstaller ? supports(model) : "CT1105_SB".equals(model);
    }

    static boolean supports(String model) {
        // Earlier KT software reports just the family name. Match whole values only.
        return "CT1105".equals(model)
                || "CT1105_SB".equals(model) || "CT1105-SB".equals(model)
                || "CT1105_LW".equals(model) || "CT1105-LW".equals(model);
    }
}
