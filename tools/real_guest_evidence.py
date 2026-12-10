#!/usr/bin/env python3
"""EXP-BG: decide, from artifacts only, whether a real guest ran — and whether that is E2.

    python3 tools/real_guest_evidence.py \\
        --guest build/guest/boot-1/guest-evidence.json --serial build/guest/boot-1/serial-1.log \\
        --nonce <nonce-1> --backend-log build/guest/boot-1/backend.log \\
        --shutdown-log build/guest/boot-1/backend.log --pgrep-during build/guest/boot-1/qemu-during.txt \\
        --pgrep build/guest/boot-1/qemu-after.txt \\
        --guest build/guest/boot-2/guest-evidence.json --serial build/guest/boot-2/serial-2.log \\
        --nonce <nonce-2> --backend-log build/guest/boot-2/backend.log \\
        --shutdown-log build/guest/boot-2/backend.log --pgrep-during build/guest/boot-2/qemu-during.txt \\
        --pgrep build/guest/boot-2/qemu-after.txt \\
        --provisioning-log build/guest/host-facts.txt --emulator-version build/guest/qemu-version.txt \\
        --backend-id qemu-generic-guest --out build/guest/e2-record.json

Why this is a program and not a paragraph
-----------------------------------------
The claim under test is small and expensive: *a generic guest ran*. Two things make it easy to say by
accident — a QEMU process that started and never booted anything, and a serial file that already contained
the marker line when the emulator opened it. So the decision is made here, against bytes on disk, and the CI
step's exit code is this program's exit code. It refuses unless every criterion below holds, and it prints
the criteria it could not satisfy rather than rounding them off.

The twelve criteria, in the order they are checked
1.  **emulator version recorded** — the emulator's own bounded version output names QEMU.
2.  **the emulator ran *this* guest** — the kernel version recorded in the guest image appears in that boot's
    serial output, so an unrelated boot cannot satisfy the run.
3.  **the guest emitted its marker** — exactly one `PC5-GUEST-BOOT-COMPLETE nonce=<expected nonce> bootid=<uuid>`
    line per boot, with the nonce compiled into that image.
4.  **generic guest CPUID observed** — exactly one report per boot is bound to the same image nonce and marker
    boot id; its vendor, maximum basic leaf, family and model match the selected QEMU `EPYC-Rome` profile
    (AMD family 23, model 49, basic leaf `0xd`). This describes only the generic virtual CPU, not a PS5.
5.  **the marker is the guest's, not the host's** — the `bootid` differs from the builder's boot id and does not
    appear in the build or provisioning logs.
6.  **guest userspace reached the payload** — the independent running notice precedes completion in every log.
7.  **production backend observed it** — its log binds the fixed factory id to the concrete implementation,
    records the checked QEMU profile and serial completion, and carries the exact E2 sentence; the runner's
    process capture corroborates the PID.
8.  **image identity holds now** — the kernel and initramfs are re-hashed at verdict time; paths, bytes, digests
    and the explicit generic profile must match the record, not the other way round.
9.  **shutdown classified, nothing left behind** — the stop is recorded and no emulator survives it.
10. **reproducible** — at least two boots have distinct nonces.
11. **generic image kind recorded** — every image is `GenericGuest` and the backend identity agrees.
12. **no overstatement** — no artifact includes one of the forbidden claims.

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
# Match the application backend's record-bound contract: a 16-hex builder nonce followed by the exact D-format
# UUID shape accepted by Guid.TryParseExact(..., "D"). Linux boot_id uses this 8-4-4-4-12 layout; accepting an
# arbitrary 8..64-character hex/hyphen string here let the evidence judge award E2 for a line PC5 itself rejects.
BOOT_ID_TEXT_PATTERN = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
BOOT_ID_PATTERN = BOOT_ID_TEXT_PATTERN.encode("ascii")
MARKER_LINE = re.compile(
    rb"^" + MARKER.encode() + rb" nonce=([0-9a-f]{16}) bootid=(" + BOOT_ID_PATTERN + rb")\r*$", re.M
)
QEMU_MACHINE = "q35"
QEMU_ACCELERATOR = "tcg"
QEMU_CPU_MODEL = "EPYC-Rome"
QEMU_CPU_VENDOR = "AuthenticAMD"
QEMU_CPU_FAMILY = 23
QEMU_CPU_MODEL_NUMBER = 49
QEMU_CPU_MAX_BASIC_LEAF = 0xD
CPUID_REGISTER = rb"[0-9a-f]{8}"
CPUID_TAGGED_LINE = re.compile(rb"^PC5-GUEST-CPUID(?:[ \t].*)?\r?$", re.M)
CPUID_LINE = re.compile(
    rb"^PC5-GUEST-CPUID nonce=([0-9a-f]{16}) bootid=(" + BOOT_ID_PATTERN + rb") "
    rb"vendor=([A-Za-z0-9_]{12}) max_basic=(" + CPUID_REGISTER + rb") "
    rb"leaf1_eax=(" + CPUID_REGISTER + rb") leaf1_ecx=(" + CPUID_REGISTER + rb") "
    rb"leaf1_edx=(" + CPUID_REGISTER + rb") leaf7_eax=(" + CPUID_REGISTER + rb") "
    rb"leaf7_ebx=(" + CPUID_REGISTER + rb") leaf7_ecx=(" + CPUID_REGISTER + rb") "
    rb"leaf7_edx=(" + CPUID_REGISTER + rb") max_extended=(" + CPUID_REGISTER + rb") "
    rb"ext1_eax=(" + CPUID_REGISTER + rb") ext1_ecx=(" + CPUID_REGISTER + rb") "
    rb"ext1_edx=(" + CPUID_REGISTER + rb")\r*$",
    re.M,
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
# Cross-language runtime identity contract. The C# backend writes both values into its own exec.011 event: the
# factory id is a compile-time constant, while the implementation name comes from typeof(EmulatedGuestBackend),
# neither from the guest record nor from this tool's --backend-id argument.
RUNTIME_BACKEND_ID = "qemu-generic-guest"
RUNTIME_BACKEND_IMPLEMENTATION = "Pc5.Core.Execution.EmulatedGuestBackend"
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


def read_capture(path: str | None) -> tuple[bytes, bool]:
    """Read a required capture without turning a missing/unreadable file into an empty successful one."""
    if not path:
        return b"", False
    try:
        candidate = Path(path)
        if not candidate.is_file():
            return b"", False
        return candidate.read_bytes(), True
    except (OSError, ValueError):
        return b"", False


def read_guest_record(path: Path) -> tuple[dict, str]:
    """Read one JSON object; malformed content becomes evidence of refusal, never a traceback or empty pass."""
    try:
        value = json.loads(path.read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as error:
        return {}, f"record could not be read as JSON ({type(error).__name__})"
    if not isinstance(value, dict):
        return {}, f"record root is {type(value).__name__}, not a JSON object"
    return value, ""


def record_string(record: dict, *path: str) -> str:
    """Return a nested record value only when every segment exists and the leaf is actually a JSON string."""
    value: object = record
    for segment in path:
        if not isinstance(value, dict):
            return ""
        value = value.get(segment)
    return value if isinstance(value, str) else ""


def decode_cpuid_signature(signature: int) -> dict[str, int]:
    """Decode the Intel/AMD leaf-1 family/model fields without assigning them platform meaning."""
    base_family = (signature >> 8) & 0xF
    extended_family = (signature >> 20) & 0xFF
    family = base_family + extended_family if base_family == 0xF else base_family
    base_model = (signature >> 4) & 0xF
    extended_model = (signature >> 16) & 0xF
    model = ((extended_model << 4) | base_model) if base_family in (0x6, 0xF) else base_model
    return {"family": family, "model": model, "stepping": signature & 0xF}


MALFORMED_TAGGED_EVENT = "\x00malformed tagged event"


def event_messages(log: bytes, event_id: str) -> list[tuple[int, str]]:
    """Return every tagged line, preserving order; malformed tag lines are included as invalid events."""
    tag = re.compile(rb"\[" + re.escape(event_id.encode("ascii")) + rb"\]")
    line_pattern = re.compile(
        rb"^(?:\S+ )?(?:TRACE|DEBUG|INFO|WARN|ERROR|Trace|Debug|Info|Warn|Error)\s+\["
        + re.escape(event_id.encode("ascii")) + rb"\] (.*)$"
    )
    messages = []
    for line_number, line in enumerate(log.splitlines(), start=1):
        if tag.search(line) is None:
            continue
        match = line_pattern.fullmatch(line)
        message = match.group(1).decode(errors="replace") if match else MALFORMED_TAGGED_EVENT
        messages.append((line_number, message))
    return messages


def has_qemu_pid(process_list: bytes, pid: str) -> bool:
    """Match pgrep's PID field and executable, not an accidental occurrence in some other column."""
    for raw_line in process_list.decode(errors="replace").splitlines():
        fields = raw_line.strip().split(maxsplit=1)
        if len(fields) != 2 or fields[0] != pid:
            continue
        executable = fields[1].split(maxsplit=1)[0]
        name = executable.replace(chr(92), "/").rsplit("/", 1)[-1]
        if name.startswith("qemu-system"):
            return True
    return False


def qemu_process_capture(path: Path | None) -> tuple[bool, str]:
    """Require an explicit pgrep exit code; a pre-created empty file is not evidence of a clean shutdown."""
    if path is None:
        return False, "process capture missing"
    raw, available = read_capture(str(path))
    if not available:
        return False, "process capture missing or unreadable"
    lines = [line.strip() for line in raw.decode(errors="replace").splitlines() if line.strip()]
    statuses = [re.fullmatch(r"PC5_QEMU_PGREP_EXIT=([0-9]+)", line) for line in lines]
    status_lines = [match for match in statuses if match is not None]
    processes = [line for line, match in zip(lines, statuses) if match is None]
    if len(status_lines) != 1:
        return False, f"expected one explicit pgrep status, found {len(status_lines)}"
    status = int(status_lines[0].group(1))
    if status != 1:
        return False, f"pgrep exit {status} does not prove that no QEMU process matched"
    if processes:
        return False, f"pgrep reported {len(processes)} surviving process line(s) despite exit 1"
    return True, "pgrep exit 1; no QEMU process matched"


def same_recorded_path(first: object, second: object) -> bool:
    """Compare the paths from one build record with the process working directory as their base."""
    if not isinstance(first, str) or not first or not isinstance(second, str) or not second:
        return False
    try:
        return Path(first).resolve() == Path(second).resolve()
    except (OSError, RuntimeError, ValueError):
        return False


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
    """Pair each boot's record, serial, nonce, backend logs and process captures positionally."""
    serials = args.serial or []
    nonces = args.nonce or []
    guests = args.guest or []
    count = len(guests)
    optional_per_boot = (
        ("--backend-log", args.backend_log or []),
        ("--shutdown-log", args.shutdown_log or []),
        ("--pgrep", args.pgrep or []),
        ("--pgrep-during", args.pgrep_during or []),
    )
    mismatch = any(values and len(values) != count for _, values in optional_per_boot)
    if not nonces and guests:
        # The nonce belongs to the image record. Invalid/malformed records contribute an empty value and are
        # rejected by the criteria below; loading them here must never turn a refusal into a traceback.
        nonces = []
        for guest in guests:
            data, _ = read_guest_record(Path(guest))
            nonces.append(record_string(data, "marker", "nonce"))
    if mismatch or len(serials) != len(nonces) or len(serials) != count:
        print(
            f"real-guest: {count} --guest, {len(serials)} --serial and {len(nonces)} --nonce argument(s); "
            + ", ".join(f"{flag}={len(values)}" for flag, values in optional_per_boot if values)
            + ("; " if any(values for _, values in optional_per_boot) else "; ")
            + "a boot needs one of each per-boot value, and a mismatch is a usage error rather than a dropped boot",
            file=sys.stderr,
        )
        raise SystemExit(2)

    records = []
    for index, (guest, serial, nonce) in enumerate(zip(guests, serials, nonces)):
        record = {"serial": Path(serial), "nonce": nonce, "guest_path": Path(guest)}
        for key, values in (
            ("backend_log", args.backend_log or []),
            ("shutdown_log", args.shutdown_log or []),
            ("pgrep_after", args.pgrep or []),
            ("pgrep_during", args.pgrep_during or []),
        ):
            record[key] = Path(values[index]) if values else None
        records.append(record)
    return records


def judge(args: argparse.Namespace) -> tuple[list[Criteria], dict]:
    out: list[Criteria] = []
    boots = boot_records(args)
    guest_files = []
    for boot in boots:
        try:
            guest_files.append(boot["guest_path"].is_file())
        except (OSError, ValueError):
            guest_files.append(False)
    if not any(guest_files):
        print(f"real-guest: {args.guest[0]} does not exist; there is nothing to judge", file=sys.stderr)
        raise SystemExit(3)

    for boot in boots:
        boot["guest"], boot["record_error"] = read_guest_record(boot["guest_path"])
    guest = boots[0]["guest"] if boots else {}
    record: dict = {"experiment": "EXP-BG", "decided_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    provisioning_log, provisioning_available = read_capture(args.provisioning_log)

    # 1 — the emulator ran, and said which version it was
    version_line = ""
    if args.emulator_version:
        try:
            version_path = Path(args.emulator_version)
            if version_path.is_file():
                version_line = version_path.read_text(encoding="utf-8", errors="replace").strip()
        except (OSError, ValueError):
            version_line = ""
    out.append(Criteria(
        "emulator_executed",
        bool(version_line) and b"QEMU emulator version" in version_line.encode(),
        version_line.splitlines()[0] if version_line else "no emulator version file",
        "the job did not record the emulator's own `--version` output, so nothing here can name the "
        "infrastructure the guest ran under",
    ))

    # Every boot is judged against its own image record. A blank version must not match every byte string (the
    # empty byte sequence is contained in every log), and boot 2 cannot borrow boot 1's version or kind.
    observed: list[dict] = []
    for index, boot in enumerate(boots, start=1):
        raw = read(boot["serial"])
        lines = [m.groups() for m in MARKER_LINE.finditer(raw)]
        decoded = [(n.decode(), b.decode()) for n, b in lines]
        host = boot["guest"].get("host", {})
        host_boot_value = host.get("boot_id", "") if isinstance(host, dict) else ""
        host_boot_id = host_boot_value if isinstance(host_boot_value, str) else ""
        marker_record = boot["guest"].get("marker", {})
        if not isinstance(marker_record, dict):
            marker_record = {}
        nonce_value = marker_record.get("nonce", "")
        record_nonce = nonce_value if isinstance(nonce_value, str) else ""
        prefix_value = marker_record.get("prefix", "")
        record_prefix = prefix_value if isinstance(prefix_value, str) else ""
        expected_line_value = marker_record.get("expected_line", "")
        expected_line = expected_line_value if isinstance(expected_line_value, str) else ""
        marker_contract_ok = (
            record_prefix == MARKER
            and expected_line == f"{MARKER} nonce={record_nonce} bootid="
        )
        kernel_record = boot["guest"].get("kernel", {})
        if not isinstance(kernel_record, dict):
            kernel_record = {}
        version_value = kernel_record.get("version", "")
        recorded_kernel_version = version_value if isinstance(version_value, str) else ""
        kernel_version_named = re.match(r"^[0-9]+\.[0-9]+\.[0-9]+", recorded_kernel_version) is not None
        kernel_banner_pattern = (
            re.compile(
                rb"(?m)^(?:\[\s*[0-9]+(?:\.[0-9]+)?\]\s*)?Linux version "
                + re.escape(recorded_kernel_version.encode("utf-8"))
                + rb"(?=[\s(]|$)"
            )
            if kernel_version_named else None
        )
        kernel_version_seen = bool(kernel_banner_pattern and kernel_banner_pattern.search(raw))
        notice_match = re.search(rb"(?m)^" + re.escape(RUNNING_NOTICE.encode("ascii")) + rb"\r?$", raw)
        completion_match = MARKER_LINE.search(raw)
        # Count the protocol tag separately from syntactically valid reports. Otherwise a valid line plus a
        # malformed extra line would look like exactly one report because the strict parser silently skips the
        # malformed event. One tagged line and one fully valid line are both required for this boot.
        cpuid_tagged_lines = list(CPUID_TAGGED_LINE.finditer(raw))
        cpuid_matches = list(CPUID_LINE.finditer(raw))
        cpuid_report_count = len(cpuid_tagged_lines)
        cpuid_observation = None
        cpuid_nonce = ""
        cpuid_boot_id = ""
        cpuid_profile_matches = False
        cpuid_binding_ok = False
        if cpuid_report_count == 1 and len(cpuid_matches) == 1:
            cpuid_match = cpuid_matches[0]
            cpuid_nonce = cpuid_match.group(1).decode("ascii")
            cpuid_boot_id = cpuid_match.group(2).decode("ascii")
            cpuid_vendor = cpuid_match.group(3).decode("ascii")
            cpuid_max_basic = int(cpuid_match.group(4), 16)
            cpuid_registers = {
                "leaf1_eax": cpuid_match.group(5).decode("ascii"),
                "leaf1_ecx": cpuid_match.group(6).decode("ascii"),
                "leaf1_edx": cpuid_match.group(7).decode("ascii"),
                "leaf7_eax": cpuid_match.group(8).decode("ascii"),
                "leaf7_ebx": cpuid_match.group(9).decode("ascii"),
                "leaf7_ecx": cpuid_match.group(10).decode("ascii"),
                "leaf7_edx": cpuid_match.group(11).decode("ascii"),
                "max_extended": cpuid_match.group(12).decode("ascii"),
                "ext1_eax": cpuid_match.group(13).decode("ascii"),
                "ext1_ecx": cpuid_match.group(14).decode("ascii"),
                "ext1_edx": cpuid_match.group(15).decode("ascii"),
            }
            signature = int(cpuid_registers["leaf1_eax"], 16)
            cpu_identity = decode_cpuid_signature(signature)
            qemu_record = boot["guest"].get("qemu", {})
            if not isinstance(qemu_record, dict):
                qemu_record = {}
            qemu_profile_ok = (
                qemu_record.get("machine") == QEMU_MACHINE
                and qemu_record.get("accel") == QEMU_ACCELERATOR
                and qemu_record.get("cpu") == QEMU_CPU_MODEL
            )
            cpuid_binding_ok = (
                cpuid_nonce == record_nonce
                and cpuid_boot_id.casefold() in {boot_id.casefold() for _, boot_id in decoded}
            )
            cpuid_profile_matches = (
                qemu_profile_ok
                and cpuid_vendor == QEMU_CPU_VENDOR
                and cpuid_max_basic == QEMU_CPU_MAX_BASIC_LEAF
                and cpu_identity["family"] == QEMU_CPU_FAMILY
                and cpu_identity["model"] == QEMU_CPU_MODEL_NUMBER
                and int(cpuid_registers["max_extended"], 16) >= 0x80000001
            )
            cpuid_observation = {
                "nonce": cpuid_nonce,
                "boot_id": cpuid_boot_id,
                "vendor": cpuid_vendor,
                "max_basic": f"{cpuid_max_basic:08x}",
                "leaf1_eax": cpuid_registers["leaf1_eax"],
                "identity": cpu_identity,
                **cpuid_registers,
                "recorded_qemu_profile": {
                    "machine": qemu_record.get("machine"),
                    "accel": qemu_record.get("accel"),
                    "cpu": qemu_record.get("cpu"),
                },
                "profile_matches": cpuid_profile_matches,
                "bound_to_marker": cpuid_binding_ok,
            }
        observed.append({
            "index": index,
            "guest": boot["guest"],
            "record_error": boot["record_error"],
            "serial": str(boot["serial"]),
            "bytes": len(raw),
            "nonce": boot["nonce"].decode() if isinstance(boot["nonce"], bytes) else boot["nonce"],
            "record_nonce": record_nonce,
            "record_prefix": record_prefix,
            "expected_boot_line": expected_line,
            "marker_contract_ok": marker_contract_ok,
            "host_boot_id": host_boot_id,
            "marker_lines": [n for n, _ in decoded],
            "boot_ids": [b for _, b in decoded],
            "cpuid_report_count": cpuid_report_count,
            "cpuid": cpuid_observation,
            "cpuid_nonce": cpuid_nonce,
            "cpuid_boot_id": cpuid_boot_id,
            "cpuid_profile_matches": cpuid_profile_matches,
            "cpuid_binding_ok": cpuid_binding_ok,
            "kernel_version": recorded_kernel_version,
            "kernel_version_named": kernel_version_named,
            "guest_kernel_version_seen": kernel_version_seen,
            # Ordering, not presence: the exact standalone notice has to arrive *before* the completion line it is
            # supposed to distinguish, or arbitrary text containing the token could stand in for userspace.
            "notice_at": notice_match.start() if notice_match else -1,
            "completion_at": completion_match.start() if completion_match else -1,
        })

    # 2 — this image, not merely some image. Require a version-shaped value from each record and an exact
    # `Linux version` banner in that boot's own serial file; a missing version can never match the empty string.
    version_failures = []
    for boot in observed:
        if not boot["kernel_version_named"]:
            version_failures.append(
                f"log {boot['index']}: image names no kernel build to attribute a boot to"
            )
        elif not boot["guest_kernel_version_seen"]:
            version_failures.append(
                f"log {boot['index']}: serial output does not carry its recorded kernel version"
            )
    version_seen = bool(observed) and not version_failures
    version_evidence = (
        "each boot's recorded kernel version appears in its own Linux version banner"
        if version_seen else "; ".join(version_failures or ["no guest image records to compare"])
    )
    out.append(Criteria(
        "emulator_ran_this_guest",
        version_seen,
        version_evidence,
        "the serial output does not carry the version string recorded in that boot's guest image, so the boot "
        "cannot be attributed to the image this run built",
    ))

    # 3 — the marker, with the nonce compiled into the image, exactly once per boot
    # Each boot carries its own nonce, because the image is rebuilt per boot; what must hold is that the
    # marker line names exactly that boot's nonce, once, and that the nonces are distinct hex strings.
    nonce_ok = bool(observed) and all(
        boot["marker_lines"] == [boot["nonce"]]
        and boot["nonce"] == boot["record_nonce"]
        and boot["marker_contract_ok"]
        and re.fullmatch(r"[0-9a-f]{16}", boot["nonce"])
        for boot in observed
    ) and len({boot["nonce"] for boot in observed}) == len(observed)
    out.append(Criteria(
        "guest_emitted_its_marker",
        nonce_ok,
        json.dumps([{"expected_nonce": b["nonce"], "record_nonce": b["record_nonce"],
                     "record_prefix": b["record_prefix"], "expected_boot_line": b["expected_boot_line"],
                     "marker_contract_ok": b["marker_contract_ok"], "marker_lines": b["marker_lines"]}
                    for b in observed]),
        "no single marker line matches the builder record's exact 16-lowercase-hex nonce, or more than one "
        "marker was recorded for a boot: the completion is counted, not assumed, because a repeated line usually "
        "means a log that was never truncated",
    ))

    # 4 — one guest-side CPU snapshot, bound to the same image nonce and kernel boot id as the completion event.
    # Its identity is checked only against the selected generic QEMU model; it says nothing about a PS5 CPU or
    # any genuine kernel requirement. Leaf 7 and the selected extended registers are retained as raw evidence.
    cpuid_ok = bool(observed) and all(
        boot["cpuid_report_count"] == 1
        and boot["cpuid_binding_ok"]
        and boot["cpuid_profile_matches"]
        for boot in observed
    )
    cpuid_detail = json.dumps([
        {
            "boot": boot["index"],
            "report_count": boot["cpuid_report_count"],
            "nonce": boot["cpuid_nonce"],
            "boot_id": boot["cpuid_boot_id"],
            "bound_to_marker": boot["cpuid_binding_ok"],
            "matches_generic_qemu_profile": boot["cpuid_profile_matches"],
            "observation": boot["cpuid"],
        }
        for boot in observed
    ], sort_keys=True)
    out.append(Criteria(
        "generic_guest_cpuid_matches_recorded_profile",
        cpuid_ok,
        cpuid_detail,
        "each boot must emit exactly one guest-side CPUID report bound to that image's nonce and marker boot id, "
        "with the generic QEMU EPYC-Rome vendor/family/model/max-leaf fingerprint. This check characterizes only "
        "the selected generic VM and is not a PS5 CPU requirement or compatibility result",
    ))

    # 5 — the value only a running guest could print. The recorded host id has to agree with the independent
    # host-facts capture, and a guest id must be absent from that same log. An absent capture is not an empty pass.
    forged = []
    host_ids_valid = provisioning_available
    provisioning_lower = provisioning_log.lower()
    host_ids = []
    if not provisioning_available:
        forged.append("the provisioning log is missing or unreadable; host boot ids cannot be corroborated")
    for boot in observed:
        host_boot_id = boot["host_boot_id"]
        if re.fullmatch(BOOT_ID_TEXT_PATTERN, host_boot_id) is None:
            host_ids_valid = False
            forged.append(f"host boot id for log {boot['index']} is missing or not a canonical UUID")
        else:
            normalized_host_id = host_boot_id.casefold()
            host_ids.append(normalized_host_id)
            if provisioning_available and normalized_host_id.encode("ascii") not in provisioning_lower:
                host_ids_valid = False
                forged.append(f"host boot id for log {boot['index']} does not appear in the host facts log")
        for boot_id in boot["boot_ids"]:
            if host_boot_id and boot_id.casefold() == host_boot_id.casefold():
                forged.append(f"bootid {boot_id} is the building host's own")
            if boot_id.lower().encode("ascii") in provisioning_lower:
                forged.append(f"bootid {boot_id} was already present in the provisioning log")
    if len(set(host_ids)) > 1:
        host_ids_valid = False
        forged.append("guest image records disagree about the host boot id")
    any_boot_id = any(boot["boot_ids"] for boot in observed)
    origin_detail = (
        f"guest boot ids {sorted({b for boot in observed for b in boot['boot_ids']})} vs host boot ids "
        f"{[boot['host_boot_id'] or 'unread' for boot in observed]}"
    )
    if forged:
        origin_detail += "; findings: " + "; ".join(forged)
    out.append(Criteria(
        "marker_originated_in_the_guest",
        any_boot_id and host_ids_valid and not forged,
        origin_detail,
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

    # 5 — each boot's own production-backend log must show the engine id, the fixed factory id, the concrete
    # implementation type, process start, exact completion, claim and shutdown in order. The external process
    # list corroborates that boot's PID and executable; record agreement or --backend-id alone is insufficient.
    backend_ids = []
    backend_record_ok = True
    backend_observations = []
    for boot in observed:
        source = boots[boot["index"] - 1]
        backend_log, backend_available = read_capture(
            str(source["backend_log"]) if source["backend_log"] is not None else None
        )
        shutdown_log, shutdown_available = read_capture(
            str(source["shutdown_log"]) if source["shutdown_log"] is not None else None
        )
        same_backend_log = False
        if source["backend_log"] is not None and source["shutdown_log"] is not None:
            try:
                same_backend_log = source["backend_log"].resolve() == source["shutdown_log"].resolve()
            except (OSError, RuntimeError, ValueError):
                same_backend_log = False

        init_events = event_messages(backend_log, "exec.011")
        valid_inits = []
        for line_number, message in init_events:
            match = re.fullmatch(
                r"initialized backend=([A-Za-z0-9_.-]+) "
                r"factory_backend=([A-Za-z0-9_.-]+) "
                r"implementation=([A-Za-z0-9_.]+) label=.+ kind=GenericGuest",
                message,
            )
            if match:
                valid_inits.append((line_number, match.group(1), match.group(2), match.group(3)))
        init_ok = backend_available and len(init_events) == 1 and len(valid_inits) == 1
        init_detail = ""
        if not backend_available:
            init_detail = "backend log missing or unreadable"
        elif len(init_events) != 1:
            init_detail = f"{len(init_events)} tagged initialization events"
        elif len(valid_inits) != 1:
            init_detail = "tagged initialization event is malformed or not GenericGuest"
        reported_backend_id = valid_inits[0][1] if init_ok else ""
        factory_backend_id = valid_inits[0][2] if init_ok else ""
        implementation = valid_inits[0][3] if init_ok else ""
        actual_backend_id = factory_backend_id if init_ok else ""
        runtime_identity_ok = (
            init_ok
            and reported_backend_id == factory_backend_id
            and factory_backend_id == RUNTIME_BACKEND_ID
            and implementation == RUNTIME_BACKEND_IMPLEMENTATION
        )
        if init_ok and not runtime_identity_ok:
            init_detail = (
                f"runtime identity disagrees: backend={reported_backend_id!r}, "
                f"factory={factory_backend_id!r}, implementation={implementation!r}; expected "
                f"{RUNTIME_BACKEND_ID!r} from {RUNTIME_BACKEND_IMPLEMENTATION}"
            )
        backend_ids.append(actual_backend_id)

        profile_expected_message = (
            f"launch platform machine={QEMU_MACHINE} accel={QEMU_ACCELERATOR} cpu={QEMU_CPU_MODEL}"
        )
        profile_events = event_messages(backend_log, "exec.018")
        profile_ok = backend_available and len(profile_events) == 1 and profile_events[0][1] == profile_expected_message
        profile_line = profile_events[0][0] if len(profile_events) == 1 else 0
        if not backend_available:
            profile_detail = "backend log missing or unreadable"
        elif len(profile_events) != 1:
            profile_detail = f"{len(profile_events)} tagged QEMU profile events"
        elif profile_events[0][1] != profile_expected_message:
            profile_detail = f"tagged QEMU profile is {profile_events[0][1]!r}, expected {profile_expected_message!r}"
        else:
            profile_detail = "recorded q35/tcg/EPYC-Rome profile logged by the production backend"

        record_backend_id_present = "backend_id" in boot["guest"]
        declared_backend = boot["guest"].get("backend_id")
        if record_backend_id_present:
            declared_backend_ok = (
                isinstance(declared_backend, str) and bool(declared_backend)
                and declared_backend == actual_backend_id
            )
        else:
            # The image record describes an artifact, not the backend selected later to run it. Absence is neutral;
            # when a record does carry a backend id, it can only corroborate the runtime identity, never provide it.
            declared_backend_ok = True
        requested_backend_ok = args.backend_id == actual_backend_id
        backend_record_ok = backend_record_ok and declared_backend_ok and requested_backend_ok

        start_events = event_messages(backend_log, "exec.012")
        valid_starts = []
        for line_number, message in start_events:
            match = re.fullmatch(r"emulator started pid=([1-9][0-9]*) marker=([A-Za-z0-9_-]+)", message)
            if match and match.group(2) == MARKER:
                valid_starts.append((line_number, match.group(1)))
        start_ok = len(start_events) == 1 and len(valid_starts) == 1
        start_detail = ""
        if len(start_events) != 1:
            start_detail = f"{len(start_events)} tagged start events"
        elif len(valid_starts) != 1:
            start_detail = "tagged start event is malformed or names a different marker"
        pid = valid_starts[0][1] if start_ok else ""
        start_line = start_events[0][0] if len(start_events) == 1 else 0

        completion_events = event_messages(backend_log, "exec.014")
        completion_quotes = [
            (line_number, message[len("completion observed: "):])
            for line_number, message in completion_events
            if message.startswith("completion observed: ")
        ]
        quote = completion_quotes[0][1] if len(completion_quotes) == 1 else ""
        quoted = MARKER_LINE.fullmatch(quote.encode("utf-8")) if quote else None
        expected_lines = {
            f"{MARKER} nonce={nonce} bootid={boot_id}"
            for nonce, boot_id in zip(boot["marker_lines"], boot["boot_ids"])
        }
        completion_ok = (
            len(completion_events) == 1 and len(completion_quotes) == 1 and bool(quoted)
            and quote in expected_lines and quoted.group(1).decode() == boot["nonce"]
            and boot["nonce"] == boot["record_nonce"] and boot["marker_contract_ok"]
        )
        completion_detail = ""
        if not completion_events:
            completion_detail = "without an `exec.014` event tag"
        elif len(completion_events) != 1:
            completion_detail = f"{len(completion_events)} tagged completion quotes are ambiguous"
        elif len(completion_quotes) != 1:
            completion_detail = "tagged completion event is malformed"
        elif quote == RUNNING_NOTICE:
            completion_detail = "backend quoted the running notice, not the completion marker"
        elif not quoted:
            completion_detail = "completion quote is not a canonical marker line"
        elif quote not in expected_lines:
            later_boot = next((other["index"] for other in observed if other["index"] != boot["index"]
                               and quote in {
                                   f"{MARKER} nonce={nonce} bootid={boot_id}"
                                   for nonce, boot_id in zip(other["marker_lines"], other["boot_ids"])
                               }), None)
            completion_detail = (
                f"completion quote belongs to later boot, not boot {boot['index']}"
                if later_boot is not None and later_boot > boot["index"]
                else "completion quote does not match this boot's serial marker"
            )
        elif quoted.group(1).decode() != boot["nonce"]:
            completion_detail = "completion quote nonce does not match this boot's image"
        elif boot["nonce"] != boot["record_nonce"] or not boot["marker_contract_ok"]:
            completion_detail = "completion quote does not satisfy this boot's image-record marker contract"
        completion_line = completion_events[0][0] if len(completion_events) == 1 else 0

        sentence_for_boot = E2_SENTENCE.format(backend=actual_backend_id or "unverified")
        claim_events = event_messages(backend_log, "harness.claim")
        claim_messages = [message for _, message in claim_events]
        claim_ok = len(claim_events) == 1 and claim_messages == [sentence_for_boot]
        if len(claim_events) != 1:
            claim_detail = f"{len(claim_events)} tagged E2 claim events"
        elif claim_messages != [sentence_for_boot]:
            claim_detail = f"claim did not match; expected {sentence_for_boot!r}"
        else:
            claim_detail = ""
        claim_line = claim_events[0][0] if len(claim_events) == 1 else 0

        stop_events = event_messages(shutdown_log, "exec.015")
        status_events = event_messages(shutdown_log, "harness.shutdown")
        stop_ok = False
        stop_detail = "shutdown log missing or unreadable" if not shutdown_available else "stop event unverified"
        stop_line = status_line = 0
        if len(stop_events) == 1 and len(status_events) == 1 and same_backend_log:
            stop_line, stop_message = stop_events[0]
            status_line, status_message = status_events[0]
            stop_match = re.fullmatch(
                r"guest process ([1-9][0-9]*) ended=(True|False) graceful=(True|False) stillAlive=(True|False)",
                stop_message,
            )
            status_match = re.search(r"(?:^|; )shutdown: (.+)$", status_message)
            if not stop_match:
                stop_detail = "tagged stop event has an unrecognized shape"
            elif not pid or stop_match.group(1) != pid:
                stop_detail = "stop event PID does not match this boot's backend start event"
            elif stop_match.group(2) != "True" or stop_match.group(4) != "False":
                stop_detail = "stop event does not report an ended process with no live orphan"
            elif not status_match:
                stop_detail = "final status has no shutdown classification"
            else:
                expected_shutdown = (
                    "emulator honoured its monitor and exited" if stop_match.group(3) == "True"
                    else "the monitor never answered; the process ended by Kill or on its own"
                )
                if status_match.group(1) == expected_shutdown and stop_line < status_line:
                    stop_ok = True
                    stop_detail = expected_shutdown
                elif stop_line >= status_line:
                    stop_detail = "final status precedes the backend stop event"
                else:
                    stop_detail = "final status disagrees with the backend stop classification"
        elif not same_backend_log:
            stop_detail = "start and shutdown evidence do not come from the same log file"
        else:
            stop_detail = (
                f"expected one tagged stop event and one final status, found "
                f"{len(stop_events)} and {len(status_events)}"
            )

        during, during_available = read_capture(
            str(source["pgrep_during"]) if source["pgrep_during"] is not None else None
        )
        corroborated = bool(pid) and during_available and has_qemu_pid(during, pid)
        order_ok = (
            init_ok and profile_ok and start_ok and completion_ok and claim_ok and stop_ok
            and valid_inits[0][0] < profile_line < start_line < completion_line < claim_line < stop_line < status_line
        )
        if not order_ok:
            stop_detail += "; backend event order is invalid"
        diagnostics = [detail for detail in
                       (init_detail, profile_detail, start_detail, completion_detail, claim_detail) if detail]
        if not corroborated:
            if not pid:
                diagnostics.append("runner could not corroborate a PID because the start event was invalid")
            elif not during_available:
                diagnostics.append(f"process-during capture missing or unreadable for pid {pid}")
            else:
                diagnostics.append(f"runner did not see pid {pid} as a qemu-system process")
        if not stop_ok:
            diagnostics.append(stop_detail)
        if not order_ok:
            diagnostics.append("backend event order is invalid")
        if not declared_backend_ok:
            diagnostics.append("image record backend id does not match the backend log")
        if not requested_backend_ok:
            diagnostics.append("backend id does not match the requested backend id")
        backend_observations.append({
            "boot": boot["index"],
            "backend_id": actual_backend_id,
            "reported_backend_id": reported_backend_id,
            "factory_backend_id": factory_backend_id,
            "implementation": implementation,
            "runtime_identity_ok": runtime_identity_ok,
            "qemu_profile_ok": profile_ok,
            "qemu_profile_detail": profile_detail,
            "pid": pid,
            "completion_quote": quote,
            "completion_matches_serial": completion_ok,
            "process_list_corroborated": corroborated,
            "event_order_ok": order_ok,
            "shutdown_classified": stop_ok,
            "shutdown_detail": stop_detail,
            "diagnostics": diagnostics,
            "record_backend_id_present": record_backend_id_present,
            "record_backend_id_ok": declared_backend_ok,
            "requested_backend_id_ok": requested_backend_ok,
        })

    backend_ids_consistent = (
        bool(backend_ids) and len(backend_ids) == len(observed)
        and all(backend_ids) and len(set(backend_ids)) == 1 and backend_record_ok
        and all(run["runtime_identity_ok"] for run in backend_observations)
    )
    backend_id = backend_ids[0] if backend_ids and backend_ids[0] else "unverified"
    sentence = E2_SENTENCE.format(backend=backend_id)
    production_ok = (
        bool(backend_observations) and len(backend_observations) == len(observed)
        and all(
            run["backend_id"] and run["runtime_identity_ok"] and run["qemu_profile_ok"]
            and run["completion_matches_serial"] and run["process_list_corroborated"] and run["event_order_ok"]
            and run["shutdown_classified"] and run["record_backend_id_ok"]
            and run["requested_backend_id_ok"]
            for run in backend_observations
        )
        and backend_ids_consistent
    )
    backend_detail = "; ".join(
        f"boot {run['boot']}: backend {run['backend_id'] or 'unverified'} "
        f"(reported={run['reported_backend_id'] or 'unverified'}, "
        f"factory={run['factory_backend_id'] or 'unverified'}, "
        f"implementation={run['implementation'] or 'unverified'}, "
        f"runtime={'matched' if run['runtime_identity_ok'] else 'mismatched'}), "
        f"QEMU profile={'matched' if run['qemu_profile_ok'] else 'mismatched'}, "
        f"pid {run['pid'] or 'unverified'}, "
        f"quote={'matched serial' if run['completion_matches_serial'] else 'unmatched'}, "
        f"process={'corroborated' if run['process_list_corroborated'] else 'not corroborated'}, "
        f"order={'valid' if run['event_order_ok'] else 'invalid'}, shutdown={run['shutdown_detail']}"
        + (f"; findings: {', '.join(run['diagnostics'])}" if run["diagnostics"] else "")
        for run in backend_observations
    ) or "no per-boot backend logs"
    out.append(Criteria(
        "production_backend_observed_it",
        production_ok,
        backend_detail,
        "every boot must have one production initialization whose engine id matches the compiled factory id and "
        "concrete EmulatedGuestBackend implementation, then a start, exact serial-matched completion, the exact E2 "
        "claim, a PID corroborated as QEMU by the runner, and a same-file ordered stop/status record. Missing or "
        "malformed tagged events, mismatched runtime/factory/requested ids, or evidence from only one boot cannot "
        "establish the production backend's repeated result",
    ))

    # 6 — identity of the image, re-measured now, and the same paths QEMU was told to load.
    identity_ok = True
    identity_detail = []
    for boot in observed:
        guest_record = boot["guest"]
        if boot["record_error"]:
            identity_ok = False
            identity_detail.append(f"record (boot {boot['index']}): {boot['record_error']}")
        qemu_record = guest_record.get("qemu", {})
        if not isinstance(qemu_record, dict):
            qemu_record = {}
        if guest_record.get("experiment") != "EXP-BG":
            identity_ok = False
            identity_detail.append(f"record (boot {boot['index']}): experiment is not the string EXP-BG")
        for field, value in (
            ("built_at", guest_record.get("built_at")),
            ("qemu.append", qemu_record.get("append")),
            ("qemu.serial", qemu_record.get("serial")),
        ):
            if not isinstance(value, str) or not value.strip():
                identity_ok = False
                identity_detail.append(f"record (boot {boot['index']}): required string {field} is missing or mistyped")
        for field, expected in (
            ("machine", QEMU_MACHINE),
            ("accel", QEMU_ACCELERATOR),
            ("cpu", QEMU_CPU_MODEL),
        ):
            if qemu_record.get(field) != expected:
                identity_ok = False
                identity_detail.append(
                    f"record (boot {boot['index']}): qemu.{field} is not the explicit generic profile {expected!r}"
                )
        for part, qemu_key in (("kernel", "kernel"), ("initramfs", "initrd")):
            item = guest_record.get(part, {})
            if not isinstance(item, dict):
                identity_ok = False
                identity_detail.append(f"{part} (boot {boot['index']}): record is not a JSON object")
                continue
            artifact_path = item.get("path")
            qemu_path = qemu_record.get(qemu_key)
            if not same_recorded_path(artifact_path, qemu_path):
                identity_ok = False
                identity_detail.append(
                    f"{part} (boot {boot['index']}): artifact path and qemu.{qemu_key} disagree or are not strings"
                )
                continue
            expected_size = item.get("bytes")
            if isinstance(expected_size, bool) or not isinstance(expected_size, int) or expected_size <= 0:
                identity_ok = False
                identity_detail.append(
                    f"{part} (boot {boot['index']}): recorded byte count is not a positive JSON integer"
                )
                continue
            expected_digest = item.get("sha256")
            if not isinstance(expected_digest, str) or re.fullmatch(r"[0-9a-fA-F]{64}", expected_digest) is None:
                identity_ok = False
                identity_detail.append(f"{part} (boot {boot['index']}): recorded SHA-256 is missing or malformed")
                continue
            path = Path(artifact_path)
            try:
                if not path.is_file():
                    identity_ok = False
                    identity_detail.append(f"{part} (boot {boot['index']}): {path} missing")
                    continue
                digest = sha256_file(path)
                actual_size = path.stat().st_size
            except (OSError, RuntimeError, ValueError) as error:
                identity_ok = False
                identity_detail.append(
                    f"{part} (boot {boot['index']}): file could not be measured ({type(error).__name__})"
                )
                continue
            if digest != expected_digest.lower():
                identity_ok = False
                identity_detail.append(f"{part} (boot {boot['index']}): digest drifted")
            elif actual_size != expected_size:
                identity_ok = False
                identity_detail.append(f"{part} (boot {boot['index']}): size drifted")
            else:
                identity_detail.append(f"{part} boot {boot['index']}: {digest[:16]}… "
                                       f"{actual_size} B matches its record and QEMU path")
    out.append(Criteria(
        "image_identity_holds",
        identity_ok,
        "; ".join(identity_detail),
        "the bytes on disk no longer match the record, so the verdict would describe an image that is not "
        "the one available; rebuild rather than editing the record",
    ))

    # 7 — every boot's stop is classified, and each post-stop process capture explicitly says no QEMU matched.
    after_results = [qemu_process_capture(source["pgrep_after"]) for source in boots]
    shutdown_ok = (
        len(backend_observations) == len(observed)
        and all(run["shutdown_classified"] and run["event_order_ok"] for run in backend_observations)
    )
    after_ok = len(after_results) == len(observed) and all(ok for ok, _ in after_results)
    shutdown_detail = "; ".join(
        f"boot {run['boot']}: {run['shutdown_detail']}; "
        f"{after_results[index][1] if index < len(after_results) else 'process capture missing'}"
        for index, run in enumerate(backend_observations)
    ) or "no per-boot stop or process captures"
    out.append(Criteria(
        "shutdown_classified_and_clean",
        shutdown_ok and after_ok,
        shutdown_detail,
        "each backend log must report one completed stop for that boot's started PID, its final status must "
        "repeat the classification in order, and every explicit post-stop pgrep capture must exit 1 with no "
        "QEMU process lines; missing, malformed or inconclusive captures are not an empty clean result",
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

    # 9 — every boot's image kind and backend id must support the same ceiling sentence.
    image_kinds = []
    for boot in observed:
        kernel_record = boot["guest"].get("kernel", {})
        if not isinstance(kernel_record, dict):
            kernel_record = {}
        kind = kernel_record.get("kind", "")
        image_kinds.append(kind if isinstance(kind, str) else str(kind))
    kinds_are_generic = bool(image_kinds) and all(kind == "GenericGuest" for kind in image_kinds)
    generic_record_ok = kinds_are_generic and backend_ids_consistent
    kind_detail = (
        f"image kinds {image_kinds}; backend ids {backend_ids}; "
        f"the sentence this earns is {sentence!r}"
    )
    evidence_corpus = [
        provisioning_log,
        version_line.encode("utf-8"),
        sentence.encode("utf-8"),
        *[read(source["backend_log"]) for source in boots if source["backend_log"] is not None],
        *[read(source["shutdown_log"]) for source in boots if source["shutdown_log"] is not None],
        *[read(source["pgrep_during"]) for source in boots if source["pgrep_during"] is not None],
        *[read(source["pgrep_after"]) for source in boots if source["pgrep_after"] is not None],
        *[read(Path(boot["serial"])) for boot in observed],
        *[json.dumps(boot["guest"], sort_keys=True).encode("utf-8") for boot in observed],
    ]
    corpus = b"\n".join(evidence_corpus)
    forbidden_hit = [word for word in FORBIDDEN if word in corpus.decode("latin-1").lower()]
    out.append(Criteria(
        "generic_guest_kind_recorded",
        generic_record_ok,
        kind_detail,
        "every boot must name a GenericGuest, and the observed runtime id must agree with the compiled factory id, "
        "the concrete backend implementation and the exact E2 sentence. An optional backend_id in an image record "
        "may add a consistency check but cannot supply the runtime identity. A PC5-authored workload that boots is a "
        "workload: this repository's own rule, and this tool will not talk its way past it",
    ))
    out.append(Criteria(
        "no_overstatement_in_the_record",
        not forbidden_hit,
        "no forbidden claim present" if not forbidden_hit else f"found {forbidden_hit}",
        "the record asserts something the ladder has no evidence for",
    ))

    first_kernel = guest.get("kernel", {}) if isinstance(guest.get("kernel", {}), dict) else {}
    first_initramfs = guest.get("initramfs", {}) if isinstance(guest.get("initramfs", {}), dict) else {}
    first_init = guest.get("init", {}) if isinstance(guest.get("init", {}), dict) else {}
    first_qemu = guest.get("qemu", {}) if isinstance(guest.get("qemu", {}), dict) else {}
    record.update({
        "guest": {
            "kernel": first_kernel,
            "initramfs": {key: value for key, value in first_initramfs.items() if key != "entries"},
            "init": first_init,
            "qemu": first_qemu,
        },
        "host": guest.get("host", {}),
        "boots": observed,
        "backend": {
            "id": backend_id,
            "e2_sentence": sentence,
            "per_boot": backend_observations,
        },
        "emulator": {"version": version_line},
        "criteria": [c.as_dict() for c in out],
        "level_before": "application-builds (E1)",
    })
    earned = all(c.ok for c in out)
    record["e2_earned"] = earned
    record["earned_level"] = "generic-guest (E2)" if earned else "application-builds (E1)"
    record["not_claimed"] = [
        "no PS5 component, service, key or firmware byte is involved in this guest; it is a Linux kernel "
        "supplied by the runner's distribution, and the only PC5-authored part is one payload that reports and waits",
        "the CPUID snapshot describes only the generic QEMU virtual CPU and does not establish Sony's CPU "
        "requirements or compatibility",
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
    parser.add_argument("--backend-log", action="append", default=[],
                        help="one production-backend log per boot, in the same order as --guest")
    parser.add_argument("--provisioning-log", default=None, help="the build/provision log, searched for a "
                                                                  "boot id that could not have come from a guest")
    parser.add_argument("--emulator-version", default=None, help="file holding the emulator's --version output")
    parser.add_argument("--shutdown-log", action="append", default=[],
                        help="one same-file backend shutdown log per boot, in the same order as --guest")
    parser.add_argument("--pgrep", action="append", default=[],
                        help="one post-stop pgrep capture per boot, including its explicit exit status")
    parser.add_argument("--pgrep-during", action="append", default=[],
                        help="one process-list capture per boot; corroborates the PID the backend logged")
    parser.add_argument("--backend-id", required=True,
                        help="expected production backend id; must match the runtime's fixed factory-id evidence")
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
