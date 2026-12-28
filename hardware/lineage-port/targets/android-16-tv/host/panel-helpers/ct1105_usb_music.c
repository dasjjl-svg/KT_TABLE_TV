// SPDX-License-Identifier: Apache-2.0
// CT1105-SB eMMC build only. The USB disk isn't managed by vold on this image.
// Production: ct1105_usb_music HOME_UID
// -DCT1105_USB_TEST_LOOP: ct1105_usb_music HOME_UID /dev/block/loopN
// Test builds accept only a loop backed by /data/local/tmp/ct1105-usb-test.img.
#define _FILE_OFFSET_BITS 64
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#ifndef CT1105_USB_HOST_TEST
#include <linux/mount.h>
#include <sys/mount.h>
#include <sys/system_properties.h>
#define SYS "/sys/block/"
#endif

#define TARGET "/mnt/ct1105-music"
#define SERVICE "org.ct1105.homepanel.tv/.UsbMusicService"
#define BLOCK "/dev/block/"
#define TEST_IMAGE "/data/local/tmp/ct1105-usb-test.img"

static unsigned home_uid;
static volatile sig_atomic_t quitting;

static unsigned parse_uid(const char *arg) {
    if (strlen(arg) != 5 || arg[0] != '1' || strspn(arg, "0123456789") != 5) return 0;
    return (unsigned)atoi(arg);
}

#ifdef CT1105_USB_TEST_LOOP
static bool test_device(const char *path) {
    const char prefix[] = BLOCK "loop";
    if (strncmp(path, prefix, sizeof(prefix) - 1)) return false;
    const char *number = path + sizeof(prefix) - 1;
    return *number && strlen(number) <= 5 && strspn(number, "0123456789") == strlen(number);
}
#else
static bool usb_disk(const char *name, const char *path) {
    if (strlen(name) != 3 || strncmp(name, "sd", 2) || name[2] < 'a' || name[2] > 'z')
        return false;
    if (strncmp(path, "/sys/devices/platform/", sizeof("/sys/devices/platform/") - 1))
        return false;
    const char *bus = strstr(path, ".usb/usb");
    if (!bus) return false;
    bus += strlen(".usb/usb");
    size_t digits = strspn(bus, "0123456789");
    const char *block = strstr(bus, "/block/");
    return digits && bus[digits] == '/' && block && !strcmp(block + 7, name);
}

static int partition_number(const char *disk, const char *name) {
    if (strncmp(disk, name, 3)) return 0;
    const char *n = name + 3;
    if (!*n || *n == '0' || strlen(n) > 3 || strspn(n, "0123456789") != strlen(n))
        return 0;
    return atoi(n);
}

// A Mac-created GPT stick may have a small FAT EFI volume before the music.
static bool efi_partition(const char *disk, int number) {
    char path[96], line[256];
    snprintf(path, sizeof(path), SYS "%s/%s%d/uevent", disk, disk, number);
    FILE *f = fopen(path, "re");
    if (!f) return false;
    bool efi = false;
    while (fgets(line, sizeof(line), f)) {
        line[strcspn(line, "\r\n")] = 0;
        if (!strcasecmp(line, "PARTNAME=EFI System Partition") || !strcasecmp(line, "PARTNAME=EFI")) {
            efi = true;
            break;
        }
    }
    fclose(f);
    return efi;
}
#endif

// Linux diskseq changes even when a replacement stick immediately reuses sda.
static unsigned long long sequence(const char *name) {
    char path[128];
    snprintf(path, sizeof(path), SYS "%s/diskseq", name);
    FILE *f = fopen(path, "re");
    unsigned long long seq = 0;
    if (f) {
        if (fscanf(f, "%llu", &seq) != 1) seq = 0;
        fclose(f);
    }
    return seq;
}

// Read the OEM field from the same open device that will be mounted. Never
// send FAT options to NTFS3 or attempt recovery on an unreadable NTFS volume.
static bool mount_volume(int fd) {
    char oem[8], path[48], options[96];
    if (pread(fd, oem, sizeof(oem), 3) != sizeof(oem)) return false;
    snprintf(path, sizeof(path), "/proc/self/fd/%d", fd);
    snprintf(options, sizeof(options), "uid=%u,gid=%u,fmask=0177,dmask=0077",
             home_uid, home_uid);
    const unsigned long flags = MS_RDONLY | MS_NODEV | MS_NOSUID | MS_NOEXEC | MS_SILENT;
    if (!memcmp(oem, "NTFS    ", sizeof(oem))) {
        // NTFS reparse points can expose symlinks outside the music tree.
        strcat(options, ",iocharset=utf8");
        return !mount(path, TARGET, "ntfs3", flags | MS_NOSYMFOLLOW, options);
    }
    if (!mount(path, TARGET, "exfat", flags, options)) return true;
    strcat(options, ",utf8=1");
    return !mount(path, TARGET, "vfat", flags, options);
}

#ifndef CT1105_USB_HOST_TEST
static bool internal_boot(void) {
    struct stat data, block;
    char suffix[PROP_VALUE_MAX];
    return __system_property_get("ro.boot.fstab_suffix", suffix) > 0 &&
           !strcmp(suffix, "bigfish") && !stat("/data", &data) &&
           !stat(BLOCK "mmcblk0p19", &block) && S_ISBLK(block.st_mode) &&
           data.st_dev == block.st_rdev;
}

static bool service(bool start) {
    pid_t child = fork();
    if (child < 0) return false;
    if (child == 0) {
        alarm(10);
        execl("/system/bin/am", "am", start ? "start-foreground-service" : "stopservice",
              "--user", "0", "-n", SERVICE, (char *)NULL);
        _exit(127);
    }
    int status;
    while (waitpid(child, &status, 0) < 0)
        if (errno != EINTR) return false;
    return WIFEXITED(status) && WEXITSTATUS(status) == 0;
}

// O_EXCL on the whole disk fails when any partition is mounted or claimed.
// Never hold the exclusive descriptor across mount(2), which claims it itself.
static bool unclaimed(const char *disk) {
    char path[96];
    snprintf(path, sizeof(path), BLOCK "%s", disk);
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK | O_EXCL);
    if (fd < 0) return false;
    close(fd);
    return true;
}

static bool mount_audio(const char *name, unsigned long long seq, dev_t *device) {
    char path[96];
    snprintf(path, sizeof(path), BLOCK "%s", name);
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return false;
    struct stat st;
    unsigned long long actual;
    bool ok = !fstat(fd, &st) && S_ISBLK(st.st_mode) &&
              !ioctl(fd, BLKGETDISKSEQ, &actual) && actual == seq;
#ifdef CT1105_USB_TEST_LOOP
    char backing[128];
    snprintf(path, sizeof(path), SYS "%s/loop/backing_file", name);
    FILE *f = fopen(path, "re");
    ok = ok && f && fgets(backing, sizeof(backing), f) && !strcmp(backing, TEST_IMAGE "\n");
    if (f) fclose(f);
#endif
    if (ok) ok = mount_volume(fd);
    if (ok) *device = st.st_rdev;
    close(fd);
    return ok;
}

static bool detach(dev_t device) {
    struct stat st;
    if (lstat(TARGET, &st) || st.st_dev != device) return true;
    return !umount2(TARGET, MNT_DETACH | UMOUNT_NOFOLLOW);
}

// WSL metadata on NTFS can override the requested uid and permission masks.
static bool private_root(dev_t device) {
    struct stat st;
    return !lstat(TARGET, &st) && st.st_dev == device && S_ISDIR(st.st_mode) &&
           st.st_uid == home_uid && !(st.st_mode & 0077) && (st.st_mode & 0500) == 0500;
}
#endif

struct watcher {
    char disk[24];
    unsigned long long seq;
    dev_t device;
};

static bool begin(struct watcher *w, const char *disk, unsigned long long seq) {
    if (!seq || !unclaimed(disk)) return false;
    bool mounted = false;
#ifdef CT1105_USB_TEST_LOOP
    mounted = mount_audio(disk, seq, &w->device);
#else
    char path[96];
    snprintf(path, sizeof(path), SYS "%s", disk);
    DIR *dir = opendir(path);
    if (!dir) return false;
    bool parts[256] = {false};
    bool partitioned = false;
    struct dirent *item;
    while ((item = readdir(dir))) {
        int n = partition_number(disk, item->d_name);
        if (!n) continue;
        partitioned = true;
        if (n < 256) parts[n] = true;
    }
    closedir(dir);
    for (int n = 1; !mounted && n < 256; ++n) {
        if (!parts[n] || efi_partition(disk, n)) continue;
        snprintf(path, sizeof(path), "%s%d", disk, n);
        mounted = mount_audio(path, seq, &w->device);
    }
    if (!partitioned) mounted = mount_audio(disk, seq, &w->device);
#endif
    if (!mounted) return false;
    snprintf(w->disk, sizeof(w->disk), "%s", disk);
    w->seq = seq;
    if (quitting || sequence(disk) != seq || !private_root(w->device) || !service(true)) {
        if (!detach(w->device)) quitting = 1;
        w->seq = 0;
        return false;
    }
    fprintf(stderr, "ct1105-usb-music: mounted %s read-only\n", disk);
    return true;
}

static bool end(struct watcher *w) {
    if (!w->seq) return true;
    service(false);
    if (!detach(w->device)) return false;
    w->seq = 0;
    return true;
}

#ifndef CT1105_USB_HOST_TEST
static void stop(int sig) {
    (void)sig;
    quitting = 1;
}

int main(int argc, char **argv) {
#ifdef CT1105_USB_TEST_LOOP
    if (argc != 3 || !test_device(argv[2])) return 2;
    const char *loop = argv[2] + strlen(BLOCK);
#else
    if (argc != 2) return 2;
    struct probe { unsigned long long seq; unsigned tries; } probes[26] = {{0}};
#endif
    home_uid = parse_uid(argv[1]);
    if (!home_uid || getuid() != 0 || !internal_boot()) return 2;
    int lock = open("/dev/.ct1105-music.lock", O_CREAT | O_CLOEXEC | O_NOFOLLOW | O_RDWR, 0600);
    if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB)) return 1;
    struct stat root, target;
    if ((mkdir(TARGET, 0700) && errno != EEXIST) ||
        stat("/mnt", &root) || lstat(TARGET, &target) ||
        !S_ISDIR(target.st_mode) || target.st_uid || (target.st_mode & 0022) ||
        root.st_dev != target.st_dev) return 1;
    signal(SIGTERM, stop);
    signal(SIGINT, stop);
    signal(SIGHUP, stop);
    struct watcher w = {0};
#ifdef CT1105_USB_TEST_LOOP
    if (!begin(&w, loop, sequence(loop))) return 1;
#endif
    while (!quitting) {
        if (w.seq) {
            if (sequence(w.disk) != w.seq && !end(&w)) return 1;
        } else {
#ifdef CT1105_USB_TEST_LOOP
            break;
#else
            DIR *dir = opendir(SYS);
            if (!dir) return 1;
            struct dirent *item;
            while (!quitting && (item = readdir(dir))) {
                const char *name = item->d_name;
                if (strlen(name) != 3 || strncmp(name, "sd", 2)) continue;
                char path[64], resolved[PATH_MAX];
                snprintf(path, sizeof(path), SYS "%s", name);
                if (!realpath(path, resolved) || !usb_disk(name, resolved)) continue;
                unsigned long long seq = sequence(name);
                if (!seq) continue;
                struct probe *probe = &probes[name[2] - 'a'];
                if (probe->seq != seq) {
                    *probe = (struct probe){seq, 0};
                    // Allow ueventd to finish creating the partition nodes.
                    usleep(300000);
                }
                // Bound retries on unsupported filesystems and busy devices.
                if (probe->tries >= 3 || quitting || sequence(name) != seq) continue;
                ++probe->tries;
                if (begin(&w, name, seq)) break;
            }
            closedir(dir);
#endif
        }
        if (!quitting) sleep(w.seq ? 1 : 2);
    }
    return end(&w) ? 0 : 1;
}
#endif
