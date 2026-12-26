package net.quber.afactorymode;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.Charset;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

final class FactoryOverlayPolicy {
    static final String PACKAGE = "net.innodigital.StartupService";
    static final String COMPONENT = PACKAGE + ".StartupService";
    static final String APK_SHA256 = "1d0e6f77edb477678b13518f8fc6c73a89b0c24a5aa70241d45a63f1fe105112";
    static final int MAX_DUMP = 1024 * 1024, MAX_WINDOWS = 256, MAX_PID = 4194304;
    static final Charset UTF8 = Charset.forName("UTF-8");
    static final String REASONS = "overlay_absent|overlay_dismissed|overlay_preflight|overlay_bdinfo_not_ready|overlay_factory_flag|overlay_dump_failed|overlay_window_guard|overlay_package_guard|overlay_process_guard|overlay_process_changed|overlay_service_guard|overlay_service_stop|overlay_signal_failed|overlay_not_cleared|overlay_deadline|overlay_helper_unavailable|overlay_attempt_interrupted";
    static final String BDINFO_STATES = "unobserved|present_deviceid|missing|unreadable|short|empty_deviceid|placeholder|malformed";
    static final String FACTORY_STATES = "unobserved|absent|present|unreadable";
    private static final Pattern HEADER = Pattern.compile("(?m)^  Window #[0-9]+ Window\\{([0-9a-f]+) u([0-9]+) [^\\r\\n]*\\}:\\r?$");

    private FactoryOverlayPolicy() { }

    static final class Windows {
        final int total, matching, pid;
        final List<String> tokens;
        Windows(int total, List<String> tokens, int pid) {
            this.total = total; this.matching = tokens.size(); this.pid = pid; this.tokens = tokens;
        }
        boolean sameTarget(Windows other) {
            return other != null && pid == other.pid && tokens.equals(other.tokens);
        }
    }

    static final class ProcessIdentity {
        final int pid;
        final long startTime;
        ProcessIdentity(int pid, long startTime) { this.pid = pid; this.startTime = startTime; }
        boolean same(ProcessIdentity other) { return other != null && pid == other.pid && startTime == other.startTime; }
    }

    static String decode(byte[] data, int maximum) {
        if (data == null || data.length > maximum) throw new IllegalArgumentException("bounded_input");
        try {
            return UTF8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(data)).toString();
        } catch (CharacterCodingException error) { throw new IllegalArgumentException("input_encoding"); }
    }

    static String bdinfo(byte[] data) {
        final String text;
        try { text = decode(data, 16384); } catch (IllegalArgumentException error) { return "malformed"; }
        if (text.indexOf('\0') >= 0 || text.indexOf('\r') >= 0) return "malformed";
        String[] lines = text.split("\n", -1);
        if (lines.length < 10 || !text.endsWith("\n")) return "short";
        if (lines[7].length() == 0) return "empty_deviceid";
        if ("00000000011342562342340000BE97155DC2BB".equals(lines[6])
                || placeholder(lines[6]) || placeholder(lines[7])) return "placeholder";
        if (!identifierField(lines[6]) || !identifierField(lines[7])) return "malformed";
        return "present_deviceid";
    }

    private static boolean placeholder(String value) {
        return "0000000000".equals(value) || "1342562342340000".equals(value);
    }

    private static boolean identifierField(String value) {
        if (value.length() < 1 || value.length() > 511 || !value.substring(0, 1).matches("[A-Za-z0-9]")) return false;
        for (int i = 0; i < value.length(); i++) if (value.charAt(i) < 33 || value.charAt(i) > 126) return false;
        return true;
    }

    static Windows windows(String text) {
        if (text == null || text.length() > MAX_DUMP || text.indexOf('\0') >= 0
                || !text.startsWith("WINDOW MANAGER WINDOWS (dumpsys window windows)\n")) {
            throw new IllegalArgumentException("window_dump_format");
        }
        Matcher headers = HEADER.matcher(text);
        ArrayList<Integer> starts = new ArrayList<Integer>(), ends = new ArrayList<Integer>();
        ArrayList<String> tokens = new ArrayList<String>(), users = new ArrayList<String>();
        while (headers.find()) {
            if (starts.size() == MAX_WINDOWS) throw new IllegalArgumentException("window_count");
            starts.add(headers.start()); ends.add(headers.end()); tokens.add(headers.group(1)); users.add(headers.group(2));
        }
        if (starts.isEmpty()) throw new IllegalArgumentException("window_dump_empty");
        int rawHeaders = 0;
        Matcher raw = Pattern.compile("(?m)^  Window #").matcher(text);
        while (raw.find()) rawHeaders++;
        if (rawHeaders != starts.size()) throw new IllegalArgumentException("window_header");
        ArrayList<String> targets = new ArrayList<String>();
        int targetPid = 0;
        for (int i = 0; i < starts.size(); i++) {
            String block = text.substring(ends.get(i), i + 1 < starts.size() ? starts.get(i + 1) : text.length());
            String owner = line(block, "mOwnerUid=");
            Matcher owned = Pattern.compile("mOwnerUid=([0-9]+) mShowToOwnerOnly=(?:true|false) package=([^ ]+) appop=[^ ]+").matcher(owner);
            if (!owned.matches()) throw new IllegalArgumentException("window_owner_format");
            if (!PACKAGE.equals(owned.group(2))) continue;
            if (!"1000".equals(owned.group(1)) || !"0".equals(users.get(i))) throw new IllegalArgumentException("window_owner");
            String session = line(block, "mDisplayId=");
            Matcher match = Pattern.compile("mDisplayId=0 mSession=Session\\{[0-9a-f]+ ([1-9][0-9]{0,6}):1000\\} mClient=.+").matcher(session);
            if (!match.matches()) throw new IllegalArgumentException("window_session");
            int pid = Integer.parseInt(match.group(1));
            if (pid <= 1 || pid > MAX_PID || (targetPid != 0 && targetPid != pid)) throw new IllegalArgumentException("window_pid");
            String attrs = line(block, "mAttrs=");
            Matcher types = Pattern.compile("(?:^| )ty=([0-9]+)(?= |\\})").matcher(attrs);
            if (!types.find() || !"2006".equals(types.group(1)) || types.find()) throw new IllegalArgumentException("window_type");
            String visibility = line(block, "mViewVisibility=");
            if (!visibility.startsWith("mViewVisibility=0x0 ")) throw new IllegalArgumentException("window_visibility");
            String surface = line(block, "mHasSurface=");
            if (!surface.startsWith("mHasSurface=true ") || !surface.endsWith(" isReadyForDisplay()=true")) {
                throw new IllegalArgumentException("window_surface");
            }
            if (Pattern.compile("(?m)^    (?=(?:mPolicyVisibility|mExiting)=)[^\\r\\n]*(?:mPolicyVisibility=false|mPolicyVisibilityAfterAnim=false|mAppOpVisibility=false|mAttachedHidden=true|mExiting=true|mRemoveOnExit=true|mDestroying=true|mRemoved=true)[^\\r\\n]*$").matcher(block).find()) {
                throw new IllegalArgumentException("window_hidden");
            }
            if (targets.contains(tokens.get(i))) throw new IllegalArgumentException("window_duplicate");
            targets.add(tokens.get(i)); targetPid = pid;
        }
        return new Windows(starts.size(), targets, targetPid);
    }

    private static String line(String block, String prefix) {
        Matcher matcher = Pattern.compile("(?m)^    " + Pattern.quote(prefix) + "[^\\r\\n]*\\r?$").matcher(block);
        if (!matcher.find()) throw new IllegalArgumentException("window_field_absent");
        String value = matcher.group().substring(4).replace("\r", "");
        if (matcher.find()) throw new IllegalArgumentException("window_field_duplicate");
        return value;
    }

    static void requireProcess(int expectedPid, int actualPid, int uid, String name, String[] packages) {
        if (expectedPid <= 1 || expectedPid > MAX_PID || actualPid != expectedPid || uid != 1000
                || !PACKAGE.equals(name) || packages == null || packages.length != 1 || !PACKAGE.equals(packages[0])) {
            throw new IllegalArgumentException("process_identity");
        }
    }

    static ProcessIdentity proc(int pid, byte[] command, byte[] stat, byte[] status) {
        if (pid <= 1 || pid > MAX_PID || !commandName(command)) {
            throw new IllegalArgumentException("proc_command");
        }
        String state = decode(stat, 4096).trim();
        int close = state.lastIndexOf(") ");
        if (!state.startsWith(pid + " (") || close < 0) throw new IllegalArgumentException("proc_stat");
        String[] fields = state.substring(close + 2).split(" +");
        if (fields.length < 20 || !fields[19].matches("[0-9]{1,19}")) throw new IllegalArgumentException("proc_starttime");
        long started = Long.parseLong(fields[19]);
        if (started < 1) throw new IllegalArgumentException("proc_starttime");
        Matcher ids = Pattern.compile("(?m)^Uid:[^\\r\\n]*$").matcher(decode(status, 8192));
        if (!ids.find() || !ids.group().matches("Uid:[ \\t]+1000[ \\t]+1000[ \\t]+1000[ \\t]+1000[ \\t]*") || ids.find()) {
            throw new IllegalArgumentException("proc_uid");
        }
        return new ProcessIdentity(pid, started);
    }

    private static boolean commandName(byte[] command) {
        byte[] expected = PACKAGE.getBytes(UTF8);
        if (command == null || command.length <= expected.length || command.length > 1024) return false;
        for (int i = 0; i < expected.length; i++) if (command[i] != expected[i]) return false;
        for (int i = expected.length; i < command.length; i++) if (command[i] != 0) return false;
        return true;
    }

    static boolean allowedOwner(int expected, int actual) {
        return expected == -1 || (expected == -2 ? actual == 0 || actual == 1000 : actual == expected);
    }

    static void requireMutation(String bdinfo, String factoryFlag, Windows before, Windows now, ProcessIdentity first, ProcessIdentity current) {
        if (!"present_deviceid".equals(bdinfo) || !"absent".equals(factoryFlag)
                || before == null || before.matching < 1 || !before.sameTarget(now)
                || first == null || !first.same(current) || first.pid != before.pid) {
            throw new IllegalArgumentException("mutation_guard");
        }
    }
}
