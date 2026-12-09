# Update system

## 1. Two completely different things

| | PC5 update | Sony system-software update |
|---|---|---|
| What changes | the PC5 boot environment and compatibility layer | the PlayStation 5 system software |
| Source | this project's releases | Sony |
| Format | PC5 release artifact (ISO + signed manifest) | `PS5UPDATE.PUP` (proprietary) |
| Implemented | design only (below) | not applicable: PC5 does not install or update Sony software |
| Roadmap | `M8` (WS12, `not_started`); `M1b` is CI and release publication, not an updater | `M21` — blocked on `M17` and `M18` |

Applying a Sony PUP is something only a PS5 console does, through its own
updater with its own signature checks. PC5 does not reproduce that, and ADR-022
forbids the version of it that would be tempting: no decryption, no key
handling, no signature bypass. What the architecture does plan for is a
platform *model* that a genuine updater could lawfully drive (`M13`, `M17`,
`M21`) — a destination milestone, blocked, and claimed by nobody.

## 2. PC5 update design (not implemented)

Target design, in the order it will be built:

1. **Artifact manifest** — `pc5-release.json`: version, channel, ISO SHA-256,
   kernel ABI version, hardware requirements, changelog, signature.
2. **Signature** — detached Ed25519 signature over the manifest, public key
   shipped in the image (`docs/SECURITY.md`).
3. **Channels** — `stable`, `beta`, `experimental`; the image records which
   channel it was built from.
4. **A/B slots** — once an installer exists, two system slots with an atomic
   switch and a boot counter; a failed boot falls back to the previous slot.
5. **Rollback** — keep the previous image until the new one has booted twice.
6. **Integrity check** — verify every file against the manifest before
   switching.
7. **Update history** — recorded on the target medium, shown in the UI.

## 3. What exists today

* `build/build-info.json` — machine-readable build record (layout, per-file
  SHA-256, image SHA-256). This is the seed of the release manifest.
* `build/pc5.iso.sha256` — the checksum users verify before flashing.
* `tools/verify_iso.py` — structural verification of an image.
* Version identity compiled into the kernel (`PC5_VERSION`, `PC5_BUILD_ID`,
  `PC5_BUILD_DATE`) and shown on every screen.

Missing: any notion of applying an update, slots, signatures, or a network
transport. PC5 has a 512-byte write path but no partition table, filesystem or
metadata safety, so it cannot write an update at
all — the first real update mechanism has to wait for the installer milestone.

## 4. Sony firmware version tracking

`docs/playstation/FIRMWARE_VERSIONS.md` is the record of PlayStation system
software versions relevant to PC5's compatibility work. It is empty of analysed
versions because no firmware image has been supplied. When one is:

1. record the SHA-256 and the source (never the image),
2. run `tools/firmware.py analyze` and store the manifest,
3. add a row with the compatibility impact,
4. never infer that a new version works because the previous one did.

---

## ISO 9660 / El Torito boot structures: what PC5 can read, and what reading does not prove

Documented at `2ce74fc30` / Campaign 27, as a section of the update-system file it belongs to. §1 of this document
separates PC5's own update artifact from Sony's `PS5UPDATE.PUP`; this section adds the one thing a person can do
with either file *today* without a proprietary payload: say, from a measurement, whether it carries boot structures
at all, and refuse the candidates that do not.

### The two surfaces, in order

| step | surface | question it answers | what it refuses |
| --- | --- | --- | --- |
| 1 | `SystemImageIntake` (`pc5-system-image/1`) | "is this the file its descriptor says it is, and am I allowed to look?" | `RefusedSource` on the descriptor's own words, `PointerOnly` on a 135-byte pointer naming 1.4 GB, `IdentityMismatch`/`SizeMismatch` on a measurement that disagrees |
| 2 | `Iso9660ElToritoProbe` | "does this file carry an ISO 9660 volume descriptor set with an El Torito boot catalog, and what does that catalog say?" | everything below, as one of 16 statuses |

Structure work starts only from a `Verified` intake verdict. `FromVerifiedIntake` returns `IntakeNotVerified` for
every other status **before opening the candidate**, and the resulting report carries no digests and no boot entry —
which is how the ordering is tested rather than asserted.

### The rules the walk enforces, and the standard's own numbers

| what | rule | offset / value | status on failure |
| --- | --- | --- | --- |
| volume space size | the little- and big-endian 32-bit fields must agree | LBA 16, +80 / +84 | `InvalidVolumeDescriptor` |
| descriptor set | type `1` first, `CD001` at +1, version `1` at +6, `255` terminator last | LBA 16 … +128 | `NotIso9660Image`, `InvalidVolumeDescriptor` |
| boot record | `EL TORITO SPECIFICATION` at +7, catalog LBA at +71 | LBA 17 … +18 | `BootRecordAbsent`, `InvalidBootRecord` |
| validation entry | id `0x01`, extension zero, all 16-bit words sum to zero | catalog +0 | `InvalidCatalog`, `InvalidValidationEntry` |
| boot entry | `0x88`/`0x00` bootable, media type, load segment, sector count, load LBA, `55AA` key and checksum | catalog +32, +32 per entry | `InvalidBootEntry`, `UnsupportedMediaType` |
| "zero means" | load segment `0`/`0x07C0` → `0x07C0`; sector count `0` → the rest of the file | expanded, never multiplied out | — (a finding, not a fault) |
| bounds | `lba * 2048 + size` inside the length actually supplied, via a wrap-refusing helper | any 32-bit LBA | `BootImageOutOfBounds`, `TruncatedImage` |

Nothing in the walk mounts a filesystem, follows a path stored in the image, allocates from a length field, or
writes. `TryByteOffset` exists because `lba = 4294967295` is a legal field value and a legal `-348` byte offset is
not a finding about an image.

### What a verified entry is, and is not

A `VerifiedStructure` verdict means: the bytes at these offsets have the shapes the standard defines, and the boot
image the catalog points at is inside the file. It does **not** mean the payload is a bootloader, is a kernel, is
bootable on any machine, is signed by anyone, or belongs to a PS5. No file in this repository is a PS5 image; every
test fixture is bytes the test itself wrote. The report's own sentence carries that limit in the same breath as the
finding, and `Iso9660ElToritoGateTests` fails if a verb stronger than *locating, validating, refusing* appears or a
denial is deleted.

For the claim ladder this feeds — `M24`'s storage state, `M27`'s boot structures, `M21`'s blocked system software —
see the evidence ladder in §5 of [`PRODUCT_VISION.md`](PRODUCT_VISION.md) and the roadmap row for
`M27` in [`architecture/roadmap.json`](architecture/roadmap.json). Promotion is recorded in
`docs/evidence/2026-11-29-app-launch/record.json`
and is the owner's decision; the reader being correct is not a promotion event.
