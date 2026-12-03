#!/usr/bin/env python3
"""EXP-BG: decide, from artifacts only, whether a real guest ran — and whether that is E2.

    python3 tools/real_guest_evidence.py \\
        --guest build/guest/guest-evidence.json \\
        --serial build/guest/serial-1.log --nonce <nonce-1> \\
        --serial build/guest/serial-2.log --nonce <nonce-2> \\
        --backend-log build/logs/dotnet-real-guest.log \\
        --pgrep build/guest/qemu-processes-after.txt \\
        --out build/guest/e2-record.json

Why this is a program and not a paragraph
-----------------------------------------
The claim under test is small and expensive: *a generic guest ran*. Two things make it easy to say by
accident — a QEMU process that started and never booted anything, and a serial file that already contained
the marker line when the emulator opened it. So the decision is made here, against bytes on disk, and the CI
step's exit code is this program's exit code. It refuses unless every criterion below holds, and it prints
the criteria it could not satisfy rather than rounding them off.

The criteria, in the order they are checked
1.  **emulator executed** — its version string is recorded and it started a process the backend named.
2.  **the emulator ran *this* guest** — the kernel version recorded in the guest image's own header appears
    in the guest's serial output, so an unrelated boot cannot satisfy the run.
3.  **the guest emitted its marker** — a line `PC5-GUEST-BOOT-COMPLETE nonce=<expected nonce> bootid=<uuid>`,
    one per boot, with the nonce that was compiled into *that* image.
4.  **the marker is the guest's, not the host's** — the `bootid` value must differ from the boot id of the
    machine that built the image, and must not appear anywhere in the build or provisioning logs. A host
    that never ran the guest cannot print a value it was never able to read.
5.  **the backend observed it** — the production backend's own log says it reached `Running` on the serial
    stream, and its status carries the E2 sentence with the real backend id in it.
6.  **image identity holds now** — the kernel and initramfs are re-hashed at verdict time; the record must
    match the bytes, not the other way round.
7.  **shutdown classified, nothing left behind** — the stop is recorded as graceful or as a kill, and no
    emulator process survives it.
8.  **reproducible** — at least two boots, each with a different nonce, each independently satisfying 2–4.
9.  **the ceiling sentence is the shipped one** — and the record keeps saying what it is not.

Exit codes: 0 all criteria met · 1 at least one unmet (the reason is printed) · 2 usage · 3 no artifacts to
judge (NOT TESTED — the CI job turns this into a failure, because a run that examined nothing is not a pass).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

MARKER = "PC5-GUEST-BOOT-COMPLETE"
MARKER_LINE = re.compile(
    rb"^" + MARKER.encode() + rb" nonce=([0-9a-f]{8,64}) bootid=([0-9a-fA-F-]{8,64})\s*$", re.M
)
#: The payload's ordinary "userspace is running" line, spelled *independently* of the marker.
#:
#: It used to be `MARKER + "-INIT-RUNNING"`, which is a substring-collision with the completion event the
#: backend matches by containment, so the notice completed the boot (`141641674685`:
#: `completion observed: PC5-GUEST-BOOT-COMPLETE-INIT-RUNNING`). A notice may neither contain the marker nor be
#: contained by it — asserted at startup below rather than trusted, because the day someone "tidies" this
#: literal back into a derived one, the tool that exists to refuse a false completion would be its source.
RUNNING_NOTICE = "PC5-GUEST-INIT-RUNNING"

assert MARKER not in RUNNING_NOTICE and RUNNING_NOTICE not in MARKER, (
    "the running notice and the completion marker must not be substrings of one another: the backend matches a "
    "completion by containment, so a derived notice completes the boot")
E2_SENTENCE = f"a generic guest ran under {{backend}}; this is not PS5 execution"
# The words a record may not use whatever the verdict is: the ladder's own guard rails, repeated here so a
# tool cannot be the thing that overstates.
#: Words no artifact of this experiment may assert. The list is `tests/test_pc5_app_structure.py`'s
#: `FORBIDDEN_CLAIMS`, repeated here rather than imported because the app tree and a CI verdict are read by
#: different tools and must not be able to disagree about what is over-claiming; when one list grows, the
#: structure gate's test over the source of this file keeps them together.
FORBIDDEN = (
    "genuine ps5 operating system booted",
    "ps5 os is running",
    "runs playstation 5 games",
    "e5 evidence",
    "firmware decrypted",
    "decryption implemented",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


class Criteria:
    """One criterion, with the evidence line a reader can check and the thing it refuses to say."""

    __slots__ = ("name", "ok", "evidence", "refusal")

    def __init__(self, name: str, ok: bool, evidence: str, refusal: str) -> None:
        self.name = name
        self.ok = bool(ok)
        self.evidence = evidence
        self.refusal = refusal

    def as_dict(self) -> dict:
        out = {"name": self.name, "met": self.ok, "evidence": self.evidence}
        if not self.ok:
            out["not_met_because"] = self.refusal
        return out


def boot_records(args: argparse.Namespace) -> list[dict]:
    """Pair each boot's `--guest`, `--serial` and `--nonce`, in the order given.

    Argparse cannot express "one of each, matched positionally" cleanly, so the pairing is explicit here and
    a length mismatch is a usage error rather than a silently dropped boot. One guest record per boot,
    because the image is rebuilt for each one: a verdict that re-hashes "the image" when two images were
    built would verify whichever file happened to be named last.
    """
    serials = args.serial or []
    nonces = args.nonce or []
    guests = args.guest or []
    if not nonces and guests:
        # the nonce is a property of the image, so the image record is where it comes from unless a caller
        # is deliberately testing a mismatch — in which case it names the nonce it expects
        nonces = []
        for guest in guests:
            path = Path(guest)
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                nonces.append(str(data.get("marker", {}).get("nonce", "")))
    if len(serials) != len(nonces) or len(serials) != len(guests):
        print(f"real-guest: {len(guests)} --guest, {len(serials)} --serial and {len(nonces)} --nonce "
              "argument(s); a boot is one of each, and a mismatch is a usage error rather than a dropped boot",
              file=sys.stderr)
        raise SystemExit(2)
    return [{"serial": Path(serial), "nonce": nonce, "guest": Path(guest)}
            for guest, serial, nonce in zip(guests, serials, nonces)]


def judge(args: argparse.Namespace) -> tuple[list[Criteria], dict]:
    out: list[Criteria] = []
    if not any(boot["guest"].is_file() for boot in boot_records(args)):
        print(f"real-guest: {args.guest[0]} does not exist; there is nothing to judge", file=sys.stderr)
        raise SystemExit(3)
    guest = json.loads(boot_records(args)[0]["guest"].read_text(encoding="utf-8"))
    record: dict = {"experiment": "EXP-BG", "decided_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    backend_log = read(Path(args.backend_log)) if args.backend_log else b""
    provisioning_log = read(Path(args.provisioning_log)) if args.provisioning_log else b""
    boots = boot_records(args)

    # 1 — the emulator ran, and said which version it was
    version_line = ""
    if args.emulator_version:
        version_line = Path(args.emulator_version).read_text(encoding="utf-8", errors="replace").strip() \
            if Path(args.emulator_version).is_file() else ""
    out.append(Criteria(
        "emulator_executed",
        bool(version_line) and b"QEMU emulator version" in version_line.encode(),
        version_line.splitlines()[0] if version_line else "no emulator version file",
        "the job did not record the emulator's own `--version` output, so nothing here can name the "
        "infrastructure the guest ran under",
    ))

    kernel_version = str(guest.get("kernel", {}).get("version", ""))
    # Shape, not the producer's spelling of "unknown". Run `46363632540` had the image record the placeholder
    # `unread-from-bzImage-header` (the hosted runner's kernel is `/boot/vmlinuz-aws`: no version in the name,
    # none readable in the header), and the criterion then asked whether the guest's banner contained that
    # placeholder. It did not, so the line was `unmet` — the right verdict for the wrong reason, since six of
    # the eleven criteria were `met` on a boot that happened. Testing the *shape* rather than comparing against
    # a sentinel keeps this file reading artifacts only, and says which of the two things is missing: a boot
    # that printed a different build, or an image that never named its own.
    kernel_named = re.match(r"^[0-9]+\.[0-9]+\.[0-9]+", kernel_version) is not None
    host_boot_id = str(guest.get("host", {}).get("boot_id", "unread"))
    image_kind = str(guest.get("kernel", {}).get("kind", ""))

    observed: list[dict] = []
    for index, boot in enumerate(boots, start=1):
        boot["guest"] = json.loads(boot["guest"].read_text(encoding="utf-8")) if boot["guest"].is_file() else {}
        raw = read(boot["serial"])
        lines = [m.groups() for m in MARKER_LINE.finditer(raw)]
        decoded = [(n.decode(), b.decode()) for n, b in lines]
        observed.append({
            "index": index,
            "guest": boot["guest"],
            "serial": str(boot["serial"]),
            "bytes": len(raw),
            "nonce": boot["nonce"].decode() if isinstance(boot["nonce"], bytes) else boot["nonce"],
            "marker_lines": [n for n, _ in decoded],
            "boot_ids": [b for _, b in decoded],
            "guest_kernel_version_seen": (str(boot["guest"].get("kernel", {}).get("version", kernel_version))
                                          .encode() in raw),
            # Ordering, not presence: the notice has to arrive *before* the completion line it is supposed to
            # distinguish, or "userspace ran" and "the guest finished" collapse into whichever byte order the
            # emulator happened to produce.
            "notice_at": raw.find(RUNNING_NOTICE.encode()),
            "completion_at": (lambda m: m.start() if m else -1)(MARKER_LINE.search(raw)),
        })

    # 2 — this image, not merely some image
    version_seen = all(boot["guest_kernel_version_seen"] for boot in observed) if observed else False
    out.append(Criteria(
        "emulator_ran_this_guest",
        version_seen,
        f"the recorded kernel version {kernel_version!r} appears in every serial log" if version_seen
        else ("the guest image names no kernel build to attribute a boot to, so no serial text can be "
              "matched against it" if not kernel_named else f"serial logs; expected {kernel_version!r}"),
        "the serial output does not carry the version string recorded in the guest image, so the boot "
        "cannot be attributed to the image this run built",
    ))

    # 3 — the marker, with the nonce compiled into the image, exactly once per boot
    # Each boot carries its own nonce, because the image is rebuilt per boot; what must hold is that the
    # marker line names exactly that boot's nonce, once, and that the nonces are distinct hex strings.
    nonce_ok = bool(observed) and all(
        boot["marker_lines"] == [boot["nonce"]] and re.fullmatch(r"[0-9a-f]{8,64}", boot["nonce"])
        for boot in observed
    ) and len({boot["nonce"] for boot in observed}) == len(observed)
    out.append(Criteria(
        "guest_emitted_its_marker",
        nonce_ok,
        json.dumps([{"nonce": b["nonce"], "marker_lines": b["marker_lines"]} for b in observed]),
        "no marker line with this image's nonce, or more than one per boot: the completion is counted, not "
        "assumed, because a repeated line usually means a log that was never truncated",
    ))

    # 4 — the value only a running guest could print
    forged = []
    for boot in observed:
        for boot_id in boot["boot_ids"]:
            if boot_id == host_boot_id:
                forged.append(f"bootid {boot_id} is the building host's own")
            if boot_id.encode() in provisioning_log:
                forged.append(f"bootid {boot_id} was already present in the provisioning log")
    any_boot_id = any(boot["boot_ids"] for boot in observed)
    out.append(Criteria(
        "marker_originated_in_the_guest",
        any_boot_id and not forged,
        f"guest boot ids {sorted({b for boot in observed for b in boot['boot_ids']})} vs host boot id "
        f"{host_boot_id}",
        "; ".join(forged) if forged else "no boot id was printed, so there is nothing to attribute",
    ))

    # and the pre-marker notice, which separates "userspace ran" from "the file had the word in it"
    def reached(boot: dict) -> bool:
        # Presence is what the criterion's name claims, so presence is what it requires: a guest that printed the
        # notice and died before its completion line *did* reach userspace, and the run is refused by the
        # completion criteria, which is where that belongs. What is added here is precedence — a notice that
        # appears only *after* the completion line is not evidence of anything before it, and a log assembled in
        # that order is the shape this criterion was written to catch.
        return boot["notice_at"] != -1 and (boot["completion_at"] == -1 or boot["notice_at"] < boot["completion_at"])

    notices = bool(observed) and all(reached(boot) for boot in observed)
    out.append(Criteria(
        "guest_userspace_reached_the_payload",
        notices,
        (f"`{RUNNING_NOTICE}` precedes the marker in every log" if notices else
         ("; ".join(f"log {boot['index']}: notice at byte {boot['notice_at']}, completion at byte "
                    f"{boot['completion_at']}" for boot in observed) or "no serial log to read")),
        "the payload prints a notice before the completion line; without it a marker could have arrived from "
        "anywhere in the stream",
    ))

    # 5 — the backend's own observation, in the backend's own words. Three lines, all of them emitted by
    # `EmulatedGuestBackend` itself into the log the job gave it: the pid it started the emulator with, the
    # completion it read back off the serial stream, and the sentence the status object produced. The first
    # two are the backend speaking; the third is written by the harness after asserting on `AllowableClaim()`,
    # and the evidence text says so, because a record that hides which line came from where is the thing
    # this whole experiment exists to stop.
    started = re.search(rb"emulator started pid=(\d+)", backend_log)
    # The line has to quote the guest's *completion*, not any line the backend chose to log: `exec.014` is
    # emitted whenever the serial stream matches the awaited marker, and the notice used to match it. Requiring
    # the quoted text to carry this image's nonce is what makes the criterion about the event rather than about
    # the log format.
    quote_match = re.search(rb"exec\.014[^\n]*completion observed: ?([^\n]*)", backend_log) or \
        re.search(rb"completion observed: ?([^\n]*)", backend_log)
    quote = quote_match.group(1).decode(errors="replace").strip() if quote_match else ""
    quoted = re.match(r"^" + re.escape(MARKER) + r" nonce=([0-9a-fA-F-]{8,64})\b", quote)
    nonces = {str(boot["nonce"]) for boot in observed}
    observed_line = bool(quoted) and (not nonces or quoted.group(1) in nonces)
    claim = ""
    match = re.search(rb"a generic guest ran under [^\n;]*", backend_log)
    if match:
        claim = match.group(0).decode(errors="replace")
    pid = started.group(1).decode() if started else ""
    during = read(Path(args.pgrep_during)) if args.pgrep_during else b""
    corroborated = bool(pid) and bool(during) and pid.encode() in during
    if observed_line:
        completion_says = f"quoted nonce {quoted.group(1)}"
    elif quote and RUNNING_NOTICE in quote:
        completion_says = (f"quoted the running notice ({quote!r}), which is ordinary output and not a "
                           f"completion event")
    elif quote:
        completion_says = f"quoted {quote!r}, which is not a completion line for any image built here"
    else:
        completion_says = "no completion line was logged at all"
    detail = (f"pid {pid or 'not logged'}, completion line {completion_says}, "
              f"claim line {claim or 'missing'}")
    if pid and during:
        detail += f"; the runner's own process list {'did' if corroborated else 'did not'} see pid {pid}"
    out.append(Criteria(
        "production_backend_observed_it",
        bool(pid) and observed_line and bool(claim) and corroborated,
        detail,
        "the shipped `EmulatedGuestBackend` did not log starting a process, seeing the completion, and "
        "reporting the E2 sentence — with a process-list capture agreeing on the pid. Without all four the "
        "run belongs to a shell script and not to the backend, which is the difference between E2 and an "
        "ad-hoc QEMU call",
    ))

    # 6 — identity of the image, re-measured now
    identity_ok = True
    identity_detail = []
    for boot in observed:
      for part in ("kernel", "initramfs"):
        item = boot["guest"].get(part, {})
        path = Path(str(item.get("path", "")))
        if not path.is_file():
            identity_ok = False
            identity_detail.append(f"{part} (boot {boot['index']}): {path} missing")
            continue
        digest = sha256_file(path)
        if digest != item.get("sha256"):
            identity_ok = False
            identity_detail.append(f"{part} (boot {boot['index']}): digest drifted")
        elif path.stat().st_size != item.get("bytes"):
            identity_ok = False
            identity_detail.append(f"{part} (boot {boot['index']}): size drifted")
        else:
            identity_detail.append(f"{part} boot {boot['index']}: {digest[:16]}… "
                                   f"{path.stat().st_size} B matches its record")
    out.append(Criteria(
        "image_identity_holds",
        identity_ok,
        "; ".join(identity_detail),
        "the bytes on disk no longer match the record, so the verdict would describe an image that is not "
        "the one available; rebuild rather than editing the record",
    ))

    # 7 — shutdown, and nothing left running
    shutdown_line = ""
    if args.shutdown_log:
        text = read(Path(args.shutdown_log)).decode(errors="replace")
        found = re.findall(r"shutdown: ([^\n]+)", text)
        shutdown_line = found[-1] if found else ""
    orphans = []
    if args.pgrep and Path(args.pgrep).is_file():
        orphans = [ln.strip() for ln in Path(args.pgrep).read_text(encoding="utf-8").splitlines() if ln.strip()]
    out.append(Criteria(
        "shutdown_classified_and_clean",
        bool(shutdown_line) and not orphans,
        f"{shutdown_line or 'no shutdown clause'}; leftover processes: {len(orphans)}",
        "a stop that is not classified is a stop that might not have happened, and a surviving emulator "
        "process means the run left something behind on a shared runner",
    ))

    # 8 — more than one boot, each with its own nonce
    # the printed values, deliberately: two boots that both echo one nonce are one experiment run twice, and
    # an image reused across boots is also how a stale log reaches a verdict
    printed = [nonce for boot in observed for nonce in boot["marker_lines"]]
    out.append(Criteria(
        "reproducible",
        len(observed) >= 2 and len(set(printed)) == len(printed) and all(printed),
        f"{len(observed)} boot(s), markers carrying nonces {printed}",
        "one boot is an event; the record claims a mechanism, so it needs a second, independent one with its "
        "own nonce",
    ))

    # 9 — the image kind the promotion rule requires, and the words the record may not use
    sentence = E2_SENTENCE.format(backend=guest.get("backend_id", args.backend_id or "qemu-ovmf"))
    # searched in the material this verdict is built from, not in this tool's own cautionary prose: a list of
    # things not to claim must not be the thing that trips the check
    corpus = b"\n".join([backend_log, provisioning_log] + [read(Path(b["serial"])) for b in observed])
    forbidden_hit = [word for word in FORBIDDEN if word in corpus.decode("latin-1").lower()]
    out.append(Criteria(
        "generic_guest_kind_recorded",
        image_kind == "GenericGuest",
        f"image kind {image_kind!r}; the sentence this earns is {sentence!r}",
        "the image is not recorded as a generic guest. A PC5-authored workload that boots is a workload: "
        "this repository's own rule, and this tool will not talk its way past it",
    ))
    out.append(Criteria(
        "no_overstatement_in_the_record",
        not forbidden_hit,
        "no forbidden claim present" if not forbidden_hit else f"found {forbidden_hit}",
        "the record asserts something the ladder has no evidence for",
    ))

    record.update({
        "guest": {
            "kernel": guest.get("kernel", {}),
            "initramfs": {k: v for k, v in guest.get("initramfs", {}).items() if k != "entries"},
            "init": guest.get("init", {}),
        },
        "host": guest.get("host", {}),
        "boots": observed,
        "backend": {"id": args.backend_id or "qemu-ovmf", "e2_sentence": sentence},
        "emulator": {"version": version_line},
        "criteria": [c.as_dict() for c in out],
        "level_before": "application-builds (E1)",
    })
    earned = all(c.ok for c in out)
    record["e2_earned"] = earned
    record["earned_level"] = "generic-guest (E2)" if earned else "application-builds (E1)"
    record["not_claimed"] = [
        "no PS5 component, service, key or firmware byte is involved in this guest; it is a Linux kernel "
        "supplied by the runner's distribution, and the only PC5-authored part is one payload that prints a line",
        "E2 says a generic guest ran; it does not say a PlayStation does",
    ]
    return out, record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--guest", action="append", required=True,
                        help="a build/guest/guest-evidence.json, one per boot (repeatable, matched to --serial)")
    parser.add_argument("--serial", action="append", default=[], help="a serial log, one per boot (repeatable)")
    parser.add_argument("--nonce", action="append", default=[], help="the nonce compiled into that image "
                                                                      "(repeatable, matched to --serial)")
    parser.add_argument("--backend-log", default=None, help="the production backend's own log or test output")
    parser.add_argument("--provisioning-log", default=None, help="the build/provision log, searched for a "
                                                                  "boot id that could not have come from a guest")
    parser.add_argument("--emulator-version", default=None, help="file holding the emulator's --version output")
    parser.add_argument("--shutdown-log", default=None, help="log carrying the backend's `shutdown:` clause")
    parser.add_argument("--pgrep", default=None, help="file listing surviving emulator processes after the stop")
    parser.add_argument("--pgrep-during", default=None, help="a process list captured while the guest was "
                                                              "booting; corroborates the pid the backend logged")
    parser.add_argument("--backend-id", default=None)
    parser.add_argument("--out", default="build/guest/e2-record.json")
    args = parser.parse_args(argv)

    criteria, record = judge(args)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    for criterion in criteria:
        print(f"real-guest: [{'met  ' if criterion.ok else 'UNMET'}] {criterion.name}: {criterion.evidence}")
    unmet = [c for c in criteria if not c.ok]
    if unmet:
        print(f"real-guest: E2 not earned; {len(unmet)} of {len(criteria)} criteria unmet, first: "
              f"{unmet[0].refusal}")
        print(f"real-guest: record written to {out}; the ceiling stays application-builds (E1)")
        return 1
    print(f"real-guest: every criterion met — {record['earned_level']} under {record['backend']['id']}")
    print(f"real-guest: and still not PS5 execution; record at {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
