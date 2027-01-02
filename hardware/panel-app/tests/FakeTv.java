package net.quber.afactorymode;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.Charset;
import java.nio.file.Files;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.Signature;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.RSAKeyGenParameterSpec;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Random;
import java.util.TreeMap;
import java.util.zip.CRC32;

/** A stock TV and its USB stick made of files in a temporary folder, signed with a key made here. */
final class FakeTv implements StockDiagnostics.Source {
    static final Charset ASCII = Charset.forName("US-ASCII");
    static final int MIB = 1048576;
    static final String MAC = "02:AB:CD:10:20:3F", SERIAL = "ZZ12345678901234";
    static final String MTD = "mtdparts=hi_sfc:1M(fastboot),1M(bootargs) ";
    private static KeyPair key;

    final boolean bw;
    final File root, stickDir;
    final Map<String, File> areas = new LinkedHashMap<String, File>();
    byte[] spi;
    BoardProfiles profiles;
    String cmdline = "console=x bootid=2 quiet";
    String service = HiSysManagerBuilds.SB.sha256;
    String model = "CT1105_SB";
    long elapsed;
    int spiReads, opened;
    String spiFailure;
    Runnable onOpen;
    String bwImageSha256 = "";
    long bwImageBytes;
    final byte[] bl31 = random(31, BoardProfiles.BL31_BYTES);

    static synchronized KeyPair key() throws Exception {
        if (key == null) key = newKey();
        return key;
    }

    static KeyPair newKey() throws Exception {
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(new RSAKeyGenParameterSpec(2048, java.math.BigInteger.valueOf(3)));
        return generator.generateKeyPair();
    }

    FakeTv(boolean bw) throws Exception {
        this.bw = bw;
        root = Files.createTempDirectory("ct1105-arm-test").toFile();
        stickDir = new File(root, "stick");
        if (bw) { model = "CT1105_BW"; service = HiSysManagerBuilds.BW_1_0_2160.sha256; }
        int fastbootBytes = bw ? 299520 : 300032;
        spi = new byte[4 * MIB];
        System.arraycopy(random(bw ? 7 : 8, fastbootBytes), 0, spi, 0, fastbootBytes);
        putKey(spi, key());
        put(spi, 0x3000, "Hi3798CV200".getBytes(ASCII));
        byte[] env1 = signedEnv(env(stockVariables(1)), key()), env2 = signedEnv(env(stockVariables(2)), key());
        System.arraycopy(env2, 0, spi, MIB, env2.length);
        System.arraycopy(env1, 0, spi, 2 * MIB, env1.length);
        area("bootargs1", Arrays.copyOf(env1, MIB));
        area("bootargs2", Arrays.copyOf(env2, MIB));
        byte[] info = new byte[65536];
        put(info, 0, MAC.getBytes(ASCII));
        put(info, 1536, SERIAL.getBytes(ASCII));
        area("deviceinfo", info);
        area("fastplay", new byte[262144]);
        area("misc", new byte[65536]);
        area("trustedcore", Arrays.copyOf(signedImage(random(3, 150001), key()), 400000));
        byte[] body = random(4, 200003);
        System.arraycopy(bl31, 0, body, BoardProfiles.BL31_KERNEL_OFFSET - StockSignatures.IMAGE_BODY, bl31.length);
        area("kernel", Arrays.copyOf(signedImage(body, key()), 400000));

        byte[] env = env("bootdelay=0", "bootcmd=usb start;fatload usb 0:1 0x01000000 ct1105.img;bootm 0x01000000;"
                + "mmc read 0 0x01000000 0x1E000 0x11000;bootm 0x01000000");
        stick("ct1105/env.bin", env);
        stick("ct1105/manifest.txt", (sha(env) + " 65536 env.bin bootargs2\n").getBytes(ASCII));
        stick("ct1105.img", "ANDROID! and more".getBytes(ASCII));
        byte[] image = random(9, 120000);
        Arrays.fill(image, BoardProfiles.BL31_IMAGE_OFFSET, BoardProfiles.BL31_IMAGE_OFFSET + BoardProfiles.BL31_BYTES, (byte) 0);
        stick("kttvboot.img", image);
        bwImageSha256 = sha(image);
        bwImageBytes = image.length;
        profiles = profiles(sha(usbFirst()));
    }

    /** The profiles of this fake hardware. The other board keeps its real values and never matches. */
    BoardProfiles profiles(String usbFirstSha256) {
        int bytes = bw ? 299520 : 300032;
        String fastboot = sha(Arrays.copyOf(spi, bytes));
        if (!bw) return new BoardProfiles(new BoardProfiles.Profile("sb", bytes, fastboot, 0, null, null, null, null, null), BoardProfiles.KNOWN.bw);
        byte[] env1 = signed(env(stockVariables(1))), env2 = signed(env(stockVariables(2)));
        return new BoardProfiles(BoardProfiles.KNOWN.sb, new BoardProfiles.Profile("bw", bytes, fastboot, 2, sha(env1),
                sha(Arrays.copyOf(env2, 65536)), sha(Arrays.copyOfRange(env2, 65536, 131072)), usbFirstSha256, sha(bl31)));
    }

    static String[] stockVariables(int slot) {
        return new String[]{"bootdelay=0", "ipaddr=192.0.2.1", "bootid=" + slot,
                "bootcmd=" + BwEnvironmentTest.STOCK, "bootargs=androidboot.selinux=disabled " + MTD
                + "blkdevparts=mmcblk0:1M(bootargs1) hbcomp=/dev/block/mmcblk0p12",
                "bootargs_2G=mem=1983M bootid=" + slot, "stdin=serial"};
    }

    /** The expected result written down on its own, not with the code under test. */
    static byte[] usbFirst() {
        String[] v = stockVariables(2);
        v[3] = "bootcmd=" + BwEnvironmentTest.USB_FIRST;
        v[4] = "bootargs=androidboot.selinux=disabled mtdparts=hi_sfc:1M(fastboot),1M(spare),1M(bootargs) "
                + "blkdevparts=mmcblk0:1M(bootargs1) hbcomp=/dev/block/mmcblk0p12 kttv_env=2";
        return env(v);
    }

    /** The start after the power cycle: the bootloader carries out the command in misc. */
    void powerCycle() throws IOException {
        byte[] misc = read("misc");
        String command = new String(misc, 32, 32, ASCII).trim();
        check(new String(misc, 0, 32, ASCII).trim().equals("boot-kernel") && command.matches("install-success-[12]"));
        useSettings(Arrays.copyOf(read("bootargs" + command.charAt(16)), 131072));
        area("misc", new byte[65536]);
    }

    /** KT runs from this slot, as after one of its own updates. */
    void runFrom(int slot) throws IOException {
        useSettings(Arrays.copyOf(read("bootargs" + slot), 131072));
        cmdline = "console=x bootid=" + slot + " quiet";
    }

    void useSettings(byte[] settings) { System.arraycopy(settings, 0, spi, MIB, settings.length); }

    /** What the installer does to take back the boot settings, with the next start. */
    void undo() throws IOException {
        byte[] area = read("bootargs2"), misc = new byte[65536];
        put(area, 0, Files.readAllBytes(new File(folder(), "bootargs2.bin").toPath()));
        String record = new String(Files.readAllBytes(new File(folder(), "stock-boot.txt").toPath()), ASCII);
        area("bootargs2", area);
        put(misc, 0, "boot-kernel".getBytes(ASCII));
        put(misc, 32, ("install-success-" + (record.contains("\nslot 1\n") ? 1 : 2)).getBytes(ASCII));
        area("misc", misc);
        powerCycle();
    }

    private static void check(boolean ok) { if (!ok) throw new AssertionError("no command in misc"); }

    UsbInstallFlow flow() {
        return new UsbInstallFlow(profiles, new UsbInstallFlow.Release() {
            public void check(File stick, byte[] manifest) {}
            public void checkBw(File image, String bl31Sha256) throws IOException {
                UsbInstallerRelease.checkBw(image, bl31Sha256, bwImageSha256, bwImageBytes);
            }
        }, this);
    }

    // What the code under test sees.
    public String model() { return model; }
    public String firmware() { return StockFolder.firmware(bw ? "1.0.2160" : "1.0.2430", "x"); }
    public String cmdline() { return cmdline; }
    public String kernel() { return "3.18.24_test"; }
    public String serial() { return SERIAL; }
    public String serviceSha256() { return service; }
    public String spiSummary() { return "spi_id1=c29e16c29e16c29e\n"; }
    public String partitions() { return "mmcblk0p1 0 2048 bootargs1\nmmcblk0p2 2048 2048 bootargs2\n"; }
    public Map<String, File> libraries() {
        Map<String, File> files = new LinkedHashMap<String, File>();
        files.put("libhisysmanagerservice", new File(root, "service.so"));
        return files;
    }
    public File area(String name) throws IOException {
        if (!areas.containsKey(name)) throw new IOException(name + "_layout_unexpected");
        return areas.get(name);
    }
    public byte[] spi() throws IOException {
        spiReads++;
        if (spiFailure != null) throw new IOException(spiFailure);
        return spi.clone();
    }
    public File stick() { return stickDir; }
    public File openStick() { opened++; if (onOpen != null) onOpen.run(); return stickDir; }
    public void closeStick() {}
    public void sync() {}
    public long elapsedMillis() { return elapsed; }

    // Building blocks.
    void area(String name, byte[] data) throws IOException {
        File file = new File(root, name);
        write(file, data);
        areas.put(name, file);
    }

    void stick(String name, byte[] data) throws IOException { write(new File(stickDir, name), data); }

    byte[] read(String area) throws IOException { return Files.readAllBytes(areas.get(area).toPath()); }

    void flip(String area, int at) throws IOException {
        byte[] data = read(area);
        data[at] ^= 1;
        area(area, data);
    }

    File folder() { return new File(stickDir, "ct1105-stock-" + id()); }

    static String id() { return sha(MAC.toLowerCase().getBytes(ASCII)).substring(0, 12); }

    /** Every file below a folder with its hash. */
    static Map<String, String> tree(File folder) throws IOException {
        Map<String, String> out = new TreeMap<String, String>();
        File[] files = folder.listFiles();
        for (File file : files == null ? new File[0] : files) {
            if (file.isDirectory()) for (Map.Entry<String, String> e : tree(file).entrySet()) out.put(file.getName() + "/" + e.getKey(), e.getValue());
            else out.put(file.getName(), sha(Files.readAllBytes(file.toPath())));
        }
        return out;
    }

    static void write(File file, byte[] data) throws IOException {
        file.getParentFile().mkdirs();
        try (FileOutputStream out = new FileOutputStream(file)) { out.write(data); }
    }

    void delete() { delete(root); }

    static void delete(File file) {
        File[] files = file.listFiles();
        for (File child : files == null ? new File[0] : files) delete(child);
        file.delete();
    }

    static byte[] random(int seed, int bytes) {
        byte[] out = new byte[bytes];
        new Random(seed).nextBytes(out);
        return out;
    }

    static void put(byte[] data, int at, byte[] value) { System.arraycopy(value, 0, data, at, value.length); }

    static void putKey(byte[] spi, KeyPair pair) {
        byte[] modulus = ((RSAPublicKey) pair.getPublic()).getModulus().toByteArray();
        System.arraycopy(modulus, modulus.length - 256, spi, 0, 256);
        Arrays.fill(spi, 256, 512, (byte) 0);
        spi[511] = 3;
    }

    static byte[] env(String... variables) {
        ByteArrayOutputStream text = new ByteArrayOutputStream();
        for (String v : variables) { byte[] b = v.getBytes(ASCII); text.write(b, 0, b.length); text.write(0); }
        byte[] out = new byte[65536];
        put(out, 4, text.toByteArray());
        fixCrc(out);
        return out;
    }

    static void fixCrc(byte[] env) {
        CRC32 crc = new CRC32();
        crc.update(env, 4, 65532);
        for (int i = 0; i < 4; i++) env[i] = (byte) (crc.getValue() >>> (8 * i));
    }

    private static byte[] signed(byte[] env) {
        try { return signedEnv(env, key()); } catch (Exception impossible) { throw new AssertionError(impossible); }
    }

    static byte[] signedEnv(byte[] env, KeyPair pair) throws Exception {
        byte[] out = Arrays.copyOf(env, 131072);
        put(out, 65536, "Hisilicon_ADVCA_ImgHead_MagicNum".getBytes(ASCII));
        put(out, 65536 + 0x50, java.security.MessageDigest.getInstance("SHA-256").digest(env));
        put(out, 65536 + 0x74, sign(env, env.length, pair));
        return out;
    }

    static byte[] signedImage(byte[] body, KeyPair pair) throws Exception {
        int signature = 0x2000 + body.length;
        byte[] out = new byte[signature + 0x2000];
        put(out, 0, "Hisilicon_ADVCA_ImgHead_MagicNum".getBytes(ASCII));
        le32(out, 0x28, out.length);
        le32(out, 0x2c, 0x2000);
        le32(out, 0x30, signature);
        le32(out, 0x34, signature);
        le32(out, 0x38, 256);
        put(out, 0x2000, body);
        put(out, signature, sign(out, signature, pair));
        return out;
    }

    static byte[] sign(byte[] data, int count, KeyPair pair) throws Exception {
        Signature signer = Signature.getInstance("SHA256withRSA");
        signer.initSign(pair.getPrivate());
        signer.update(data, 0, count);
        return signer.sign();
    }

    static void le32(byte[] out, int at, int value) { for (int i = 0; i < 4; i++) out[at + i] = (byte) (value >>> (8 * i)); }

    static String sha(byte[] data) { return LiveUsbStockExportPolicy.sha256Hex(data); }
}
