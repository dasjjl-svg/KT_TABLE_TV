package net.quber.afactorymode;

import java.nio.charset.Charset;
import java.util.HashSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

final class BootReadinessSnapshotPolicy {
    static final Charset UTF8 = Charset.forName("UTF-8");
    static final int MAX_RAW = 16384;
    static final String[] FILES = {"iomem", "cmdline", "partitions", "mtd", "mounts"};
    static final String STATES = "unobserved|ok|absent|unreadable|error|truncated|malformed|limit";
    private static final String NUMBER = "(?:0[xX][0-9a-fA-F]{1,8}|[0-9]{1,10})";
    private static final String SIZE = NUMBER + "[kKmMgG]?";
    private static final String BLOCK = "(?:mmcblk[0-9]{1,2}(?:p[1-9][0-9]{0,2}|boot[01]|rpmb)?|mtdblock[0-9]{1,3})";
    private BootReadinessSnapshotPolicy() { }

    static String sanitize(String kind, byte[] raw) {
        if (raw == null || raw.length > MAX_RAW) throw new IllegalArgumentException("snapshot_limit");
        for (byte b : raw) if (b != 10 && b != 9 && (b < 32 || b > 126)) throw new IllegalArgumentException("snapshot_encoding");
        String value = new String(raw, UTF8);
        if ("cmdline".equals(kind)) return cmdline(value);
        if (!value.isEmpty() && !value.endsWith("\n")) throw new IllegalArgumentException("snapshot_truncated");
        if ("iomem".equals(kind)) return iomem(value);
        if ("partitions".equals(kind)) return partitions(value);
        if ("mtd".equals(kind)) return mtd(value);
        if ("mounts".equals(kind)) return mounts(value);
        throw new IllegalArgumentException("snapshot_query");
    }

    private static String cmdline(String value) {
        if (value.endsWith("\n")) value = value.substring(0, value.length() - 1);
        if (value.indexOf('\n') >= 0 || value.indexOf('\t') >= 0) throw new IllegalArgumentException("snapshot_cmdline");
        StringBuilder out = new StringBuilder(); HashSet<String> seen = new HashSet<String>();
        for (String word : value.split(" +")) {
            int equals = word.indexOf('=');
            if (equals < 1) continue;
            String key = word.substring(0, equals), val = word.substring(equals + 1), allowed;
            if ("bootid".equals(key)) allowed = "[12]";
            else if ("mem".equals(key)) allowed = SIZE + "(?:@" + NUMBER + ")?";
            else if ("vmalloc".equals(key)) allowed = SIZE;
            else if ("initrd".equals(key)) allowed = NUMBER + "," + NUMBER;
            else if ("root".equals(key)) allowed = "/dev/(?:ram[0-9]{1,2}|block/" + BLOCK + ")";
            else if ("rootfstype".equals(key)) allowed = "ext4|ext3|ext2|ramfs|rootfs|squashfs";
            else if ("console".equals(key)) allowed = "(?:tty(?:AMA|S)?[0-9]{1,3}|hvc[0-9]{1,3})(?:,(?:9600|19200|38400|57600|115200)(?:n8)?)?";
            else continue;
            if (!val.matches(allowed) || !seen.add(key)) throw new IllegalArgumentException("snapshot_cmdline");
            if (out.length() != 0) out.append(' ');
            out.append(key).append('=').append(val);
        }
        if (out.length() != 0) out.append('\n');
        return out.toString();
    }

    private static String iomem(String value) {
        Pattern shape = Pattern.compile(" *([0-9a-fA-F]{8})-([0-9a-fA-F]{8}) : ([ -~]{1,160})");
        StringBuilder out = new StringBuilder(); int count = 0;
        for (String line : value.split("\n")) {
            if (line.isEmpty()) continue;
            Matcher m = shape.matcher(line);
            if (!m.matches() || ++count > 128 || Long.parseLong(m.group(1),16) > Long.parseLong(m.group(2),16)) throw new IllegalArgumentException("snapshot_iomem");
            String label = m.group(3);
            boolean known = label.matches("System RAM|Kernel code|Kernel data|reserved|ath|uart-pl011|f9200000\\.gpu")
                    || label.matches("/soc/(?:amba/uart@0xf8b0[02]000|ehci@0xf9890000|ethernet@f9841000|himciv200\\.(?:MMC@0xf9830000|SD@0xf9820000|SD@0xf9c40000)|ohci@0xf9880000|pcie@f9860000|xhci@0xf98[ab]0000)");
            out.append(m.group(1).toLowerCase(java.util.Locale.US)).append('-').append(m.group(2).toLowerCase(java.util.Locale.US))
                    .append(" : ").append(known ? label : "other").append('\n');
        }
        return out.toString();
    }

    private static String partitions(String value) {
        StringBuilder out = new StringBuilder(); HashSet<String> seen = new HashSet<String>(); int count = 0;
        for (String line : value.split("\n")) {
            line = line.trim();
            if (line.isEmpty() || line.equals("major minor  #blocks  name") || line.matches("major +minor +#blocks +name")) continue;
            Matcher m = Pattern.compile("([0-9]{1,4}) +([0-9]{1,7}) +([0-9]{1,13}) +([A-Za-z0-9_-]{1,40})").matcher(line);
            if (!m.matches() || ++count > 256) throw new IllegalArgumentException("snapshot_partitions");
            if (!m.group(4).matches(BLOCK)) continue;
            if (Long.parseLong(m.group(1)) > 4095 || Long.parseLong(m.group(2)) > 1048575 || Long.parseLong(m.group(3)) > 1099511627776L || !seen.add(m.group(4))) throw new IllegalArgumentException("snapshot_partitions");
            out.append(Long.parseLong(m.group(1))).append(' ').append(Long.parseLong(m.group(2))).append(' ').append(Long.parseLong(m.group(3))).append(' ').append(m.group(4)).append('\n');
        }
        return out.toString();
    }

    private static String mtd(String value) {
        StringBuilder out = new StringBuilder(); HashSet<String> seen = new HashSet<String>(); int count = 0;
        for (String line : value.split("\n")) {
            if (line.isEmpty() || line.matches("dev: +size +erasesize +name")) continue;
            Matcher m = Pattern.compile("(mtd[0-9]{1,3}): ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8}) \"([^\"]{1,80})\"").matcher(line);
            if (!m.matches() || ++count > 128 || !seen.add(m.group(1))) throw new IllegalArgumentException("snapshot_mtd");
            String label = m.group(4);
            if (!label.matches("fastboot|bootargs|boot|kernel|recovery|system|userdata|cache|rootfs|misc|baseparam")) label = "other";
            out.append(m.group(1)).append(": ").append(m.group(2).toLowerCase(java.util.Locale.US)).append(' ')
                    .append(m.group(3).toLowerCase(java.util.Locale.US)).append(" \"").append(label).append("\"\n");
        }
        return out.toString();
    }

    private static String mounts(String value) {
        StringBuilder out = new StringBuilder(); HashSet<String> seen = new HashSet<String>(); int count = 0;
        for (String line : value.split("\n")) {
            if (line.isEmpty()) continue;
            String[] fields = line.split(" ", -1);
            if (fields.length != 6 || ++count > 256 || !fields[4].matches("[0-9]{1,3}") || !fields[5].matches("[0-9]{1,3}")) throw new IllegalArgumentException("snapshot_mounts");
            if (!fields[1].matches("/|/system|/data|/cache|/persist|/vendor|/securestore|/mnt/ddd")) continue;
            if (!fields[0].matches("rootfs|/dev/block/" + BLOCK + "|/dev/block/platform/(?:soc|hi_mci\\.0)/by-name/(?:system|userdata|cache|persist|vendor|securestore|tmpdata)")) throw new IllegalArgumentException("snapshot_mount_source");
            if (!fields[2].matches("rootfs|ext4|ext3|ext2|squashfs") || !seen.add(fields[1])) throw new IllegalArgumentException("snapshot_mounts");
            String access = "";
            for (String option : fields[3].split(",")) if (option.equals("ro") || option.equals("rw")) {
                if (!access.isEmpty()) throw new IllegalArgumentException("snapshot_mount_mode");
                access = option;
            }
            if (access.isEmpty()) throw new IllegalArgumentException("snapshot_mount_mode");
            out.append(fields[0]).append(' ').append(fields[1]).append(' ').append(fields[2]).append(' ').append(access).append(" 0 0\n");
        }
        return out.toString();
    }
}
