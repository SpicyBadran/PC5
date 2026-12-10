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
#include <stdint.h>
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

/* The pre-completion notice, spelled independently of the marker on purpose.
 *
 * It used to be `MARKER_PREFIX "-INIT-RUNNING"`, which looks like a tidy way to say "the same event, not yet
 * finished" and is a defect. The completion rule in `EmulatedGuestBackend.ScanForMarker` was then *a line of the
 * guest's output that contains the awaited marker*, so a notice built by appending to the marker contained the
 * marker, and run `141641674685` proved the consequence: the backend logged
 * `completion observed: PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING` and completed on ordinary output, three seconds
 * before the real completion line existed.
 *
 * Two things changed, and both hold this line in place. The matcher now requires the marker as a whole word, so
 * no suffixed spelling can satisfy it; and this notice shares no substring with the marker, so it would not
 * satisfy a containment rule either. The second is the one a reader of this file can check without opening the
 * backend, and `tools/guest_image.py` refuses to build an image whose payload contains any other printable
 * string with the marker in it — so neither half can regress quietly. */
#define RUNNING_NOTICE "PC5-GUEST-INIT-RUNNING\n"
#define BOOT_ID_PATH "/proc/sys/kernel/random/boot_id"
#define SERIAL_PATH "/dev/ttyS0"

/* This is an observation from the CPU the guest sees through QEMU, not a read of the host CPU and not a PS5
 * requirement. The experiment pins QEMU's generic EPYC-Rome model; the guest reports the raw CPUID leaves that
 * model exposes so a later compatibility investigation has an actual guest-side baseline rather than a host
 * inventory being silently treated as the guest's. */
struct cpuid_words
{
    uint32_t eax;
    uint32_t ebx;
    uint32_t ecx;
    uint32_t edx;
};

static void read_cpuid(uint32_t leaf, uint32_t subleaf, struct cpuid_words *out)
{
#if defined(__x86_64__) || defined(__i386__)
    __asm__ volatile("cpuid"
                     : "=a"(out->eax), "=b"(out->ebx), "=c"(out->ecx), "=d"(out->edx)
                     : "a"(leaf), "c"(subleaf));
#else
    (void)leaf;
    (void)subleaf;
    out->eax = 0;
    out->ebx = 0;
    out->ecx = 0;
    out->edx = 0;
#endif
}

static void write_guest_cpuid_line(char *out, size_t cap, const char *nonce, const char *boot_id)
{
    struct cpuid_words basic = {0};
    struct cpuid_words leaf1 = {0};
    struct cpuid_words leaf7 = {0};
    struct cpuid_words extended = {0};
    struct cpuid_words ext1 = {0};
    char vendor[13];

    read_cpuid(0, 0, &basic);
    memcpy(vendor, &basic.ebx, sizeof(basic.ebx));
    memcpy(vendor + 4, &basic.edx, sizeof(basic.edx));
    memcpy(vendor + 8, &basic.ecx, sizeof(basic.ecx));
    vendor[12] = '\0';

    if (basic.eax >= 1)
    {
        read_cpuid(1, 0, &leaf1);
    }
    if (basic.eax >= 7)
    {
        read_cpuid(7, 0, &leaf7);
    }

    read_cpuid(0x80000000u, 0, &extended);
    if (extended.eax >= 0x80000001u)
    {
        read_cpuid(0x80000001u, 0, &ext1);
    }

    (void)snprintf(out, cap,
                   "PC5-GUEST-CPUID nonce=%s bootid=%s vendor=%s max_basic=%08x "
                   "leaf1_eax=%08x leaf1_ecx=%08x leaf1_edx=%08x "
                   "leaf7_eax=%08x leaf7_ebx=%08x leaf7_ecx=%08x leaf7_edx=%08x "
                   "max_extended=%08x ext1_eax=%08x ext1_ecx=%08x ext1_edx=%08x\n",
                   nonce, boot_id, vendor,
                   (unsigned int)basic.eax,
                   (unsigned int)leaf1.eax, (unsigned int)leaf1.ecx, (unsigned int)leaf1.edx,
                   (unsigned int)leaf7.eax, (unsigned int)leaf7.ebx, (unsigned int)leaf7.ecx,
                   (unsigned int)leaf7.edx,
                   (unsigned int)extended.eax,
                   (unsigned int)ext1.eax, (unsigned int)ext1.ecx, (unsigned int)ext1.edx);
}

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
    char cpu_line[640];
    char line[320];
    int fd;

    /* Prove that userspace is really running before anything is claimed: this write is the first guest-side
     * instruction output the host can see, and it arrives before the completion marker. A guest that died
     * between exec and this line is therefore distinguishable from one that never started.
     *
     * It is *not* a completion event and must never be able to read as one — see RUNNING_NOTICE above.
     *
     * The length comes from the array itself, minus its NUL. The first version of this line wrote
     * `sizeof(MARKER_PREFIX) + 12`, which is one byte short of the notice, and the tool's own self-test
     * caught it by finding the two lines glued together — an off-by-one that would have made the *marker*
     * line unfindable in the serial log while the guest printed it correctly. */
    static const char running_notice[] = RUNNING_NOTICE;
    fd = open_console();
    (void)write(fd, running_notice, sizeof(running_notice) - 1);

    read_boot_id(boot_id, sizeof(boot_id));

    /* Raw CPUID is sampled by the guest process after the kernel booted. Tie it to the same nonce and kernel boot
     * id as the completion event so the evidence reader can match the observation to one image and one boot. */
    write_guest_cpuid_line(cpu_line, sizeof(cpu_line), PC5_GUEST_NONCE, boot_id);
    (void)write(fd, cpu_line, strlen(cpu_line));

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