package net.quber.afactorymode;

import java.nio.ByteBuffer;
import java.nio.charset.Charset;
import java.nio.charset.CodingErrorAction;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

final class ConsoleEvidencePolicy {
    static final Charset UTF8 = Charset.forName("UTF-8");
    static final String NAME = "(?:tty(?:AMA|S|USB|ACM|FIQ)?[0-9]{1,3}|hvc[0-9]{1,3})";
    static final String READ_STATES = "unobserved|ok|missing|unreadable|malformed";
    static final String SERVICE_STATES = "unobserved|absent|stopped|running|restarting|stopping|unreadable|unknown";
    static final String SERVICE_NORMAL = "absent|stopped|running|restarting|stopping";
    private static final Pattern CONSOLE = Pattern.compile("(" + NAME + ")[ \\t]+[R-][W-][U-][ \\t]+\\(([ E][ C][ B][ p][ b][ a])\\)[ \\t]+([0-9]{1,4}):([0-9]{1,7})");
    private ConsoleEvidencePolicy() { }

    static final class Entry {
        final String name; final int major, minor; final boolean enabled, preferred;
        Entry(String name, int major, int minor, boolean enabled, boolean preferred) {
            this.name = name; this.major = major; this.minor = minor; this.enabled = enabled; this.preferred = preferred;
        }
    }

    static String text(byte[] data, int maximum) {
        if (data == null || data.length > maximum) throw new IllegalArgumentException("console_input");
        try {
            String text = UTF8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(data)).toString();
            if (text.indexOf('\0') >= 0 || text.indexOf('\r') >= 0) throw new IllegalArgumentException();
            return text;
        } catch (Exception error) { throw new IllegalArgumentException("console_encoding"); }
    }

    static List<Entry> consoles(byte[] data) {
        String text = text(data, 4096);
        ArrayList<Entry> entries = new ArrayList<Entry>(); HashSet<String> names = new HashSet<String>();
        if (text.length() == 0) return entries;
        if (!text.endsWith("\n")) throw new IllegalArgumentException("console_truncated");
        String[] lines = text.split("\n", -1);
        for (int i = 0; i < lines.length - 1; i++) {
            Matcher line = CONSOLE.matcher(lines[i]);
            if (!line.matches() || entries.size() == 8 || !names.add(line.group(1))) throw new IllegalArgumentException("console_line");
            int major = Integer.parseInt(line.group(3)), minor = Integer.parseInt(line.group(4));
            if (major > 4095 || minor > 1048575) throw new IllegalArgumentException("console_device");
            entries.add(new Entry(line.group(1), major, minor, line.group(2).charAt(0) == 'E', line.group(2).charAt(1) == 'C'));
        }
        return entries;
    }

    static List<String> active(byte[] data) {
        String text = text(data, 512);
        if (text.endsWith("\n")) text = text.substring(0, text.length() - 1);
        ArrayList<String> names = new ArrayList<String>();
        if (text.length() == 0) return names;
        if (!text.matches(NAME + "(?: " + NAME + "){0,7}")) throw new IllegalArgumentException("console_active");
        for (String name : text.split(" ")) if (names.contains(name)) throw new IllegalArgumentException("console_duplicate"); else names.add(name);
        return names;
    }

    static String bootName(String value) {
        if (value == null || value.length() > 32 || !(value.length() == 0 || value.matches(NAME))) throw new IllegalArgumentException("console_boot");
        return value;
    }

    static String service(String value) {
        if (value == null) return "unreadable";
        if (value.length() == 0) return "absent";
        return value.matches("stopped|running|restarting|stopping") ? value : "unknown";
    }

    static int major(long dev) {
        long value = ((dev >>> 8) & 0xfffL) | ((dev >>> 32) & 0xfffff000L);
        if (value > 4095) throw new IllegalArgumentException("console_major");
        return (int)value;
    }
    static int minor(long dev) {
        long value = (dev & 0xffL) | ((dev >>> 12) & 0xffffff00L);
        if (value > 1048575) throw new IllegalArgumentException("console_minor");
        return (int)value;
    }
}
