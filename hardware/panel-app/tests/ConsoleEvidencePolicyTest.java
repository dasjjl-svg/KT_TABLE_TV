package net.quber.afactorymode;

import java.util.List;

public final class ConsoleEvidencePolicyTest {
    private static int count;
    private static byte[] bytes(String text) { return text.getBytes(ConsoleEvidencePolicy.UTF8); }
    private static void check(boolean value) { count++; if (!value) throw new AssertionError("check " + count); }
    private static void reject(Runnable action) {
        count++; try { action.run(); } catch (IllegalArgumentException expected) { return; }
        throw new AssertionError("accepted invalid input " + count);
    }
    public static void main(String[] args) {
        String serial = "ttyAMA0              -W- (EC p a)  204:64\n";
        String vt = "tty0                 -WU (E  p  )    4:7\n";
        List<ConsoleEvidencePolicy.Entry> rows = ConsoleEvidencePolicy.consoles(bytes(serial + vt));
        check(rows.size() == 2);
        check("ttyAMA0".equals(rows.get(0).name) && rows.get(0).major == 204 && rows.get(0).minor == 64);
        check(rows.get(0).enabled && rows.get(0).preferred);
        check(rows.get(1).enabled && !rows.get(1).preferred && rows.get(1).minor == 7);
        check(ConsoleEvidencePolicy.consoles(bytes("")).isEmpty());
        String[] bad = {serial + serial, serial.trim(), serial.replace("EC p a", "CE p a"), serial.replace("204:64", "4096:64"),
                serial.replace("204:64", "204:1048576"), serial.replace("ttyAMA0", "private_identifier"), serial.replace("-W-", "xxx"),
                serial.replace("204:64", "204:-1"), serial + "\n", serial + "secret", serial.replace("\n", "\r\n"),
                serial.replace("  204:64", ""), serial + "\0", serial.replace("ttyAMA0", "../../ttyAMA0")};
        for (final String value : bad) reject(() -> ConsoleEvidencePolicy.consoles(bytes(value)));
        final StringBuilder excess = new StringBuilder();
        for (int i = 0; i < 9; i++) excess.append("tty").append(i).append(" -WU (E     ) 4:").append(i).append("\n");
        reject(() -> ConsoleEvidencePolicy.consoles(bytes(excess.toString())));
        reject(() -> ConsoleEvidencePolicy.consoles(new byte[4097]));
        reject(() -> ConsoleEvidencePolicy.text(new byte[] {(byte)0xc3, 0x28}, 2));
        check(ConsoleEvidencePolicy.active(bytes("tty0 ttyAMA0\n")).size() == 2);
        check(ConsoleEvidencePolicy.active(bytes("ttyAMA0")).get(0).equals("ttyAMA0"));
        check(ConsoleEvidencePolicy.active(bytes("\n")).isEmpty());
        check(ConsoleEvidencePolicy.active(bytes("")).isEmpty());
        for (final String value : new String[]{"tty0 tty0\n", " tty0\n", "tty0 \n", "tty0\nttyAMA0\n", "tty0\t ttyAMA0\n", "tty0;id\n", "/dev/ttyAMA0\n", "tty0\0"}) {
            reject(() -> ConsoleEvidencePolicy.active(bytes(value)));
        }
        reject(() -> ConsoleEvidencePolicy.active(new byte[513]));
        check(ConsoleEvidencePolicy.bootName("").equals(""));
        check(ConsoleEvidencePolicy.bootName("ttyAMA0").equals("ttyAMA0"));
        for (final String value : new String[]{"/dev/ttyAMA0", "ttyAMA0\n", "ttyAMA0,115200", "ttyAMA0 tty0", "../../etc/passwd", "deviceid"}) {
            reject(() -> ConsoleEvidencePolicy.bootName(value));
        }
        check(ConsoleEvidencePolicy.service("").equals("absent"));
        check(ConsoleEvidencePolicy.service("running").equals("running"));
        check(ConsoleEvidencePolicy.service("stopped").equals("stopped"));
        check(ConsoleEvidencePolicy.service("restarting").equals("restarting"));
        check(ConsoleEvidencePolicy.service("stopping").equals("stopping"));
        check(ConsoleEvidencePolicy.service("arbitrary private text").equals("unknown"));
        check(ConsoleEvidencePolicy.service(null).equals("unreadable"));
        check(ConsoleEvidencePolicy.major((204L << 8) | 64) == 204);
        check(ConsoleEvidencePolicy.minor((204L << 8) | 64) == 64);
        check(ConsoleEvidencePolicy.major((5L << 8) | 1) == 5);
        check(ConsoleEvidencePolicy.minor((5L << 8) | 1) == 1);
        long extendedMinor = (0xfffL << 20) | (0xfffL << 8) | 0xff;
        check(ConsoleEvidencePolicy.major(extendedMinor) == 4095 && ConsoleEvidencePolicy.minor(extendedMinor) == 1048575);
        reject(() -> ConsoleEvidencePolicy.major(1L << 44));
        reject(() -> ConsoleEvidencePolicy.minor(1L << 32));
        System.out.println("ConsoleEvidencePolicyTest: " + count + " checks passed");
    }
}
