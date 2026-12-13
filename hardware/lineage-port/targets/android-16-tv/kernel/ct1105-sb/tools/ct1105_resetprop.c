// SPDX-License-Identifier: Apache-2.0
/*
 * ct1105_resetprop.c - Minimal, safe in-place Bionic property updater for
 * existing read-only properties (e.g. ro.hardware.egl, ro.hardware.vulkan)
 * in /dev/__properties__ on Kaonmedia CT1105-SB Live-USB bring-up.
 *
 * Walks Bionic's exact prop_area (magic 0xfb62164c, version 0xfc6ed0ab)
 * ternary radix trie (prop_bt -> prop_info), verifies exact name match and
 * value capacity (< 92 bytes), and performs Bionic's atomic serial dirty-bit
 * + FUTEX_WAKE update protocol.
 */

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/futex.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#define PROP_AREA_MAGIC   0x504f5250U /* "PROP" */
#define PROP_AREA_VERSION 0xfc6ed0abU
#define PROP_VALUE_MAX    92U
#define K_LONG_FLAG       (1U << 16)

struct prop_area_hdr {
    uint32_t bytes_used;
    uint32_t serial;
    uint32_t magic;
    uint32_t version;
    uint32_t reserved[28];
};

struct prop_bt_node {
    uint32_t namelen;
    uint32_t prop;
    uint32_t left;
    uint32_t right;
    uint32_t children;
    char name[];
};

struct prop_info_rec {
    uint32_t serial;
    char value[PROP_VALUE_MAX];
    char name[];
};

static int cmp_prop_name(const char *one, uint32_t one_len, const char *two, uint32_t two_len) {
    if (one_len < two_len) return -1;
    if (one_len > two_len) return 1;
    return memcmp(one, two, one_len);
}

static void futex_wake_all(uint32_t *addr) {
    syscall(SYS_futex, addr, FUTEX_WAKE, INT_MAX, NULL, NULL, 0);
}

static struct prop_info_rec *find_in_area(uint8_t *map, size_t map_sz, const char *full_name) {
    if (map_sz < sizeof(struct prop_area_hdr) + sizeof(struct prop_bt_node)) return NULL;
    struct prop_area_hdr *hdr = (struct prop_area_hdr *)map;
    if (hdr->magic != PROP_AREA_MAGIC || hdr->version != PROP_AREA_VERSION) return NULL;

    size_t data_sz = map_sz - sizeof(struct prop_area_hdr);
    if (hdr->bytes_used > data_sz) return NULL;
    uint8_t *data = map + sizeof(struct prop_area_hdr);

    uint32_t cur_off = 0;
    const char *rem = full_name;

    for (;;) {
        const char *sep = strchr(rem, '.');
        uint32_t seg_len = sep ? (uint32_t)(sep - rem) : (uint32_t)strlen(rem);
        if (seg_len == 0) return NULL;

        if (cur_off + sizeof(struct prop_bt_node) > hdr->bytes_used) return NULL;
        struct prop_bt_node *parent = (struct prop_bt_node *)(data + cur_off);
        uint32_t node_off = __atomic_load_n(&parent->children, __ATOMIC_ACQUIRE);
        if (node_off == 0) return NULL;

        struct prop_bt_node *match = NULL;
        uint32_t guard = 0;
        while (node_off != 0 && guard++ < 4096) {
            if (node_off + sizeof(struct prop_bt_node) > hdr->bytes_used) return NULL;
            struct prop_bt_node *n = (struct prop_bt_node *)(data + node_off);
            if (node_off + sizeof(struct prop_bt_node) + n->namelen + 1 > hdr->bytes_used) return NULL;
            int c = cmp_prop_name(rem, seg_len, n->name, n->namelen);
            if (c == 0) {
                match = n;
                break;
            } else if (c < 0) {
                node_off = __atomic_load_n(&n->left, __ATOMIC_ACQUIRE);
            } else {
                node_off = __atomic_load_n(&n->right, __ATOMIC_ACQUIRE);
            }
        }
        if (!match) return NULL;

        if (!sep) {
            uint32_t poff = __atomic_load_n(&match->prop, __ATOMIC_ACQUIRE);
            if (poff == 0 || poff + sizeof(struct prop_info_rec) >= hdr->bytes_used) return NULL;
            struct prop_info_rec *pi = (struct prop_info_rec *)(data + poff);
            size_t max_name = hdr->bytes_used - (poff + sizeof(struct prop_info_rec));
            if (strnlen(pi->name, max_name) >= max_name) return NULL;
            if (strcmp(pi->name, full_name) != 0) return NULL;
            return pi;
        }
        cur_off = (uint32_t)((uint8_t *)match - data);
        rem = sep + 1;
    }
}

static int patch_prop_file(const char *path, const char *key, const char *val) {
    size_t val_len = strlen(val);
    if (val_len >= PROP_VALUE_MAX) return 0;

    int fd = open(path, O_RDWR | O_CLOEXEC);
    if (fd < 0) return 0;

    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size < (off_t)sizeof(struct prop_area_hdr)) {
        close(fd);
        return 0;
    }

    size_t sz = (size_t)st.st_size;
    uint8_t *map = (uint8_t *)mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (map == MAP_FAILED) return 0;

    int updated = 0;
    struct prop_info_rec *pi = find_in_area(map, sz, key);
    if (pi != NULL) {
        uint32_t old_serial = __atomic_load_n(&pi->serial, __ATOMIC_RELAXED);
        if ((old_serial & K_LONG_FLAG) == 0) {
            __atomic_store_n(&pi->serial, old_serial | 1U, __ATOMIC_RELEASE);
            memset(pi->value, 0, PROP_VALUE_MAX);
            memcpy(pi->value, val, val_len);
            uint32_t next_cnt = ((old_serial + 2U) & 0x00ffffffU) & ~1U;
            next_cnt &= ~K_LONG_FLAG;
            uint32_t new_serial = ((uint32_t)val_len << 24) | next_cnt;
            __atomic_store_n(&pi->serial, new_serial, __ATOMIC_RELEASE);
            futex_wake_all(&pi->serial);

            struct prop_area_hdr *hdr = (struct prop_area_hdr *)map;
            uint32_t ga = __atomic_load_n(&hdr->serial, __ATOMIC_RELAXED);
            __atomic_store_n(&hdr->serial, ga + 1U, __ATOMIC_RELEASE);
            futex_wake_all(&hdr->serial);
            msync(map, sz, MS_SYNC);
            updated = 1;
        }
    }
    munmap(map, sz);
    return updated;
}

static int scan_prop_dir(const char *dir_path, const char *key, const char *val) {
    DIR *d = opendir(dir_path);
    if (!d) return 0;
    int total = 0;
    struct dirent *de;
    char sub[512];
    while ((de = readdir(d)) != NULL) {
        if (strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0) continue;
        if (strcmp(de->d_name, "property_info") == 0) continue;
        snprintf(sub, sizeof(sub), "%s/%s", dir_path, de->d_name);
        struct stat st;
        if (stat(sub, &st) != 0) continue;
        if (S_ISDIR(st.st_mode)) {
            total += scan_prop_dir(sub, key, val);
        } else if (S_ISREG(st.st_mode)) {
            total += patch_prop_file(sub, key, val);
        }
    }
    closedir(d);
    return total;
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "Usage: %s <existing.prop.name> <new_value>\n", argv[0]);
        return 2;
    }
    const char *key = argv[1];
    const char *val = argv[2];
    if (strlen(val) >= PROP_VALUE_MAX) {
        fprintf(stderr, "[ct1105-resetprop] value too long (max %u)\n", PROP_VALUE_MAX - 1);
        return 2;
    }
    int n = scan_prop_dir("/dev/__properties__", key, val);
    if (n <= 0) {
        fprintf(stderr, "[ct1105-resetprop] property '%s' not found in /dev/__properties__\n", key);
        return 1;
    }
    printf("[ct1105-resetprop] updated '%s'='%s' (%d area(s))\n", key, val, n);
    return 0;
}
