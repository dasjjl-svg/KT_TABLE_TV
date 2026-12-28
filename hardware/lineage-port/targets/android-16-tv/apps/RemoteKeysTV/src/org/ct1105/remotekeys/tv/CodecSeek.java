package org.ct1105.remotekeys.tv;

import android.os.Process;
import android.os.SystemClock;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;

import java.io.FileDescriptor;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/** One local, volatile seek slot provisioned by the ROM. No network or media data. */
final class CodecSeek {
    private static final String SLOT = "/dev/ct1105-seek125/target";
    private static final long MAGIC = Ct1105SeekReceipt.MAGIC;
    private static final int START = 0x40000000;
    private static final int ID_MASK = START - 1;
    private static final int MAX_AGE = 1500;

    private static final String REPORT = "/dev/ct1105-seek125/completed";

    private static FileDescriptor open(int access) {
        return open(SLOT, access, 0660, 1006, 4096);
    }

    private static FileDescriptor open(String path, int access, int mode, int group, long size) {
        FileDescriptor fd = null;
        try {
            fd = Os.open(path, access | OsConstants.O_CLOEXEC | OsConstants.O_NONBLOCK
                    | OsConstants.O_NOFOLLOW, 0);
            StructStat s = Os.fstat(fd);
            if (OsConstants.S_ISREG(s.st_mode) && (s.st_mode & 0777) == mode
                    && s.st_uid == Process.myUid() && s.st_gid == group
                    && s.st_size == size && s.st_nlink == 1) return fd;
        } catch (Exception ignored) { /* ROM without the paired decoders. */ }
        close(fd);
        return null;
    }

    private static void close(FileDescriptor fd) {
        try { if (fd != null) Os.close(fd); } catch (Exception ignored) {}
    }

    static long arm(long origin, long goal, boolean paused) {
        if (origin < 0 || goal <= 0 || goal > 86400000L || Math.abs(goal - origin) != 10000)
            return 0;
        FileDescriptor fd = open(OsConstants.O_WRONLY);
        if (fd == null) return 0;
        try {
            long id = SystemClock.elapsedRealtimeNanos();
            long now = SystemClock.elapsedRealtime();
            int token = (int)id & ID_MASK;
            if (token == 0) return 0;
            long mode = paused ? 1L : 0L;
            ByteBuffer slot = ByteBuffer.allocate(Ct1105SeekReceipt.SIZE).order(ByteOrder.LITTLE_ENDIAN);
            slot.putLong(MAGIC).putLong(id).putLong(origin).putLong(goal).putLong(now).putLong(mode)
                    .putLong(MAGIC ^ id ^ origin ^ goal ^ now ^ mode).putInt(token);
            return Os.pwrite(fd, slot.array(), 0, slot.capacity(), 0) == slot.capacity() ? id : 0;
        } catch (Exception unavailable) {
            return 0;
        } finally {
            close(fd);
        }
    }

    // 2 means pre-roll was committed. It does NOT mean both output works succeeded.
    static int state(long id) {
        if (id == 0) return 0;
        FileDescriptor fd = open(OsConstants.O_RDONLY);
        if (fd == null) return 0;
        try {
            byte[] header = new byte[64];
            if (Os.pread(fd, header, 0, header.length, 0) != header.length) return 0;
            ByteBuffer slot = ByteBuffer.wrap(header).order(ByteOrder.LITTLE_ENDIAN);
            if (slot.getLong(0) != MAGIC || slot.getLong(8) != id) return 0;
            int token = (int)id & ID_MASK;
            int gate = slot.getInt(56);
            if (gate == (token | START)) return 2;
            long age = SystemClock.elapsedRealtime() - slot.getLong(32);
            return gate == token && age >= 0 && age < MAX_AGE ? 1 : 0;
        } catch (Exception unavailable) {
            return 0;
        } finally {
            close(fd);
        }
    }

    static Ct1105SeekReceipt completion(long id, long goal, boolean paused, boolean publish) {
        if (id == 0) return null;
        FileDescriptor fd = open(OsConstants.O_RDONLY);
        if (fd == null) return null;
        try {
            byte[] bytes = new byte[Ct1105SeekReceipt.SIZE];
            if (Os.pread(fd, bytes, 0, bytes.length, 0) != bytes.length) return null;
            Ct1105SeekReceipt receipt = Ct1105SeekReceipt.parse(bytes, SystemClock.elapsedRealtime());
            if (receipt == null || receipt.id != id || receipt.goalMs != goal
                    || receipt.paused != paused) return null;
            if (!publish) return receipt;
            // The system server can read this copy, never the writable codec command page.
            // A ROM without the optional clock continues using the controller's own anchor.
            FileDescriptor report = open(REPORT, OsConstants.O_WRONLY, 0640, 1000, bytes.length);
            if (report != null) {
                try { Os.pwrite(report, bytes, 0, bytes.length, 0); }
                catch (Exception ignored) {}
                finally { close(report); }
            }
            return receipt;
        } catch (Exception unavailable) {
            return null;
        } finally {
            close(fd);
        }
    }

    static void cancel(long id) {
        if (id == 0 || state(id) != 1) return;
        FileDescriptor fd = open(OsConstants.O_WRONLY);
        if (fd == null) return;
        try {
            // A new command replaces this whole record. Only the main thread writes requests.
            Os.pwrite(fd, new byte[8], 0, 8, 0);
        } catch (Exception ignored) {
        } finally {
            close(fd);
        }
    }
}
