package org.ct1105.homepanel.tv;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import java.util.stream.Stream;

public final class UsbPlaylistTest {
    public static void run() {
        try {
            Path temp = Files.createTempDirectory("usb-test");
            try {
                Path root = Files.createDirectory(temp.resolve("disk"));
                for (String name : new String[] {"02.Mp3", "01.wav", "가요/곡.flac", "Android/test.ogg",
                        "$RECYCLE.BIN/deleted.wav", "System Volume Information/hidden.flac",
                        ".trash/bad.wav", "._01.wav", "ignore.m3u", "x.mp3.foo", "private/.nomedia", "private/a.aac",
                        ".trash/movie.mp4", "._movie.mkv", "Android/media.mp4", "$RECYCLE.BIN/deleted.avi",
                        "System Volume Information/hidden.ts", "private/folder/movie.mkv", "movie.mp4.part",
                        ".cache/tiny.jpeg", "._cover.jpg", "Android/pic.png", "$RECYCLE.BIN/deleted.bmp",
                        "System Volume Information/hidden.gif", "private/photos/skip.webp", "image.jpg.url",
                        "playlist.m3u8", "subtitles.srt", "mp4", "noextension"}) {
                    Path track = root.resolve(name);
                    Files.createDirectories(track.getParent());
                    Files.write(track, new byte[] {1});
                }
                List<File> expectedVideos = new ArrayList<>();
                for (String name : new String[] {"a.MkV", "B.MP4", "clips/01.m4v", "clips/02.avi", "clips/03.ts",
                        "clips/04.m2ts", "clips/05.MOV", "clips/06.webm", "clips/07.mpg", "clips/08.mpeg",
                        "clips/09.flv", "clips/10.wmv", "clips/11.3gp", "clips/12.mts", "clips/13.m2t",
                        "clips/14.3g2", "clips/15.ogv", "clips/16.vob", "영화/한글 제목.2026.mp4"}) {
                    Path video = root.resolve(name);
                    Files.createDirectories(video.getParent());
                    Files.write(video, new byte[] {1});
                    expectedVideos.add(video.toFile());
                }
                List<File> expectedPhotos = new ArrayList<>();
                for (String name : new String[] {"cover.jpg", "Photos/01.JpEg", "Photos/02.jpe", "Photos/03.png",
                        "Photos/04.webp", "Photos/05.GIF", "Photos/06.bmp", "Photos/07.heif", "Photos/08.HEIC",
                        "사진/봄 여행.2026.avif"}) {
                    Path photo = root.resolve(name);
                    Files.createDirectories(photo.getParent());
                    Files.write(photo, new byte[] {1});
                    expectedPhotos.add(photo.toFile());
                }
                Files.createFile(root.resolve("empty.opus"));
                Files.createFile(root.resolve("empty.mp4"));
                Files.createFile(root.resolve("empty.jpg"));
                Files.createDirectory(root.resolve("directory.png"));
                Files.createDirectory(root.resolve("directory.mkv"));
                Files.createSymbolicLink(root.resolve("link.mp3"), root.resolve("02.Mp3"));
                Files.createSymbolicLink(root.resolve("link.mp4"), Files.write(temp.resolve("outside.mp4"), new byte[] {1}));
                Files.createSymbolicLink(root.resolve("link.jpg"), Files.write(temp.resolve("outside.jpg"), new byte[] {1}));
                Files.createSymbolicLink(root.resolve("escape"), temp);
                List<File> expected = Arrays.asList(root.resolve("01.wav").toFile(),
                        root.resolve("02.Mp3").toFile(), root.resolve("가요/곡.flac").toFile());
                if (!UsbPlaylist.scan(root.toFile()).equals(expected)) throw new AssertionError("USB tracks");
                if (!UsbPlaylist.videos(root.toFile()).equals(expectedVideos)) throw new AssertionError("USB videos");
                if (!UsbPlaylist.photos(root.toFile()).equals(expectedPhotos)) throw new AssertionError("USB photos");
                Files.createFile(root.resolve(".nomedia"));
                if (!UsbPlaylist.scan(root.toFile()).isEmpty()) throw new AssertionError(".nomedia");
                if (!UsbPlaylist.videos(root.toFile()).isEmpty()) throw new AssertionError(".nomedia videos");
                if (!UsbPlaylist.photos(root.toFile()).isEmpty()) throw new AssertionError(".nomedia photos");
            } finally {
                try (Stream<Path> files = Files.walk(temp)) {
                    for (Path f : (Iterable<Path>) files.sorted(Comparator.reverseOrder())::iterator) Files.delete(f);
                }
            }
        } catch (IOException e) {
            throw new AssertionError(e);
        }
    }
}
