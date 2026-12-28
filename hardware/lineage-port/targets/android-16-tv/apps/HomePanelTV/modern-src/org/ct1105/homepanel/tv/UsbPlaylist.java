package org.ct1105.homepanel.tv;

import java.io.File;
import java.io.IOException;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.function.Predicate;

/** A snapshot of one read-only USB volume. Never follow links or interpret playlists as URLs. */
final class UsbPlaylist {
    static final File ROOT = new File("/mnt/ct1105-music");
    private static final int LIMIT = 10000;

    static List<File> scan(File mount) throws IOException {
        return scan(mount, UsbPlaylist::isAudio);
    }

    static List<File> videos(File mount) throws IOException {
        return scan(mount, UsbPlaylist::isVideo);
    }

    static List<File> photos(File mount) throws IOException {
        return scan(mount, UsbPlaylist::isPhoto);
    }

    private static List<File> scan(File mount, Predicate<String> acceptsExtension) throws IOException {
        List<File> tracks = new ArrayList<>();
        Files.walkFileTree(mount.toPath(), Collections.emptySet(), 32, new SimpleFileVisitor<Path>() {
            @Override public FileVisitResult preVisitDirectory(Path path, BasicFileAttributes attrs) {
                if (Thread.currentThread().isInterrupted()) return FileVisitResult.TERMINATE;
                String name = path.getFileName().toString();
                if (name.startsWith(".") || name.equalsIgnoreCase("Android")
                        || name.equalsIgnoreCase("System Volume Information")
                        || name.equalsIgnoreCase("$RECYCLE.BIN") || Files.exists(path.resolve(".nomedia"))) {
                    return FileVisitResult.SKIP_SUBTREE;
                }
                return FileVisitResult.CONTINUE;
            }

            @Override public FileVisitResult visitFile(Path path, BasicFileAttributes attrs) {
                if (Thread.currentThread().isInterrupted()) return FileVisitResult.TERMINATE;
                String name = path.getFileName().toString();
                int dot = name.lastIndexOf('.');
                if (attrs.isRegularFile() && attrs.size() > 0 && !name.startsWith(".")
                        && dot > 0 && acceptsExtension.test(name.substring(dot + 1).toLowerCase(Locale.ROOT))) {
                    tracks.add(path.toFile());
                }
                return tracks.size() < LIMIT ? FileVisitResult.CONTINUE : FileVisitResult.TERMINATE;
            }

            @Override public FileVisitResult visitFileFailed(Path path, IOException failure) {
                return FileVisitResult.CONTINUE;
            }
        });
        tracks.sort((a, b) -> {
            int cmp = a.getPath().compareToIgnoreCase(b.getPath());
            return cmp != 0 ? cmp : a.compareTo(b);
        });
        return tracks;
    }

    private static boolean isAudio(String extension) {
        switch (extension) {
            case "mp3": case "m4a": case "flac": case "wav": case "aac":
            case "ogg": case "oga": case "opus": return true;
            default: return false;
        }
    }

    private static boolean isVideo(String extension) {
        switch (extension) {
            case "mkv": case "mp4": case "m4v": case "avi": case "mov": case "webm":
            case "ts": case "m2ts": case "mts": case "m2t": case "mpg": case "mpeg":
            case "flv": case "wmv": case "3gp": case "3g2": case "ogv": case "vob": return true;
            default: return false;
        }
    }

    private static boolean isPhoto(String extension) {
        switch (extension) {
            case "jpg": case "jpeg": case "jpe": case "png": case "webp": case "gif":
            case "bmp": case "heif": case "heic": case "avif": return true;
            default: return false;
        }
    }

    private UsbPlaylist() {}
}
