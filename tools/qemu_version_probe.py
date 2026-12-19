#!/usr/bin/env python3
"""Run a bounded emulator version probe without buffering untrusted process output.

The application has its own .NET probe because it must work without Python. This helper is for CI's candidate
selection and build gates: both stdout and stderr are drained concurrently into fixed-size buffers, and the child
is refused and killed on a timeout or the first byte over either cap. This does not authenticate the executable;
it only records what that process returned to the probe.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from typing import BinaryIO, Sequence

DEFAULT_TIMEOUT_SECONDS = 5.0
DEFAULT_MAX_BYTES_PER_STREAM = 8_192
MAX_BANNER_BYTES = 512
KILL_GRACE_SECONDS = 1.0
READ_CHUNK_BYTES = 4_096
QEMU_VERSION_BANNER = re.compile(r"^QEMU emulator version [0-9]+(?:\.[0-9]+)+(?:\s|$)")


class _Capture:
    def __init__(self, stream: BinaryIO, limit: int) -> None:
        self.stream = stream
        self.limit = limit
        self.data = bytearray()
        self.exceeded = threading.Event()
        self.finished = threading.Event()
        self.error: str | None = None

    def run(self) -> None:
        try:
            read = getattr(self.stream, "read1", self.stream.read)
            while True:
                remaining_with_probe = self.limit + 1 - len(self.data)
                if remaining_with_probe <= 0:
                    self.exceeded.set()
                    return
                chunk = read(min(READ_CHUNK_BYTES, remaining_with_probe))
                if not chunk:
                    return
                self.data.extend(chunk)
                if len(self.data) > self.limit:
                    self.exceeded.set()
                    return
        except (OSError, ValueError) as error:
            # A pipe closed while the owning process was killed is a cleanup event, not a successful banner.
            self.error = type(error).__name__
        finally:
            self.finished.set()


def _kill_process_tree(process: subprocess.Popen[bytes]) -> bool:
    """Terminate the probe and its descendants where the host exposes a process-tree primitive."""
    if os.name == "nt":
        # `taskkill /T` is available on the Windows runners and is needed because a wrapper executable may leave
        # its child holding the redirected pipe open. The parent is also killed directly if taskkill is absent or
        # cannot identify its tree.
        if process.poll() is None:
            try:
                killer = subprocess.Popen(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                killer.wait(timeout=KILL_GRACE_SECONDS)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                except OSError:
                    pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            try:
                process.kill()
            except OSError:
                pass

    try:
        process.wait(timeout=KILL_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass
        try:
            process.wait(timeout=KILL_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            return False
    return process.poll() is not None


def probe_version(
    executable: str | os.PathLike[str],
    *,
    arguments: Sequence[str] = ("--version",),
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_bytes_per_stream: int = DEFAULT_MAX_BYTES_PER_STREAM,
    banner_max_bytes: int = MAX_BANNER_BYTES,
    cancel_event: threading.Event | None = None,
) -> dict[str, object]:
    """Return bounded facts about a child invocation; never return its complete output.

    An optional event gives in-process callers a cancellation path. Cancellation is a refusal, and the process
    tree is terminated with the same bounded cleanup used for timeouts and over-limit output.
    """
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    if max_bytes_per_stream < 0 or banner_max_bytes < 1:
        raise ValueError("output limits must be non-negative and the banner limit must be positive")

    command = [os.fspath(executable), *arguments]
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            start_new_session=(os.name != "nt"),
            creationflags=(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0),
        )
    except (OSError, ValueError) as error:
        return {
            "accepted": False,
            "banner": "",
            "reason": f"start-failed:{type(error).__name__}",
            "exit_code": None,
            "stdout_bytes": 0,
            "stderr_bytes": 0,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
        }

    assert process.stdout is not None and process.stderr is not None
    stdout = _Capture(process.stdout, max_bytes_per_stream)
    stderr = _Capture(process.stderr, max_bytes_per_stream)
    readers = [
        threading.Thread(target=stdout.run, name="qemu-version-stdout", daemon=True),
        threading.Thread(target=stderr.run, name="qemu-version-stderr", daemon=True),
    ]
    for reader in readers:
        reader.start()

    deadline = started + timeout_seconds
    reason = ""
    while True:
        if stdout.exceeded.is_set():
            reason = "stdout-limit-exceeded"
            break
        if stderr.exceeded.is_set():
            reason = "stderr-limit-exceeded"
            break
        if cancel_event is not None and cancel_event.is_set():
            reason = "probe-cancelled"
            break
        if process.poll() is not None and stdout.finished.is_set() and stderr.finished.is_set():
            break
        if time.monotonic() >= deadline:
            reason = "probe-timeout"
            break
        time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))

    cleanup_ok = True
    if reason:
        cleanup_ok = _kill_process_tree(process)
    else:
        try:
            process.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            reason = "probe-timeout"
            cleanup_ok = _kill_process_tree(process)

    # Bound reader joins independently of the child deadline. Closing the parent's pipe handles unblocks normal
    # reads; daemon readers hold at most `max_bytes_per_stream + 1` bytes each if a hostile descendant kept a pipe.
    for stream in (process.stdout, process.stderr):
        try:
            stream.close()
        except OSError:
            pass
    for reader in readers:
        reader.join(timeout=KILL_GRACE_SECONDS)

    if not reason and stdout.error:
        reason = f"stdout-read-failed:{stdout.error}"
    if not reason and stderr.error:
        reason = f"stderr-read-failed:{stderr.error}"
    if not reason and process.returncode != 0:
        reason = f"nonzero-exit:{process.returncode}"

    combined = bytes(stdout.data) + b"\n" + bytes(stderr.data)
    first_line = next((line.strip() for line in combined.splitlines() if line.strip()), b"")
    if not reason and not first_line:
        reason = "empty-banner"
    if not reason and len(first_line) > banner_max_bytes:
        reason = "banner-line-limit-exceeded"

    banner = ""
    if not reason:
        try:
            bytes(stdout.data).decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            reason = "stdout-invalid-utf8"
        if not reason:
            try:
                bytes(stderr.data).decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                reason = "stderr-invalid-utf8"
        if not reason:
            candidate_banner = first_line.decode("utf-8", errors="strict")
            if QEMU_VERSION_BANNER.match(candidate_banner):
                banner = candidate_banner
            else:
                reason = "invalid-qemu-version-banner"
    if reason and not cleanup_ok:
        reason += ";process-exit-unconfirmed"

    return {
        "accepted": not reason,
        "banner": banner,
        "reason": reason or "accepted",
        "exit_code": process.returncode,
        "stdout_bytes": len(stdout.data),
        "stderr_bytes": len(stderr.data),
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, help="executable to invoke with --version")
    parser.add_argument("--timeout-seconds", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--max-bytes-per-stream", type=int, default=DEFAULT_MAX_BYTES_PER_STREAM)
    parser.add_argument("--banner-max-bytes", type=int, default=MAX_BANNER_BYTES)
    args = parser.parse_args(argv)

    result = probe_version(
        args.candidate,
        timeout_seconds=args.timeout_seconds,
        max_bytes_per_stream=args.max_bytes_per_stream,
        banner_max_bytes=args.banner_max_bytes,
    )
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0 if result["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
