/*
 * kexecctl - on-device helper for crosbreaker/kexec (kexec_mod).
 *
 * Runs as root (in practice through the CVE-2026-43499 payload helper):
 *   kexecctl modload <module.ko> [param=value ...]
 *   kexecctl load --entry HEX <file>=<phys> ...
 *   kexecctl unload
 *   kexecctl loaded
 *   kexecctl exec
 *
 * Wire contract with kexec_mod (kernel/kexec_drv.c @ d7dfa9c1):
 *   /dev/kexec ioctl 0x45584542 (LINUX_REBOOT_CMD_KEXEC - 1) takes
 *   { unsigned long entry; unsigned long nr_segs;
 *     struct kexec_segment *segs; unsigned long flags; }
 *   and calls sys_kexec_load(). nr_segs == 0 unloads the loaded image.
 *   /dev/kexec ioctl 0x45584543 calls kernel_kexec().
 *   /sys/kernel/kexec_loaded prints 1 while kimage is installed.
 *
 * Build static for aarch64 (scripts/tempboot-kexec does it).
 */
#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#define KEXEC_DEV "/dev/kexec"
#define KEXEC_LOADED_PATH "/sys/kernel/kexec_loaded"
#define KEXEC_IOCTL_LOAD 0x45584542UL
#define KEXEC_IOCTL_EXEC 0x45584543UL
#define KEXEC_SEGMENT_MAX 16
#define KEXEC_FLAGS_DEFAULT 0UL /* KEXEC_ARCH_DEFAULT */
#define MAX_MODULE_PARAMS 4096

struct kexec_segment {
	void *buf;
	unsigned long bufsz;
	unsigned long mem;
	unsigned long memsz;
};

struct kexec_load_args {
	unsigned long entry;
	unsigned long nr_segs;
	struct kexec_segment *segs;
	unsigned long flags;
};

struct loaded_segment {
	int fd;
	void *map;
	size_t map_len;
	struct kexec_segment seg;
};

static void usage(FILE *out, const char *argv0)
{
	fprintf(out,
		"usage: %s <command> [args]\n"
		"  modload <module.ko> [param=value ...]  load a module (finit_module)\n"
		"  load --entry HEX <file>=<phys> ...     load a kexec image (max %d segments)\n"
		"  unload                                 unload the loaded image\n"
		"  loaded                                 print 1 if loaded, else 0\n"
		"  exec                                   jump to the loaded image\n",
		argv0, KEXEC_SEGMENT_MAX);
}

static int parse_hex_ulong(const char *s, unsigned long *out)
{
	char *end = NULL;
	unsigned long long v;

	if (s == NULL || *s == '\0' || *s == '-')
		return -1;
	errno = 0;
	v = strtoull(s, &end, 16);
	if (errno != 0 || end == s || *end != '\0')
		return -1;
	if (v > (unsigned long long)ULONG_MAX)
		return -1;
	*out = (unsigned long)v;
	return 0;
}

static int open_kexec_dev(void)
{
	int fd = open(KEXEC_DEV, O_RDONLY | O_CLOEXEC);

	if (fd < 0)
		fprintf(stderr, "kexecctl: open %s: %s\n", KEXEC_DEV, strerror(errno));
	return fd;
}

static int cmd_modload(int argc, char **argv)
{
	const char *path;
	char params[MAX_MODULE_PARAMS];
	size_t used = 0;
	int fd;
	int i;
	long ret;

	if (argc < 1) {
		fprintf(stderr, "kexecctl: modload needs a module path\n");
		return 2;
	}
	path = argv[0];

	params[0] = '\0';
	for (i = 1; i < argc; i++) {
		size_t len = strlen(argv[i]);

		if (used + (used != 0 ? 1 : 0) + len >= sizeof(params)) {
			fprintf(stderr, "kexecctl: module parameters exceed %d bytes\n",
				MAX_MODULE_PARAMS - 1);
			return 2;
		}
		if (used != 0)
			params[used++] = ' ';
		memcpy(params + used, argv[i], len);
		used += len;
		params[used] = '\0';
	}

	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0) {
		fprintf(stderr, "kexecctl: open %s: %s\n", path, strerror(errno));
		return 1;
	}

#ifdef SYS_finit_module
	ret = syscall(SYS_finit_module, fd, params, 0);
#else
#error "SYS_finit_module is required (aarch64 Linux/Android)"
#endif
	if (ret != 0) {
		int err = errno;

		fprintf(stderr, "kexecctl: finit_module %s: %s (%d)\n",
			path, strerror(err), err);
		close(fd);
		return 1;
	}

	close(fd);
	printf("modload: %s ok\n", path);
	return 0;
}

static int cmd_load(int argc, char **argv)
{
	struct loaded_segment held[KEXEC_SEGMENT_MAX];
	struct kexec_segment segs[KEXEC_SEGMENT_MAX];
	struct kexec_load_args args;
	unsigned long entry = 0;
	int have_entry = 0;
	unsigned long page_size;
	long ps;
	int nsegs = 0;
	int i;
	int j;
	int fd;
	int ret;

	ps = sysconf(_SC_PAGESIZE);
	if (ps <= 0 || ((unsigned long)ps & ((unsigned long)ps - 1)) != 0) {
		fprintf(stderr, "kexecctl: bad page size from sysconf: %ld\n", ps);
		return 1;
	}
	page_size = (unsigned long)ps;

	for (i = 0; i < argc; i++) {
		const char *arg = argv[i];
		const char *eq;
		char *path;
		size_t path_len;
		unsigned long phys;
		struct stat st;
		size_t file_size;
		unsigned long bufsz;
		unsigned long memsz;
		unsigned long mend;
		void *map;
		int kfd;

		if (strcmp(arg, "--entry") == 0) {
			if (have_entry) {
				fprintf(stderr, "kexecctl: --entry given twice\n");
				return 2;
			}
			if (i + 1 >= argc || parse_hex_ulong(argv[i + 1], &entry) != 0 ||
			    entry == 0) {
				fprintf(stderr, "kexecctl: --entry needs a non-zero hex address\n");
				return 2;
			}
			have_entry = 1;
			i++;
			continue;
		}
		if (arg[0] == '-' && arg[1] == '-') {
			fprintf(stderr, "kexecctl: unknown option %s\n", arg);
			return 2;
		}

		eq = strrchr(arg, '=');
		if (eq == NULL || eq == arg || eq[1] == '\0') {
			fprintf(stderr, "kexecctl: segment must be <file>=<phys>: %s\n", arg);
			return 2;
		}
		if (nsegs >= KEXEC_SEGMENT_MAX) {
			fprintf(stderr, "kexecctl: at most %d segments\n", KEXEC_SEGMENT_MAX);
			return 2;
		}
		path_len = (size_t)(eq - arg);
		path = malloc(path_len + 1);
		if (path == NULL) {
			fprintf(stderr, "kexecctl: out of memory\n");
			return 1;
		}
		memcpy(path, arg, path_len);
		path[path_len] = '\0';
		if (parse_hex_ulong(eq + 1, &phys) != 0 || phys == 0) {
			fprintf(stderr, "kexecctl: %s: bad physical address %s\n", path, eq + 1);
			free(path);
			return 2;
		}

		kfd = open(path, O_RDONLY | O_CLOEXEC);
		if (kfd < 0) {
			fprintf(stderr, "kexecctl: open %s: %s\n", path, strerror(errno));
			free(path);
			return 1;
		}
		if (fstat(kfd, &st) != 0) {
			fprintf(stderr, "kexecctl: fstat %s: %s\n", path, strerror(errno));
			close(kfd);
			free(path);
			return 1;
		}
		if (!S_ISREG(st.st_mode) || st.st_size <= 0) {
			fprintf(stderr, "kexecctl: %s is not a non-empty regular file\n", path);
			close(kfd);
			free(path);
			return 1;
		}
		file_size = (size_t)st.st_size;
		if ((off_t)file_size != st.st_size || file_size > (size_t)ULONG_MAX) {
			fprintf(stderr, "kexecctl: %s is too large\n", path);
			close(kfd);
			free(path);
			return 1;
		}
		bufsz = (unsigned long)file_size;
		if (bufsz > ULONG_MAX - (page_size - 1)) {
			fprintf(stderr, "kexecctl: %s size overflows\n", path);
			close(kfd);
			free(path);
			return 1;
		}
		memsz = (bufsz + page_size - 1) & ~(page_size - 1);
		if (memsz == 0 || (memsz & (page_size - 1)) != 0) {
			fprintf(stderr, "kexecctl: %s rounded size is invalid\n", path);
			close(kfd);
			free(path);
			return 1;
		}
		if ((phys & (page_size - 1)) != 0) {
			fprintf(stderr,
				"kexecctl: %s: physical address 0x%lx is not %lu-byte page aligned\n",
				path, phys, page_size);
			close(kfd);
			free(path);
			return 2;
		}
		if (phys > ULONG_MAX - memsz) {
			fprintf(stderr, "kexecctl: %s: physical range overflows\n", path);
			close(kfd);
			free(path);
			return 2;
		}
		mend = phys + memsz;
		for (j = 0; j < nsegs; j++) {
			unsigned long pstart = held[j].seg.mem;
			unsigned long pend = pstart + held[j].seg.memsz;

			if (mend > pstart && phys < pend) {
				fprintf(stderr,
					"kexecctl: %s: physical range 0x%lx-0x%lx overlaps segment %d\n",
					path, phys, mend, j);
				close(kfd);
				free(path);
				return 2;
			}
		}

		map = mmap(NULL, file_size, PROT_READ, MAP_PRIVATE, kfd, 0);
		if (map == MAP_FAILED) {
			fprintf(stderr, "kexecctl: mmap %s: %s\n", path, strerror(errno));
			close(kfd);
			free(path);
			return 1;
		}
		held[nsegs].fd = -1; /* closed below; mapping pins the pages */
		held[nsegs].map = map;
		held[nsegs].map_len = file_size;
		held[nsegs].seg.buf = map;
		held[nsegs].seg.bufsz = bufsz;
		held[nsegs].seg.mem = phys;
		held[nsegs].seg.memsz = memsz;
		close(kfd);
		free(path);
		nsegs++;
	}

	if (!have_entry || entry == 0) {
		fprintf(stderr, "kexecctl: load needs --entry <hex>\n");
		for (i = 0; i < nsegs; i++)
			munmap(held[i].map, held[i].map_len);
		return 2;
	}
	if (nsegs == 0) {
		fprintf(stderr, "kexecctl: load needs at least one <file>=<phys> segment\n");
		return 2;
	}

	for (i = 0; i < nsegs; i++)
		segs[i] = held[i].seg;
	memset(&args, 0, sizeof(args));
	args.entry = entry;
	args.nr_segs = (unsigned long)nsegs;
	args.segs = segs;
	args.flags = KEXEC_FLAGS_DEFAULT;

	fd = open_kexec_dev();
	if (fd < 0) {
		ret = -1;
	} else {
		ret = ioctl(fd, KEXEC_IOCTL_LOAD, &args);
		if (ret < 0) {
			int err = errno;

			fprintf(stderr, "kexecctl: ioctl KEXEC_LOAD failed: %s (%d)\n",
				strerror(err), err);
			if (err == EPERM)
				fprintf(stderr,
					"kexecctl: EPERM: CAP_SYS_BOOT missing (run under the payload root) or kexec_load_disabled=1\n");
			else if (err == EINVAL)
				fprintf(stderr,
					"kexecctl: EINVAL: segment layout/flags rejected by kernel sanity checks\n");
			else if (err == EADDRNOTAVAIL)
				fprintf(stderr,
					"kexecctl: EADDRNOTAVAIL: unaligned/out-of-range physical destination\n");
			else if (err == EFAULT)
				fprintf(stderr, "kexecctl: EFAULT: kernel could not read the segment list\n");
			ret = -1;
		} else {
			ret = 0;
		}
		close(fd);
	}

	for (i = 0; i < nsegs; i++)
		munmap(held[i].map, held[i].map_len);

	if (ret != 0)
		return 1;
	printf("load: entry 0x%lx, %d segment(s) ok\n", entry, nsegs);
	return 0;
}

static int cmd_unload(int argc)
{
	struct kexec_load_args args;
	int fd;
	int ret;

	if (argc != 0) {
		fprintf(stderr, "kexecctl: unload takes no arguments\n");
		return 2;
	}
	memset(&args, 0, sizeof(args));
	fd = open_kexec_dev();
	if (fd < 0)
		return 1;
	if (ioctl(fd, KEXEC_IOCTL_LOAD, &args) < 0) {
		fprintf(stderr, "kexecctl: ioctl KEXEC_LOAD (unload) failed: %s (%d)\n",
			strerror(errno), errno);
		close(fd);
		return 1;
	}
	close(fd);
	printf("unload: ok\n");
	ret = 0;
	return ret;
}

static int cmd_loaded(int argc)
{
	char buf[64];
	ssize_t n;
	int fd;
	size_t i;
	size_t len;
	size_t start = 0;
	size_t end;

	if (argc != 0) {
		fprintf(stderr, "kexecctl: loaded takes no arguments\n");
		return 2;
	}
	fd = open(KEXEC_LOADED_PATH, O_RDONLY | O_CLOEXEC);
	if (fd < 0) {
		fprintf(stderr, "kexecctl: open %s: %s\n", KEXEC_LOADED_PATH,
			strerror(errno));
		return 1;
	}
	n = read(fd, buf, sizeof(buf) - 1);
	if (n < 0) {
		fprintf(stderr, "kexecctl: read %s: %s\n", KEXEC_LOADED_PATH,
			strerror(errno));
		close(fd);
		return 1;
	}
	close(fd);
	buf[n] = '\0';
	len = (size_t)n;
	while (start < len && (buf[start] == ' ' || buf[start] == '\t' ||
			       buf[start] == '\n' || buf[start] == '\r'))
		start++;
	end = len;
	while (end > start && (buf[end - 1] == ' ' || buf[end - 1] == '\t' ||
			       buf[end - 1] == '\n' || buf[end - 1] == '\r'))
		end--;
	for (i = start; i < end; i++)
		putchar(buf[i]);
	putchar('\n');
	if (end - start == 1 && (buf[start] == '0' || buf[start] == '1'))
		return 0;
	fprintf(stderr, "kexecctl: unexpected content in %s\n", KEXEC_LOADED_PATH);
	return 1;
}

static int cmd_exec(int argc)
{
	int fd;
	int ret;

	if (argc != 0) {
		fprintf(stderr, "kexecctl: exec takes no arguments\n");
		return 2;
	}
	fd = open_kexec_dev();
	if (fd < 0)
		return 1;
	ret = ioctl(fd, KEXEC_IOCTL_EXEC, 0);
	if (ret < 0) {
		fprintf(stderr, "kexecctl: ioctl KEXEC_EXEC failed: %s (%d)\n",
			strerror(errno), errno);
		close(fd);
		return 1;
	}
	close(fd);
	printf("exec: kernel_kexec returned (the kernel did not jump)\n");
	return 0;
}

int main(int argc, char **argv)
{
	const char *cmd;

	if (argc < 2) {
		usage(stderr, argc > 0 ? argv[0] : "kexecctl");
		return 2;
	}
	cmd = argv[1];
	if (strcmp(cmd, "-h") == 0 || strcmp(cmd, "--help") == 0) {
		usage(stdout, argv[0]);
		return 0;
	}
	if (strcmp(cmd, "modload") == 0)
		return cmd_modload(argc - 2, argv + 2);
	if (strcmp(cmd, "load") == 0)
		return cmd_load(argc - 2, argv + 2);
	if (strcmp(cmd, "unload") == 0)
		return cmd_unload(argc - 2);
	if (strcmp(cmd, "loaded") == 0)
		return cmd_loaded(argc - 2);
	if (strcmp(cmd, "exec") == 0)
		return cmd_exec(argc - 2);

	fprintf(stderr, "kexecctl: unknown command %s\n", cmd);
	usage(stderr, argv[0]);
	return 2;
}
