package android.media.audiofx;

public class LoudnessEnhancer extends AudioEffect {
    public int gain;
    public LoudnessEnhancer(int session) { super(session); }
    public void setTargetGain(int value) {
        assert hasControl();
        gain = value;
    }
}
