package net.quber.afactorymode;

import java.util.Arrays;

public final class FactoryOverlayPolicyTest {
    private static int checks;
    private static final String PKG = FactoryOverlayPolicy.PACKAGE;
    private static final String TITLE = "WINDOW MANAGER WINDOWS (dumpsys window windows)\n";
    private static final byte[] UID = bytes("Name:\tStartupService\nUid:\t1000\t1000\t1000\t1000\nGid:\t1000\t1000\t1000\t1000\n");

    private static byte[] bytes(String value) { return value.getBytes(FactoryOverlayPolicy.UTF8); }
    private static void check(boolean value) { checks++; if (!value) throw new AssertionError("check " + checks); }
    private static void reject(Runnable action) {
        checks++;
        try { action.run(); } catch (IllegalArgumentException expected) { return; }
        throw new AssertionError("accepted invalid input at " + checks);
    }
    private static String window(int number, String token, String pkg, int pid) {
        return "  Window #" + number + " Window{" + token + " u0 " + pkg + "}:\n"
                + "    mDisplayId=0 mSession=Session{abc " + pid + ":1000} mClient=android.os.BinderProxy@abc\n"
                + "    mOwnerUid=1000 mShowToOwnerOnly=false package=" + pkg + " appop=SYSTEM_ALERT_WINDOW\n"
                + "    mAttrs=WM.LayoutParams{(0,0)(fillxfill) gr=#11 ty=2006 fl=#40000 fmt=-3}\n"
                + "    Requested w=0 h=0 mLayoutSeq=42\n"
                + "    mViewVisibility=0x0 mHaveFrame=true mObscured=false\n"
                + "    mHasSurface=true mShownFrame=[0.0,0.0][1280.0,800.0] isReadyForDisplay()=true\n";
    }
    private static byte[] info(String serial, String device) {
        return bytes("a\nb\nc\nd\ne\nf\n" + serial + "\n" + device + "\n001122334455\n");
    }
    private static byte[] stat(int pid, long started) {
        StringBuilder value = new StringBuilder(pid + " (Startup ) service) S");
        for (int field = 4; field <= 21; field++) value.append(" 0");
        return bytes(value.append(" ").append(started).append(" 0 0\n").toString());
    }
    private static FactoryOverlayPolicy.ProcessIdentity process(byte[] command, byte[] status) {
        return FactoryOverlayPolicy.proc(123, command, stat(123, 5678), status);
    }
    public static void main(String[] args) {
        final String good = TITLE + window(0, "abc", PKG, 123);
        FactoryOverlayPolicy.Windows exact = FactoryOverlayPolicy.windows(good);
        check(exact.total == 1 && exact.matching == 1 && exact.pid == 123);
        FactoryOverlayPolicy.Windows mixed = FactoryOverlayPolicy.windows(good + window(1, "def", "com.android.systemui", 321));
        check(mixed.total == 2 && mixed.matching == 1 && mixed.sameTarget(exact));
        FactoryOverlayPolicy.Windows absent = FactoryOverlayPolicy.windows(TITLE + window(0, "abc", "dev.homepanel.community", 222));
        check(absent.matching == 0 && absent.pid == 0 && absent.total == 1);
        String[] invalidWindows = {
            good.replace("mOwnerUid=1000", "mOwnerUid=1001"),
            good.replace(" u0 ", " u1 "), good.replace("123:1000", "123:1001"),
            good.replace("123:1000", "1:1000"), good.replace("123:1000", "4194305:1000"),
            good.replace("mDisplayId=0", "mDisplayId=1"), good.replace("ty=2006", "ty=2005"),
            good.replace("ty=2006", "ty=2006 ty=2006"), good.replace("mViewVisibility=0x0 ", "mViewVisibility=0x8 "),
            good.replace("mHasSurface=true", "mHasSurface=false"), good.replace("isReadyForDisplay()=true", "isReadyForDisplay()=false"),
            good + "    mPolicyVisibility=false mPolicyVisibilityAfterAnim=true mAppOpVisibility=true mAttachedHidden=false\n",
            good + "    mPolicyVisibility=true mPolicyVisibilityAfterAnim=false mAppOpVisibility=true mAttachedHidden=false\n",
            good + "    mExiting=true mRemoveOnExit=false mDestroying=false mRemoved=false\n",
            good + "    mExiting=false mRemoveOnExit=true mDestroying=false mRemoved=false\n",
            good + "    mOwnerUid=1000 mShowToOwnerOnly=false package=" + PKG + " appop=SYSTEM_ALERT_WINDOW\n",
            good + window(1, "def", PKG, 124), good + window(1, "abc", PKG, 123),
            good.replace("  Window #0", "  Window #bad"), good.replace("    mAttrs=", "     mAttrs="),
            "untrusted prefix\n" + good, TITLE, good + "\0",
            good.replace("    mHasSurface=true", "    ignored=true") + window(1, "def", "com.android.systemui", 321)
        };
        for (final String invalid : invalidWindows) reject(() -> FactoryOverlayPolicy.windows(invalid));
        check(FactoryOverlayPolicy.windows(good + "    mPolicyVisibility=true mPolicyVisibilityAfterAnim=true mAppOpVisibility=true mAttachedHidden=false\n").matching == 1);
        final StringBuilder tooMany = new StringBuilder(TITLE);
        for (int i = 0; i < 257; i++) tooMany.append(window(i, Integer.toHexString(i + 1), "other", 123));
        reject(() -> FactoryOverlayPolicy.windows(tooMany.toString()));
        reject(() -> FactoryOverlayPolicy.decode(new byte[] {(byte)0xc3, 0x28}, 2));
        reject(() -> FactoryOverlayPolicy.decode(new byte[3], 2));

        check("present_deviceid".equals(FactoryOverlayPolicy.bdinfo(info("TESTSERIAL", "TESTDEVICE"))));
        check("empty_deviceid".equals(FactoryOverlayPolicy.bdinfo(info("TESTSERIAL", ""))));
        for (String value : new String[] {"0000000000", "1342562342340000"}) {
            check("placeholder".equals(FactoryOverlayPolicy.bdinfo(info(value, "TESTDEVICE"))));
            check("placeholder".equals(FactoryOverlayPolicy.bdinfo(info("TESTSERIAL", value))));
        }
        check("placeholder".equals(FactoryOverlayPolicy.bdinfo(info("00000000011342562342340000BE97155DC2BB", "TESTDEVICE"))));
        check("short".equals(FactoryOverlayPolicy.bdinfo(bytes("a\nb\nc\nd\ne\nf\nTESTSERIAL\nTESTDEVICE\n"))));
        check("short".equals(FactoryOverlayPolicy.bdinfo(bytes("a\nb\nc\nd\ne\nf\nTESTSERIAL\nTESTDEVICE\n001122334455"))));
        check("malformed".equals(FactoryOverlayPolicy.bdinfo(info("", "TESTDEVICE"))));
        check("malformed".equals(FactoryOverlayPolicy.bdinfo(info("TESTSERIAL", "TEST DEVICE"))));
        check("malformed".equals(FactoryOverlayPolicy.bdinfo(info("TESTSERIAL", "\0"))));
        check("malformed".equals(FactoryOverlayPolicy.bdinfo(info("TESTSERIAL", "TEST\rDEVICE"))));
        check("malformed".equals(FactoryOverlayPolicy.bdinfo(new byte[16385])));

        FactoryOverlayPolicy.requireProcess(123, 123, 1000, PKG, new String[] {PKG}); checks++;
        reject(() -> FactoryOverlayPolicy.requireProcess(123, 124, 1000, PKG, new String[] {PKG}));
        reject(() -> FactoryOverlayPolicy.requireProcess(123, 123, 0, PKG, new String[] {PKG}));
        reject(() -> FactoryOverlayPolicy.requireProcess(123, 123, 1000, "other", new String[] {PKG}));
        reject(() -> FactoryOverlayPolicy.requireProcess(123, 123, 1000, PKG, new String[] {PKG, "other"}));
        reject(() -> FactoryOverlayPolicy.requireProcess(123, 123, 1000, PKG, null));
        byte[] command = bytes(PKG + "\0");
        FactoryOverlayPolicy.ProcessIdentity identity = process(command, UID);
        check(identity.pid == 123 && identity.startTime == 5678);
        check(identity.same(process(Arrays.copyOf(command, 1024), UID)));
        reject(() -> process(bytes(PKG), UID));
        reject(() -> process(bytes(PKG + "\0argument\0"), UID));
        reject(() -> process(bytes(PKG + ":other\0"), UID));
        reject(() -> process(Arrays.copyOf(command, 1025), UID));
        reject(() -> process(command, bytes("Uid:\t0\t0\t0\t0\n")));
        reject(() -> process(command, bytes("Uid:\t1000\t1000\t1000\t1001\n")));
        reject(() -> process(command, bytes("Uid:\t1000\t1000\t1000\t1000\nUid:\t0\t0\t0\t0\n")));
        reject(() -> FactoryOverlayPolicy.proc(123, command, stat(124, 5678), UID));
        reject(() -> FactoryOverlayPolicy.proc(123, command, stat(123, 0), UID));
        check(!identity.same(FactoryOverlayPolicy.proc(123, command, stat(123, 5679), UID)));
        check(FactoryOverlayPolicy.allowedOwner(-2, 0));
        check(FactoryOverlayPolicy.allowedOwner(-2, 1000));
        check(!FactoryOverlayPolicy.allowedOwner(-2, 1001));
        check(!FactoryOverlayPolicy.allowedOwner(0, 1000));
        check(FactoryOverlayPolicy.allowedOwner(0, 0));
        FactoryOverlayPolicy.requireMutation("present_deviceid", "absent", exact, mixed, identity, identity); checks++;
        reject(() -> FactoryOverlayPolicy.requireMutation("missing", "absent", exact, exact, identity, identity));
        reject(() -> FactoryOverlayPolicy.requireMutation("present_deviceid", "present", exact, exact, identity, identity));
        reject(() -> FactoryOverlayPolicy.requireMutation("present_deviceid", "unreadable", exact, exact, identity, identity));
        reject(() -> FactoryOverlayPolicy.requireMutation("present_deviceid", "absent", exact, absent, identity, identity));
        reject(() -> FactoryOverlayPolicy.requireMutation("present_deviceid", "absent", exact, exact, identity, new FactoryOverlayPolicy.ProcessIdentity(123, 9999)));
        reject(() -> FactoryOverlayPolicy.requireMutation("present_deviceid", "absent", exact, exact, identity, new FactoryOverlayPolicy.ProcessIdentity(124, 5678)));
        System.out.println("FactoryOverlayPolicyTest: " + checks + " checks passed");
    }
}
