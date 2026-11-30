/*
 * PC5 EXP-BG guest init — the payload a generic guest runs, not a PC5 OS.
 *
 * This file is deliberately small and deliberately limited to one job: to be the first thing a *third-party*
 * kernel executes, and to write one line to the guest's own console. It is linked statically against libc
 * because an initramfs has no loader and no shared objects, and it is freestanding in spirit: no config
 * parsing, no daemonising, nothing that could fail for a reason unrelated to the question being asked.
 *
 * The line it prints carries a value this host cannot know in advance: the guest kernel's boot id, generated
 * by the kernel that is running, per boot. `tools/real_guest_evidence.py` compares it against the boot id of
 * the machine that built the image, and the two being different is part of what "the guest ran" means here.
 *
 * Build (the exact command is recorded in build/guest/guest-evidence.json by tools/guest_image.py):
 *
 *     gcc -O2 -static -o init tools/guest_init.c
 *
 * Licensed under GPL-3.0-only, like the rest of PC5; see LICENSING.md.
 */

#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

/* The marker is a prefix, not a whole line: the boot-completion line the backend looks for is
 * `PC5-GUEST-BOOT-COMPLETE nonce=<nonce> bootid=<boot id>`, and the nonce is baked into this binary at
 * compile time by tools/guest_image.py (-DPC5_GUEST_NONCE=...). Nothing here reads the nonce from a file,
 * from the command line or from the environment, so the value the guest prints is a property of the image
 * the backend was given — which is what makes the observation attributable to an image rather than to a
 * process that happened to be nearby. */
#ifndef PC5_GUEST_NONCE
#define PC5_GUEST_NONCE "unset"
#endif

#define MARKER_PREFIX "PC5-GUEST-BOOT-COMPLETE"
#define BOOT_ID_PATH "/proc/sys/kernel/random/boot_id"
#define SERIAL_PATH "/dev/ttyS0"

static int open_console(void)
{
    int fd = open(SERIAL_PATH, O_WRONLY | O_NOCTTY);
    if (fd < 0) {
        fd = open("/dev/console", O_WRONLY | O_NOCTTY);
    }
    if (fd < 0) {
        fd = 1; /* the kernel's default console; -append console=ttyS0 lands it in the same stream */
    }
    return fd;
}

static void read_boot_id(char *out, size_t cap)
{
    int fd;
    ssize_t n;
    size_t used = 0;

    out[0] = '\0';

    /* procfs is not mounted by default when the kernel runs an initramfs init, and mounting it is the only
     * privileged thing this program does. If the mount fails, the boot id read below fails too and the line
     * is still printed, with bootid=missing — a record of the failure rather than a silent omission. */
    (void)mount("proc", "/proc", "proc", 0, NULL);

    fd = open(BOOT_ID_PATH, O_RDONLY);
    if (fd < 0) {
        strncpy(out, "missing", cap - 1);
        out[cap - 1] = '\0';
        return;
    }

    while (used + 1 < cap) {
        n = read(fd, out + used, cap - used - 1);
        if (n <= 0) {
            break;
        }
        used += (size_t)n;
    }
    close(fd);
    out[used] = '\0';

    /* the kernel writes a trailing newline; strip it and any whitespace so the marker is one clean line */
    while (used > 0 && (out[used - 1] == '\n' || out[used - 1] == '\r' || out[used - 1] == ' ')) {
        out[--used] = '\0';
    }
}

int main(void)
{
    char boot_id[128];
    char line[320];
    int fd;

    /* Prove that userspace is really running before anything is claimed: this write is the first guest-side
     * instruction output the host can see, and it arrives before the completion marker. A guest that died
     * between exec and this line is therefore distinguishable from one that never started.
     *
     * The length comes from the array itself, minus its NUL. The first version of this line wrote
     * `sizeof(MARKER_PREFIX) + 12`, which is one byte short of the notice, and the tool's own self-test
     * caught it by finding the two lines glued together — an off-by-one that would have made the *marker*
     * line unfindable in the serial log while the guest printed it correctly. */
    static const char running_notice[] = MARKER_PREFIX "-INIT-RUNNING\n";
    fd = open_console();
    (void)write(fd, running_notice, sizeof(running_notice) - 1);

    read_boot_id(boot_id, sizeof(boot_id));

    snprintf(line, sizeof(line), "%s nonce=%s bootid=%s\n", MARKER_PREFIX, PC5_GUEST_NONCE, boot_id);
    (void)write(fd, line, strlen(line));

    /* Stay alive so the backend can observe a running guest and then stop it: an init that exits makes the
     * kernel panic ("Attempted to kill init"), which would turn a successful boot into a boot failure and
     * mis-file the shutdown as a crash. `pause()` is the shortest honest way to wait to be stopped. */
    for (;;) {
        pause();
    }

    return 0;
}