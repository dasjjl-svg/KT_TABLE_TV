package android.media.audiofx;

public class Equalizer extends AudioEffect {
    public static short limit = 1500;
    public static int bands = 5;
    public final short[] levels = new short[bands];

    public Equalizer(int priority, int session) { super(session); }
    public short getNumberOfBands() { return (short) levels.length; }
    public short getBandLevel(short band) { return levels[band]; }
    public short[] getBandLevelRange() { return new short[] {(short) -limit, limit}; }
    public void setBandLevel(short band, short level) {
        assert hasControl() && Math.abs(level) <= limit;
        levels[band] = level;
    }
}
