#!/usr/bin/env python3
"""The PS5 boot dependency chain, as data: one row per link, eight attributes per row, no aggregates.

Why this file exists
-------------------
``docs/playstation/BOOT_FEASIBILITY.md`` already carries the chain as prose and two tables, and
``docs/architecture/COMPATIBILITY_READINESS.json`` carries one verdict per *progress dimension*. Neither
answers the question the campaign was given, which is narrower and harder: for each individual link in the
chain, what is publicly established, what does PC5 implement, what is missing, what needs console silicon,
what needs a secret, what may lawfully be reproduced, what can be tested here with synthetic fixtures, and
what would need real hardware before anybody could say the link works.

Those eight attributes are the whole point. A summary that says "CPU: compatible" is answering one of the
eight and letting the reader infer the other seven, which is the inference this repository has been
repeatedly caught making. So every attribute here is a separate field with its own evidence list, and
``tests/test_pc5_app_structure.py::BootDependencyMapTests`` refuses the file when an attribute is empty,
when an evidence path does not exist, or when a row's fields contradict each other.

What this file is not
--------------------
It is not a progress bar. There is no count of "8 of 11 links complete" anywhere in the output, and the
gate refuses a ``totals`` key. The chain is a *sequence of dependencies*: rows 2, 3 and 11 blocked on
inputs PC5 will not obtain, and a row that is fully testable (row 1) is worth nothing to booting because
row 2 is upstream of execution and downstream of nothing.

Every state below is the project's own reading of what is public as of the ``generated`` date. The
research documents cited in each row are the source; where a row says ``not-established`` it means nobody
has shown it, not that it has been shown false.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSON_PATH = os.path.join("docs", "architecture", "PS5_BOOT_DEPENDENCIES.json")
MD_PATH = os.path.join("docs", "architecture", "PS5_BOOT_DEPENDENCIES.md")

SCHEMA = "pc5.ps5-boot-dependencies/1"

#: The eight attributes, in the order the campaign asked for them. Renaming one here renames it in the
#: rendered document and in the gate; a row that omits one is refused, because the missing attribute is
#: exactly the one a reader would otherwise fill in by guessing.
ATTRIBUTES = (
    "publicly_established",
    "implemented_in_pc5",
    "missing",
    "needs_hardware",
    "needs_proprietary",
    "lawfully_reproducible",
    "synthetic_testable",
    "needs_future_real_hardware_evidence",
)

#: The vocabulary per attribute. Free text is allowed only in ``note``, so that a state can be compared,
#: gated and diffed; a new state has to be added here before any row may use it.
VOCABULARY = {
    "publicly_established": ("established", "partial", "not-established"),
    "implemented_in_pc5": ("implemented", "partial", "none"),
    "missing": ("named", "unnameable"),
    "needs_hardware": ("yes", "no"),
    "needs_proprietary": ("yes", "no", "unknown"),
    "lawfully_reproducible": ("yes", "yes-with-owner-inputs", "no", "unknown"),
    "synthetic_testable": ("yes", "partial", "no"),
    "needs_future_real_hardware_evidence": ("yes", "no"),
}

#: The four rows the campaign named as needing a capability model rather than a verdict. The other seven
#: rows carry no ``capability`` block, and the gate enforces that asymmetry: a capability model for "trust
#: anchor" would be invented, since nothing about it is observable from here.
CAPABILITY_ROWS = ("cpu", "memory", "gpu", "storage")
CAPABILITY_KEYS = ("observed_here", "required_by_the_genuine_system", "gap", "forbidden_inference")

#: Rows whose required input is not public may not state a requirement as fact. The gate looks for one of
#: these words in ``required_by_the_genuine_system`` for the four capability rows, which is a weak check
#: with a strong purpose: it is what stops a future edit from replacing "unknown" with a confident number
#: nobody can source.
UNKNOWN_MARKERS = ("unknown", "not public", "not established", "undocumented")

LEVEL = "application-builds (E1)"

# -------------------------------------------------------------------------------------------
# The table. Each row: id, chain step (as BOOT_FEASIBILITY.md numbers it), the requirement in
# one clause, then the eight attributes as (state, note, [evidence]) and an optional capability.
# Evidence paths are repository-relative and are checked for existence by the gate.
# -------------------------------------------------------------------------------------------
ROWS = [
    {
        "id": "container",
        "step": 1,
        "requirement": "the system software's outer container understood",
        "publicly_established": ("partial",
                                 "the magic at 0x00 and a file table at 0x30 are documented; the record "
                                 "layout is disputed between two community layouts",
                                 ["docs/research/PUP_FORMAT_FINDINGS.md", "tools/pup_format.py"]),
        "implemented_in_pc5": ("implemented",
                               "a bounded, read-only analyst and the same reader inside the app, both "
                               "refusing to claim more than the header and table",
                               ["tools/pup_format.py", "app/src/PC5.Core/Firmware/PupContainer.cs"]),
        "missing": ("named",
                    "a payload to read: the repository holds a 135-byte Git LFS pointer, not the 1.4 GB object",
                    ["PS5UPDATE.PUP"]),
        "needs_hardware": ("no", "parsing a header needs no device", []),
        "needs_proprietary": ("no",
                              "the two disputed layouts are public descriptions; nothing here needs a secret",
                              ["docs/research/PUP_FORMAT_FINDINGS.md"]),
        "lawfully_reproducible": ("yes",
                                  "synthetic containers are written from the published layouts and are the "
                                  "only input either reader has ever been shown",
                                  ["tools/mkpup.py", "tools/pup_fixture.py"]),
        "synthetic_testable": ("yes",
                               "21 fixture cases, three of them cross-checked between the two grammars' own "
                               "readers, plus the integrity states",
                               ["tests/test_pup_format.py", "app/tests/PC5.Core.Tests/PupContainerTests.cs"]),
        "needs_future_real_hardware_evidence": ("no",
                                                "a real package on any host would settle it; no console needed",
                                                []),
    },
    {
        "id": "payload_access",
        "step": 2,
        "requirement": "a verified, authorised way to obtain the inner components",
        "publicly_established": ("partial",
                                "Sony publishes update packages and their digests; what is inside them is "
                                "encrypted per version",
                                ["docs/research/PS5_FIRMWARE_AND_PUP.md"]),
        "implemented_in_pc5": ("partial",
                               "this checkout's 135-byte Git LFS pointer is inspected as text; the declared "
                               "object id and size are not measurements of payload bytes",
                               ["PS5UPDATE.PUP", "tools/pup_identity.py", "tests/test_pup_format.py"]),
        "missing": ("named",
                    "the declared 1,423,697,408-byte object is not present in this checkout; no payload byte "
                    "was read in this audit",
                    ["PS5UPDATE.PUP"]),
        "needs_hardware": ("no", "the obstacle is authorisation, not silicon", []),
        "needs_proprietary": ("yes",
                             "decryption needs keys PC5 does not have and will not derive",
                             ["docs/PS5_SYSTEM_SOFTWARE_TARGET.md"]),
        "lawfully_reproducible": ("yes-with-owner-inputs",
                                  "an owner with a lawful copy can hash and mount it on their own machine; "
                                  "nothing about that is reproducible from this checkout",
                                  []),
        "synthetic_testable": ("partial",
                               "the *refusals* are testable — pointer-only, unreadable, digest mismatch — and "
                               "are; the payload is not",
                               ["tests/test_pup_format.py"]),
        "needs_future_real_hardware_evidence": ("no", "a host with the file is enough", []),
    },
    {
        "id": "trust_anchor",
        "step": 3,
        "requirement": "a trust anchor equivalent to the console's security processor",
        "publicly_established": ("not-established",
                                 "the existence of the anchor is documented; its behaviour is not",
                                 ["docs/playstation/BOOT_FEASIBILITY.md"]),
        "implemented_in_pc5": ("none",
                               "PC5 has no authentication stack and refuses the whole class of work",
                               ["docs/PS5_SYSTEM_SOFTWARE_TARGET.md"]),
        "missing": ("unnameable",
                    "the specification is not public, so the gap cannot be written as a to-do list",
                    []),
        "needs_hardware": ("yes", "fuses and a Sony-specific security processor", []),
        "needs_proprietary": ("yes", "the anchor is the secret", []),
        "lawfully_reproducible": ("no",
                                  "reproduction would mean circumventing an access control, which the project "
                                  "rules out regardless of capability",
                                  ["docs/PS5_SYSTEM_SOFTWARE_TARGET.md"]),
        "synthetic_testable": ("no",
                               "there is no observable behaviour here to model; a synthetic anchor would be a "
                               "prop that always agrees",
                               []),
        "needs_future_real_hardware_evidence": ("yes", "console hardware, or a public specification", []),
    },
    {
        "id": "platform_init",
        "step": 4,
        "requirement": "platform initialisation matching the console's expectations",
        "publicly_established": ("partial",
                                 "a generic x86-64 UEFI, ACPI and SMBIOS contract is public and PC5 drives it; "
                                 "the console's own boot strap, memory map and device tree are undocumented, "
                                 "and it is the second half that the chain needs",
                                 ["docs/playstation/BOOT_FEASIBILITY.md"]),
        "implemented_in_pc5": ("partial",
                               "PC5 boots *its own* guests under UEFI with a hand-built ISO and an OVMF "
                               "firmware it did not write",
                               ["boot/uefi/README.md", "app/src/PC5.Core/Storage/Iso9660ElTorito.cs"]),
        "missing": ("unnameable",
                    "the console's own initialisation contract; PC5's chain cannot be extended towards it "
                    "without that",
                    []),
        "needs_hardware": ("yes", "the SoC's boot strap", []),
        "needs_proprietary": ("yes", "the initialization code the boot ROM loads", []),
        "lawfully_reproducible": ("unknown",
                                  "a generic x86-64 UEFI platform is reproducible and is what PC5 already "
                                  "drives; the console's is not public",
                                  []),
        "synthetic_testable": ("partial",
                               "the platform PC5 does have is testable and is: OVMF boots, the loader "
                               "resolves, a guest reports back",
                               ["docs/evidence/real-guest"]),
        "needs_future_real_hardware_evidence": ("yes", "the genuine chain has never been observed from here", []),
    },
    {
        "id": "cpu",
        "step": 5,
        "requirement": "CPU compatibility for the kernel the package carries",
        "publicly_established": ("partial",
                                 "the console's cores are Zen 2, so the instruction-set family is shared with a "
                                 "PC; the kernel's platform expectations are not public",
                                 ["docs/research/PS5_FIRMWARE_AND_PUP.md"]),
        "implemented_in_pc5": ("partial",
                               "Host CPUID (`HostCpuInventory`, `host-cpuid-identification`) and JIT-enabled ISA "
                               "classes (`host-instruction-sets`) remain separate. Record-backed generic guests "
                               "pin QEMU `q35`/`tcg`/`EPYC-Rome` and print nonce/boot-id-bound guest CPUID leaves; "
                               "this is not the PS5 APU or a compatibility filter",
                               ["app/src/PC5.Core/Diagnostics/HostCpuInventory.cs",
                                "app/src/PC5.Core/Diagnostics/HostInstructionSetSurface.cs",
                                "app/src/PC5.Core/Diagnostics/RuntimeHostProbe.cs",
                                "app/tests/PC5.Core.Tests/HostCpuInventoryTests.cs",
                                "app/src/PC5.Core/Execution/GuestImageRecord.cs",
                                "app/src/PC5.Core/Execution/EmulatorGuestBackend.cs",
                                "app/tests/PC5.Core.Tests/GuestImageRecordTests.cs",
                                "app/tests/PC5.Core.Tests/EmulatedGuestBackendTests.cs",
                                "tools/guest_image.py",
                                "tools/guest_init.c",
                                "tests/test_guest_image.py",
                                "tests/test_real_guest_evidence.py",
                                "app/tests/PC5.Core.RealGuest.Tests/RealGuestBootTests.cs"]),
        "missing": ("named",
                    "the genuine kernel's CPU feature expectations and any console-specific MSR/device contract, "
                    "which remain inside the encrypted payload",
                    []),
        "needs_hardware": ("no",
                           "an x86-64 host can execute the family; what it cannot do is satisfy an unknown "
                           "platform contract",
                           []),
        "needs_proprietary": ("unknown",
                              "whether the kernel reads console-specific MSRs or a Sony device is not "
                              "establishable without the payload",
                              []),
        "lawfully_reproducible": ("yes",
                                  "a generic q35/TCG/EPYC-Rome VM with a third-party Linux kernel is reproducible "
                                  "without Sony material; its CPUID is the selected virtual model, not a comparison "
                                  "against genuine requirements",
                                  ["tools/guest_image.py", "tools/guest_init.c"]),
        "synthetic_testable": ("yes",
                               "synthetic host CPUID providers test leaf bounds; record/argv tests pin the generic "
                               "profile, and the native payload test checks report syntax only. QEMU guest values "
                               "still require a QEMU run",
                               ["app/tests/PC5.Core.Tests/HostCpuInventoryTests.cs",
                                "app/tests/PC5.Core.Tests/GuestImageRecordTests.cs",
                                "app/tests/PC5.Core.Tests/EmulatedGuestBackendTests.cs",
                                "tests/test_guest_image.py",
                                "tests/test_real_guest_evidence.py"]),
        "needs_future_real_hardware_evidence": ("yes",
                                                "running the genuine kernel is the only evidence that its "
                                                "expectations are met",
                                                []),
        "capability": {
            "observed_here": "host CPUID and JIT-enabled ISA classes are reported separately. A record-backed "
                           "generic guest pins q35/TCG/EPYC-Rome and its init prints selected virtual CPUID leaves "
                           "with the image nonce and guest boot id; the native format self-test reads the host, not "
                           "the QEMU guest",
            "required_by_the_genuine_system": "unknown: the genuine kernel's CPU requirements are inside an "
                                              "encrypted payload PC5 has not read, so no flag, family or model may "
                                              "be named as required",
            "gap": "the generic virtual profile is explicit and observable, but no exact-branch QEMU measurement "
                   "is established here and no comparison to the genuine kernel's unknown CPU contract exists",
            "forbidden_inference": "q35/TCG/EPYC-Rome describes only this generic QEMU VM; neither its CPUID nor "
                                   "the host's CPUID establishes Sony requirements or compatibility",
        },
    },
    {
        "id": "memory",
        "step": 5,
        "requirement": "a memory map and address-space contract the kernel accepts",
        "publicly_established": ("partial",
                                 "the console ships 16 GB of GDDR6 in marketing material; its address map as "
                                 "the kernel sees it is not published",
                                 ["docs/architecture/PS5_PLATFORM_CONTRACT.md"]),
        "implemented_in_pc5": ("partial",
                               "PC5 sizes and reserves memory for its own guests and reports the host's "
                               "capacity; there is no console memory map to target",
                               ["docs/architecture/PS5_PLATFORM_CONTRACT.md"]),
        "missing": ("named",
                    "the layout the genuine kernel expects, which is a property of the payload, not of the "
                    "host",
                    []),
        "needs_hardware": ("yes",
                           "the unified GDDR6 pool and its controller are not separable from the SoC",
                           []),
        "needs_proprietary": ("yes", "the memory map as the boot code programs it", []),
        "lawfully_reproducible": ("yes-with-owner-inputs",
                                  "measuring a host's capacity and comparing it to a published figure is "
                                  "reproducible; inventing a console map is not",
                                  []),
        "synthetic_testable": ("yes",
                               "a guest that asks for more than it is given and one that fits, told apart by "
                               "the same reservation path",
                               []),
        "needs_future_real_hardware_evidence": ("yes", "the map is only observable from a running system", []),
        "capability": {
            "observed_here": "host capacity, and the reservation PC5 makes for a guest it launches",
            "required_by_the_genuine_system": "not public: the address map the boot code programs is inside "
                                              "the payload and has never been read here",
            "gap": "a size comparison is possible, a layout comparison is not",
            "forbidden_inference": "16 GB on the console and 16 GB on the host is not a memory contract; "
                                   "capacity says nothing about where the kernel expects to find itself",
        },
    },
    {
        "id": "gpu",
        "step": 6,
        "requirement": "graphics: an RDNA 2 command path with the console's firmware interface",
        "publicly_established": ("partial",
                                 "the architecture family and its shader/feature generation are public; the "
                                 "console's firmware interface and command submission path are not",
                                 ["docs/research/VIRTUALIZATION_BACKENDS.md"]),
        "implemented_in_pc5": ("none",
                               "PC5 has no GPU backend: nothing in `app/src` initialises a device, records a "
                               "command buffer or presents a frame, and no software fallback is offered. The "
                               "one graphics fact the capability report carries is the *host's* display "
                               "adapter description, read from the Plug and Play class key for the window PC5 "
                               "renders into, and that row's own `not_proven` says a host adapter is not a "
                               "guest GPU "
                               "than offering a software fallback",
                               ["app/src/PC5.App/Platform/WindowsHostProbe.cs"]),
        "missing": ("named",
                    "a decoded command stream, a firmware interface, and a driver contract; all three are "
                    "unpublished for the console",
                    []),
        "needs_hardware": ("yes", "the GPU's own firmware and MMIO interface", []),
        "needs_proprietary": ("yes", "the driver interface the shell uses", []),
        "lawfully_reproducible": ("no",
                                  "reproducing the command path is the kind of reverse-engineering of a "
                                  "protected interface this project rules out",
                                  ["docs/PS5_SYSTEM_SOFTWARE_TARGET.md"]),
        "synthetic_testable": ("partial",
                               "the *capability report* is testable: it must say no GPU, and must not say "
                               "DirectX 12 means RDNA 2",
                               ["tests/test_pc5_app_structure.py"]),
        "needs_future_real_hardware_evidence": ("yes", "no claim about graphics can be made before this", []),
        "capability": {
            "observed_here": "the host's DirectX 12 feature level and the absence of any RDNA 2 modelling",
            "required_by_the_genuine_system": "undocumented: the command submission path is not public, so "
                                              "no feature level can be recorded as satisfying it",
            "gap": "PC5 implements nothing here, so the comparison is between an absence and an unknown",
            "forbidden_inference": "DirectX 12 on the host is not RDNA 2 for the guest; a feature level is a "
                                   "contract with Windows, not with a console GPU's firmware",
        },
    },
    {
        "id": "storage",
        "step": 7,
        "requirement": "the storage the system software is installed on and how it is read",
        "publicly_established": ("partial",
                                 "a custom NVMe controller with a hardware decompression path is publicly "
                                 "described; its command interface to the kernel is not",
                                 ["docs/playstation/BOOT_FEASIBILITY.md"]),
        "implemented_in_pc5": ("implemented",
                               "an ISO 9660 / El Torito writer, an independent reader, a 65-case walk "
                               "(34 `[Fact]` + 31 `[InlineData]` rows in "
                               "`app/tests/PC5.Core.Tests/Iso9660ElToritoTests.cs`, §141), "
                               "and an intake that refuses what it cannot verify",
                               ["app/src/PC5.Core/Storage/Iso9660ElTorito.cs", "tools/iso_manifest.py"]),
        "missing": ("named",
                    "the console's filesystem image and its decompression contract; a PUP is not a bootable "
                    "ISO and PC5 does not treat it as one",
                    ["docs/UPDATE_SYSTEM.md"]),
        "needs_hardware": ("yes", "the decompression path is in the controller", []),
        "needs_proprietary": ("unknown",
                              "whether the kernel talks to the controller through a standard NVMe queue or a "
                              "custom one cannot be established from public material",
                              []),
        "lawfully_reproducible": ("yes",
                                  "a read-only inventory of what Windows reports about a device is "
                                  "reproducible and destroys nothing",
                                  []),
        "synthetic_testable": ("yes",
                               "images written here are read back here and by an independent parser; the "
                               "refusal paths have fixtures",
                               ["tools/iso_manifest.py"]),
        "needs_future_real_hardware_evidence": ("yes",
                                                "only a genuine volume can show whether the decompression path "
                                                "is on the critical route",
                                                []),
        "capability": {
            "observed_here": "what Windows reports about the devices attached, read without writing",
            "required_by_the_genuine_system": "not public: the package's own filesystem has never been read "
                                              "from this side of the encryption",
            "gap": "PC5's formats are exercised; the console's are enumerated and untested",
            "forbidden_inference": "Windows seeing a volume is not the console reading it, and a formatted "
                                   "ISO is not a system image",
        },
    },
    {
        "id": "audio",
        "step": 8,
        "requirement": "audio through the Tempest DSP",
        "publicly_established": ("not-established", "the device is named publicly; its interface is not", []),
        "implemented_in_pc5": ("none", "PC5 has no audio path and has never claimed one", []),
        "missing": ("unnameable", "no public interface to write against", []),
        "needs_hardware": ("yes", "the DSP", []),
        "needs_proprietary": ("yes", "its programming interface", []),
        "lawfully_reproducible": ("no", "reproduction is the prohibited direction", []),
        "synthetic_testable": ("no", "nothing to model that would not be a prop", []),
        "needs_future_real_hardware_evidence": ("yes", "any claim here needs the device", []),
    },
    {
        "id": "input_wireless",
        "step": 9,
        "requirement": "controller, Bluetooth and wireless pairing",
        "publicly_established": ("partial",
                                 "USB descriptor identity work exists in this repository's own evidence set; "
                                 "the console's pairing contract is not public",
                                 ["evidence/usb-descriptor-remediation-v2"]),
        "implemented_in_pc5": ("partial",
                               "descriptor-level reading of a device, and the refusals that keep that reading "
                               "from becoming a claim about the console",
                               ["evidence/usb-descriptor-remediation-v1/pristine/pc5ctl.py"]),
        "missing": ("named",
                    "the pairing and authentication contract, which is the part the shell actually depends on",
                    []),
        "needs_hardware": ("yes", "the console's wireless module", []),
        "needs_proprietary": ("yes", "pairing keys and their exchange", []),
        "lawfully_reproducible": ("unknown",
                                  "a standard USB class driver is reproducible; the console's contract is not "
                                  "public enough to say",
                                  []),
        "synthetic_testable": ("partial",
                               "descriptor parsing and its failure modes are fixture-testable today",
                               []),
        "needs_future_real_hardware_evidence": ("yes", "pairing cannot be observed without a peer", []),
    },
    {
        "id": "services_shell",
        "step": 10,
        "requirement": "system services and the user-facing shell",
        "publicly_established": ("not-established", "the service contracts are undocumented", []),
        "implemented_in_pc5": ("none",
                               "the application layer PC5 has is a launcher, a capability report and an "
                               "evidence writer; none of them is a shell",
                               ["app/src/PC5.App/App.xaml.cs"]),
        "missing": ("unnameable", "every dependency above it is unmet, so this row cannot be decomposed yet", []),
        "needs_hardware": ("yes", "it sits on the whole chain", []),
        "needs_proprietary": ("yes", "the services and their authorisation", []),
        "lawfully_reproducible": ("no", "it is the part that is not ours to build", []),
        "synthetic_testable": ("no", "a mock shell would be a screen, not evidence", []),
        "needs_future_real_hardware_evidence": ("yes", "nothing short of running it", []),
    },
    {
        "id": "game_execution",
        "step": 11,
        "requirement": "a game running on the genuine system software",
        "publicly_established": ("not-established", "the title formats and their guards are not public", []),
        "implemented_in_pc5": ("none",
                               "the only guest PC5 has ever executed is a Linux guest it built itself, and the "
                               "evidence bundle says so in its own words",
                               ["docs/evidence/real-guest"]),
        "missing": ("unnameable", "every row above", []),
        "needs_hardware": ("yes", "the whole platform", []),
        "needs_proprietary": ("yes", "the whole operating system", []),
        "lawfully_reproducible": ("no", "this is the row the objective names and the one nothing here reaches", []),
        "synthetic_testable": ("no", "a synthetic game would be a demo, and a demo is not a milestone", []),
        "needs_future_real_hardware_evidence": ("yes", "the objective's own definition of done", []),
    },
]


def _attribute(entry):
    state, note, evidence = entry
    return {"state": state, "note": note, "evidence": list(evidence)}


def document() -> dict:
    """The machine-readable map, built from the table above and nothing else."""
    return {
        "schema": SCHEMA,
        "generated": "2026-11-16",
        "level": LEVEL,
        "purpose": ("one row per link in the PS5 boot chain, eight attributes per row, so that no reader can "
                    "convert 'this part is understood' into 'that part works' by skipping an attribute they "
                    "were never shown"),
        "why_it_exists": ("Campaign 30 asked for a documented dependency map with eight named attributes per "
                          "component and a machine-readable matrix. The prose chain in "
                          "docs/playstation/BOOT_FEASIBILITY.md answers 'what has to happen, in order'; this "
                          "file answers, per component, what is public, what exists here, what is missing, "
                          "what is hardware-bound, what is secret, what may lawfully be reproduced, what can "
                          "be tested with fixtures, and what needs real hardware."),
        "attributes": list(ATTRIBUTES),
        "vocabulary": {key: list(states) for key, states in VOCABULARY.items()},
        "capability_rows": list(CAPABILITY_ROWS),
        "capability_keys": list(CAPABILITY_KEYS),
        "cross_reference": {
            "readiness_matrix": "docs/architecture/COMPATIBILITY_READINESS.json",
            "feasibility_chain": "docs/playstation/BOOT_FEASIBILITY.md",
            "pup_pipeline": "docs/engineering/PUP_INSPECTION_PIPELINE.md",
        },
        "rules_enforced_by_tests": [
            "every row carries all eight attributes, each with a state from the vocabulary and a non-empty note",
            "an evidence path must exist in the repository, so a citation cannot decay into a rumor",
            "a row whose required input is not public may not be marked implemented_in_pc5 anything but none "
            "when publicly_established is not-established",
            "a row that needs both console hardware and a proprietary input may never be marked "
            "lawfully_reproducible: yes — with only one of the two, a sub-investigation can still be lawful, "
            "and the note has to say which part",
            "the four capability rows must name what is unknown as unknown, in words",
            "this file has no totals, no score and no percentage, and a test refuses one",
        ],
        "not_a_goal_this_file_serves": ("this map is not a plan with a finish line. Row 3 and row 6 are "
                                        "closed for the project by policy, not by difficulty, and the file "
                                        "would stay the same length if PC5 shipped every test in it."),
        "components": [_component(row) for row in ROWS],
    }


def _component(row: dict) -> dict:
    out = {"id": row["id"], "chain_step": row["step"], "requirement": row["requirement"], "attributes": {}}
    for name in ATTRIBUTES:
        if name not in row:
            raise SystemExit(f"{row['id']}: attribute {name!r} is missing from the table; the gate refuses a "
                             "row with a hole in it rather than letting a reader fill it in by guessing")
        out["attributes"][name] = _attribute(row[name])
    if "capability" in row:
        missing = [key for key in CAPABILITY_KEYS if key not in row["capability"]]
        if missing:
            raise SystemExit(f"{row['id']}: capability block missing {missing}")
        out["capability"] = dict(row["capability"])
    return out


def markdown(doc: dict) -> str:
    """The same table, rendered. One sentence per cell, and the diagram is derived, never hand-kept."""
    lines = [
        "# PS5 boot dependencies, eight attributes per link",
        "",
        "<!-- Generated by tools/boot_dependencies.py; edit the table there and run",
        "     `python3 tools/boot_dependencies.py --write`. This file is not edited by hand, because a",
        "     prose table and a JSON table kept apart are two tables, and they drift. -->",
        "",
        doc["purpose"],
        "",
        f"Progress level this is written at: **{doc['level']}**. The chain is a dependency chain, not a "
        "score: there is no total here to quote, and `tests/test_pc5_app_structure.py` refuses one.",
        "",
        "## The chain, as far as it goes",
        "",
        "```mermaid",
        "flowchart TD",
    ]
    previous = None
    for component in doc["components"]:
        label = f"{component['chain_step']}. {component['id']}"
        safe = component["id"].replace("-", "_")
        lines.append(f"    {safe}[\"{label}\"]")
        if previous:
            lines.append(f"    {previous} --> {safe}")
        previous = safe
    lines += ["    game_execution -.-x blocked[\"blocked by policy: rows 3 and 6\"]",
              "    blocked:::stop",
              "    classDef stop stroke-dasharray: 4 2",
              "```",
              "",
              "## The matrix",
              "",
              "One row per link, one column per attribute. A cell is a state and its note; the evidence paths "
              "live in `docs/architecture/PS5_BOOT_DEPENDENCIES.json` and are checked for existence by the "
              "test suite.",
              "",
              "| Link | " + " | ".join(ATTRIBUTES) + " |",
              "|---" * (len(ATTRIBUTES) + 1) + "|",
            ]
    for component in doc["components"]:
        cells = []
        for name in ATTRIBUTES:
            attribute = component["attributes"][name]
            note = attribute["note"]
            # A Markdown table cell cannot contain a pipe or a newline, so the note is shortened rather than
            # reflowed: the full text is always available in the JSON, which is the artifact the gate reads.
            text = f"`{attribute['state']}` — {note}".replace("|", "/").replace("\n", " ")
            cells.append(text if len(text) <= 150 else text[:147] + "...")
        lines.append(f"| **{component['id']}** (step {component['chain_step']}) | " + " | ".join(cells) + " |")
    lines += ["", "## The four capability rows", "",
              "These are the rows the campaign named as needing a model rather than a verdict. Each states "
              "what PC5 can observe here, what the genuine system would require, the gap between them, and "
              "the inference that must not be drawn from the first two.", ""]
    for component in doc["components"]:
        if "capability" not in component:
            continue
        lines.append(f"### {component['id']}")
        lines.append("")
        for key in CAPABILITY_KEYS:
            lines.append(f"- **{key.replace('_', ' ')}** — {component['capability'][key]}")
        lines.append("")
    lines += ["## Reading it", ""]
    for rule in doc["rules_enforced_by_tests"]:
        lines.append(f"- {rule}")
    lines += ["", doc["not_a_goal_this_file_serves"], ""]
    return "\n".join(lines)


def check_paths(doc: dict, root: str = REPO) -> list:
    """Every evidence path in the document must exist. A citation that rots is worse than none."""
    problems = []
    for component in doc["components"]:
        for name, attribute in component["attributes"].items():
            for path in attribute["evidence"]:
                if not os.path.exists(os.path.join(root, path)):
                    problems.append(f"{component['id']}.{name}: no such evidence path: {path}")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="render the PS5 boot dependency map")
    ap.add_argument("--check", action="store_true", help="fail if the committed files are stale")
    ap.add_argument("--write", action="store_true", help="write both the JSON and the Markdown")
    ap.add_argument("--dump-json", action="store_true", help="print the document and write nothing")
    args = ap.parse_args(argv)

    doc = document()
    problems = check_paths(doc)
    if problems:
        for problem in problems:
            print(f"boot-map: {problem}", file=sys.stderr)
        return 1
    if args.dump_json:
        sys.stdout.write(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        return 0
    json_text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    md_text = markdown(doc)
    if args.check:
        stale = []
        for path, text in ((JSON_PATH, json_text), (MD_PATH, md_text)):
            full = os.path.join(REPO, path)
            if not os.path.exists(full) or open(full, encoding="utf-8").read() != text:
                stale.append(path)
        if stale:
            print(f"boot-map: STALE -> {', '.join(stale)} "
                  "(run `python3 tools/boot_dependencies.py --write`)")
            return 1
        print("boot-map: current")
        return 0
    for path, text in ((JSON_PATH, json_text), (MD_PATH, md_text)):
        with open(os.path.join(REPO, path), "w", encoding="utf-8") as handle:
            handle.write(text)
    print(f"boot-map: wrote {JSON_PATH} and {MD_PATH} ({len(doc['components'])} components)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
