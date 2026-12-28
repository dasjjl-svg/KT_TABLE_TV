package android.media.audiofx;

public class BassBoost extends AudioEffect {
    public short strength;
    public BassBoost(int priority, int session) { super(session); }
    public boolean getStrengthSupported() { return true; }
    public void setStrength(short value) {
        assert hasControl() && value >= 0 && value <= 1000;
        strength = value;
    }
}
