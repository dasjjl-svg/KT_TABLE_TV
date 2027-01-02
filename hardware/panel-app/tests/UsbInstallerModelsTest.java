package net.quber.afactorymode;

public final class UsbInstallerModelsTest {
    public static void main(String[] args) {
        for (String s : new String[]{"CT1105", "CT1105_SB", "CT1105_LW", "CT1105-SB", "CT1105-LW",
                                    "CT1105_BW", "CT1105-BW", "CT1105_BB", "CT1105-BB"}) {
            if (!UsbInstallerModels.supports(s) || !UsbInstallerModels.supportsBackup(s, true))
                throw new AssertionError(s);
            if (UsbInstallerModels.supportsBackup(s, false) != "CT1105_SB".equals(s))
                throw new AssertionError("non-USB policy changed");
        }
        for (String s : new String[]{null, "", "CT110", "CT11050", "CT1105-", "CT1105_", "CT1105BW",
                                    "CT1105 ", " CT1105", "ct1105", "1105", "CT1105_BC", "CT1100-LW",
                                    "CT1105-LW2", "CT1105_SB ", "ct1105_lw"}) {
            if (UsbInstallerModels.supports(s) || UsbInstallerModels.supportsBackup(s, true)
                    || UsbInstallerModels.supportsBackup(s, false)) throw new AssertionError(s);
        }
        System.out.println("USB installer models and non-USB policy passed");
    }
}
