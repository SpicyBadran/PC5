from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tools import qemu_version_probe
from tools.qemu_version_probe import (
    DEFAULT_MAX_BYTES_PER_STREAM,
    MAX_BANNER_BYTES,
    inspect_pe_identity,
    probe_version,
)


class QemuVersionProbeTests(unittest.TestCase):
    def run_python(self, source: str, **limits: object) -> dict[str, object]:
        options: dict[str, object] = {"timeout_seconds": 1.0}
        options.update(limits)
        return probe_version(sys.executable, arguments=("-c", source), **options)

    def write_pe_fixture(self, machine: int = 0x8664, *, dos_signature: bytes = b"MZ") -> Path:
        data = bytearray(128)
        data[:2] = dos_signature
        struct.pack_into("<I", data, 0x3C, 64)
        data[64:68] = b"PE\0\0"
        struct.pack_into("<H", data, 68, machine)
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(data)
        path = Path(handle.name)
        self.addCleanup(path.unlink, missing_ok=True)
        return path

    def test_pe_identity_reports_the_x64_machine_size_and_sha256(self) -> None:
        candidate = self.write_pe_fixture()

        identity = inspect_pe_identity(candidate)

        self.assertTrue(identity["valid"], identity)
        self.assertEqual("x86_64", identity["architecture"])
        self.assertEqual("0x8664", identity["machine"])
        self.assertEqual(candidate.stat().st_size, identity["size_bytes"])
        self.assertEqual(hashlib.sha256(candidate.read_bytes()).hexdigest(), identity["sha256"])

    def test_pe_identity_refuses_non_pe_and_unsupported_architecture(self) -> None:
        not_pe = self.write_pe_fixture(dos_signature=b"NO")
        unknown_machine = self.write_pe_fixture(machine=0x1234)

        self.assertEqual("invalid-pe-dos-header", inspect_pe_identity(not_pe)["reason"])
        unsupported = inspect_pe_identity(unknown_machine)
        self.assertFalse(unsupported["valid"])
        self.assertEqual("unsupported-pe-machine:0x1234", unsupported["reason"])

    def test_cli_refuses_a_non_x64_pe_before_running_its_version_probe(self) -> None:
        candidate = self.write_pe_fixture(machine=0xAA64)
        output = io.StringIO()

        with mock.patch.object(qemu_version_probe, "probe_version") as probe:
            with contextlib.redirect_stdout(output):
                status = qemu_version_probe.main([
                    "--candidate", str(candidate), "--require-pe-architecture", "x86_64",
                ])

        self.assertEqual(1, status)
        probe.assert_not_called()
        result = json.loads(output.getvalue())
        self.assertFalse(result["accepted"])
        self.assertEqual("architecture-mismatch:expected-x86_64:actual-arm64", result["reason"])
        self.assertEqual("arm64", result["architecture"])

    def test_accepts_a_small_stdout_banner_and_records_only_the_first_line(self) -> None:
        result = self.run_python(
            "import sys; sys.stdout.write('QEMU emulator version 9.9.0\\nlarge diagnostics ignored\\n')"
        )

        self.assertTrue(result["accepted"])
        self.assertEqual("QEMU emulator version 9.9.0", result["banner"])
        self.assertEqual("accepted", result["reason"])

    def test_accepts_a_banner_written_to_stderr(self) -> None:
        result = self.run_python("import sys; sys.stderr.write('QEMU emulator version 9.9.0\\n')")

        self.assertTrue(result["accepted"])
        self.assertEqual("QEMU emulator version 9.9.0", result["banner"])

    def test_refuses_empty_output_and_non_qemu_or_malformed_version_text(self) -> None:
        cases = (
            ("empty-banner", "pass"),
            ("invalid-qemu-version-banner", "print('not an emulator version')"),
            ("invalid-qemu-version-banner", "print('QEMU emulator version unknown')"),
            ("invalid-qemu-version-banner", "print('QEMU emulator version 9')"),
        )
        for reason, source in cases:
            with self.subTest(reason=reason, source=source):
                result = self.run_python(source)

                self.assertFalse(result["accepted"])
                self.assertEqual(reason, result["reason"])
                self.assertEqual("", result["banner"])

    def test_accepts_exactly_the_per_stream_byte_limit(self) -> None:
        size = DEFAULT_MAX_BYTES_PER_STREAM
        source = (
            "import sys; banner=b'QEMU emulator version 9.9.0\\n'; "
            f"sys.stdout.buffer.write(banner + b'x' * ({size} - len(banner))); sys.stdout.flush()"
        )

        result = self.run_python(source)

        self.assertTrue(result["accepted"])
        self.assertEqual(size, result["stdout_bytes"])

    def test_accepts_both_streams_at_their_limits_while_draining_them_concurrently(self) -> None:
        size = DEFAULT_MAX_BYTES_PER_STREAM
        source = """
import sys, threading
banner = b'QEMU emulator version 9.9.0\\n'
payload = banner + b'x' * (LIMIT - len(banner))
def write(stream):
    stream.buffer.write(payload)
    stream.flush()
threads = [threading.Thread(target=write, args=(stream,)) for stream in (sys.stdout, sys.stderr)]
for thread in threads: thread.start()
for thread in threads: thread.join()
""".replace("LIMIT", str(size))

        result = self.run_python(source, timeout_seconds=2.0)

        self.assertTrue(result["accepted"], result)
        self.assertEqual(size, result["stdout_bytes"])
        self.assertEqual(size, result["stderr_bytes"])

    def test_refuses_simultaneous_over_limit_output_on_both_streams_without_deadlocking(self) -> None:
        size = DEFAULT_MAX_BYTES_PER_STREAM
        source = """
import sys, threading
banner = b'QEMU emulator version 9.9.0\\n'
payload = banner + b'x' * (LIMIT + 1 - len(banner))
def write(stream):
    stream.buffer.write(payload)
    stream.flush()
threads = [threading.Thread(target=write, args=(stream,)) for stream in (sys.stdout, sys.stderr)]
for thread in threads: thread.start()
for thread in threads: thread.join()
""".replace("LIMIT", str(size))

        result = self.run_python(source, timeout_seconds=2.0)

        self.assertFalse(result["accepted"])
        self.assertIn(result["reason"], {"stdout-limit-exceeded", "stderr-limit-exceeded"})
        self.assertLessEqual(int(result["stdout_bytes"]), size + 1)
        self.assertLessEqual(int(result["stderr_bytes"]), size + 1)
        self.assertLess(int(result["elapsed_ms"]), 1_500)

    def test_refuses_one_byte_over_stdout_limit_and_terminates_the_child(self) -> None:
        size = DEFAULT_MAX_BYTES_PER_STREAM
        source = (
            "import sys,time; banner=b'QEMU emulator version 9.9.0\\n'; "
            f"sys.stdout.buffer.write(banner + b'x' * ({size} + 1 - len(banner))); "
            "sys.stdout.flush(); time.sleep(5)"
        )

        result = self.run_python(source, timeout_seconds=2.0)

        self.assertFalse(result["accepted"])
        self.assertTrue(str(result["reason"]).startswith("stdout-limit-exceeded"))
        self.assertLess(int(result["elapsed_ms"]), 1_500)
        self.assertLessEqual(int(result["stdout_bytes"]), size + 1)
        self.assertIsNotNone(result["exit_code"], "the probe did not reap its over-limit child")

    def test_refuses_one_byte_over_stderr_limit_and_terminates_the_child(self) -> None:
        size = DEFAULT_MAX_BYTES_PER_STREAM
        source = (
            "import sys,time; banner=b'QEMU emulator version 9.9.0\\n'; "
            f"sys.stderr.buffer.write(banner + b'x' * ({size} + 1 - len(banner))); "
            "sys.stderr.flush(); time.sleep(5)"
        )

        result = self.run_python(source, timeout_seconds=2.0)

        self.assertFalse(result["accepted"])
        self.assertTrue(str(result["reason"]).startswith("stderr-limit-exceeded"))
        self.assertLess(int(result["elapsed_ms"]), 1_500)
        self.assertLessEqual(int(result["stderr_bytes"]), size + 1)
        self.assertIsNotNone(result["exit_code"], "the probe did not reap its over-limit child")

    def test_refuses_a_banner_that_is_not_valid_utf8(self) -> None:
        result = self.run_python(
            "import sys; sys.stdout.buffer.write(b'QEMU emulator version 9.9.0 \\xff\\n')"
        )

        self.assertFalse(result["accepted"])
        self.assertEqual("stdout-invalid-utf8", result["reason"])
        self.assertEqual("", result["banner"])

    def test_refuses_malformed_utf8_after_a_valid_banner_in_either_stream(self) -> None:
        cases = (
            (
                "stdout-invalid-utf8",
                "import sys; sys.stdout.buffer.write(b'QEMU emulator version 9.9.0\\n\\xff')",
            ),
            (
                "stderr-invalid-utf8",
                "import sys; sys.stdout.write('QEMU emulator version 9.9.0\\n'); "
                "sys.stderr.buffer.write(b'diagnostic \\xff')",
            ),
        )
        for reason, source in cases:
            with self.subTest(reason=reason):
                result = self.run_python(source)

                self.assertFalse(result["accepted"])
                self.assertEqual(reason, result["reason"])
                self.assertEqual("", result["banner"])

    def test_refuses_a_long_first_banner_line_without_truncating_it_into_acceptance(self) -> None:
        size = MAX_BANNER_BYTES + 1
        source = f"print('QEMU emulator version 9.9.0 ' + 'x' * ({size} - len('QEMU emulator version 9.9.0 ')))"

        result = self.run_python(source)

        self.assertFalse(result["accepted"])
        self.assertEqual("banner-line-limit-exceeded", result["reason"])
        self.assertEqual("", result["banner"])

    def test_refuses_a_silent_process_that_exceeds_its_deadline_and_reaps_it(self) -> None:
        result = self.run_python("import time; time.sleep(5)", timeout_seconds=0.08)

        self.assertFalse(result["accepted"])
        self.assertTrue(str(result["reason"]).startswith("probe-timeout"))
        self.assertLess(int(result["elapsed_ms"]), 1_500)
        self.assertIsNotNone(result["exit_code"], "the timed-out child was not reaped")

    def test_timeout_kills_and_reaps_a_descendant_holding_the_probe_pipes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pc5-qemu-probe-tree-") as temporary:
            pid_file = Path(temporary) / "pids.txt"
            source = self._tree_process_source(pid_file)

            result = self.run_python(source, timeout_seconds=0.2)

            self.assertFalse(result["accepted"])
            self.assertTrue(str(result["reason"]).startswith("probe-timeout"), result)
            self.assertIsNotNone(result["exit_code"], "the timed-out parent was not reaped")
            self._assert_pid_file_processes_exited(pid_file)

    def test_cancellation_kills_and_reaps_the_probe_process_tree(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pc5-qemu-probe-cancel-") as temporary:
            pid_file = Path(temporary) / "pids.txt"
            cancel = threading.Event()
            result_box: list[dict[str, object]] = []
            source = self._tree_process_source(pid_file)
            worker = threading.Thread(
                target=lambda: result_box.append(
                    probe_version(
                        sys.executable,
                        arguments=("-c", source),
                        timeout_seconds=5.0,
                        cancel_event=cancel,
                    )
                ),
                name="qemu-version-probe-cancellation-test",
                daemon=True,
            )
            worker.start()
            self._wait_for_pid_file(pid_file, worker)
            cancel.set()
            worker.join(timeout=5.0)

            self.assertFalse(worker.is_alive(), "the cancelled probe did not return")
            self.assertEqual(1, len(result_box))
            result = result_box[0]
            self.assertFalse(result["accepted"])
            self.assertTrue(str(result["reason"]).startswith("probe-cancelled"), result)
            self.assertIsNotNone(result["exit_code"], "the cancelled parent was not reaped")
            self._assert_pid_file_processes_exited(pid_file)

    def test_refuses_and_records_an_unconfirmed_cleanup(self) -> None:
        original_kill = qemu_version_probe._kill_process_tree

        def kill_but_report_unconfirmed(process: subprocess.Popen[bytes]) -> bool:
            self.assertTrue(original_kill(process), "the injected cleanup did not actually terminate the child")
            return False

        with mock.patch.object(qemu_version_probe, "_kill_process_tree", side_effect=kill_but_report_unconfirmed):
            result = self.run_python("import time; time.sleep(5)", timeout_seconds=0.08)

        self.assertFalse(result["accepted"])
        self.assertEqual("probe-timeout;process-exit-unconfirmed", result["reason"])
        self.assertIsNotNone(result["exit_code"])

    def test_refuses_nonzero_exit_even_with_a_banner_and_refuses_a_missing_executable(self) -> None:
        nonzero = self.run_python("import sys; print('QEMU emulator version 9.9.0'); sys.exit(17)")
        missing = probe_version("pc5-missing-qemu-version-probe-executable")

        self.assertFalse(nonzero["accepted"])
        self.assertEqual("nonzero-exit:17", nonzero["reason"])
        self.assertFalse(missing["accepted"])
        self.assertEqual("", missing["banner"])
        self.assertTrue(str(missing["reason"]).startswith("start-failed:"))

    @staticmethod
    def _tree_process_source(pid_file: Path) -> str:
        child_source = "import time; time.sleep(30)"
        return "\n".join(
            (
                "import os, subprocess, sys, time",
                f"child = subprocess.Popen([sys.executable, '-c', {child_source!r}])",
                f"open({str(pid_file)!r}, 'w', encoding='ascii').write(str(os.getpid()) + '\\n' + str(child.pid))",
                "print('QEMU emulator version 9.9.0', flush=True)",
                "time.sleep(30)",
            )
        )

    def _wait_for_pid_file(self, path: Path, worker: threading.Thread) -> None:
        deadline = time.monotonic() + 5.0
        while True:
            if path.is_file():
                try:
                    lines = path.read_text(encoding="ascii").splitlines()
                except OSError:
                    lines = []
                if len(lines) == 2 and all(line.isdecimal() for line in lines):
                    return
            if not worker.is_alive():
                self.fail("the probe returned before its child fixture wrote the process IDs")
            if time.monotonic() >= deadline:
                self.fail("the child fixture did not publish both process IDs before the timeout")
            threading.Event().wait(0.01)

    def _assert_pid_file_processes_exited(self, path: Path) -> None:
        raw = path.read_text(encoding="ascii").splitlines()
        self.assertEqual(2, len(raw), raw)
        pids = [int(value) for value in raw]
        deadline = time.monotonic() + 5.0
        while any(self._pid_is_alive(pid) for pid in pids):
            if time.monotonic() >= deadline:
                self.fail(f"the probe process tree still has live pids: {pids}")
            threading.Event().wait(0.02)

    @staticmethod
    def _pid_is_alive(pid: int) -> bool:
        if os.name == "nt":
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                check=False,
            )
            return bool(re.search(rf'"[^"\r\n]+","{pid}"', result.stdout))

        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

        stat = Path(f"/proc/{pid}/stat")
        if stat.is_file():
            fields = stat.read_text(encoding="ascii", errors="replace").rsplit(")", 1)[-1].split()
            if fields and fields[0] == "Z":
                return False
        return True

    def test_rejects_invalid_limit_arguments(self) -> None:
        with self.assertRaisesRegex(ValueError, "timeout_seconds"):
            probe_version(sys.executable, timeout_seconds=0)
        with self.assertRaisesRegex(ValueError, "output limits"):
            probe_version(sys.executable, max_bytes_per_stream=-1)


if __name__ == "__main__":
    unittest.main()
