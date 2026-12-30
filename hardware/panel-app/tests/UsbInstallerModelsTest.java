package net.quber.afactorymode;

public final class UsbInstallerModelsTest {
    public static void main(String[] args) {
        for (String s : new String[]{"CT1105_SB","CT1105_LW","CT1105-SB","CT1105-LW"})
            if (!UsbInstallerModels.supports(s)) throw new AssertionError(s);
        for (String s : new String[]{null,"","CT1105","CT1105_BW","CT1100-LW","CT1105-LW2","CT1105_SB ","ct1105_lw"})
            if (UsbInstallerModels.supports(s)) throw new AssertionError(s);
    }
}
