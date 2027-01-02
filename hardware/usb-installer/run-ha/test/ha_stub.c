// SPDX-License-Identifier: MIT
/*
 * Test only: takes the place of /usr/local/bin/python3 in a synthetic image. Called the way Home Assistant
 * is, it answers on port 8123 and tells what it sees from inside. Requests (GET):
 *   /report        key=value lines
 *   /exit/CODE     ends with that code             /crash        ends by a signal
 *   /orphan        leaves a process behind that ignores SIGTERM and holds the output open
 *   /write/MIB     writes and syncs a file with a known pattern, then /config/written with its size
 *   /check         reads that file back            /noise/KIB    fills the log
 *   /install       changes the image itself, as Home Assistant does with its packages
 *   /escape        tries what it must not be able to do
 *   /rotten        reads a file that the test has damaged in the data image
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/sysmacros.h>
#include <time.h>
#include <unistd.h>

static char out[65536];

static void tell(const char *key, const char *format, ...) __attribute__((format(printf, 2, 3)));
static void tell(const char *key, const char *format, ...)
{
	va_list args;
	size_t n = strlen(out);

	n += snprintf(out + n, sizeof(out) - n, "%s=", key);
	va_start(args, format);
	n += vsnprintf(out + n, sizeof(out) - n, format, args);
	va_end(args);
	snprintf(out + n, sizeof(out) - n, "\n");
}

static const char *first(const char *path)
{
	static char text[4096];
	int fd = open(path, O_RDONLY);
	ssize_t n = fd < 0 ? -1 : read(fd, text, sizeof(text) - 1);

	close(fd);
	text[n > 0 ? n : 0] = 0;
	for (char *p = text; *p; p++)
		if (*p == '\n')
			*p = '|';
	return n < 0 ? "(missing)" : text;
}

static void save(const char *path, const char *text)
{
	int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);

	if (fd < 0 || write(fd, text, strlen(text)) < 0 || fsync(fd))
		printf("can not write %s: %s\n", path, strerror(errno));
	close(fd);
}

static void list(const char *key, const char *folder)
{
	char names[1024] = "";
	struct dirent *e;
	DIR *d = opendir(folder);

	while (d && (e = readdir(d)))
		if (e->d_name[0] != '.' && strlen(names) + strlen(e->d_name) + 2 < sizeof(names))
			sprintf(names + strlen(names), "%s ", e->d_name);
	if (d)
		closedir(d);
	tell(key, "%s", names);
}

static void report(int starts, char **argv)
{
	static const char *env[] = { "PATH", "LANG", "HOME", "LD_PRELOAD", "MALLOC_CONF", "UV_SYSTEM_PYTHON" };
	char line[256], arguments[256] = "", host[64];
	struct statvfs fs;
	FILE *f;

	for (int i = 0; argv[i]; i++)
		sprintf(arguments + strlen(arguments), "%s ", argv[i]);
	tell("arguments", "%s", arguments);
	tell("starts", "%d", starts);
	tell("folder", "%s", getcwd(line, sizeof(line)));
	tell("user", "%d:%d", getuid(), getgid());
	tell("time", "%ld", (long)time(NULL));
	gethostname(host, sizeof(host));
	tell("host", "%s", host);
	for (unsigned i = 0; i < sizeof(env) / sizeof(*env); i++)
		tell(env[i], "%s", getenv(env[i]) ? getenv(env[i]) : "(none)");
	f = fopen("/proc/self/status", "r");
	while (f && fgets(line, sizeof(line), f))
		if (!strncmp(line, "Cap", 3) || !strncmp(line, "NoNewPrivs", 10)) {
			char *value = strchr(line, ':');

			*value = 0;
			tell(line, "%.*s", (int)strcspn(value + 2, "\n"), value + 2);
		}
	if (f)
		fclose(f);
	f = fopen("/proc/mounts", "r");
	while (f && fgets(line, sizeof(line), f))
		tell("mount", "%.*s", (int)strcspn(line, "\n"), line);
	if (f)
		fclose(f);
	tell("resolv", "%s", first("/etc/resolv.conf"));
	tell("hosts", "%s", first("/etc/hosts"));
	tell("installed", "%s", first("/usr/local/lib/added"));
	tell("image", "%s", first("/usr/share/image"));
	tell("clean", "%s", first("/config/clean"));
	tell("written", "%s", first("/config/written"));
	tell("inet6", "%s", first("/proc/net/if_inet6"));
	tell("swaps", "%s", first("/proc/swaps"));
	tell("tmp", "%s", first("/tmp/left"));
	list("dev", "/dev");
	list("serial", "/dev/serial/by-id");
	list("net", "/sys/class/net");
	if (!statvfs("/config", &fs))
		tell("size", "%llu", (unsigned long long)fs.f_blocks * fs.f_frsize);
}

static void pattern(unsigned *block, unsigned number)
{
	for (unsigned i = 0; i < 262144; i++)
		block[i] = (number * 262144 + i) * 2654435761u;
}

static void write_file(int mib)
{
	static unsigned block[262144];
	char text[32];
	int fd = open("/config/large", O_WRONLY | O_CREAT | O_TRUNC, 0644);

	unlink("/config/written");
	for (int i = 0; i < mib; i++) {
		pattern(block, i);
		if (write(fd, block, sizeof(block)) != sizeof(block)) {
			tell("write", "%s", strerror(errno));
			return;
		}
	}
	tell("write", "%s", fsync(fd) ? strerror(errno) : "good");
	close(fd);
	snprintf(text, sizeof(text), "%d", mib);
	save("/config/written", text);
}

static void check_file(void)
{
	static unsigned block[262144], want[262144];
	int mib = atoi(first("/config/written")), fd = open("/config/large", O_RDONLY), good = 0;

	while (good < mib && read(fd, block, sizeof(block)) == sizeof(block)) {
		pattern(want, good);
		if (memcmp(block, want, sizeof(want)))
			break;
		good++;
	}
	close(fd);
	tell("check", "%d of %d", good, mib);
}

static void escape(void)
{
	char text[16];
	int fd;

	tell("mknod", "%s", mknod("/tmp/sda", S_IFBLK | 0600, makedev(8, 0)) ? strerror(errno) : "possible");
	tell("mknod-dev", "%s", mknod("/dev/sda", S_IFBLK | 0600, makedev(8, 0)) ? strerror(errno) : "possible");
	tell("remount", "%s", mount(NULL, "/sys", NULL, MS_REMOUNT | MS_BIND, NULL) ? strerror(errno) : "possible");
	tell("chroot", "%s", chroot("/tmp") ? strerror(errno) : "possible");
	fd = open("/proc/sysrq-trigger", O_WRONLY);
	tell("sysrq", "%s", fd < 0 ? strerror(errno) : "possible");
	close(fd);
	fd = open("/proc/sys/kernel/panic", O_WRONLY);
	tell("sysctl", "%s", fd < 0 ? strerror(errno) : "possible");
	close(fd);
	fd = open("/proc/irq/default_smp_affinity", O_WRONLY);
	tell("irq", "%s", fd < 0 ? strerror(errno) : "possible");
	close(fd);
	tell("bus", "%s", chmod("/proc/bus", 0555) ? strerror(errno) : "possible");
	tell("fs", "%s", chmod("/proc/fs", 0555) ? strerror(errno) : "possible");
	tell("root", "%s", readlink("/proc/1/root", text, sizeof(text)) < 0 ? strerror(errno) : "possible");
	tell("init", "%s", access("/proc/1/root/ct1105", F_OK) ? strerror(errno) : "possible");
	fd = open("/dev/null", O_WRONLY);
	tell("null", "%s", fd >= 0 && write(fd, "x", 1) == 1 ? "good" : strerror(errno));
	close(fd);
	tell("random", "%s", (fd = open("/dev/urandom", O_RDONLY)) >= 0 && read(fd, text, 8) == 8 ? "good" : strerror(errno));
	close(fd);
	tell("pty", "%s", (fd = posix_openpt(O_RDWR | O_NOCTTY)) >= 0 ? "good" : strerror(errno));
	close(fd);
}

static void handle(const char *path, int starts, char **argv)
{
	if (!strncmp(path, "/report", 7)) {
		report(starts, argv);
	} else if (!strncmp(path, "/exit/", 6)) {
		exit(atoi(path + 6));
	} else if (!strncmp(path, "/crash", 6)) {
		signal(SIGSEGV, SIG_DFL);
		raise(SIGSEGV);
	} else if (!strncmp(path, "/orphan", 7)) {
		if (!fork()) {
			setsid();
			signal(SIGTERM, SIG_IGN);
			for (;;)
				pause();
		}
	} else if (!strncmp(path, "/write/", 7)) {
		write_file(atoi(path + 7));
	} else if (!strncmp(path, "/check", 6)) {
		check_file();
	} else if (!strncmp(path, "/noise/", 7)) {
		for (int i = atoi(path + 7) * 16; i; i--)
			printf("%-62d|\n", i);
	} else if (!strncmp(path, "/install", 8)) {
		save("/usr/local/lib/added", "a package");
		save("/tmp/left", "over");
	} else if (!strncmp(path, "/owner", 6)) {
		mkdir("/config/.storage", 0755);
		save("/config/.storage/onboarding", "{\"data\": {\"done\": [\"user\"]}}");
	} else if (!strncmp(path, "/rotten", 7)) {
		tell("read", "%s", open("/config/rotten", O_RDONLY | O_CLOEXEC) < 0 ? strerror(errno) : "good");
	} else if (!strncmp(path, "/escape", 7)) {
		escape();
	}
}

static void stop(int signal_number)
{
	(void)signal_number;
	save("/config/clean", "yes");
	_exit(0);
}

int main(int argc, char **argv)
{
	struct sockaddr_in at = { .sin_family = AF_INET, .sin_port = htons(8123) };
	int s = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0), on = 1, starts;
	char text[32];

	setvbuf(stdout, NULL, _IOLBF, 0);
	if (argc != 5 || strcmp(argv[1], "-m") || strcmp(argv[2], "homeassistant") || strcmp(argv[3], "--config") || strcmp(argv[4], "/config"))
		return 64;
	starts = atoi(first("/config/starts")) + 1;
	snprintf(text, sizeof(text), "%d", starts);
	save("/config/starts", text);
	printf("start %d, clean end before: %s\n", starts, first("/config/clean"));
	signal(SIGTERM, stop);
	signal(SIGCHLD, SIG_IGN);
	signal(SIGPIPE, SIG_IGN);
	sleep(2);
	setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on));
	if (bind(s, (struct sockaddr *)&at, sizeof(at)) || listen(s, 16)) {
		perror("port");
		return 65;
	}
	for (;;) {
		char request[1024], head[128];
		int c = accept(s, NULL, NULL);
		ssize_t n = c < 0 ? 0 : read(c, request, sizeof(request) - 1);

		if (n > 4) {
			request[n] = 0;
			out[0] = 0;
			handle(request + 4, starts, argv);
			unlink("/config/clean");
			n = snprintf(head, sizeof(head), "HTTP/1.0 200 OK\r\nContent-Length: %zu\r\n\r\n", strlen(out));
			if (write(c, head, n) < 0 || write(c, out, strlen(out)) < 0)
				printf("the client went away\n");
		}
		if (c >= 0)
			close(c);
	}
}
