"""Synthetic, harmless repositories exercise the CI protected-blob boundary.

These tests create dummy files bearing protected basenames. They never access this
repository's protected paths or request its protected objects.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "safe_checkout.sh"


def git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return result.stdout.strip()


class SafeCheckoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = Path(tempfile.mkdtemp(prefix="pc5-safe-checkout-test-"))
        self.source = self.temp / "source"
        self.remote = self.temp / "filtered.git"
        self.workspace = self.temp / "checkout"
        self.runner_temp = self.temp / "runner-temp"
        self.envfile = self.temp / "github-env"
        self.source.mkdir()
        git(self.source, "init", "-q")
        git(self.source, "config", "user.name", "Synthetic test")
        git(self.source, "config", "user.email", "synthetic@example.invalid")
        git(self.source, "config", "commit.gpgsign", "false")
        for name, content in {
            "README.md": "synthetic safe checkout\n",
            "Makefile": "all:\n\t@true\n",
            "docs/BUILDING.md": "synthetic\n",
            "app/src/PC5.Core/PC5.Core.csproj": "<Project />\n",
            "tools/safe_test_runner.py": "# synthetic placeholder\n",
            "tests/test_safe_ci.py": "# synthetic placeholder\n",
            "tools/safe_checkout.sh": "# synthetic placeholder\n",
            "tools/commit_citations.py": (ROOT / "tools" / "commit_citations.py").read_text(encoding="utf-8"),
            "PS5UPDATE.PUP": "harmless dummy protected-name content\n",
            "PS5_EDM-04X_REBUILT.bin": "harmless dummy protected-name content\n",
            "ps5-kernel-qemu-main.zip": "harmless dummy protected-name content\n",
        }.items():
            target = self.source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        git(self.source, "add", "-A")
        git(self.source, "commit", "-q", "-m", "synthetic base")
        self.base = git(self.source, "rev-parse", "HEAD")
        (self.source / "AUDIT_2026-11-16.md").write_text(
            f"Synthetic citation `{self.base}`.\n", encoding="utf-8")
        git(self.source, "add", "AUDIT_2026-11-16.md")
        git(self.source, "commit", "-q", "-m", "citation commit")
        self.head = git(self.source, "rev-parse", "HEAD")
        git(self.source, "branch", "-M", "synthetic")
        git(self.temp, "clone", "--bare", str(self.source), str(self.remote))
        git(self.remote, "config", "uploadpack.allowFilter", "true")
        self.env = os.environ.copy()
        self.env.update({
            "GITHUB_WORKSPACE": str(self.workspace),
            "GITHUB_SERVER_URL": "https://example.invalid",
            "GITHUB_REPOSITORY": "synthetic/pc5",
            "GITHUB_REF": "refs/heads/synthetic",
            "GITHUB_SHA": self.head,
            "GITHUB_ENV": str(self.envfile),
            "RUNNER_TEMP": str(self.runner_temp),
            "SAFE_CHECKOUT_REMOTE": str(self.remote),
            "GIT_LFS_SKIP_SMUDGE": "0",
        })

    def tearDown(self) -> None:
        shutil.rmtree(self.temp, ignore_errors=True)

    def invoke(self, *, expect_success: bool) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["bash", str(SCRIPT)], env=self.env, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
        self.assertEqual(result.returncode == 0, expect_success, result.stdout)
        return result

    def test_filtered_checkout_defers_protected_blobs_and_keeps_required_history(self) -> None:
        result = self.invoke(expect_success=True)
        self.assertIn("blob:none", result.stdout)
        self.assertIn("protected paths absent", result.stdout)
        self.assertEqual(git(self.workspace, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.workspace, "rev-list", "--count", "HEAD"), "2")
        for name in ("PS5UPDATE.PUP", "PS5_EDM-04X_REBUILT.bin", "ps5-kernel-qemu-main.zip"):
            self.assertFalse((self.workspace / name).exists(), name)
            oid = git(self.workspace, "rev-parse", f"HEAD:{name}")
            absent = subprocess.run(["git", "-C", str(self.workspace), "cat-file", "-e", oid],
                                    env={**self.env, "GIT_NO_LAZY_FETCH": "1"},
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertNotEqual(absent.returncode, 0, f"protected blob unexpectedly local: {name}")
        self.assertEqual((self.workspace / "README.md").read_text(encoding="utf-8"),
                         "synthetic safe checkout\n")
        self.assertEqual(git(self.workspace, "cat-file", "-t", self.base), "commit")
        self.assertIn("GIT_LFS_SKIP_SMUDGE=1", self.envfile.read_text(encoding="utf-8"))
        env = {**self.env, "GIT_NO_LAZY_FETCH": "1"}
        citations = subprocess.run([sys.executable, "tools/commit_citations.py"],
                                   cwd=self.workspace, env=env, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(citations.returncode, 0, citations.stdout)

    def test_server_without_filter_capability_fails_before_fetch_or_checkout(self) -> None:
        git(self.remote, "config", "uploadpack.allowFilter", "false")
        result = self.invoke(expect_success=False)
        self.assertIn("does not advertise the blob-filter capability", result.stdout)
        self.assertFalse((self.workspace / ".git/FETCH_HEAD").exists())
        self.assertFalse((self.workspace / "README.md").exists())

    def test_checkout_ref_and_expected_sha_mismatch_fails_closed(self) -> None:
        self.env["GITHUB_SHA"] = self.base
        result = self.invoke(expect_success=False)
        self.assertIn("expected triggering commit", result.stdout)
        self.assertFalse((self.workspace / "README.md").exists())


class WorkflowSafetyTests(unittest.TestCase):
    def test_every_workflow_checkout_is_the_filtered_fail_closed_script(self) -> None:
        for filename in ("build.yml", "windows-app.yml", "progress.yml"):
            text = (ROOT / ".github" / "workflows" / filename).read_text(encoding="utf-8")
            self.assertNotIn("actions/checkout@", text, filename)
            self.assertIn('bash "$bootstrap"', text, filename)
            self.assertIn('https://raw.githubusercontent.com/${GITHUB_REPOSITORY}/${GITHUB_SHA}/tools/safe_checkout.sh', text, filename)
        build = (ROOT / ".github/workflows/build.yml").read_text(encoding="utf-8")
        self.assertIn("SAFE_CHECKOUT_TOKEN: ${{ github.token }}", build)

    def test_protected_test_exclusions_and_presentation_skip_are_explicit(self) -> None:
        runner = (ROOT / "tools/safe_test_runner.py").read_text(encoding="utf-8")
        for module in ("test_completion.py", "test_presentation.py", "test_product_identity.py",
                       "test_project_independence.py", "test_pup_format.py", "test_release_esp.py"):
            self.assertIn(f'"{module}"', runner)
        for case in ("BootDependencyMapTests.test_the_document_is_the_tools_own_output",
                     "BootDependencyMapTests.test_every_cited_evidence_path_exists",
                     "RealGraphTests.test_the_shipped_graph_is_valid",
                     "BuildIntegrationTests.test_tool_runs_as_a_program",
                     "RepositoryTest.test_the_real_tree_passes",
                     "DependencyOrderTests.test_the_graph_is_still_acyclic_and_valid"):
            self.assertIn(case, runner)
        build = (ROOT / ".github/workflows/build.yml").read_text(encoding="utf-8")
        triage = (ROOT / "tools/ci_triage.py").read_text(encoding="utf-8")
        self.assertIn("--safe-subset", build)
        self.assertIn("safe_test_runner.EXCLUDED_CASES", triage)
        self.assertNotRegex(build, r"(?m)^\s*make\s+presentation-check\b")
        self.assertIn("Presentation check: NOT RUN — protected-input access policy.", build)
        self.assertIn("Documentation check: NOT RUN — protected-input access policy.", build)
        self.assertIn("Roadmap validation: NOT RUN — protected-input access policy.", build)
        self.assertNotRegex(build, r"(?m)^\s*make\s+docs-check\b")
        self.assertNotRegex(build, r"(?m)^\s*make\s+roadmap\b")

    def test_progress_job_is_disabled_before_checkout_by_default(self) -> None:
        text = (ROOT / ".github/workflows/progress.yml").read_text(encoding="utf-8")
        self.assertIn("default: false", text)
        self.assertIn("vars.PC5_ALLOW_PROGRESS_REFRESH == 'true'", text)
        self.assertNotIn("tools/presentation.py sync", text)
        self.assertNotIn("tools/presentation.py check", text)
        condition = text.index("    if: >-")
        checkout = text.index('bash "$bootstrap"')
        self.assertLess(condition, checkout)

    def test_windows_required_core_runs_and_exact_regression_cases_are_preserved(self) -> None:
        text = (ROOT / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        self.assertIn("tools/safe_test_runner.py --modules test_pc5_app_structure.py", text)
        self.assertIn("dotnet test tests/PC5.Core.Tests/PC5.Core.Tests.csproj -c Release --no-restore", text)
        for test in ("ProductionRecordCompositionUsesKernelAndInitramfsArgumentsAndOmitsConfiguredFirmwarePath",
                     "DefaultQemuArgumentBuilderHasASeparateRawPflashAndCdromShape",
                     "RefusedPs5IdentityNeverCallsAnyPayloadAccessor"):
            self.assertIn(test, text)
        self.assertIn("TRX did not prove exactly one passing execution", text)
        self.assertIn("skipped 0; failed 0", text)


if __name__ == "__main__":
    unittest.main()
