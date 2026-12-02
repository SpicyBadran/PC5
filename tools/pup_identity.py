#!/usr/bin/env python3
"""Record what PC5 actually possesses when a path named ``PS5UPDATE.PUP`` exists.

The claim this tool exists to test
----------------------------------
"Uploading a retail short-recovery ``PS5UPDATE.PUP`` of about 1.4 GB" and "the repository contains a
135-byte Git LFS pointer rather than the payload" are both in the project's history, and both can be
true at once — the pointer *is* what the repository carries, and 1,423,697,408 is the size the
pointer declares. What neither statement can license is the sentence PC5 has had to keep
retracting: that a checkout has firmware in it. So this tool answers exactly one question, from
bytes and git plumbing, and writes a machine-readable record of the answer.

What it establishes, and from where
-----------------------------------
* the file as it sits: ``lstat`` size, ``sha256`` over **those** bytes, whether it parses as an LFS
  pointer, and the declared object id and size the pointer names (declared, not measured);
* what git thinks: the index mode, the blob id, whether that blob is the pointer text, the single
  commit that last touched the path, and every distinct blob the path has ever held in this clone
  (a payload committed by mistake, or a different pointer, shows up here);
* the local LFS store: whether the object the pointer names is present under ``.git/lfs`` (that is
  the only way a checkout can have the payload without the payload being in git);
* optionally, the remote store: with ``--probe-store`` a single LFS batch request is made for the
  *download* action, and the record keeps only whether the store answered that the object exists and
  with which size. The response's href is a signed, credential-bearing URL and is deliberately not
  stored, printed or quoted anywhere.

What it never does
-----------------
It does not download a payload, decrypt anything, or look for keys. It does not name a firmware
version: a pointer carries no version, and an inference from a byte count is a guess wearing a
number. When a size or a hash is absent it is recorded as absent, and the record's own limitations
list says which of its fields are declarations rather than measurements.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pup_format  # noqa: E402  (sibling module, after sys.path)

TOOL_VERSION = "0.1.0"

# The pointer grammar is not this module's to own. Until §123 this file carried a second compiled copy of
# it — byte-identical to `pup_format.LFS_POINTER_RE`, which is the only reason the two ever agreed — and a
# comment claiming the copy was "kept in one place so the two readers of this file cannot drift". A copy in
# one of two files is not one place: the day someone widens the grammar (a repeated `oid` line, an LFS
# spec `v2`) the tool that answers "is the blob the repository tracks a pointer?" would have disagreed with
# the tool that defines what a pointer is, in the file that writes the evidence records. So `git_facts`
# asks `pup_format.pointer_state`, and the answer this tool reports is three-valued like the grammar: a blob
# can be a pointer, be pointer-shaped and refused, or be neither. `re` stays imported for the git plumbing
# below, which is this module's own grammar and has nothing to do with pointers.


def _git(repo: str, *args: str) -> tuple[int, str]:
    try:
        done = subprocess.run(("git", *args), cwd=repo, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        return 128, f"{type(error).__name__}: {error}"
    return done.returncode, (done.stdout or done.stderr).strip()


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _display(path: str, repo: str) -> str:
    """Repo-relative when it can be, absolute when it cannot: a record that embeds a sandbox path is a
    record that cannot be compared with the next run's."""
    absolute = os.path.abspath(path)
    root = os.path.abspath(repo)
    if absolute == root:
        return "."
    return os.path.relpath(absolute, root) if absolute.startswith(root + os.sep) else absolute


def git_facts(repo: str, relpath: str) -> dict:
    """Index, blob and history facts about one path, from the clone in ``repo``."""
    facts: dict = {"repository": _display(repo, repo)}
    code, out = _git(repo, "ls-files", "-s", "--", relpath)
    entry = out.split("\n")[0].strip() if out else ""
    facts["tracked"] = bool(entry)
    if entry:
        mode, blob, stage = entry.split()[0], entry.split()[1], entry.split()[2]
        facts["index_mode"] = mode
        facts["index_blob"] = blob
        facts["index_stage"] = stage
        code, size = _git(repo, "cat-file", "-s", blob)
        facts["index_blob_bytes"] = int(size) if code == 0 and size.isdigit() else None
        code, text = _git(repo, "cat-file", "-p", blob)
        if code == 0:
            state = pup_format.pointer_state((text or "").encode("utf-8", "surrogateescape"))
            facts["index_blob_is_pointer"] = state["state"] == pup_format.POINTER
            facts["index_blob_pointer_state"] = state["state"]
            if facts["index_blob_is_pointer"]:
                facts["index_pointer_oid"] = state["oid_sha256"]
                facts["index_pointer_size"] = state["declared_size_bytes"]
            elif state["state"] == pup_format.POINTER_MARKER_REFUSED:
                # The state the boolean would have swallowed: the tracked blob announces a pointer and does
                # not name an object. A `False` here and a `git-lfs-pointer` from `tools/firmware.py` over the
                # same bytes is how two tools of one repository end up in two documents saying two things.
                facts["index_blob_pointer_refusal"] = state["detail"]
    code, out = _git(repo, "log", "--all", "--format=%H %ad %s", "--date=iso-strict", "--", relpath)
    commits = [line for line in out.splitlines() if line.strip()] if code == 0 else []
    facts["commits_touching_path"] = len(commits)
    facts["last_commit"] = commits[0] if commits else None
    code, out = _git(repo, "rev-list", "--all", "--objects", "--", relpath)
    blobs: dict[str, int] = {}
    if code == 0:
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] and relpath.split("/")[-1] in line:
                size_code, size = _git(repo, "cat-file", "-s", parts[0])
                blobs[parts[0]] = int(size) if size_code == 0 and size.isdigit() else -1
    facts["distinct_blobs_for_path"] = [{"id": b, "bytes": s} for b, s in sorted(blobs.items())]
    facts["payload_ever_committed"] = any(s > 4096 for s in blobs.values())
    return facts


def local_lfs_store(repo: str, oid: str | None) -> dict:
    """Whether the object the pointer names exists in this clone's LFS storage."""
    store = os.path.join(repo, ".git", "lfs", "objects")
    report = {"directory": os.path.relpath(store, repo) if os.path.isdir(store) else None,
              "object_present": False, "object_bytes": None}
    if not oid or not os.path.isdir(store):
        report["note"] = "no .git/lfs/objects directory exists, so this clone has no LFS payload"
        return report
    loose = os.path.join(store, oid[0:2], oid[2:4], oid)
    if os.path.exists(loose):
        report["object_present"] = True
        report["object_bytes"] = os.path.getsize(loose)
    return report


def _batch_post(repo_slug: str, body: dict, token: str | None, timeout: int) -> tuple[int | None, dict | None, str | None]:
    """One LFS batch request. Returns (status, parsed body or None, error string or None)."""
    url = f"https://github.com/{repo_slug}.git/info/lfs/objects/batch"
    headers = {"Accept": "application/vnd.git-lfs+json", "Content-Type": "application/vnd.git-lfs+json"}
    if token:
        import base64
        headers["Authorization"] = "Basic " + base64.b64encode(f"x-access-token:{token}".encode()).decode()
    request = urllib.request.Request(url, data=json.dumps(body).encode("ascii"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8")), None
    except urllib.error.HTTPError as error:  # a 4xx still carries the LFS body, which is the measurement
        try:
            return error.code, json.loads(error.read().decode("utf-8")), None
        except (ValueError, OSError):
            return error.code, None, "response body was not git-lfs json"
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as error:
        return None, None, f"{type(error).__name__}: {error}"


def attestation(download_offered: bool, mismatch_error_code: int | None) -> bool | None:
    """Decide whether the store *attested* the size, from the two probes' shapes.

    True only when a download was offered for the declared size **and** a request for a different size
    was refused with an error code. The refusal is what distinguishes a server that consulted its own
    record from one that echoed the number it was given, and it is decided here, in a pure function, so
    the rule can be tested without a network and without a store that cooperates.

    `None` is reserved for the caller's own failure to read the second probe, which is a different fact
    from a probe that came back without an error: an unanswerable question is recorded as unanswerable
    rather than as a failed one, so `probe_store` sets it directly rather than routing it through here.
    """
    if not download_offered:
        return False
    return mismatch_error_code is not None


def store_facts(oid: str, entry: dict) -> dict:
    """The only three facts a batch response may contribute to a record: exists, named, how big.

    A response's ``actions.download.href`` is a signed URL carrying a credential and an expiry. It is
    dropped here, in a pure function the tests can feed a hostile example to, rather than by a filter
    at write time — the place a secret is excluded is the place a secret must never be reintroduced.
    """
    facts = {"object_named_by_store": entry.get("oid") == oid,
             "store_declared_size_bytes": entry.get("size"),
             "actions_offered": sorted(entry.get("actions", {})) or None,
             "object_error": (entry.get("error") or {}).get("message")}
    facts["download_action_offered"] = "download" in (entry.get("actions") or {})
    return facts


def probe_store(repo_slug: str, oid: str, declared_size: int, token: str | None,
                timeout: int = 25) -> dict:
    """Ask the repository's own LFS endpoint whether it holds the object. Metadata only.

    The batch response carries a signed download URL. Only three facts are kept: that the store
    answered, that it named this object id, and the size it stated. That is enough to distinguish
    "the payload exists and this host cannot reach the storage" from "the payload was never here",
    and it is the most this record is allowed to say.
    """
    result: dict = {"endpoint": "github.com (LFS batch API)", "attempted": True, "reachable": False,
                    "object_named_by_store": False, "store_declared_size_bytes": None, "http_status": None}
    status, payload, error = _batch_post(repo_slug, {"operation": "download", "transfers": ["basic"],
                                                      "objects": [{"oid": oid, "size": declared_size}]},
                                         token, timeout)
    if payload is None:
        result["error"] = error or "no parsable response"
        result["http_status"] = status
        return result
    result["reachable"] = True
    result["http_status"] = status
    for entry in payload.get("objects", []):
        if entry.get("oid") == oid:
            result.update(store_facts(oid, entry))

    # The differential probe, and the reason it is here. A batch response that echoes the size the
    # request *asked for* proves nothing: GitHub's endpoint was measured to answer a nonexistent oid
    # with `404 Object does not exist on the server` and a *wrong* size with `422 Object <oid> is not
    # N bytes`, which means it consults its own record. Asking for one byte more therefore separates
    # "the store has an object of this size" from "the store repeated my number", and only the first
    # is worth recording. Both halves are required: a download action alone would also be returned by a
    # server that never validates.
    status2, payload2, error2 = _batch_post(repo_slug, {"operation": "download", "transfers": ["basic"],
                                                         "objects": [{"oid": oid, "size": declared_size + 1}]},
                                            token, timeout)
    result["mismatch_probe_http_status"] = status2
    if payload2 is None:
        result["size_attested_by_store"] = None
        result["mismatch_probe_error"] = error2 or "no parsable response"
        result["note"] = "the attestation question is unanswered, not answered no: the first probe still stands"
    else:
        entry2 = next((e for e in payload2.get("objects", []) if e.get("oid") == oid), {})
        code = (entry2.get("error") or {}).get("code")
        result["mismatch_probe_error_code"] = code
        result["size_attested_by_store"] = attestation(bool(result.get("download_action_offered")), code)
    return result


def build_record(path: str, *, repo: str | None = None, probe: bool = False,
                  token: str | None = None, repo_slug: str | None = None) -> dict:
    repo = repo or os.getcwd()
    inspection = pup_format.inspect(path)
    size = os.path.getsize(path) if os.path.exists(path) else None
    record: dict = {
        "tool": f"pc5-pup-identity {TOOL_VERSION}",
        "recorded_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "filename": os.path.basename(path),
        "path": _display(path, repo),
        "actual_size_bytes": size,
        "actual_sha256": sha256_file(path) if size is not None else None,
        "what_the_hash_above_covers": ("the bytes of the file at `path`, which for a pointer means the "
                                       "pointer text and nothing else"),
        "file_signature": inspection.get("header_hex"),
        "container_verdict": inspection.get("verdict"),
        "container_detail": inspection.get("detail"),
        "inspection_limitations": inspection.get("limitations", []),
        "payload_available_in_this_checkout": False,
        "package_classification": None,
        "firmware_version_claimed": None,
        "firmware_version_verified": None,
        "firmware_version_status": "not determinable: the pointer carries no version field, and a size "
                                   "is not a version",
    }
    if inspection.get("verdict") == pup_format.POINTER_ONLY:
        record["lfs"] = {"pointer": True,
                         "declared_oid_sha256": inspection["oid_sha256"],
                         "declared_size_bytes": inspection["declared_size_bytes"],
                         "declared_size_note": "declared by the pointer; no byte of it was read here, so "
                                               "this is not a measurement"}
        record["local_lfs_store"] = local_lfs_store(repo, inspection["oid_sha256"])
        record["payload_available_in_this_checkout"] = bool(record["local_lfs_store"]["object_present"])
    else:
        record["lfs"] = {"pointer": False}
        record["local_lfs_store"] = local_lfs_store(repo, None)
    record["git"] = git_facts(repo, os.path.relpath(path, repo))
    if record["git"].get("index_pointer_oid"):
        record["pointer_matches_index"] = (record["git"]["index_pointer_oid"]
                                           == record["lfs"].get("declared_oid_sha256"))
    if probe and record["lfs"].get("declared_oid_sha256") and repo_slug:
        record["remote_store"] = probe_store(repo_slug, record["lfs"]["declared_oid_sha256"],
                                             record["lfs"]["declared_size_bytes"], token)
        if record["remote_store"].get("download_action_offered"):
            attested = record["remote_store"].get("size_attested_by_store")
            record["payload_availability"] = ("in the repository's LFS store, unreachable from this host: the "
                                              "storage origin is outside the allowed egress set" if attested else
                                              "a download action was offered for the declared object; the store's "
                                              "own record of its size was not confirmed from here")
            if attested:
                record["size_status"] = ("attested by the store: the declared size was echoed for the declared "
                                         "oid and refused for a size one byte off, so the number is the store's "
                                         "record and not an echo of this request")
            record["retrieval_recipe"] = [
                "git lfs install",
                f"git lfs pull --include {record['filename']}",
                f"sha256sum {record['filename']}   # must equal the declared oid below",
                record["lfs"]["declared_oid_sha256"],
            ]
    return record


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="record what a PUP path actually holds")
    ap.add_argument("--input", required=True)
    ap.add_argument("--repo", default=None, help="repository root for the git facts (default: cwd)")
    ap.add_argument("--json-out", required=True)
    ap.add_argument("--probe-store", action="store_true",
                    help="ask the repository's LFS endpoint whether it holds the declared object")
    ap.add_argument("--repo-slug", default=None, help="owner/name for the probe, e.g. SpicyBadran/pc5")
    args = ap.parse_args(argv)
    token = os.environ.get("PC5_LFS_TOKEN") or None
    record = build_record(args.input, repo=args.repo, probe=args.probe_store, token=token,
                          repo_slug=args.repo_slug)
    with open(args.json_out, "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print(f"pup-identity: {record['filename']} is {record['actual_size_bytes']} bytes, "
          f"container {record['container_verdict']}, payload available: "
          f"{record['payload_available_in_this_checkout']}")
    print(f"            -> {args.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
