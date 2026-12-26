package net.quber.afactorymode;

import android.os.Process;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.RandomAccessFile;

/**
 * Root helper started through app_process32 for eMMC reads beyond SystemBackupProtocol.DD_SEEK_LIMIT.
 * Copies exactly one validated range of /dev/block/mmcblk0* to stdout with 64-bit offsets; read-only.
 * Exit status 0 only after the whole range was read and written. stdout is closed before exiting and the
 * process ends with Runtime.halt (no shutdown hooks or finalizers); a daemon watchdog halts it after 20 s.
 */
public final class BlockReadMain {
    private static final long WATCHDOG_MS = 20000L;

    private BlockReadMain() { }

    public static void main(String[] args) {
        Thread watchdog = new Thread(new Runnable() {
            public void run() {
                try { Thread.sleep(WATCHDOG_MS); } catch (InterruptedException ignored) { }
                Runtime.getRuntime().halt(3);
            }
        }, "block-read-watchdog");
        watchdog.setDaemon(true);
        watchdog.start();
        int code = 1;
        try {
            if (args != null && args.length == 3 && Process.myUid() == 0
                    && args[1].matches("0|[1-9][0-9]{0,18}") && args[2].matches("[1-9][0-9]{0,7}")) {
                String name = args[0];
                long offset = Long.parseLong(args[1]);
                int length = Integer.parseInt(args[2]);
                SystemBackupProtocol.requireBlock(name, offset, length);
                byte[] data = new byte[length];
                RandomAccessFile file = new RandomAccessFile("/dev/block/" + name, "r");
                try {
                    file.seek(offset);
                    file.readFully(data);
                } finally {
                    file.close();
                }
                FileOutputStream out = new FileOutputStream(FileDescriptor.out);
                out.write(data);
                out.flush();
                out.close();
                code = 0;
            }
        } catch (Exception error) {
            code = 1;
        } catch (LinkageError error) {
            code = 1;
        }
        Runtime.getRuntime().halt(code);
    }
}
