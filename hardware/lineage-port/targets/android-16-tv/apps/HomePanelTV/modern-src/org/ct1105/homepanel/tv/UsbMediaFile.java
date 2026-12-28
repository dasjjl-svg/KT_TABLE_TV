package org.ct1105.homepanel.tv;

import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;

import java.io.File;
import java.io.FileDescriptor;
import java.io.IOException;
import java.nio.file.Path;

/** Open only scanned files from the current read-only mount. The caller owns the descriptor. */
final class UsbMediaFile {
    static FileDescriptor open(File file, long device) throws IOException {
        Path path = file.toPath();
        if (!path.startsWith(UsbPlaylist.ROOT.toPath()) || !path.equals(path.normalize()))
            throw new IOException("Outside USB mount");
        try {
            // NTFS is mounted nosymfollow. Also refuse links at the final path component.
            FileDescriptor fd = Os.open(file.getPath(), OsConstants.O_RDONLY | OsConstants.O_NOFOLLOW
                    | OsConstants.O_CLOEXEC | OsConstants.O_NONBLOCK, 0);
            boolean accepted = false;
            try {
                StructStat stat = Os.fstat(fd);
                if (stat.st_dev != device || !OsConstants.S_ISREG(stat.st_mode) || stat.st_size <= 0)
                    throw new IOException("Not a regular file on the selected USB volume");
                accepted = true;
                return fd;
            } finally {
                if (!accepted) Os.close(fd);
            }
        } catch (ErrnoException unavailable) {
            throw new IOException("USB file unavailable", unavailable);
        }
    }

    private UsbMediaFile() {}
}
