package net.quber.afactorymode;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;

/** Host only. Pass the extracted new and previous USB roots, in that order. */
public final class UsbInstallerReleaseTest {
    public static void main(String[] args) throws IOException {
        File usb = new File(args[0]), old = new File(args[1]);
        byte[] data = Files.readAllBytes(new File(usb, "ct1105/manifest.txt").toPath());
        UsbInstallerRelease.check(usb, data);
        reject(old, data);
        reject(usb, Files.readAllBytes(new File(old, "ct1105/manifest.txt").toPath()));
        data[0] ^= 1;
        reject(usb, data);
        System.out.println("Pinned USB release accepted, mismatched installer, old manifest and corruption rejected");
    }

    private static void reject(File root, byte[] data) {
        try { UsbInstallerRelease.check(root, data); }
        catch (IOException expected) { return; }
        throw new AssertionError("mixed or corrupt USB release accepted");
    }
}
