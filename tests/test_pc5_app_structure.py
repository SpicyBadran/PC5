"""Structural gates for the Windows application tree.

These are not a substitute for `dotnet build`. This repository's development host has no
.NET SDK (`command -v dotnet` → absent), so no test here can compile C#, and none pretends
to. What they do instead is pin the invariants that a compiler or a reviewer would otherwise
have to catch by eye, and that CI on the real runners enforces the rest:

  * the boundary between the portable core and the Windows shell is a rule, not an intent;
  * the deliverable is named what the product is named;
  * no file in the application tree may claim a PlayStation 5 capability;
  * the CI dimension for the app states its own limits and cannot write to the repository.

Anything here that could be checked by `dotnet` is left to the `windows app` workflow.
"""

import ast
import json
import re
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
APP = REPO / "app"
CORE = APP / "src" / "PC5.Core"
SHELL = APP / "src" / "PC5.App"
TESTS = APP / "tests" / "PC5.Core.Tests"
def _bzimage_with_banner() -> bytes:
    """A file whose boot-protocol header points at a distribution's full version banner.

    Built to the layout `Documentation/arch/x86/boot.rst` documents and to the numbers run `46505574395` measured on
    a real Alpine kernel — `HdrS` at 0x202, `setup_sects` 31, a `kernel_version` pointer of 0x3800 at 0x20e, so the
    string sits at 0x3a00, outside any window a scan could reach. Kept in this file rather than imported from another
    module's fixture so the correspondence test depends on nothing but the tool it is checking.
    """
    # The 95 bytes run `46505574395` quoted in its own refusal, split only for line length: setup_sects 0x1f,
    # HdrS at 0x202, protocol 0x020f and a kernel_version pointer of 0x3800, which is what makes 0x3a00 the
    # address a reader has to reach.
    window_hex = (
        "1f010040580a000000ffff000055aaeb6a486472530f0200000000001000380001008000001000000000000000000000"
        "0000000051000000000000ffffff7f0000000101153b00ff070000000000000000000000000000c4020000b2a4a400"
    )
    assert len(window_hex) == 190, "the measured window is 95 bytes; a split literal must not lose one"
    window = bytes.fromhex(window_hex)
    body = bytearray(b"\x00" * 0x5000)
    body[0x1f1:0x1f1 + len(window)] = window
    banner = b"6.6.134-0-virt (arena-test@fixture) #1- SMP PREEMPT_DYNAMIC\x00"
    body[0x200 + 0x3800:0x200 + 0x3800 + len(banner)] = banner
    return bytes(body)


WORKFLOW = REPO / ".github" / "workflows" / "windows-app.yml"

# Outcome words of the shape `GuestSession` declares, so a hosted matcher can be checked against the
# producer's vocabulary without hard-coding which of them a step is allowed to want.
GUEST_OUTCOME_TOKEN = re.compile(r"\b(booted-[a-z]+-and-[a-z]+|cancelled-by-[a-z]+|refused-before-[a-z]+" 
                                 r"|started-and-[a-z]+)\b")


#: References that would make PC5.Core a Windows library wearing a portable name.
FORBIDDEN_IN_CORE = (
    "Microsoft.UI",
    "Microsoft.Windows",
    "Microsoft.Win32",
    "Windows.Storage",
    "Windows.Graphics",
    "P/Invoke",
    "DllImport",
)

#: WPF vocabulary that has no WinUI 3 meaning. Each entry is something PC5.App could write and
#: the C# compiler alone would catch, which is precisely why it is listed here: this host has no
#: compiler, and run 46156820577 proved that "the shell has never been compiled" is a state in
#: which WPF habits survive. Application.MainWindow was the first of them.
FORBIDDEN_IN_SHELL = (
    "System.Windows.",                 # the WPF namespace, not Microsoft.UI.Xaml
    "Application.Current.MainWindow",  # WPF's; WinUI 3's Application has no MainWindow
    "MessageBox.Show",                 # WPF/WinForms; WinUI 3 shows a ContentDialog
    "StartupUri",                      # WPF's App.xaml, which opens the window for you
    "WindowStartupLocation",           # WPF's Window property
)

#: Claims the application tree must not make, at rest or in a test name.
FORBIDDEN_CLAIMS = (
    "genuine PS5 operating system booted",
    "PS5 OS is running",
    "runs PlayStation 5 games",
    "E5 evidence",
    "firmware decrypted",
    "decryption implemented",
)


#: What `dotnet build` writes inside the tree. A gate over *source* has to skip these, and the
#: first hosted run is what proved the point: `app/src/PC5.Core/obj/Debug/net8.0/AssemblyInfo.cs`
#: carries no `namespace` declaration, so the namespace rule failed on generated code while the
#: hand-written files were fine.
GENERATED = ("bin", "obj", "TestResults", "build", ".vs")


def generated(path: Path) -> bool:
    return any(part in GENERATED for part in path.relative_to(APP).parts)


def walk(root: Path, *patterns: str) -> list:
    """Every non-generated file under `root` matching any pattern (or any file if none)."""
    found = []
    for pattern in patterns or ("*",):
        for path in root.rglob(pattern):
            if path.is_file() and not generated(path):
                found.append(path)
    return sorted(found)


def sources(root: Path):
    return walk(root, "*.cs", "*.xaml", "*.csproj")


def brace_depth(text: str) -> int:
    """How far from balanced a file's code braces are, ignoring strings and comments.

    A state machine rather than a regex: a C# source file puts apostrophes inside doc
    comments and braces inside interpolated strings, and any pattern-matching shortcut ends
    up reading those as code. This only needs to answer one question -- did a block get
    closed -- so it walks characters and keeps track of what it is inside.
    """
    depth = 0
    in_line_comment = in_string = in_char = False
    previous = ""
    for character in text:
        if in_line_comment:
            if character == "\n":
                in_line_comment = False
        elif in_string:
            if character == '"' and previous != "\\":
                in_string = False
        elif in_char:
            if character == "'" and previous != "\\":
                in_char = False
        elif previous == "/" and character == "/":
            in_line_comment = True
        elif character == '"':
            in_string = True
        elif character == "'":
            in_char = True
        elif character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
        previous = character
    return depth


def code_lines(text: str):
    """The lines that can carry an assertion: comments and claim mappings are not claims."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("///", "//", "*")):
            continue
        if "=> \"" in stripped:
            # The evidence ladder maps a level to the sentence that level may print. Those
            # strings name levels, including ones PC5 has not reached; they are the contract,
            # not a claim, and the test that forbids overstating must not silence the ladder.
            continue
        yield stripped


class TreeTests(unittest.TestCase):
    def test_the_solution_and_every_project_it_names_are_present(self):
        solution = (APP / "PC5.sln").read_text(encoding="utf-8")
        for project in ("src\\PC5.Core\\PC5.Core.csproj", "src\\PC5.App\\PC5.App.csproj",
                        "tests\\PC5.Core.Tests\\PC5.Core.Tests.csproj"):
            self.assertIn(project, solution, f"PC5.sln does not reference {project}")
        for relative in ("src/PC5.Core/PC5.Core.csproj", "src/PC5.App/PC5.App.csproj",
                         "tests/PC5.Core.Tests/PC5.Core.Tests.csproj"):
            self.assertTrue((APP / relative).is_file(), f"{relative} is named by the solution but missing")

    def test_no_empty_directories_were_created_for_appearance(self):
        for directory in sorted(d for d in APP.rglob("*") if d.is_dir() and not generated(d)):
            self.assertTrue(any(entry for entry in directory.iterdir() if not generated(entry)),
                            f"{directory.relative_to(REPO)} is an empty folder")

    def test_every_file_in_the_tree_is_text_and_small(self):
        for path in walk(APP):
            body = path.read_bytes()
            self.assertNotIn(b"\x00", body, f"{path.relative_to(REPO)} looks binary; the app tree holds source only")
            self.assertLess(len(body), 64 * 1024, f"{path.relative_to(REPO)} is unexpectedly large")

    def test_braces_balance_in_every_csharp_file(self):
        for path in walk(CORE, "*.cs") + walk(SHELL, "*.cs") + walk(TESTS, "*.cs"):
            depth = brace_depth(path.read_text(encoding="utf-8"))
            self.assertEqual(0, depth, f"unbalanced braces in {path.relative_to(REPO)} (depth {depth:+d})")

    def test_namespaces_follow_the_project_they_live_in(self):
        for root, expected in ((CORE, "Pc5.Core"), (SHELL, "Pc5.App"), (TESTS, "Pc5.Core.Tests")):
            for path in walk(root, "*.cs"):
                text = path.read_text(encoding="utf-8")
                if "[assembly:" in text:
                    # Assembly-level attributes belong to the compilation unit and are intentionally not namespaced.
                    continue
                match = re.search(r"^\s*namespace\s+([\w.]+)\s*;", text, re.M)
                self.assertIsNotNone(match, f"{path.relative_to(REPO)} declares no namespace")
                self.assertTrue(match.group(1).startswith(expected),
                                f"{path.relative_to(REPO)} is in namespace {match.group(1)}, expected under {expected}")


class MarkupTests(unittest.TestCase):
    """Every XML file in `app/` has to be well-formed, and this host can check that.

    The point of this class is that it *caught nothing* the first time: the first hosted run
    (46109038081) failed with MSB4024, "An XML comment cannot contain '--'", in
    `app/Directory.Build.props` -- a file every project imports, so no C# was ever compiled and
    the failure looked like "the code is broken". Python parses XML without a .NET toolchain, so
    the whole class of project-file syntax errors is now caught here, before a runner spends
    four minutes telling us the same thing.
    """

    def test_every_xml_file_parses(self):
        for path in walk(APP, "*.props", "*.csproj", "*.xaml"):
            text = path.read_text(encoding="utf-8")
            try:
                ET.fromstring(text)
            except ET.ParseError as failure:
                self.fail(f"{path.relative_to(REPO)} is not well-formed XML: {failure}")

    def test_no_xml_comment_carries_a_double_hyphen(self):
        for path in walk(APP, "*.props", "*.csproj", "*.xaml"):
            text = path.read_text(encoding="utf-8")
            for comment in re.findall(r"<!--(.*?)-->", text, flags=re.S):
                self.assertNotIn("--", comment,
                                 f"{path.relative_to(REPO)} has '--' inside an XML comment, "
                                 f"which MSBuild refuses to load (MSB4024)")
                self.assertFalse(comment.rstrip().endswith("-"),
                                 f"{path.relative_to(REPO)} ends an XML comment with '-', "
                                 f"which is equally illegal")

    def test_the_project_files_declare_the_frameworks_the_boundary_requires(self):
        for name, expected in (("PC5.Core.csproj", "net8.0"),
                              ("PC5.App.csproj", "net8.0-windows10.0.19041.0"),
                              ("PC5.Core.Tests.csproj", "net8.0")):
            path = next(iter(walk(APP, name)))
            root = ET.fromstring(path.read_text(encoding="utf-8"))
            tfms = [node.text.strip() for node in root.iter()
                    if node.tag.endswith("TargetFramework") or node.tag.endswith("TargetFrameworks")]
            self.assertIn(expected, tfms, f"{name} targets {tfms}, expected {expected}")

    #: The .NET SDK floors `Microsoft.WindowsAppSDK 1.6.2` names in its own targets, copied from
    #: the Windows runner of run `46154901478`: "This version of the Windows App SDK requires
    #: Microsoft.Windows.SDK.NET.Ref  or later. Please update to .NET SDK 6.0.134, 6.0.426,
    #: 8.0.109, 8.0.305 or 8.0.402 (or later)." A version a dependency states is better evidence
    #: than a version a reviewer finds convenient, so it is quoted rather than rounded.
    SDK_FLOORS = ((8, 0, 1, 9), (8, 0, 3, 5), (8, 0, 4, 2), (6, 0, 1, 34), (6, 0, 4, 26))

    @staticmethod
    def sdk_parts(version: str) -> tuple:
        """`8.0.402` -> (8, 0, 4, 2): major, minor, feature band, patch within the band."""
        bits = re.split(r"[.\-]", version)
        major, minor = int(bits[0]), int(bits[1])
        band = int(bits[2][0])
        patch = int(bits[2][1:] or 0)
        return (major, minor, band, patch)

    def test_the_sdk_floor_says_what_it_meant(self):
        """A floor is only a floor if the roll-forward policy can reach one of the requirements.

        This file has now been wrong in both directions, twice, and a hosted run caught each:
        `latestMajor` let SDK 11.0.100 build a documented .NET 8 tree; tightening it to
        `latestFeature` pinned the selection inside band 1, which is *below* every SDK the
        Windows App SDK accepts, and the Windows build died in `Microsoft.WindowsAppSDK.targets`
        saying so. `latestMinor` is the policy that satisfies both constraints: it may reach a
        newer feature band, and it may not cross the major.
        """
        global_json = json.loads((APP / "global.json").read_text(encoding="utf-8"))
        sdk = global_json["sdk"]
        roll = sdk["rollForward"]
        self.assertNotIn(roll, ("latestMajor", "latestRuntime", "latestQuality"),
                         "a floor needs a ceiling: this is how a preview SDK of a later major "
                         "silently built a documented .NET 8 tree")
        self.assertIn(roll, ("latestMinor", "latestFeature", "latestPatch", "disable"), roll)

        pinned = self.sdk_parts(sdk["version"])
        if roll == "disable":
            reachable = pinned
        elif roll == "latestPatch":
            reachable = pinned[:3] + (999,)
        elif roll == "latestFeature":
            reachable = pinned[:3] + (999,)
        else:  # latestMinor: any feature band and patch inside the pinned major.minor
            reachable = (pinned[0], 999, 999, 999)
        self.assertTrue(any(reachable >= floor for floor in self.SDK_FLOORS if floor[0] == pinned[0]),
                        f"`{sdk['version']}` with `rollForward: {roll}` can never reach an SDK the "
                        f"Windows App SDK accepts; the floors it names are {[ '.'.join(map(str, f)) for f in self.SDK_FLOORS if f[0] == pinned[0] ]}")

    def test_the_ci_channel_and_the_tree_floor_cannot_drift_apart(self):
        """Two pins that agree in prose and disagree in practice are what cost the last run.

        `setup-dotnet`'s channel decides what is *installed*; `global.json` decides what is
        *selected*. Either can hold the build below a dependency's floor alone, so the gate reads
        both and requires the installed channel to sit in a band the dependency accepts.
        """
        text = WORKFLOW.read_text(encoding="utf-8")
        channels = re.findall(r"dotnet-version: \|\n\s+(\S+)", text)
        self.assertEqual(3, len(channels), f"each SDK-using .NET job must state a channel, found {channels}")
        floors_by_major = {}
        for major, minor, band, _ in self.SDK_FLOORS:
            floors_by_major.setdefault(major, set()).add(band)
        global_json = json.loads((APP / "global.json").read_text(encoding="utf-8"))
        pinned_major = self.sdk_parts(global_json["sdk"]["version"])[0]
        for channel in channels:
            match = re.match(r"(\d+)\.(\d+)\.(\d+)", channel)
            self.assertIsNotNone(match, f"{channel} is not a resolvable channel")
            major, _, band = match.groups()
            self.assertEqual(pinned_major, int(major),
                             f"{channel} installs a different major than app/global.json floors")
            self.assertIn(int(band), floors_by_major.get(int(major), set()),
                          f"{channel} installs feature band {band}, which no floor the Windows App "
                          "SDK names accepts (it names the bands in SDK_FLOORS)")

class BoundaryTests(unittest.TestCase):
    def test_the_core_targets_a_portable_framework_and_nothing_else(self):
        project = (CORE / "PC5.Core.csproj").read_text(encoding="utf-8")
        self.assertIn("<TargetFramework>net8.0</TargetFramework>", project)
        self.assertNotIn("-windows", project, "PC5.Core may not acquire a Windows TFM")
        self.assertNotIn("<PackageReference", project, "PC5.Core has no third-party dependencies; keep it that way")

    def test_the_core_references_no_windows_api_at_all(self):
        for path in walk(CORE, "*.cs"):
            text = path.read_text(encoding="utf-8")
            for forbidden in FORBIDDEN_IN_CORE:
                self.assertNotIn(forbidden, text,
                                 f"{path.relative_to(REPO)} touches {forbidden}: that belongs in PC5.App/Platform")

    def test_windows_inventory_covers_every_csharp_project_outside_and_inside_the_solution(self):
        expected = {
            "app/src/PC5.App/PC5.App.csproj",
            "app/src/PC5.Core/PC5.Core.csproj",
            "app/tests/PC5.Core.RealGuest.Tests/PC5.Core.RealGuest.Tests.csproj",
            "app/tests/PC5.Core.Tests/PC5.Core.Tests.csproj",
            "tools/qemu-probe-fixture/PC5.QemuProbeFixture.csproj",
            "tools/startup-control/PC5.StartupControl.csproj",
        }
        projects = {
            path.relative_to(REPO).as_posix()
            for path in REPO.rglob("*.csproj")
            if not any(part in {"bin", "obj"} for part in path.parts)
            and ".git" not in path.parts
        }
        self.assertEqual(expected, projects, "the C# project inventory changed; update its Windows validation scope")

        solution = (APP / "PC5.sln").read_text(encoding="utf-8")
        outside_solution = expected - {
            "app/src/PC5.App/PC5.App.csproj",
            "app/src/PC5.Core/PC5.Core.csproj",
            "app/tests/PC5.Core.Tests/PC5.Core.Tests.csproj",
        }
        for project in outside_solution:
            self.assertNotIn(Path(project).name, solution,
                             f"{project} is intentionally outside PC5.sln and must be discovered separately")

        workflow = WORKFLOW.read_text(encoding="utf-8")
        begin = workflow.index("  csharp-projects-windows:")
        end = workflow.index("  # --------------------------------------------------------------------------\n  # The portable half.", begin)
        job = workflow[begin:end]
        for required in (
            "runs-on: windows-latest",
            "Get-ChildItem -Path $repo -Filter '*.csproj' -File -Recurse",
            "-getProperty:TargetFramework,TargetFrameworks,IsTestProject",
            "dotnet restore",
            "dotnet build",
            "dotnet test",
            "--no-restore",
            "--no-build",
            "--logger",
            "project-validation.json",
            "Report-ProjectFailure",
            "expectedProjects",
            "discoveredProjects",
            "missingProjects",
            "unexpectedProjects",
            "inventoryMatches",
            "expected_project_paths",
            "discovered_project_paths",
            "missing_project_paths",
            "unexpected_project_paths",
            "$env:GITHUB_SHA",
            "Win32_OperatingSystem",
            "dotnet --version",
            "PC5.Core.RealGuest.Tests.csproj",
            "executed by build.yml real-guest on ubuntu-24.04",
            "upload-artifact@v4",
        ):
            self.assertIn(required, job, f"the Windows .NET project measurement lost {required!r}")
        for relative in sorted(expected):
            self.assertIn(relative, job, f"the Windows inventory does not fail closed on missing {relative}")

    def test_windows_project_failures_file_a_bounded_actionable_annotation(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        begin = workflow.index("  csharp-projects-windows:")
        end = workflow.index("  # --------------------------------------------------------------------------\n  # The portable half.", begin)
        job = workflow[begin:end]
        for phase in ("MSBuild metadata", "dotnet restore", "dotnet build", "dotnet test"):
            self.assertIn(f"Report-ProjectFailure -phase '{phase}'", job,
                          f"a {phase} failure must be named in a runner annotation, not only hidden in an artifact")
        self.assertIn("::error::$phase failed for $projectPath (exit $exitCode): $flat", job)
        self.assertIn("Get-Content -LiteralPath $restoreLog -Tail 12", job)
        self.assertIn("Get-Content -LiteralPath $buildLog -Tail 12", job)
        self.assertIn("Get-Content -LiteralPath $testLog -Tail 12", job)
        self.assertIn("--name-failures $trxPath --limit 10", job,
                      "the failed TRX must name its case in a reachable check annotation; a log-tail tally is not a diagnosis")
        self.assertIn("$flat.Substring($flat.Length - 2500)", job,
                      "diagnostic annotations must stay bounded even when a compiler prints a large error")

    def test_windows_app_project_uses_the_pri_toolset_from_visual_studio_msbuild(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        begin = workflow.index("  csharp-projects-windows:")
        end = workflow.index("  # --------------------------------------------------------------------------\n  # The portable half.", begin)
        job = workflow[begin:end]
        for required in (
            "C:\\Program Files (x86)\\Microsoft Visual Studio\\Installer\\vswhere.exe",
            "Microsoft.Component.MSBuild",
            "$visualStudioMsbuild = [string]($msbuildCandidates | Select-Object -First 1)",
            "if ($relative -eq 'app/src/PC5.App/PC5.App.csproj')",
            "& $visualStudioMsbuild @buildArgs",
            "/p:Platform=x64",
            "visual_studio_msbuild = $visualStudioMsbuild",
            "$record.commands.Add([ordered]@{",
            "command = $buildCommand",
        ):
            self.assertIn(required, job,
                          f"the Windows App SDK PRI build-tool boundary lost {required!r}")
        start = job.index("if ($relative -eq 'app/src/PC5.App/PC5.App.csproj')")
        end = job.index('} else {\n              $buildCommand = "dotnet build', start)
        app_build = job[start:end]
        self.assertNotIn("& dotnet @buildArgs", app_build,
                         "dotnet build resolves an SDK MSBuildExtensionsPath without the PRI task assembly; "
                         "the app path must use the VS toolset the packaging job uses")

        for relative, framework in (
            ("app/src/PC5.Core/PC5.Core.csproj", "net8.0"),
            ("app/src/PC5.App/PC5.App.csproj", "net8.0-windows10.0.19041.0"),
            ("app/tests/PC5.Core.Tests/PC5.Core.Tests.csproj", "net8.0"),
            ("app/tests/PC5.Core.RealGuest.Tests/PC5.Core.RealGuest.Tests.csproj", "net8.0"),
            ("tools/qemu-probe-fixture/PC5.QemuProbeFixture.csproj", "net8.0"),
            ("tools/startup-control/PC5.StartupControl.csproj", "net8.0"),
        ):
            root = ET.fromstring((REPO / relative).read_text(encoding="utf-8"))
            target = next(node.text.strip() for node in root.iter() if node.tag.endswith("TargetFramework"))
            self.assertEqual(framework, target, relative)

    def test_real_guest_project_is_built_before_the_qemu_tests_and_its_record_is_uploaded(self):
        workflow = (REPO / ".github/workflows/build.yml").read_text(encoding="utf-8")
        start = workflow.index("  real-guest:")
        end = workflow.index("\n  file-guest-evidence:", start)
        job = workflow[start:end]
        build_label = "      - name: Restore and build PC5.Core.RealGuest.Tests on the Linux guest runner"
        self.assertIn(build_label, job)
        build_start = job.index(build_label)
        boot_start = job.index("      - name: Build and boot the guest, twice, and judge it from the artifacts")
        build_step = job[build_start:boot_start]
        for required in (
            "dotnet restore \"$project\"",
            "dotnet build \"$project\"",
            "--no-restore",
            "PC5_REAL_GUEST_PROJECT_RESTORE_EXIT",
            "PC5_REAL_GUEST_PROJECT_BUILD_EXIT",
            "real-guest-project.json",
            "test_runs",
            "GITHUB_SHA",
        ):
            self.assertIn(required, build_step, f"the Linux RealGuest build record lost {required!r}")
        self.assertIn("--no-build --no-restore", job,
                      "the gated test loop must execute the exact assembly that the build record names")
        upload = job[job.index("- name: Keep the images, serial logs, test results and project-build record"):]
        for required in ("build/app-project-validation/", "build/logs/real-guest-dotnet-*.log", "build/app-trx/"):
            self.assertIn(required, upload, f"the Linux RealGuest artifact omits {required!r}")

    def test_the_shell_is_the_deliverable_and_declares_its_platform(self):
        """The packaging assertions here are the runner's words, not a preference.

        This test used to *require* `<WindowsPackageType>MSIX</WindowsPackageType>`, and that
        requirement is what made the first real Windows build fail: run `46153950435` died inside
        the Windows App SDK's own targets with `Microsoft.Build.Msix.Packaging.targets(157,5):
        error : Improper project configuration: no AppxManifest is specified`. A manifest needs
        package identity and logo assets; assets are binary; the app tree is source only. `M29`
        owns the package, the manifest and the signature, in that order, with the signing identity
        held outside this repository. So M23 ships the executable it is named for, and the gate
        now refuses the conflation rather than demanding it.
        """
        project = (SHELL / "PC5.App.csproj").read_text(encoding="utf-8")
        self.assertIn("<AssemblyName>PC5</AssemblyName>", project, "the product is PC5.exe")
        self.assertIn("<OutputType>WinExe</OutputType>", project)
        self.assertIn("<UseWinUI>true</UseWinUI>", project)
        self.assertIn("<Platforms>x64</Platforms>", project)
        self.assertIn("-windows10.0.19041.0", project)
        self.assertIn('<ProjectReference Include="..\\PC5.Core\\PC5.Core.csproj" />', project)
        self.assertIn("<WindowsPackageType>None</WindowsPackageType>", project,
                      "unpackaged is what this project builds as, per the error quoted above")
        self.assertNotIn("<WindowsPackageType>MSIX</WindowsPackageType>", project,
                         "an unsigned build must not invoke the MSIX packaging targets: that is M29")
        self.assertNotIn("<EnableMsixTooling>", project,
                         "the tooling switch only pulls in the targets that failed, with nothing to sign")

    def test_a_platform_framework_states_its_minimum(self):
        """A TFM ending in a platform version is a promise the targets have to price.

        Both Windows build failures of run `46154901478`/`46155580834` printed
        `This version of the Windows App SDK requires Microsoft.Windows.SDK.NET.Ref  or later`
        with the required version *blank*: the targets derive it from `TargetPlatformMinVersion`
        and this project declared none, so it had nothing to compare against and failed on the
        arithmetic rather than on the SDK. A gate that reads the two together is the difference
        between that being a compile-time fact and a hosted mystery.
        """
        offenders = []
        for path in walk(SHELL, "PC5.App.csproj"):
            root = ET.fromstring(path.read_text(encoding="utf-8"))
            tfm = next((node.text.strip() for node in root.iter()
                        if node.tag.endswith("TargetFramework")), "")
            platform = re.search(r"-windows(\d+)\.(\d+)\.(\d+)", tfm)
            if not platform:
                continue
            minimum = next((node.text.strip() for node in root.iter()
                            if node.tag.endswith("TargetPlatformMinVersion")), "")
            if not minimum:
                offenders.append(f"{path.relative_to(REPO)} targets {tfm} and declares no TargetPlatformMinVersion")
                continue
            parts = tuple(int(bit) for bit in minimum.split(".")[:3])
            wanted = tuple(int(bit) for bit in platform.groups())
            self.assertLessEqual(parts, wanted,
                                 f"{path.name}: TargetPlatformMinVersion {minimum} is above the "
                                 f"target framework's platform {wanted}, which cannot both be true")
        self.assertEqual([], offenders)

    def test_the_adr_amendment_matches_what_the_project_actually_declares(self):
        # ADR-035 chose "MSIX packaging" before any runner had compiled this project, and the first
        # Windows build refused it (`no AppxManifest is specified`). The ADR was amended in a
        # follow-up section rather than rewritten, because an id that evidence is filed against is
        # never re-pointed at different work. That amendment is only worth anything if it stays true
        # of the file it describes: `WindowsPackageType` is `None` here and the section exists there.
        csproj = (APP / "src/PC5.App/PC5.App.csproj").read_text(encoding="utf-8")
        adr = (REPO / "docs/architecture/ARCHITECTURE_DECISION_RECORD.md").read_text(encoding="utf-8")
        self.assertIn("<WindowsPackageType>None</WindowsPackageType>", csproj,
                      "the ADR's follow-up states the project is unpackaged; if that changes, the "
                      "amendment and M29's scope have to move together, in one commit")
        self.assertIn("### Follow-up, recorded with the runs that settled it", adr,
                      "no AppxManifest or logo asset is asserted here, so packaging stays M29's")
        for claim in ("MrtCore.PriGen.targets", "vswhere", "WindowsSdkPackageVersion"):
            self.assertIn(claim, adr,
                          f"the follow-up section has to keep stating {claim}, which is what the "
                          "runs established and a reader cannot re-derive from the project files")

    def test_the_windows_sdk_reference_pack_is_paired_to_the_target_platform(self):
        """`WindowsSdkPackageVersion` must be `10.0.<the TFM's build>.38` or later, per the SDK.

        The rule is not house style: `Microsoft.WindowsAppSDK.targets` computes
        `Required = 10.0.$([System.Version]::Parse($(WindowsSdkPackageVersion)).Build).38` and
        errors when the resolved reference is below it. The Windows App SDK 1.6 release notes say
        the same thing in prose ("managed apps require `Microsoft.Windows.SDK.NET.Ref` `*.*.*.38`
        or later, which can be specified via `WindowsSdkPackageVersion`"), and their worked
        example for a 10.0.19041 target is `10.0.19041.38` - the value this project carries after
        run `46154901478` printed a requirement with a blank in it.

        So the two numbers are one fact, and a bump to the target platform that leaves the
        package version behind reproduces that failure exactly. This gate is the difference
        between that being caught here and being caught by a Windows runner three commits later.
        """
        path = next(iter(walk(SHELL, "PC5.App.csproj")))
        root = ET.fromstring(path.read_text(encoding="utf-8"))
        values = {node.tag.rpartition("}")[2]: (node.text or "").strip() for node in root.iter()
                  if node.tag.rpartition("}")[2] in ("TargetFramework", "WindowsSdkPackageVersion",
                                                      "TargetPlatformMinVersion")}
        platform = re.search(r"windows(\d+)\.(\d+)\.(\d+)", values["TargetFramework"])
        self.assertIsNotNone(platform, "the shell must target a concrete Windows platform version")
        wanted = tuple(int(bit) for bit in platform.groups())
        reference = re.match(r"(\d+)\.(\d+)\.(\d+)\.(\d+)$", values.get("WindowsSdkPackageVersion", ""))
        self.assertIsNotNone(reference, "WindowsSdkPackageVersion is missing or not a four-part version; "
                                        "the Windows App SDK's target cannot name a requirement without it")
        got = tuple(int(bit) for bit in reference.groups())
        self.assertEqual((10, 0, wanted[2]), got[:3],
                         f"WindowsSdkPackageVersion {got[0]}.{got[1]}.{got[2]} is paired to platform "
                         f"{wanted[2]}, but the TFM declares {wanted[2]}")
        self.assertGreaterEqual(got[3], 38,
                                "the release notes require `*.*.*.38` or later; a lower revision is the "
                                "exact error this project already paid for")
        minimum = tuple(int(bit) for bit in values["TargetPlatformMinVersion"].split(".")[:3])
        self.assertLessEqual(minimum, (10, 0, wanted[2]),
                             "the minimum may not exceed the platform the framework targets")

    def test_extension_methods_are_only_called_where_the_namespace_is_imported(self):
        """An extension method needs its *declaring* namespace in scope; the type does not.

        `LifecycleViewModel` referenced `FileLog` through a fully qualified type and called
        `host.Log.Info(...)`, and the compiler was unimpressed three times over (run
        `46156820577`: `'FileLog' does not contain a definition for 'Info'`). That class lives in
        `Pc5.Core.Logging`, whose `using` the file never had - so the type resolved and the
        extension did not. Nothing about this is checkable by eye at a review, and C# cannot be
        compiled on this host, but the lookup rule is lexical, so it is checkable here: find the
        extension classes in `PC5.Core`, and require any file in the shell that calls one of their
        names to import the namespace that declares it. Scoped to `PC5.App`, where the core's
        contracts are consumed; a false positive in that directory is a file that should carry the
        `using` anyway.
        """
        extensions = {}
        for path in walk(CORE, "*.cs"):
            text = path.read_text(encoding="utf-8")
            declaring = re.search(r"^namespace\s+([\w.]+)", text, re.M)
            if not declaring:
                continue
            names = re.findall(r"public static [\w<>\[\]?.]+ (\w+)\(this [\w.<>]+ \w+", text)
            if names:
                extensions.setdefault(declaring.group(1), set()).update(names)
        self.assertTrue(extensions, "PC5.Core is expected to declare at least one extension class")

        offenders = []
        for path in walk(SHELL, "*.cs"):
            text = path.read_text(encoding="utf-8")
            for namespace, names in extensions.items():
                if f"using {namespace};" in text:
                    continue
                used = sorted(name for name in names
                              if re.search(r"\.(?:%s)\s*\(" % "|".join(names), text)
                              and re.search(rf"\.{name}\s*\(", text))
                if used:
                    offenders.append(f"{path.relative_to(REPO)} calls {used} without `using {namespace};`")
        self.assertEqual([], offenders, "; ".join(offenders))

    def test_the_shell_writes_winui_and_not_wpf(self):
        """A WPF word in a WinUI 3 project is a compile error, and a cheap one to refuse first.

        The pair `MainWindow = new MainWindow(Host); MainWindow.Activate();` looked like ordinary
        application code and was two errors (run `46156820577`), because `MainWindow` is a property
        of WPF's `Application` and a *type name* in this project. No compiler on this host can
        catch the next one of those, so a word list does, over code lines only: a comment that
        explains why `Application.MainWindow` is wrong must not be refused for saying so.
        """
        for path in walk(SHELL, "*.cs"):
            for line in code_lines(path.read_text(encoding="utf-8")):
                for forbidden in FORBIDDEN_IN_SHELL:
                    self.assertNotIn(forbidden, line,
                                     f"{path.relative_to(REPO)}: {forbidden!r} is WPF; PC5.App is WinUI 3")
        for path in walk(SHELL, "*.xaml"):
            self.assertNotIn("StartupUri", path.read_text(encoding="utf-8"),
                             f"{path.relative_to(REPO)}: WinUI 3 opens its window from OnLaunched, not App.xaml")

    def test_the_app_tree_carries_no_package_inputs(self):
        """A manifest or an asset in `app/` would move M29's work into M23 by the back door."""
        for name in ("Package.appxmanifest", "AppIcon.png", "StoreLogo.png"):
            self.assertEqual([], walk(SHELL, name),
                             f"{name} belongs with the signing identity, which lives outside this repository")
        binaries = [path.name for path in walk(SHELL)
                    if path.suffix.lower() in (".png", ".jpg", ".ico", ".appx", ".msix", ".pri")]
        self.assertEqual([], binaries, "packaging payloads found in the source tree: " + ", ".join(binaries))

    def test_the_file_log_shares_its_file_the_way_windows_requires(self):
        """The one product change this branch made because Linux could not see the bug.

        Windows locks files against the sharing mask on each handle; POSIX does not. A writer
        opened with `FileShare.Read` is therefore fine on the runner that built this code for
        four runs and broken on the platform the product is *for*: the diagnostics view of a live
        PC5.exe, or a second component appending to the same log, would throw IOException.
        `SettingsAndLogTests.TheLevelFilterCountsWhatItRefused` is where that surfaced, failing on
        the Windows job of run `46153950435` while the same 50 assertions passed on Linux.
        """
        text = (CORE / "Logging" / "Log.cs").read_text(encoding="utf-8")
        self.assertIn("FileAccess.Write, FileShare.ReadWrite", text,
                      "a log that locks out its own readers is not a diagnostics surface")
        self.assertIn("FileAccess.Read, FileShare.ReadWrite", text,
                      "and reading it back must survive a writer that has not been disposed")
        self.assertNotIn("File.ReadLines(", text,
                         "which opens with FileShare.Read and so conflicts with a live writer handle")

    def test_the_window_holds_no_policy_of_its_own(self):
        code = (SHELL / "MainWindow.xaml.cs").read_text(encoding="utf-8")
        for banned in ("ExecutionStateMachine(", "MoveTo(", "FirmwareArtifactProbe.Describe("):
            self.assertNotIn(banned, code,
                             f"the window must not compute lifecycle or firmware state ({banned}); ask the view model")

    def test_only_one_service_owner_per_contract(self):
        composition = (SHELL / "App.xaml.cs").read_text(encoding="utf-8")
        registrations = re.findall(r"Services\.Register<([^>]+)>", composition)
        self.assertEqual(len(registrations), len(set(registrations)),
                         f"a contract is registered twice in the composition root: {registrations}")
        # The contract names, and the namespace each one is imported from. This used to search for the fully
        # qualified `Pc5.Core.Execution.IExecutionEngine` inside the registration, which stopped being the file's
        # shape the day the composition needed the type for more than that one line; what the rule is about is
        # that the engine registered here is PC5.Core's contract and not a same-named local one, and the import
        # plus the registration together say exactly that.
        for contract, namespace in (("IExecutionEngine", "Pc5.Core.Execution"),
                                    ("IHostCapabilityProbe", "Pc5.Core.Diagnostics")):
            self.assertIn(f"using {namespace};", composition,
                          f"{composition} does not import {namespace}, so `{contract}` here is not PC5.Core's")
            self.assertIn(f"Services.Register<{contract}>(", composition,
                          f"{contract} is never registered, so Resolve would refuse at runtime")
            self.assertEqual(1, composition.count(f"Services.Register<{contract}>("),
                             f"{contract} is registered more than once by the composition root")


def APP_WINDOWS_EVIDENCE():
    """The hosted Windows record, if this tree has one.

    A claim ban that stops at `app/` has a hole exactly where the temptation is: the one document
    that could say "it works on Windows" because a runner said "it *built* on Windows". The CI job's
    own title is `PC5.exe builds and packages on Windows`; it publishes a self-contained direct-launch
    folder, but does not create an MSIX, package identity, or signed installer.
    """
    d = REPO / "docs/evidence/2026-11-28-app-windows-build"
    return [f for f in sorted(d.iterdir()) if f.is_file()] if d.is_dir() else []


class ClaimTests(unittest.TestCase):
    def test_nothing_in_the_app_tree_claims_a_playstation_capability(self):
        for path in list(sources(APP)) + APP_WINDOWS_EVIDENCE():
            lines = list(code_lines(path.read_text(encoding="utf-8")))
            for claim in FORBIDDEN_CLAIMS:
                offenders = [line for line in lines if claim.lower() in line.lower()]
                self.assertFalse(offenders,
                                 f"{path.relative_to(REPO)} asserts {claim!r} outside the evidence ladder: "
                                 + " | ".join(offenders[:2]))

    def test_the_windows_record_agrees_with_itself_and_does_not_overclaim(self):
        # The record is derived from annotations, so its discipline has to be checkable: a JSON twin
        # that contradicts the prose, or a `verified` row whose source is "no run", is how a hosted
        # green tick quietly turns into a capability claim.
        files = APP_WINDOWS_EVIDENCE()
        if not files:
            self.skipTest("no hosted Windows record in this tree")
        readme = next((f for f in files if f.name == "README.md"), None)
        record = next((f for f in files if f.name == "record.json"), None)
        self.assertIsNotNone(readme, "the record needs its prose half: what it does not prove")
        self.assertIsNotNone(record, "the record needs its machine half")
        data = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(data["level"], "application-builds (E1)",
                         "the ceiling in the record must be the ceiling the tool printed, not a higher one")
        self.assertEqual(data["outcome"], "partial",
                         "a milestone that has never launched its window cannot record `passed`")
        self.assertTrue(data["blockers"], "an unmet milestone names what is missing; that is ADR-033")
        self.assertTrue(data["not_proven"], "and says what the run cannot speak to")
        for row in data["requirements"]:
            if row["state"] == "verified":
                self.assertNotIn("no run", row["source"],
                                 f"{row['requirement']!r} is recorded as verified by nothing")
                self.assertTrue(row["check"].strip(), f"{row['requirement']!r} has no check text")
        for path in files:
            text = path.read_text(encoding="utf-8")
            for claim in FORBIDDEN_CLAIMS:
                self.assertNotIn(claim, text, f"{path.name} asserts {claim!r}")
        # the two halves must not disagree about the numbers a reader will quote
        readme_text = readme.read_text(encoding="utf-8")
        for fact in (str(data["deliverable"]["bytes"]), data["deliverable"]["sha256_prefix"],
                     str(data["commit"]), str(data["runs"][1]["id"])):
            self.assertIn(fact, readme_text,
                          f"README.md does not carry {fact}, which record.json asserts")

    def test_the_shipped_backend_is_named_for_what_it_is(self):
        backend = (CORE / "Execution" / "Pc5TestBackend.cs").read_text(encoding="utf-8")
        self.assertIn("not PS5", backend, "the test backend's display name must say what it is not")
        self.assertIn("EvidenceLevel.GenericGuest", backend)
        self.assertIn("MaximumEvidenceLevel => EvidenceLevel.GenericGuest", backend,
                      "the backend must declare its own ceiling")
        # EXP-BF's addition, kept beside the two lines above rather than in place of them: the ceiling
        # is what M24 pins, and the earned level is what a claim sentence is built from.
        self.assertIn("var level = EvidenceLevel.ApplicationBuilds;", backend,
                      "a running workload must not report the guest level it is merely capped at")
        self.assertIn("not a guest, so the level stays", backend,
                      "and the status detail has to say which of the two it is")

    def test_the_build_states_its_evidence_ceiling(self):
        build_info = (CORE / "Versioning" / "BuildInfo.cs").read_text(encoding="utf-8")
        self.assertIn("BuildEvidenceCeiling = EvidenceLevel.ApplicationBuilds", build_info)
        self.assertIn("has not been demonstrated", build_info)
        self.assertIn("TruthStatement", build_info)

    def test_the_lifecycle_can_record_every_blocked_and_unsupported_outcome(self):
        table = (CORE / "Lifecycle" / "ExecutionStateMachine.cs").read_text(encoding="utf-8")
        for state in ("Unsupported", "Blocked", "Failed", "Stopped"):
            self.assertIn(f"ExecutionState.{state}", table)
        # A refused edge must be an exception, not a silent acceptance.
        self.assertIn("refused lifecycle transition", table)


class DimensionTests(unittest.TestCase):
    def test_the_app_dimension_cannot_write_to_the_repository(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("contents: read", text)
        self.assertNotIn("contents: write", text, "the app job reports; the evidence commit belongs to progress.yml")
        self.assertNotIn("git push", text, "no workflow other than progress.yml may push to main")

    def test_the_app_dimension_files_its_record_from_a_result_file_only(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("tools/app_evidence.py", text)
        self.assertIn('if: always()', text, "an absent result file must surface as not_run, not as a missing record")
        self.assertIn("trx;LogFileName=", text)

    def test_every_job_states_a_timeout_and_an_operating_system(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertGreaterEqual(text.count("timeout-minutes:"), 2)
        self.assertIn("runs-on: windows-latest", text)
        self.assertIn("runs-on: ubuntu-latest", text)

    def test_the_milestones_the_dimension_cites_exist_in_the_graph(self):
        import json
        graph = json.loads((REPO / "docs" / "architecture" / "roadmap.json").read_text(encoding="utf-8"))
        known = {m["id"] for m in graph["milestones"]}
        text = WORKFLOW.read_text(encoding="utf-8")
        for milestone in sorted(set(re.findall(r"--milestone (M[0-9]+[a-z]?)", text))):
            self.assertIn(milestone, known,
                          f"windows-app.yml cites {milestone}, which the roadmap does not define")

    def test_the_validation_procedure_the_workflow_points_at_exists(self):
        reference = re.search(r"docs/engineering/(\w+\.md)", WORKFLOW.read_text(encoding="utf-8"))
        self.assertIsNotNone(reference, "the workflow must name the procedure for what it cannot prove")
        self.assertTrue((REPO / "docs" / "engineering" / reference.group(1)).is_file(),
                        f"docs/engineering/{reference.group(1)} is cited but missing")

    def test_the_windows_workflow_publishes_a_provenanced_direct_launch_bundle(self):
        project = (SHELL / "PC5.App.csproj").read_text(encoding="utf-8")
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("<SelfContained>true</SelfContained>", project,
                      "the direct-launch output must carry the .NET runtime, not depend on a machine install")
        for required in (
            "- name: Publish the self-contained direct-launch Windows test build",
            "'/t:Publish'",
            "'/p:SelfContained=true'",
            "- name: Confirm the deliverable is named PC5.exe and hash what was produced",
            "build/pc5-windows-test-build",
            "README.txt",
            "provenance.json",
            "SHA256SUMS.txt",
            "sourceCommitSha = $env:GITHUB_SHA",
            "workflowRunId = $env:GITHUB_RUN_ID",
            "workflowRunAttempt = $env:GITHUB_RUN_ATTEMPT",
            "visualStudioMsbuildVersion = $msbuildVersion",
            "- name: Upload the direct-launch Windows test build",
            "name: pc5-windows-test-build",
            "retention-days: 90",
        ):
            self.assertIn(required, workflow,
                          f"the Windows artifact is missing the required delivery/provenance part {required!r}")

    def test_the_manual_windows_procedure_matches_the_unpacked_app_and_its_claim_ceiling(self):
        """Human validation must launch the artifact M23 actually builds and expect the claim it actually makes."""
        project = (SHELL / "PC5.App.csproj").read_text(encoding="utf-8")
        guide = (REPO / "docs" / "engineering" / "WINDOWS_VALIDATION.md").read_text(encoding="utf-8")
        readme = (REPO / "app" / "README.md").read_text(encoding="utf-8")
        ledger = (REPO / "docs" / "TEST_RESULTS.md").read_text(encoding="utf-8")
        guide_flat = " ".join(guide.split())
        followup_start = ledger.index("### 145.14 Exact-tip API audit")
        followup = ledger[followup_start:]

        self.assertIn("<WindowsPackageType>None</WindowsPackageType>", project)
        self.assertIn("<WindowsAppSDKSelfContained>true</WindowsAppSDKSelfContained>", project)
        self.assertNotIn("Add-AppxPackage", guide,
                         "M23 produces an unpackaged executable without AppxManifest.xml; launch PC5.exe directly")
        self.assertIn("Start-Process -FilePath $exePath", guide)
        self.assertIn("WindowsPackageType=None", guide)
        self.assertIn("Microsoft.Component.MSBuild", guide)
        self.assertIn("Invoke-Checked -FilePath $msbuild", guide)
        self.assertNotIn("'build', 'src/PC5.App/PC5.App.csproj'", guide,
                         "the documented Windows app build must use the workflow's PRI-capable Visual Studio MSBuild")
        self.assertIn("settings.json.bad", guide,
                      "the human procedure must cover M23's corrupt-settings quarantine criterion")
        self.assertIn("the PC5 application exists; no guest has been started", guide)
        self.assertIn("would be an overclaim", guide,
                      "the test-backend must never be instructed to claim a generic guest")
        self.assertNotIn("future-dated", guide,
                         "the guide must describe chronology relative to the prior audit entry, not the present")
        self.assertIn("timestamps postdate the audit entry", guide)
        self.assertIn("The earlier live snapshot recorded PR #55 merged", guide_flat)
        self.assertIn("no historical artifact was inspected", followup)
        self.assertNotIn("future-dated", followup,
                         "the follow-up must not call 2026-12-08/09 future relative to the 2026-11-16 audit date")
        self.assertIn("postdate the audit entry", followup)
        self.assertIn("unverified prior-audit metadata", followup)
        for evidence in ("Start-Transcript", "Get-ComputerInfo", "winver", "Get-FileHash",
                         "WaitForExit(35000)", "ExitCode", "screen recording", "no fixed byte-size baseline",
                         "Non-developer route", "not required to extract or launch `pc5-windows-test-build`",
                         "no SDK or Git required", "pc5-windows-test-build", "provenance.json",
                         "SHA256SUMS.txt", "Extract All…", "full commit SHA", "workflowRunId",
                         "workflowRunAttempt",
                         "postdate the audit entry", "unverified prior-audit metadata",
                         "Get-FileHash -LiteralPath $exe.FullName -Algorithm SHA256",
                         "no page/tab navigation surface", "settings.json.bad.1",
                         "corrupt-settings launch is expected to fail", "separate subsequent launch",
                         "do not call the first launch recovered"):
            self.assertIn(evidence, guide,
                          f"the interactive procedure is missing required evidence or a correct failure boundary: {evidence}")
        self.assertIn("unpackaged and", readme)
        self.assertNotIn("x64, MSIX", readme,
                         "the README must not move M29 packaging into M23")


class WindowsAcceptanceHarnessTests(unittest.TestCase):
    """The packaged Windows harness verifies its inputs and records evidence without claiming acceptance."""

    HARNESS = REPO / "tools" / "windows" / "PC5-Windows-Acceptance.ps1"

    def test_bundle_verification_is_read_only_until_the_full_manifest_passes(self):
        script = self.HARNESS.read_text(encoding="utf-8")
        verifier_start = script.index("function Read-AndVerifyArtifact")
        verifier_end = script.index("function Write-NewJsonFile", verifier_start)
        verifier = script[verifier_start:verifier_end]

        for required in (
            "provenance.json", "SHA256SUMS.txt", "PC5.exe", "PC5-Windows-Acceptance.ps1",
            "sourceCommitSha", "workflowRunId", "workflowRunAttempt",
            "ExpectedRunId", "ExpectedRunAttempt", "Artifact workflow run id mismatch",
            "Artifact workflow run attempt mismatch",
            "Get-SafeArtifactFiles", "Duplicate path in SHA256SUMS.txt",
            "Unlisted file is present in the artifact", "actualRuntimePaths.Count -ne $manifestPaths.Count",
            "PC5.exe hash differs from its SHA256SUMS.txt entry",
            "The acceptance harness hash differs from its SHA256SUMS.txt entry",
        ):
            self.assertIn(required, verifier,
                          f"the artifact verifier is missing an integrity or provenance check: {required}")

        backslash = chr(92)
        self.assertIn("$RelativePath.Contains('" + backslash + "')", script,
                      "manifest paths must reject a literal Windows separator, not just a doubled slash")
        self.assertIn(".Replace('" + backslash + "', '/')", script,
                      "filesystem-relative paths must normalize one Windows separator to the manifest format")
        self.assertIn("ReparsePoint", script,
                      "all files and directories must reject reparse points before the manifest follows them")
        verify_call = script.index("$artifact = Read-AndVerifyArtifact")
        verify_only = script.index("if ($VerifyOnly)", verify_call)
        windows_gate = script.index("if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem)", verify_only)
        evidence_creation = script.index("New-Item -ItemType Directory -Path $evidenceDirectory", windows_gate)
        self.assertLess(verify_call, verify_only)
        self.assertLess(verify_only, windows_gate)
        self.assertLess(windows_gate, evidence_creation,
                        "verification-only mode and the platform gate must precede evidence creation or launch")
        self.assertIn("if ($VerifyOnly) {\n    [pscustomobject]$verification | ConvertTo-Json -Depth 6\n    return", script)

    def test_windows_regression_suite_exercises_the_packaged_harness_and_runs_in_ci(self):
        test_script = REPO / "tests" / "windows" / "Test-PC5-Windows-Acceptance.ps1"
        self.assertTrue(test_script.is_file(), "functional PowerShell regression tests must be checked in")
        script = test_script.read_text(encoding="utf-8")
        for case in (
            "valid bundle passes read-only verification",
            "wrong source SHA is rejected",
            "wrong workflow run ID is rejected",
            "wrong workflow attempt is rejected",
            "array-wrapped provenance object is rejected",
            "fractional numeric attempt is rejected",
            "numeric run ID is rejected",
            "fractional executable size is rejected",
            "parent traversal in manifest is rejected",
            "alternate data stream path is rejected",
            "reserved Windows device path is rejected",
            "case-insensitive duplicate manifest path is rejected",
            "unlisted runtime file is rejected",
            "oversized README metadata is rejected",
            "oversized checksum manifest is rejected",
            "modified executable is rejected",
            "nested junction is rejected before manifest file access",
            "root junction is rejected",
            "VerifyOnly preserved caller environment and bundle file set",
        ):
            self.assertIn(case, script, f"Windows PowerShell regression suite is missing: {case}")
        self.assertIn("synthetic bytes only; never executed", script,
                      "verification fixtures must never launch their synthetic PC5.exe")
        self.assertIn("::error title=Windows acceptance regression::", script,
                      "a failed functional case must be visible in the check annotations, not only the unreachable log")
        self.assertIn("function Get-TestRelativePath", script)
        self.assertNotIn("]::GetRelativePath", script,
                         "Windows PowerShell 5.1 runs on .NET Framework, which lacks Path.GetRelativePath")
        digest_start = script.index("function Get-TestManifestDigest")
        digest_end = script.index("function Write-TestManifest", digest_start)
        digest_helper = script[digest_start:digest_end]
        for required in ("$RelativePath.Contains(':')", "$segment -in @('.', '..')",
                         "GetInvalidFileNameChars", "if ($unsafe)", "return ('0' * 64)",
                         "$path.StartsWith($rootPrefix"):
            self.assertIn(required, digest_helper,
                          f"unsafe synthetic manifest paths must not escape the fixture writer: {required}")
        writer_end = script.index("function New-TestBundle", digest_end)
        manifest_writer = script[script.index("function Write-TestManifest", digest_end):writer_end]
        self.assertIn("Get-TestManifestDigest -Bundle $Bundle -RelativePath $relativePath", manifest_writer)
        self.assertNotIn("Get-FileHash", manifest_writer,
                         "the writer must route unsafe fixture paths through the non-reading dummy-digest path")

        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(2, workflow.count("      - 'tests/windows/Test-PC5-Windows-Acceptance.ps1'"),
                         "changes to the functional Windows regression suite must trigger push and PR runs")
        step = workflow.index("- name: Run Windows acceptance harness regression tests")
        parse_step = workflow.index("- name: Parse and verify the packaged Windows acceptance harness")
        upload_step = workflow.index("- name: Upload the direct-launch Windows test build")
        self.assertLess(parse_step, step)
        self.assertLess(step, upload_step,
                        "functional PowerShell regressions must pass before the exact bundle is uploaded")
        regression_step = workflow[step:upload_step]
        self.assertIn("[System.Management.Automation.Language.Parser]::ParseFile($testScript", regression_step,
                      "the regression suite itself must pass the Windows PowerShell parser before execution")
        self.assertIn("Windows acceptance regression script parse failure", regression_step)
        self.assertIn("build/pc5-windows-test-build/PC5-Windows-Acceptance.ps1", regression_step,
                      "regressions must execute the same staged harness that the artifact contains")

    def test_artifact_verifier_bounds_and_orders_untrusted_file_access(self):
        script = self.HARNESS.read_text(encoding="utf-8")
        verifier_start = script.index("function Read-AndVerifyArtifact")
        verifier_end = script.index("function Assert-ArtifactStillVerified", verifier_start)
        verifier = script[verifier_start:verifier_end]

        scan = verifier.index("$artifactFiles = @(Get-SafeArtifactFiles -Root $Root)")
        first_content_read = verifier.index("[System.IO.File]::ReadAllText($provenancePath", scan)
        self.assertLess(scan, first_content_read,
                        "the full reparse-point walk must finish before any manifest-named content is read")
        for required in (
            "MaximumArtifactEntries", "MaximumArtifactFiles", "MaximumArtifactBytes",
            "MaximumManifestBytes", "MaximumMetadataBytes", "MaximumManifestPathCharacters",
            "SHA256SUMS.txt must be plain ASCII", "workflowName",
            r"provenanceText -notmatch '^\s*\{'",
            "Case-insensitive duplicate file path is present in the artifact",
            "if (-not $actualRuntimePaths.Add($relativePath))",
            "[System.StringComparer]::Ordinal)",
            "workflowRunAttempt must be a positive decimal JSON string",
            "workflowRunId must be a positive decimal JSON string",
            "positive integer size", "reserved Windows device path",
            "'System.Int32'", "'System.Int64'",
        ):
            if required == "reserved Windows device path":
                self.assertIn(r"COM[1-9\u00B9\u00B2\u00B3]", script)
            else:
                self.assertIn(required, script,
                              f"the verifier is missing a strict schema/resource/path guard: {required}")
        recheck = script.index("function Assert-ArtifactStillVerified")
        gui_start = script.index("function Invoke-GuiObservation")
        corrupt_start = script.index("function Invoke-CorruptSettingsCheck")
        self.assertLess(recheck, gui_start)
        self.assertLess(recheck, corrupt_start)
        self.assertIn("$Artifact = Assert-ArtifactStillVerified -Artifact $Artifact", script[gui_start:corrupt_start])
        self.assertIn("$Artifact = Assert-ArtifactStillVerified -Artifact $Artifact", script[corrupt_start:])

    def test_gui_path_is_interactive_bounded_and_preserves_caller_state(self):
        script = self.HARNESS.read_text(encoding="utf-8")
        start = script.index("function Invoke-GuiObservation")
        end = script.index("function Invoke-CorruptSettingsCheck", start)
        gui = script[start:end]

        self.assertIn("Start-Process -FilePath $Artifact.ExecutablePath", gui)
        self.assertNotIn("-ArgumentList", gui,
                         "visible acceptance must not accidentally launch PC5 through its headless diagnostics path")
        self.assertIn("Read-Outcome", gui, "screen and control observations must remain human-reported")
        self.assertIn("WaitForExit(35000)", gui,
                      "the close observation must cover the documented bounded guest-stop interval")
        self.assertIn("processStartAttemptUtc = $startAttemptUtc", gui)
        self.assertIn("processStartUtc = $processStartUtc", gui)
        self.assertIn("finally {\n    [Environment]::SetEnvironmentVariable('PC5_HOME', $originalPc5Home, 'Process')", script)
        self.assertNotRegex(script, r"\b(?:Stop-Process|taskkill)\b|\.Kill\s*\(",
                            "the harness must retain a lingering process as evidence, never force-terminate it")
        self.assertIn("m23Disposition = 'not accepted by this harness", script)
        self.assertIn("genuineSonyPs5OperatingSystemExecution = 'not demonstrated'", script)

    def test_corrupt_settings_control_checks_bytes_exit_code_and_log(self):
        script = self.HARNESS.read_text(encoding="utf-8")
        start = script.index("function Invoke-CorruptSettingsCheck")
        end = script.index("$artifactRoot = Get-ArtifactRoot", start)
        check = script[start:end]

        for required in (
            "'{ invalid JSON'", "settings.json.bad", "settings.json.bad.1",
            "collisionSentinelSha256Before", "collisionSentinelSha256After",
            "processStartAttemptUtc = $startAttemptUtc", "processStartUtc = $processStartUtc",
            "WaitForExit(60000)", "-and $exitCode -eq 3",
            "[string]::Equals($inputHash, [string]$quarantineHash",
            "collisionSentinelPreserved", "logContainsConfigurationQuarantine",
            "logContainsHeadlessInitializationFailure",
            "measured-pass-for-this-disposable-Windows-home",
        ):
            self.assertIn(required, check,
                          f"the corrupt-settings control does not record/check {required!r}")
        self.assertIn("if ($corruptCheck.verdict -eq 'measured-pass-for-this-disposable-Windows-home')", script)
        self.assertIn("Purpose 'after-quarantine'", script)
        self.assertNotIn("Remove-Item", script, "quarantine test homes and collision evidence must not be deleted")

    def test_workflow_packages_checks_and_parses_the_same_harness_before_upload(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(2, workflow.count("      - 'tools/windows/PC5-Windows-Acceptance.ps1'"),
                         "both push and pull-request path filters must run the Windows workflow for harness edits")
        for required in (
            "$harnessSource = Join-Path $env:GITHUB_WORKSPACE 'tools/windows/PC5-Windows-Acceptance.ps1'",
            "Copy-Item -LiteralPath $harnessSource -Destination (Join-Path $bundle 'PC5-Windows-Acceptance.ps1')",
            "SHA256SUMS.txt does not include the Windows acceptance harness",
            "workflowRunAttempt = $env:GITHUB_RUN_ATTEMPT",
            "Safe acceptance (built-in Windows PowerShell",
            "Compare sourceCommitSha, workflowRunId and workflowRunAttempt in provenance.json with the selected Windows Actions run.",
            "Compare the harness hash with SHA256SUMS.txt, then run it with those exact run values:",
            "if (-not `$line) { throw 'No acceptance-harness checksum in SHA256SUMS.txt' }",
            "`$expectedCommit = Read-Host 'Paste full sourceCommitSha from selected Actions run'",
            "`$expectedRunId = Read-Host 'Paste workflowRunId from selected Actions run'",
            "`$expectedRunAttempt = [int](Read-Host 'Paste workflowRunAttempt from selected Actions run')",
            "-ExpectedCommit `$expectedCommit -ExpectedRunId `$expectedRunId -ExpectedRunAttempt `$expectedRunAttempt",
            "- name: Parse and verify the packaged Windows acceptance harness",
            "        shell: powershell\n        run: |",
            "[System.Management.Automation.Language.Parser]::ParseFile",
            '"::error::Packaged Windows acceptance harness failed: $details"',
            "-ExpectedCommit $env:GITHUB_SHA -ExpectedRunId $env:GITHUB_RUN_ID `\n              -ExpectedRunAttempt $env:GITHUB_RUN_ATTEMPT -ArtifactDirectory $bundle -VerifyOnly",
        ):
            self.assertIn(required, workflow, f"the Windows workflow is missing: {required}")
        parse_step = workflow.index("- name: Parse and verify the packaged Windows acceptance harness")
        upload_step = workflow.index("- name: Upload the direct-launch Windows test build")
        self.assertLess(parse_step, upload_step,
                        "the packaged copy must pass the real PowerShell parser and verifier before upload")

    def test_runbook_keeps_integrity_and_policy_checks_ahead_of_launch(self):
        guide = (REPO / "docs" / "engineering" / "WINDOWS_VALIDATION.md").read_text(encoding="utf-8")
        self.assertIn("PC5-Windows-Acceptance.ps1", guide)
        self.assertIn("Read-Host 'Paste full sourceCommitSha from selected Actions run'", guide)
        self.assertIn("Read-Host 'Paste workflowRunId from selected Actions run'", guide)
        self.assertIn("Read-Host 'Paste workflowRunAttempt from selected Actions run'", guide)
        self.assertIn("-ExpectedCommit $expectedCommit `", guide)
        self.assertIn("-ExpectedRunId $expectedRunId -ExpectedRunAttempt $expectedRunAttempt", guide)
        self.assertIn("The harness reports `m23Disposition = not accepted` on every run", guide)
        self.assertIn("Do not use `Bypass`", guide)
        self.assertIn("do not uninstall it", guide,
                      "an existing runtime is recorded, not removed to simulate a clean host")
        self.assertIn("fresh disposable Windows 11 VM", guide)


class RecordingTests(unittest.TestCase):
    def test_the_evidence_tool_runs_on_this_host(self):
        """The recorder is Python, so unlike the C# it describes it can be executed here."""
        result = subprocess.run(
            ["python3", str(REPO / "tools" / "app_evidence.py"), "--out", "-", "--subsystem", "app"],
            capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('"status": "not_run"', result.stdout)
        self.assertIn("no --trx was given", result.stdout)


LAUNCH_RECORD_DIR = REPO / "docs/evidence/2026-11-29-app-launch"


class LaunchRecordTests(unittest.TestCase):
    """A record written *before* the run it describes has exactly one duty: claim nothing.

    This is the inverse of the overclaiming the other claim bans defend against. The temptation with a
    mechanism record is to write it in the past tense — "the launch step proves PC5 initializes" — and
    then the next reader inherits a result that never happened, which is how `M23`'s window line survived
    nine green Windows jobs while nothing ever opened a window. So these tests read both halves and fail
    if either one states a measurement, disagrees with the other, or leaves the run out of `runs`.
    """

    def files(self):
        if not LAUNCH_RECORD_DIR.is_dir():
            self.skipTest("no launch record in this tree")
        return sorted(f for f in LAUNCH_RECORD_DIR.iterdir() if f.is_file())

    def test_the_record_claims_no_hosted_measurement(self):
        files = self.files()
        names = {f.name for f in files}
        self.assertEqual({"README.md", "record.json"}, names,
                         "a mechanism record carries exactly its prose and its JSON twin")
        data = json.loads((LAUNCH_RECORD_DIR / "record.json").read_text(encoding="utf-8"))
        self.assertEqual("application-builds (E1)", data["level"],
                         "the ladder is fixed by docs/PRODUCT_VISION.md section 5, where E2 is *a generic guest "
                         "boots*; a verified headless launch earns a sentence, never a rung, and this assertion "
                         "exists because a filing this session tried to coin `launch-observed (E2)`")
        self.assertNotIn("launch-observed", json.dumps(data),
                         "no rung of the ceiling ladder may be coined from a CI step, in prose as well as in the "
                         "`level` field")
        self.assertIn("pc5.selfcheck.result ok", json.dumps(data),
                      "the launch is called verified on one artefact only: PC5's own verdict line, which has to be "
                      "quoted here for the word `verified` to be printed at all")
        self.assertIn("ceiling_refused", data,
                      "a record that moves its outcome and not its ceiling has to say, in a field, that the ceiling "
                      "did not move and who said so — the application, via `build ceiling ApplicationBuilds`")
        refused = json.dumps(data["ceiling_refused"])
        for needle in ("PRODUCT_VISION", "generic guest", "ApplicationBuilds"):
            self.assertIn(needle, refused, f"`ceiling_refused` does not carry {needle}")
        self.assertTrue(any(stage["verdict"] == "unknown" and "window" in stage["stage"]
                            for stage in data["startup_sequence"]["stages"]),
                        "a verified launch must not launder the window claim: a window stage still has to sit at `unknown`, whatever its ceiling is called")
        # A run may be named only to record what it ended on. Three versions of this rule have now been needed, and
        # each was forced by the record growing rather than by convenience. (1) Written as a scan for failure words,
        # because the temptation this file exists to resist is filing a red as though it proved something. (2)
        # Widened when `46564476489` made the launch job green: an entry quoting `pc5.guestboot.result ok` had to be
        # fileable, or the record would edit history by omitting its best result — and the green half was held to
        # *more*, not less, because "green" without the marker the application writes is a mood. (3) Restated here,
        # because `46566597583` and `46566603721` are `build`-family runs filed to make a same-commit pairing with the
        # green guest job, and their honest conclusions are `success` and `cancelled`: a rule that admits only a
        # failure word or a launch pass line cannot hold a build run at all, which would push a reader toward leaving
        # the cancelled one out — precisely the entry a review needs. So the requirement is now "name the conclusion
        # the platform issued", and the strictness is unchanged where it bites: any entry that quotes the launch
        # diagnostic has to carry the exit code the step measured and the job it came from. The `level` pin above is
        # untouched, so a filed green still cannot lift a ceiling — and `46207792409` stays in this file because it
        # was red at the build step, the kind of entry a project is tempted to omit in either direction.
        for run in data["runs"]:
            self.assertIn("outcome", run, f"run {run.get('id')} is listed without a verdict")
            text = run["outcome"].lower()
            self.assertRegex(text,
                             r"fail|red|block|cancel|skip|action_required|timed out|success|in_progress|queued|"
                             r"pc5\.(?:guestboot|selfcheck)\.result ok",
                             f"run {run.get('id')} is cited without naming the conclusion it is reporting: the "
                             "platform's word for how it ended, or the application's own verdict line")
            # (4) A fourth word, forced by a filing this cycle attempted: two runs were cited while still running,
            # and `in_progress`/`queued` are the platform's own status words. They are admitted only in a sentence
            # that says the row is unfinished — see
            # `test_an_unfinished_run_may_be_filed_only_saying_that_it_is_unfinished`, which is the half that keeps
            # this widening from becoming a way to cite a run for nothing.
            if "pc5.guestboot" in run["outcome"] and not re.search(r"fail|red|block|cancel", text):
                self.assertRegex(run["outcome"], r"exit=0",
                                 f"run {run.get('id')} quotes the launch diagnostic without the exit code the step "
                                 "measured for it, which is an unattributed success and not a measurement")
                self.assertIn("job", run, "and a green has to name the job whose annotation it quotes")
        if not data["runs"]:
            self.assertEqual("pending", data["outcome"])
        # `verified headlessly` is the only word the evidence supports: the application launched, composed and
        # reported on a runner with no desktop. It is not `launched and initialized`, which this file forbids,
        # because the window half of that phrase is still a person's to observe.
        self.assertIn(data["outcome"], ("pending", "blocked", "verified headlessly"),
                      "the outcome says either no launch, a blocked launch, or a launch verified without a window")
        attempt = data.get("hosted_attempt", {})
        if attempt:
            self.assertIn("not established", attempt.get("no_claim", "") + attempt.get("what_the_run_did_not_say", ""),
                          "a red hosted run invites an instant cause; the record has to say which part is a guess")
        joined = json.dumps(data) + (LAUNCH_RECORD_DIR / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("launched and initialized", joined)
        for entry in data["claims_kept_apart"]:
            if "will be measured" in entry["state"]:
                self.assertNotIn("verified", json.dumps(entry),
                                 "a planned claim cannot be recorded as verified")
        for text in (f.read_text(encoding="utf-8") for f in files):
            for claim in FORBIDDEN_CLAIMS:
                self.assertNotIn(claim, text, f"the launch record asserts {claim!r}")
            for overclaim in ("launched successfully", "initialization verified on",
                              "the window appeared", "verified by a hosted launch",
                              "it runs on Windows", "proves PC5 runs"):
                self.assertNotIn(overclaim, text, f"the launch record states {overclaim!r} with no run")
        # Every hosted number has to be attributed. `152064` is the size three builds have shared, so a
        # bare copy of it in either half is read as "this run measured it" whether or not that is true.
        # Prose must name a run this record actually lists (or say the number is inherited); JSON must
        # carry the attribution in the same object as the number. A fabricated run id fails the first
        # half, and an orphan size fails the second.
        run_ids = {str(r.get("id")) for r in data["runs"]}
        commits = {r.get("at") for r in data["runs"] if r.get("at")}
        for path in files:
            text = path.read_text(encoding="utf-8")
            for n, line in enumerate(text.split("\n"), 1):
                if "152064" not in line and "152,064" not in line:
                    continue
                named = set(re.findall(r"\b\d{11}\b", line)) & run_ids
                quoted = set(re.findall(r"\b[0-9a-f]{7}\b", line)) & commits
                inherited = re.search(r"previous|prior|earlier|not this run|no run", line.lower())
                if path.suffix == ".json":
                    continue  # attribution is checked structurally below, where the object owns it
                self.assertTrue(named or quoted or inherited,
                                f"{path.name}:{n} carries a hosted size attributed to no run in this "
                                f"record and not marked as inherited: {line.strip()[:80]}")

        def walk(node, where):
            if isinstance(node, dict):
                if "bytes" in node:
                    self.assertTrue({"observed_at_run", "commit"} & set(node),
                                    f"{where} reports a byte count with no run and no commit beside it")
                    rid = str(node.get("observed_at_run", ""))
                    if rid:
                        self.assertIn(rid, run_ids,
                                      f"{where} attributes its bytes to run {rid}, which this record does not list")
                for k, v in node.items():
                    walk(v, where + "/" + k)
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    walk(v, f"{where}[{i}]")

        walk(data, "record.json")

    def test_the_two_halves_agree_about_the_numbers_they_quote(self):
        # The rule `EXP-AA` established for the Windows record, applied to this one: prose about a
        # result is held to the same standard as JSON about a result.
        files = self.files()
        if not files:
            self.skipTest("no launch record in this tree")
        data = json.loads((LAUNCH_RECORD_DIR / "record.json").read_text(encoding="utf-8"))
        readme = (LAUNCH_RECORD_DIR / "README.md").read_text(encoding="utf-8")
        self.assertIn(str(data["mechanism"]["bounded_wait_seconds"]) + " s", readme,
                      "the bound is the mechanism's sharpest edge; the halves must state it identically")
        self.assertIn(data["mechanism"]["marker_line"], readme)
        self.assertIn("`" + data["mechanism"]["argument"] + "`", readme)
        for code in data["mechanism"]["exit_codes"].values():
            self.assertIn(str(code), readme, "exit codes are a public contract; a reader needs both halves")
        self.assertEqual(sorted(data["milestones"]), ["M23", "M24"])
        for gate in data["gates_added"]:
            self.assertIn(gate["gate"].split("::")[-1], readme,
                          f"{gate['gate']} is in the JSON and not in the prose")
        # ... and a *number* in the prose is held to the same standard as the JSON it describes. README keeps
        # several chronological snapshots of the same gate, so a historical row must not be rewritten to the
        # current count. Require at least one row for each gate to match the current registry; otherwise a new
        # case can land in source and JSON while every prose count remains stale.
        rows = {}
        for gate_name, count in re.findall(r"^\| `(tests/[^`]+)`[^|]*\| (\d+) \|", readme, re.M):
            rows.setdefault(gate_name, []).append(count)
        for gate in data["gates_added"]:
            self.assertIn(gate["gate"], rows,
                          f"the gate table has no row for `{gate['gate']}`; a gate in the JSON with no row in "
                          "the prose is a gate no reader of this record will find")
            self.assertIn(str(gate["cases"]), rows[gate["gate"]],
                          f"{gate['gate']} is recorded as {gate['cases']} cases in the JSON, but its prose "
                          f"snapshots are {rows[gate['gate']]}; add a current row when the cases move, while "
                          "preserving older snapshots")
        for line in data["not_proven"]:
            subject = line.split(":")[0].replace("that ", "").split(" ")[0]
            if len(subject) > 5:
                self.assertIn(subject, readme,
                              f"the JSON disclaims {line!r}; the prose must not read as if it did not")

    def test_the_workflow_and_the_self_check_agree_on_the_marker(self):
        # Three copies of one string: the application writes it, the step reads it, the record names it.
        # Any of the three drifting apart turns a green step into a step that reads nothing.
        marker = json.loads((LAUNCH_RECORD_DIR / "record.json").read_text(encoding="utf-8"))["mechanism"]["marker_line"]
        self.assertEqual("pc5.selfcheck.result ok", marker)
        code = (SHELL / "Diagnostics" / "StartupSelfCheck.cs").read_text(encoding="utf-8")
        # `--diagnostics` is an argument a *person* can also type, and the step must pass exactly the
        # argument the application recognises; two spellings is a silent `Requested() == false`.
        self.assertIn(f'Argument = "{json.loads((LAUNCH_RECORD_DIR / "record.json").read_text(encoding="utf-8"))["mechanism"]["argument"]}"', code,
                      "the record names an argument the application does not accept")
        self.assertIn('ResultMarker = "pc5.selfcheck.result"', code,
                      "the writer's marker must be the reader's marker")
        self.assertIn('PassedSuffix = " ok"', code, "and the pass verdict is a constant too")
        self.assertIn("PassedLine = ResultMarker + PassedSuffix", code,
                      "composed, so a change to either half cannot desynchronise the two")
        self.assertIn('? $"{ResultMarker}{PassedSuffix}"', code,
                      "the pass line must be composed from the constants, not retyped: a literal typed "
                      "twice is how a reader ends up grepping for a token nobody writes")
        self.assertIn(': $"{ResultMarker}{FailedPrefix}', code,
                      "and so must the failure line, or the two halves of the verdict drift apart")
        self.assertIn("-Pattern " + chr(39) + marker.split(" ")[0] + chr(39) + " -SimpleMatch",
                      (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8"),
                      "the step greps the same token PC5 writes")
        self.assertIn(
            "$initialized = ($marker -like " + chr(39) + "*" + marker + "*" + chr(39) + ") -and (-not $timedOut)",
            (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8"),
            "the step's conjunctive glob must be exactly the record's marker and pass suffix: a glob "
            "built from a different token matches a different line, and both files agree on nothing")
        self.assertIn("crashed", code, "a self-check that throws says so, and its exit code is 3, not 0")

    def test_no_run_is_filed_twice(self):
        """The record is append-only, scripted, and therefore able to file one run twice without noticing.

        Attempt 25 was filed by a scratch script that guarded with `"46566603721" not in text` — the right reflex,
        written in the moment and deleted with the script. A duplicated id is not a cosmetic fault here: the closing
        line's tallies are what a reviewer uses to say which heads were seen, and a run counted twice makes that
        sentence read as broader coverage than exists. So the invariant lives in this file now, with the two fields
        the verdict rule needs to read an entry: every `id` unique, every entry carrying `at` and `outcome`, and
        `kind` drawn from the three values the tallies know — because a fourth `kind` would fall out of all three and
        a total would silently stop adding up.
        """
        data = json.loads((LAUNCH_RECORD_DIR / "record.json").read_text(encoding="utf-8"))
        runs = data["runs"]
        ids = [run["id"] for run in runs]
        self.assertEqual(len(ids), len(set(ids)),
                         "one run is filed under two entries; the counts in the closing line would then describe "
                         "fewer heads than they claim")
        self.assertTrue(all(isinstance(i, int) for i in ids), "a run id is the numeric run id from the platform")
        for run in runs:
            self.assertIn("at", run, f"run {run.get('id')} is filed without the SHA it ran on")
            self.assertIn(len(run["at"]), (7, 9, 40), f"run {run['id']}'s `at` is not a short or full SHA")
            self.assertIn("outcome", run, f"run {run['id']} is filed without a verdict to read")
            self.assertIn(run["kind"], ("pull_request", "push", "workflow_dispatch"),
                          f"run {run['id']} carries a kind no tally counts")


class Iso9660ElToritoGateTests(unittest.TestCase):
    """The read-only ISO 9660 / El Torito walk, gated where the rest of PC5's cross-platform contracts are
    gated. The xUnit file decides whether the parser computes the right answer, and only a host with a .NET 8
    SDK can run it - so what these cases hold is the four properties that a fixture inside the same assembly
    cannot: that no status ships untested, that the walk cannot write or balloon, that the intake refusal
    outranks structure, and that the sentence it prints keeps its negations attached. Two of the rules were
    written against mistakes a Python twin of the walk caught while the parser was being designed (a padding
    test that refused valid images, and a terminator probe that read past a hole), which is the argument for
    gating the shape here rather than trusting that the next hosted run will notice."""

    REPO = Path(__file__).resolve().parents[1]
    PARSER = REPO / "app" / "src" / "PC5.Core" / "Storage" / "Iso9660ElTorito.cs"
    CASES = REPO / "app" / "tests" / "PC5.Core.Tests" / "Iso9660ElToritoTests.cs"

    @classmethod
    def setUpClass(cls):
        for path in (cls.PARSER, cls.CASES):
            if not path.exists():
                raise unittest.SkipTest(f"{path.relative_to(cls.REPO)} is not in the checkout")
        cls.parser = cls.PARSER.read_text(encoding="utf-8")
        cls.cases = cls.CASES.read_text(encoding="utf-8")

    def test_every_status_the_walk_can_report_is_reached_by_a_fixture(self):
        """The same rule that caught `emulator_executed` having no boundary test for nine campaigns, applied
        before the fact: the enum's members are compared with the names the xUnit file asserts, so an
        eleventh or sixteenth status cannot ship as prose."""
        body = self.parser[self.parser.index("public enum BootStructureStatus"):]
        body = body[: body.index("\n}") + 2]
        declared = set(re.findall(r"^(?:\s{4})(\w+),$", body, re.M))
        self.assertTrue(declared, "the enum has no members to check")
        untested = sorted(s for s in declared if f"BootStructureStatus.{s}" not in self.cases)
        self.assertEqual([], untested, "statuses no fixture reaches: " + ", ".join(untested))

    def test_the_walk_reads_a_sector_at_a_time_and_never_the_whole_image(self):
        """Bounded by construction, because the milestone exists to inspect images that may be 1.4 GB: a
        reader that streamed the file into a buffer would be a denial of service against the user's own disk,
        and a reader that trusted a length field for an allocation size is the same bug with a number in it."""
        # A token test, not a substring test: `FileAccess.Read` is a prefix of `FileAccess.ReadWrite`, so an
        # assertion written as `assertIn` stayed green while the walk was silently given write access to the
        # user's own image. Every access token the file mentions has to be exactly `Read`.
        access = set(re.findall(r"FileAccess\.(\w+)", self.parser))
        self.assertEqual({"Read"}, access,
                         "the walk opens the candidate with rights it should not have: " + ", ".join(sorted(access)))
        self.assertNotIn("FileMode.OpenOrCreate", self.parser, "the walk can create a file it was asked to read")
        self.assertNotIn("FileMode.Create", self.parser, "the walk can truncate a file it was asked to read")
        for forbidden in ("ReadToEnd", "ReadToEndAsync", "CopyToAsync", "File.ReadAllBytes", "GetBytes(length"):
            self.assertNotIn(forbidden, self.parser, f"the walk can allocate or read without a bound: {forbidden}")
        allocs = re.findall(r"new byte\[([^\]]+)\]", self.parser)
        self.assertTrue(allocs, "no fixed sector buffer to check")
        for expr in allocs:
            self.assertNotIn("Length", expr, f"an allocation sized from the image: new byte[{expr}]")
        # Not `assertIn`: one surviving mention of the identifier satisfied that, so deleting the bound from a
        # single loop kept the gate green while the loop it guarded became unbounded. Each side of the comparison
        # has to carry the constant.
        caps = re.findall(r"for \([^;]*; [^;]*\bMaxStructures\b;[^)]*\)", self.parser)
        self.assertEqual(2, len(caps),
                         "the descriptor and catalog loops are not both bounded by the cap any more: found "
                         + str(len(caps)) + " bounded loop(s), expected 2")
        self.assertIn("this walk is willing to read", self.parser,
                      "the cap stopped reporting itself when it is the reason a walk ended")
        self.assertIn("long.MaxValue / sectorSize", self.parser,
                      "the offset helper stopped guarding against wrap-around, so a huge LBA becomes a "
                      "negative one and reads the wrong bytes")

    def test_the_intake_refusal_outranks_any_structural_finding(self):
        """Phase 4's whole requirement in one ordering: structure is read only from a verified intake, and a
        candidate the intake refused must not be opened to find out what was refused. Checked on the text
        because the fixture that proves it (a valid ISO named as PS5 system software) cannot distinguish an
        early refusal from a late one if a later edit moves the branch."""
        link = self.parser[self.parser.index("FromVerifiedIntake"):]
        check = link.index("intake.Verified")
        opens = link.index("Probe(path)")
        self.assertLess(check, opens, "the walk is reached before the intake verdict is consulted")
        self.assertIn("IntakeNotVerified", link[check - 60:check + 260],
                      "the refusal branch no longer carries a status of its own")
        self.assertIn("AttachIntakeDigests", link, "the before/after digest pair is no longer compared")

    def test_the_sentence_keeps_its_negations_and_gains_no_verbs(self):
        """The milestone's honesty boundary is a vocabulary problem: the temptation under a blocked `M21` is
        one affirmative verb in a status name or a report sentence. Forbidden strings are affirmative phrases,
        so the denials the report itself carries stay legal."""
        text = self.parser
        # Only affirmative phrasings are banned: the sentence's own denial legitimately says the walk does not
        # claim the image is bootable, and a gate that forbade the word would forbid the honesty too.
        for forbidden in ("verified PS5", "PS5 image", "bootloader verified", "ready to install",
                          "installation ready", "compatible with PS5", "boots on PC5", "the image boots"):
            self.assertNotIn(forbidden, text, f"the walk now asserts {forbidden!r}")
        self.assertIn("does not say", text, "the report lost the half of the sentence that limits it")
        for word in ("bootloader", "operating system"):
            self.assertLess(1, len(re.findall(r"\b" + word + r"\b", text)),
                            "the report no longer names, twice, the claims it is refusing to make: " + word)

    def test_the_reader_refuses_a_descriptor_that_contradicts_itself(self):
        """Two structural properties the format states as arithmetic and that a lenient reader would inherit
        silently: a volume space size has to agree between its little- and big-endian halves, and the
        descriptor set has to begin with the primary volume descriptor. Both are gated on the source because
        both are one comparison away from being dropped as 'not our business'."""
        self.assertIn("disagrees with itself", self.parser, "the endianness cross-check is gone")
        self.assertIn("has to come first", self.parser, "the primary-descriptor ordering rule is gone")
        self.assertIn("BigEndianAgrees: false", self.cases,
                      "no fixture refuses the self-contradicting descriptor")
        self.assertIn("PvdFirst: false", self.cases, "no fixture refuses a set that does not start with the PVD")

    def test_the_lba_products_in_the_fixture_are_multiplications_and_not_typing(self):
        """The one assertion in the xUnit file that is arithmetic rather than behaviour, and the only kind of
        mistake in it that a host can catch without a compiler.

        `LbaToOffsetIsSectorSizeMultiplicationAndNothingElse` pins four `[InlineData]` pairs, and their expected
        values are literals on purpose: an expectation computed by `lba * 2048` in the test would be the parser
        checking itself. That independence is also the risk — the hosted run at `56e6f38` was red on one test
        because a literal had been typed rather than multiplied (`4294967295 × 2048` came out as
        8796092874752 instead of 8796093020160, one digit transposed). No amount of brace balance, namespace
        qualification or control-flow porting sees that; recomputing the pair does, so the arithmetic in the
        fixture is verified here, against the sector size the parser itself publishes, on any host with Python.
        """
        body = self.cases
        start = body.index("LbaToOffsetIsSectorSizeMultiplicationAndNothingElse")
        pairs = re.findall(r"\[InlineData\((\d+)L?, *(\d+)L?\)\]", body[:start][-700:])
        self.assertEqual(4, len(pairs), "the four boundary pairs are what this case holds; anything else is a "
                                       "different test and has to be re-aimed on purpose")
        sector = int(re.search(r"public const int SectorSize = (\d+);", self.parser).group(1))
        for lba, expected in pairs:
            self.assertEqual(int(lba) * sector, int(expected),
                             f"LBA {lba} × {sector} is not {expected}: the fixture's expectation was typed, and "
                             "the multiplication is the fact under test")

    # ---------------------------------------------------------------------------------------------
    # The audit: the reader's field positions, checked against the repository's own writer instead
    # of against the fixture that sits beside the reader. Every case below was written because the
    # first version of this parser did not agree with the image `tools/mkiso.py` produces, and the
    # 39 hosted cases stayed green while it did not: the fixture had been written from the reader,
    # so a reader bug and a fixture bug cancelled out. These gates are the third source.
    # ---------------------------------------------------------------------------------------------
    def _parser_constants(self) -> dict:
        """The numeric field positions the reader publishes, as a table.

        A C# `const int` has no runtime surface on a host without a .NET SDK, so the declaration is the only
        place a host can read the number from — and unlike prose, a numeric declaration has exactly one
        meaning. What the table is *for* is the next case, which does not quote it back: it executes the
        numbers against real bytes and fails if they land on the wrong field.
        """
        return {name: int(value, 0) for name, value in
                re.findall(r"public const (?:int|byte|long|ushort) (\w+) = (0x[0-9A-Fa-f]+|\d+);", self.parser)}

    def _tools(self):
        """The writer and the repository's other, independent reader, imported the way the ISO tests import them.

        `tools/` is not a package, so this is a path insertion rather than an import; it happens inside the case
        that needs it because this gate file is imported by the suite as a whole, and a module-level dependency on
        the tools tree would make every app-structure case fail if the tools tree were ever moved.
        """
        import sys

        for entry in (str(REPO / "tools"), str(REPO / "tests")):
            if entry not in sys.path:
                sys.path.insert(0, entry)
        try:
            import iso_manifest
            import mbr_fixture
            import mkiso
        except ImportError as e:  # pragma: no cover - the tools tree ships with the repo
            self.skipTest(f"the ISO tools are not importable here: {e}")
        return mkiso, mbr_fixture, iso_manifest

    def _writers_image(self) -> tuple[bytes, int]:
        """A minimal ISO built by `tools/mkiso.py` itself: the writer, not a fixture of the reader.

        Same construction the manifest tests use, so the bytes are ones this repository already ships a
        reader for and boots under genuine OVMF in CI — with the UEFI section present, because the section
        header is the field the parser got wrong.
        """
        mkiso, mbr_fixture, _ = self._tools()
        boot_image = bytearray(4096)
        boot_image[0:3] = b"\xfa\xeb\xfe"
        boot_image[0xE00:0xE08] = b"PC5BOOT1"
        builder = mkiso.IsoBuilder(volume_id="PC5AUDIT")
        builder.set_bios_boot_image(bytes(boot_image), desc_offset=0xE00)
        builder.set_mbr_code(mbr_fixture.synthetic())
        builder.set_uefi_image(bytearray(4096))
        builder.add_file("KERNEL.BIN", b"\xeb\x05PC5K\x01" + bytes(2048))
        image, _ = builder.build()
        catalog_at = self._parser_constants()
        lba = int.from_bytes(image[catalog_at["DescriptorSetLba"] * 2048 + catalog_at["BootCatalogLbaOffset"]
                                   + 2048:][:4], "little")   # the boot record is the sector after the PVD
        return bytes(image), lba

    def test_the_field_positions_land_on_the_fields_the_writer_fills(self):
        """Execute the reader's offsets against the writer's bytes: the one test that could have caught the
        whole of this campaign's finding, and the one no fixture in the reader's own assembly can replace."""
        consts = self._parser_constants()
        image, catalog_lba = self._writers_image()
        cat = image[catalog_lba * 2048:(catalog_lba + 1) * 2048]
        self.assertEqual(2048, len(cat), "the audit image is smaller than one catalog sector")

        # The validation entry: identifier, then the key the format fixes, then the checksum that cancels it.
        self.assertEqual(consts["ValidationEntryId"], cat[0],
                         f"the writer's catalog opens with 0x{cat[0]:02x}, not 0x"
                         f"{consts['ValidationEntryId']:02x}: one of the two readers is off by an offset")
        key_at = consts["ValidationKeyOffset"]
        self.assertEqual(bytes([consts["ValidationKeyFirst"], consts["ValidationKeySecond"]]), cat[key_at:key_at + 2],
                         f"the reader looks for its key at {key_at}, and the writer puts 55 AA nowhere near it")
        checksum_at = consts["ValidationChecksumOffset"]
        words = [int.from_bytes(cat[i:i + 2], "little") for i in range(0, 32, 2)]
        self.assertEqual(0, sum(words) & 0xFFFF,
                         "the reader's checksum offset is not the word that cancels the entry: the writer's "
                         "image sums to 0x%04x across 16 words" % (sum(words) & 0xFFFF))
        self.assertNotEqual(0, words[checksum_at // 2],
                            "a checksum word of zero would make the sum rule vacuous here")

        # The initial entry: boot indicator, media type, sector count and load address, in the reader's words.
        entry = cat[32:64]
        self.assertEqual(consts["BootableFlag"], entry[0], "the default entry is not where the reader says it is")
        lba = int.from_bytes(entry[consts["BootEntryLbaOffset"]:consts["BootEntryLbaOffset"] + 4], "little")
        self.assertGreater(lba, 16,
                           f"the load address at offset {consts['BootEntryLbaOffset']} points inside the system "
                           "area, which is what reading the boot device address by mistake looks like")
        self.assertEqual(b"\xfa\xeb\xfe", image[lba * 2048:lba * 2048 + 3],
                         "the sector the reader calls the boot image does not begin with the boot image")
        sectors = int.from_bytes(entry[consts["BootEntrySectorCountOffset"]:consts["BootEntrySectorCountOffset"] + 2],
                                 "little")
        self.assertEqual(4096, sectors * 512,
                         f"the sector count at offset {consts['BootEntrySectorCountOffset']} does not describe "
                         "the 4096-byte image the writer placed at that LBA")

        # The section header the reader used to refuse: 0x91, the last one, announcing the EFI platform.
        header = cat[64]
        self.assertIn(header, (consts["SectionHeaderId"], consts["LastSectionHeaderId"]),
                      "the writer's section header is not one of the two indicators the reader recognises, so "
                      "one of the two is out of date")
        self.assertEqual(0xEF, cat[65], "the section the writer announced is not the EFI one")

        # And the repository's other reader, which never imports the writer, has to see the same catalog. If
        # these two disagree, one of them is reading a field the format does not have, and the disagreement is
        # the finding — not something to reconcile by editing whichever assertion went red.
        _, _, iso_manifest = self._tools()
        parsed = iso_manifest.boot_catalog(image)
        validation = next(e for e in parsed if e["role"] == "validation")
        self.assertEqual("PC5 Boot Catalog", validation["id"],
                         "the catalog's manufacturer ID is not at the offset this walk reports it from")
        self.assertEqual("x86", validation["platform"],
                         "the platform byte is not at the offset this walk reads it from")
        initial = next(e for e in parsed if e["role"] == "initial")
        self.assertEqual(lba, initial["load_rba"], "the two readers disagree about the load address")
        self.assertEqual(sectors, initial["sector_count"], "the two readers disagree about the sector count")

    def test_the_retired_rules_would_have_refused_this_repositorys_own_image(self):
        """The negative control for the finding, stated as a property of the bytes: the three rules the audit
        removed were not merely over-strict, they refused the image CI boots. If a future edit re-adds one of
        them, this case is the thing that says so in the same breath as the writer's answer."""
        consts = self._parser_constants()
        image, catalog_lba = self._writers_image()
        cat = image[catalog_lba * 2048:(catalog_lba + 1) * 2048]
        self.assertTrue(any(cat[i] for i in range(1, consts["ValidationChecksumOffset"])),
                        "bytes 1..27 came out empty, which would make the retired 'extension bytes must be zero' "
                        "rule harmless; the rule is not harmless, it refused every catalog with a platform byte "
                        "or a manufacturer ID in it — update this case only if the writer changed, not the reader")
        self.assertTrue(any(cat[consts["ValidationChecksumOffset"]:32]),
                        "the checksum and key are at zero, so the retired demand for zeros across 1..29 would "
                        "accidentally pass; it contradicts the sum rule by construction")
        entry = cat[32:64]
        self.assertNotEqual(b"\xaa\x55\x55\xaa", entry[28:32],
                            "the boot entry grew the signature the format never gives it")
        self.assertEqual(b"\x00\x00\x00\x00", entry[12:16],
                         "the boot device address is no longer zero, so a reader that mistakes it for the load "
                         "address would stop reporting byte 0 and start reporting a plausible-looking wrong "
                         "sector — the reason the load address is pinned by name, not by position, in the reader")

    def test_the_media_table_and_both_section_indicators_are_the_formats_own(self):
        """Two tables the audit found mis-numbered, gated so that fixing one file without the other is red.

        The media types are 0 no emulation, 1 = 1.2 MB, 2 = 1.44 MB, 3 = 2.88 MB, 4 = hard disk; the section
        headers are 0x90 (more follow) and 0x91 (the last). The first version of the reader numbered the
        floppy sizes one row apart and called 3 "hard disk", which also moved the rule that says what a sector
        count of zero means, and it skipped only 0x90 — so it refused the final header of every hybrid catalog.
        """
        table = dict((int(k, 0), v) for k, v in
                     re.findall(r"(\d) => \"([^\"]+)\"", self.parser))
        self.assertEqual({0: "no emulation", 1: "1.2 MB floppy", 2: "1.44 MB floppy",
                          3: "2.88 MB floppy", 4: "hard disk"}, table,
                         "the reader's media table is not the format's: " + repr(table))
        consts = self._parser_constants()
        self.assertEqual(4, consts["HardDiskMediaType"],
                         "hard disk emulation is type 4, and the whole-volume reading of a zero sector count "
                         "belongs to that type alone")
        self.assertEqual(0x90, consts["SectionHeaderId"])
        self.assertEqual(0x91, consts["LastSectionHeaderId"])
        self.assertIn(f"bootable == SectionHeaderId || bootable == LastSectionHeaderId", self.parser,
                      "one of the two header indicators is no longer skipped, which is how a hybrid catalog "
                      "gets refused as a broken entry")
        self.assertNotIn("mediaType > 3", self.parser,
                         "the media-type bound is back to refusing type 4, the one a GRUB image names")
        # The other reader in this repository numbers the same five types, independently and without importing
        # the writer, so its table is a second source rather than a mirror: what has to agree is the capacity
        # each index names, which is the part that was mis-numbered.
        _, _, iso_manifest = self._tools()

        def megabytes(label: str):
            found = re.search(r"(\d+(?:\.\d+)?)\s*MB", label, re.I)
            return float(found.group(1)) if found else None

        self.assertEqual({index: megabytes(name) for index, name in table.items()},
                         {index: megabytes(name) for index, name in iso_manifest.MEDIA.items()},
                         "the media table and this repository's other El Torito reader disagree about what a "
                         "media-type byte means; the wording may differ, the capacities may not")

        # The same five names and both indicators have to be asserted in the xUnit file, or the fix lives in
        # one file only and the next refactor that breaks the other will still be green.
        for name in table.values():
            self.assertIn(f'\"{name}\"', self.cases,
                          f"the hosted cases no longer pin the media name {name!r}")
        for indicator in (0x90, 0x91):
            self.assertIn(f"0x{indicator:02X}", self.cases,
                          f"the hosted cases no longer walk a catalog whose section header says 0x{indicator:02X}")

    def test_the_fixture_cannot_agree_with_a_reader_mistake_again(self):
        """The structural half of the lesson: the fixture has to write its validation entry through the
        offsets the reader publishes, so the two files cannot drift into a shared misreading — and it may not
        re-invent a signature in a boot entry, which is the field that made the first fixture wrong."""
        for name in ("ValidationChecksumOffset", "ValidationKeyOffset", "BootEntryLbaOffset",
                     "BootEntrySectorCountOffset"):
            self.assertIn(f"Iso9660ElToritoProbe.{name}", self.cases,
                          f"the fixture stopped writing the field the reader calls {name}: a fixture with its "
                          "own numbers is how a reader bug and a fixture bug cancelled out")
        # The checksum write has to be to the named offset and to nothing else. A literal index in the same
        # expression is the exact mistake this campaign found — the fixture summed fifteen words and wrote the
        # answer at +30, which is the key field, and stayed green because its reader asked for the same place.
        self.assertIn("Iso9660ElToritoProbe.ValidationChecksumOffset, 2), checksum)", self.cases,
                      "the fixture no longer writes the validation checksum through the offset the reader names")
        literal_offsets = re.findall(r"AsSpan\((?:catalogAt|ci) \+ (\d+)[^)]*\)", self.cases)
        self.assertEqual([], literal_offsets,
                         "the fixture addresses the validation entry by literal index again: " + ", ".join(
                             f"+{o}" for o in literal_offsets)
                         + " — which is how a checksum ended up in the key field")
        # Structural, not a window: no byte of the fixture's boot entry may be written as a signature again.
        # A fixed character span of the fixture would assert about the slice rather than about the file, so the
        # rule is on the assignments themselves — entry tails carry media, counts and a load address, not keys.
        entry_writes = re.findall(r"image\[e \+ (\d+)\] = (0x[0-9A-Fa-f]+);", self.cases)
        for offset, value in entry_writes:
            self.assertNotIn(int(offset), (28, 29, 30, 31),
                             f"the fixture writes {value} to entry byte {offset} again, which is the field the "
                             "format uses for selection criteria, not for a signature")

class SystemImageIntakeGateTests(unittest.TestCase):
    """The storage-intake contract that M24's "storage state" half and M27's first step rest on, gated in
    the language every other contract here is already gated in. Whether the C# compiles and its xUnit cases
    pass is answered by the hosted jobs that build this directory on Linux and on Windows; what these cases
    answer is whether the contract is still the one those tests were written for, since a rule with no test
    on the host side can rot between two hosted runs and nobody's local checkout would notice."""

    REPO = Path(__file__).resolve().parents[1]
    INTAKE = REPO / "app" / "src" / "PC5.Core" / "Storage" / "SystemImageIntake.cs"
    TESTS = REPO / "app" / "tests" / "PC5.Core.Tests" / "SystemImageIntakeTests.cs"
    SETTINGS = REPO / "app" / "src" / "PC5.Core" / "Configuration" / "Pc5Settings.cs"

    @classmethod
    def setUpClass(cls):
        # Same convention as every other gate in this file: a checkout without the app tree skips.
        for path in (cls.INTAKE, cls.TESTS, cls.SETTINGS):
            if not path.exists():
                raise unittest.SkipTest(f"{path.relative_to(cls.REPO)} is not in the checkout")
        cls.intake = cls.INTAKE.read_text(encoding="utf-8")
        cls.cases = cls.TESTS.read_text(encoding="utf-8")
        cls.settings = cls.SETTINGS.read_text(encoding="utf-8")

    def test_every_status_the_type_can_report_is_reached_by_a_test(self):
        """A status no test reaches is a status free to be wrong. Attempt 25 learned that the hard way on
        `emulator_executed`, which had carried no boundary test for nine campaigns; this applies the same
        rule before the fact, comparing the enum's members with the fixtures that name them so an eleventh
        status cannot ship unmeasured."""
        body = self.intake[self.intake.index("public enum SystemImageStatus"):]
        body = body[: body.index("\n}") + 2]
        declared = set(re.findall(r"^(?:\s{4})(\w+),$", body, re.M))
        self.assertTrue(declared, "the enum has no members to check")
        untested = sorted(s for s in declared if f"SystemImageStatus.{s}" not in self.cases)
        self.assertEqual([], untested, "statuses no test reaches: " + ", ".join(untested))

    def test_the_refusal_is_decided_before_the_payload_is_read(self):
        """Ordering is the guard, and a fixture passes either way, so it is pinned on the text: the branch
        that refuses on the identity must precede the branch that opens the file. Move it below the digest
        and a matching hash becomes a way past a refusal, which is the difference between a boundary and a
        formality."""
        refused = self.intake.index("SystemImageStatus.RefusedSource,")
        self.assertLess(refused, self.intake.index("DigestOf(d.PayloadPath)"),
                        "the refusal now runs after the payload has been hashed, so content decides permission")
        self.assertIn("IsRefusedIdentity", self.intake[:refused], "the refusal is no longer driven by the markers")

    def test_pointer_detection_is_bounded_and_large_payloads_stay_streamed(self):
        pointer_reader = self.intake[self.intake.index("private static LfsPointer? ReadBoundedPointer"):]
        pointer_reader = pointer_reader[:pointer_reader.index("    /// <summary>", 8)]
        self.assertIn("PupContainer.PointerTextLimit", pointer_reader,
                      "pointer classification has no shared byte ceiling")
        self.assertNotIn("File.ReadAllText", pointer_reader,
                         "the intake still materializes a full image just to classify a small LFS pointer")
        self.assertIn("DescriptorTextLimit", self.intake,
                      "the intake descriptor can still allocate an unbounded user-selected text file")
        self.assertIn("TryReadBoundedDescriptorText", self.intake)
        self.assertNotIn("File.ReadAllText(descriptorPath)", self.intake,
                         "the descriptor itself must be bounded before decoding")
        self.assertIn("no 'bytes' line", self.intake,
                      "a descriptor missing its required byte count can bypass the size comparison")
        self.assertIn("AnOversizedDescriptorIsRejectedBeforeAllocatingItsContentsAsText", self.cases,
                      "the descriptor ceiling needs a large-file regression, not only a source constant")
        digest = self.intake[self.intake.index("public static (string Sha256, long Bytes) DigestOf"):]
        digest = digest[:digest.index("    /// <summary>", 8)]
        self.assertIn("sha.ComputeHash(stream)", digest,
                      "ordinary payload hashing must remain streamed after the bounded prefix check")
        self.assertIn("ARegularLargePayloadIsHashedWithoutAllocatingItsContentsAsText", self.cases,
                      "the memory ceiling needs a large-image regression case, not a source comment")

    def test_the_settings_key_exists_and_is_validated_like_its_sibling(self):
        """Attempt 24's lesson, restated for this key: a property declared and never read is worse than no
        property, because the settings file then looks like it configured something. So the key has to be
        named in a problem message, not merely declared."""
        self.assertIn("public string? SystemImageIntake { get; init; }", self.settings,
                      "the intake descriptor has no settings key to be configured through")
        self.assertIn("systemImageIntake", self.settings,
                      "the key is declared but never validated or named in a problem message")

    def test_no_claim_of_mounting_copying_or_running_reaches_the_surface(self):
        """The sentence this type prints may say that a file was measured and nothing else. Gated on
        vocabulary because the pressure under a blocked milestone is exactly the verb someone adds to a
        status name or a UI string, and no local check would catch the drift."""
        for word in ("mounted the volume", "installation succeeded", "ready to boot", "payload accepted for "
                     "install", "PS5 system software verified"):
            self.assertNotIn(word, self.intake + self.settings,
                             f"the intake surface now asserts {word!r}, which no measurement here supports")

class PupContainerGateTests(unittest.TestCase):
    """The firmware-container reader the *packaged app* uses, gated where no local tool can compile it.

    Campaign 29 added a second opinion about the repository's own `PS5UPDATE.PUP`: the Python reader that
    writes the evidence records, and a C# reader the Windows app calls when it writes a host-capability
    report. The hosted jobs answer whether the C# compiles and its xUnit cases pass. What these cases
    answer is whether the app-side contract is still the one those hosted tests were written for, because
    the failure mode here is a *quiet* one: a verdict renamed, a meaning line frozen into a constant, or a
    probe that stops looking at the user's configured path all keep building, keep passing, and start
    reporting something other than what was measured.
    """

    REPO = Path(__file__).resolve().parents[1]
    CONTAINER = REPO / "app" / "src" / "PC5.Core" / "Firmware" / "PupContainer.cs"
    ARTIFACT = REPO / "app" / "src" / "PC5.Core" / "Firmware" / "FirmwareArtifact.cs"
    FIXTURE = REPO / "app" / "tests" / "PC5.Core.Tests" / "PupCrossLanguageFixture.cs"
    PROBE = REPO / "app" / "src" / "PC5.App" / "Platform" / "WindowsHostProbe.cs"
    SELFCHECK = REPO / "app" / "src" / "PC5.App" / "Diagnostics" / "StartupSelfCheck.cs"
    SETTINGS = REPO / "app" / "src" / "PC5.Core" / "Configuration" / "Pc5Settings.cs"
    COMPOSITION = REPO / "app" / "src" / "PC5.App" / "App.xaml.cs"
    PY_FORMAT = REPO / "tools" / "pup_format.py"
    TESTS_CS = REPO / "app" / "tests" / "PC5.Core.Tests" / "PupContainerTests.cs"
    FIRMWARE_TESTS_CS = REPO / "app" / "tests" / "PC5.Core.Tests" / "FirmwareArtifactTests.cs"
    MAKEFILE = REPO / "Makefile"

    @classmethod
    def setUpClass(cls):
        for path in (cls.CONTAINER, cls.ARTIFACT, cls.FIXTURE, cls.PROBE, cls.COMPOSITION, cls.PY_FORMAT,
                     cls.TESTS_CS, cls.FIRMWARE_TESTS_CS, cls.SELFCHECK, cls.SETTINGS):
            if not path.exists():
                raise unittest.SkipTest(f"{path.relative_to(cls.REPO)} is not in the checkout")
        cls.container = cls.CONTAINER.read_text(encoding="utf-8")
        cls.artifact = cls.ARTIFACT.read_text(encoding="utf-8")
        cls.fixture = cls.FIXTURE.read_text(encoding="utf-8")
        cls.probe = cls.PROBE.read_text(encoding="utf-8")
        cls.composition = cls.COMPOSITION.read_text(encoding="utf-8")
        cls.py_format = cls.PY_FORMAT.read_text(encoding="utf-8")
        cls.tests_cs = cls.TESTS_CS.read_text(encoding="utf-8")
        cls.firmware_tests_cs = cls.FIRMWARE_TESTS_CS.read_text(encoding="utf-8")
        cls.selfcheck = cls.SELFCHECK.read_text(encoding="utf-8")
        cls.settings = cls.SETTINGS.read_text(encoding="utf-8")

    def _enum_members(self, source, header, terminator):
        body = source[source.index(header):]
        body = body[: body.index(terminator) + len(terminator)]
        return set(re.findall(r"^(?:\s{4})(\w+),$", body, re.M))

    def test_every_verdict_the_reader_can_report_is_reached_by_a_generated_case(self):
        """A verdict no case reaches is a verdict free to be wrong, so coverage of the enum is asserted."""
        declared = self._enum_members(self.container, "public enum PupContainerVerdict", "\n}")
        self.assertGreaterEqual(len(declared), 6, "the enum has no members to check")
        emitted = set(re.findall(r"PupContainerVerdict\.(\w+),", self.fixture))
        # Two members are decided by `Probe` from the filesystem, which no byte blob can express: `Absent`
        # for a path that is not there and `Unreadable` for a path that is there and will not open. Both are
        # pinned by an xUnit case that touches the filesystem, and naming the pair here is what keeps the
        # exclusion from being a gap in the counts that nobody has to notice.
        self.assertEqual({"Absent", "Unreadable"}, declared - emitted,
                         "verdicts no generated case reaches and no filesystem case claims: "
                         + ", ".join(sorted(declared - emitted - {"Absent", "Unreadable"})))

    def test_unsigned_header_counts_and_sizes_cannot_wrap_into_readable_tables(self):
        """C# must range-check unsigned format fields before narrowing them to signed report fields.

        A UINT32_MAX entry count became -1 when cast to `int`; the positive-only guard then skipped its loop and
        could accept an empty table. A UINT64 data size above Int64.MaxValue similarly became negative and
        bypassed the file-length check. The Python reader rejects both values, so generated parity cases and
        source gates pin the unsigned checks without claiming to have run the C# tests here.
        """
        slb2_start = self.container.index("private static PupContainerReport InspectSlb2")
        slb2_end = self.container.index("private static IReadOnlyList<PupTableEntry>? Read2013", slb2_start)
        slb2 = self.container[slb2_start:slb2_end]
        read2013_start = self.container.index("private static IReadOnlyList<PupTableEntry>? Read2013")
        read2026_start = self.container.index("private static IReadOnlyList<PupTableEntry>? Read2026", read2013_start)
        read2013 = self.container[read2013_start:read2026_start]
        read2026_end = self.container.index("private static bool IsPlausibleName", read2026_start)
        read2026 = self.container[read2026_start:read2026_end]

        self.assertIn("var declaredCount = System.Buffers.Binary.BinaryPrimitives.ReadUInt32LittleEndian", slb2)
        self.assertIn("var countValue = System.Buffers.Binary.BinaryPrimitives.ReadUInt32LittleEndian", read2013)
        self.assertIn("var countValue = System.Buffers.Binary.BinaryPrimitives.ReadUInt32LittleEndian", read2026)
        self.assertIn("if (countValue == 0 || countValue > MaxEntries)", read2013)
        self.assertIn("if (countValue == 0 || countValue > MaxEntries)", read2026)
        self.assertIn("dataSize > (ulong)fileSize", read2026,
                      "a UInt64 container length must be compared unsigned before any signed conversion")
        self.assertIn('"uint32_max_count_2013"', self.fixture,
                      "the generated parity table does not exercise a count that wraps when cast to Int32")
        self.assertIn('"data_size_above_int64_2026"', self.fixture,
                      "the generated parity table does not exercise a UInt64 container size above Int64.MaxValue")

    def test_the_two_filesystem_verdicts_are_the_ones_the_blob_table_cannot_reach(self):
        """The exemption above is checked against the C# case that grants it.

        A comment naming an exemption is a claim; the same exemption written in `filesystemOnly` is data. If
        someone widens the C# exemption to a third verdict, or moves a filesystem verdict's proof out of the
        test file, this is where the two halves are caught disagreeing.
        """
        declared = self._enum_members(self.container, "public enum PupContainerVerdict", "\n}")
        exempt = re.search(r"var filesystemOnly = new\[\] \{([^}]*)\}", self.tests_cs)
        self.assertIsNotNone(exempt, "the C# exemption list is no longer written where this gate can read it; "
                                     "a gate that stops matching is a gate that passes, so this one fails")
        names = set(re.findall(r"PupContainerVerdict\.(\w+)", exempt.group(1)))
        self.assertEqual({"Absent", "Unreadable"}, names)
        self.assertTrue(names <= declared, "the exemption names verdicts the enum no longer has")
        for verdict in names:
            self.assertIn(f"PupContainerVerdict.{verdict}, report.Verdict", self.tests_cs,
                          f"no xUnit case establishes {verdict}, so it is exempt from the table and untested")

    def test_both_readers_share_one_hash_ceiling(self):
        """The read window has a sibling bound, and a second number nobody compares is a second drift.

        `MAX_HASH_BYTES` decides when the analyst refuses to hash, and `MaxHashBytes` decides when the app
        does; the fixture drives one case through an explicit smaller ceiling so the *refusal* is compared,
        not just the arithmetic each side does with its own default.
        """
        python = int(re.search(r"MAX_HASH_BYTES = (\d+) << (\d+)", self.py_format).group(1)) << int(
            re.search(r"MAX_HASH_BYTES = (\d+) << (\d+)", self.py_format).group(2))
        csharp = re.search(r"MaxHashBytes = (\d+)L? << (\d+)", self.container)
        self.assertIsNotNone(csharp, "the C# hash ceiling is no longer a shift this gate can read")
        shared_ceiling = int(csharp.group(1)) << int(csharp.group(2))
        self.assertEqual(python, shared_ceiling,
                         "the Python and container readers now refuse to hash at different sizes")
        self.assertIn("public const long MaxHashBytes = PupContainer.MaxHashBytes;", self.artifact,
                      "the standalone firmware artifact hasher could bypass the container reader's full-file hash bound")
        self.assertIn("max_hash_bytes: int = MAX_HASH_BYTES", self.py_format,
                      "the Python ceiling is no longer a parameter, so the fixture's small-ceiling case "
                      "would be testing a bound nobody can set")
        self.assertIn("long maxHashBytes = MaxHashBytes", self.container,
                      "the C# ceiling is no longer a parameter, for the same reason")

    def test_both_readers_share_one_read_window(self):
        """The bound is the safety property, so it is compared across the two files numerically.

        A cap that exists in one language and not the other is the difference between "PC5 reads a header"
        and "PC5 opened the user's 1.4 GB package during a capability probe".
        """
        python = re.search(r"MAX_READ_BYTES = (.+)", self.py_format).group(1).strip()
        csharp = re.search(r"MaxReadBytes = (.+?);", self.container).group(1).strip()
        self.assertEqual(eval(python, {"__builtins__": {}}), eval(csharp, {"__builtins__": {}}),
                         "the Python and C# read windows no longer match")
        self.assertNotIn("new byte[(int)Math.Min", self.container,
                         "the C# window is sized from the file it is reading, which is the bug the bound exists to stop")

    def test_the_app_probe_reads_the_configured_path_not_a_constant(self):
        """The defect this campaign fixed on the app side, pinned so it cannot come back.

        `FirmwareInput()` used to call `Describe(null)`: the packaged app's capability report said "no
        authorised package has been configured" whatever the user had configured. Both halves are checked:
        the composition passes the setting, and the probe uses the field rather than a literal.
        """
        self.assertRegex(self.composition,
                         r"new Platform\.WindowsHostProbe\(\s*settings\.FirmwarePath,\s*"
                         r"settings\.FirmwareExpectedSha256,\s*settings\.FirmwareExpectedSizeBytes\)",
                         "the probe is constructed without the configured path or expected size again")
        registered = self.composition.index("new Platform.WindowsHostProbe(")
        settings_line = self.composition.index("Services.Register(settings);")
        self.assertLess(settings_line, registered, "the probe is built before the settings object exists")
        self.assertIn("FirmwareArtifactProbe.DescribePresence(FirmwarePath)", self.probe,
                      "the input row must classify the configured path without hashing it a second time")
        self.assertNotIn("FirmwareArtifactProbe.Describe(FirmwarePath)", self.probe,
                         "a full file hash is redundant here; configured expectations belong to the integrity row")
        view_model = (self.REPO / "app" / "src" / "PC5.App" / "ViewModels" / "LifecycleViewModel.cs").read_text(
            encoding="utf-8")
        self.assertIn("FirmwareArtifactProbe.DescribePresence(host.Settings.FirmwarePath)", view_model,
                      "the window's redraw path must not hash a payload just to render its presence status")
        self.assertNotIn("FirmwareArtifactProbe.Describe(host.Settings.FirmwarePath)", view_model,
                         "the view model bypasses the bounded integrity finding with a full hash")
        self.assertNotIn("Describe(null)", self.probe, "a literal null is back where a measurement belongs")

    def test_the_firmware_meaning_is_composed_from_the_measurement(self):
        """Every artifact status has to have its own sentence, or one status is reported as another.

        The previous code printed one constant for all states, which is how "nothing configured" could be
        said about a directory holding a real package. The input row is now presence-only: hashing belongs to
        the separate integrity finding, and both paths share an explicit ceiling. Parsing the enum from the
        file it is declared in makes this gate fail when someone adds another status without saying what it means.
        """
        statuses = self._enum_members(self.artifact, "public enum FirmwareArtifactStatus", "\n}")
        self.assertGreaterEqual(len(statuses), 6, "the artifact enum has no members to check")
        missing = [name for name in sorted(statuses) if f"FirmwareArtifactStatus.{name} =>" not in self.probe]
        self.assertEqual([], missing, "statuses with no meaning line in the app: " + ", ".join(missing))
        # Keep the xUnit cases visible in a runnable source gate on hosts without dotnet. This does not execute
        # the C# tests; it prevents a missing positive/negative fixture while Windows/.NET execution is unavailable.
        for case in (
            "AReadablePayloadMatchesAValidExpectedSha256AndCarriesMeasuredEvidence",
            "AMatchingDigestWithTheWrongDeclaredSizeIsNotReportedAsTheExpectedObject",
            "AnInvalidExpectedHashOrPointerIsRejectedBeforeItCanBecomeAMatchOrMismatch",
            "AValidLfsPointerRemainsPointerOnlyEvenWhenItsExpectedOidMatches",
            "AFullFileAboveTheSharedHashCeilingIsNotHashedOrReportedAsCompared",
            "PresenceOnlyClassificationReadsAPrefixWithoutHashingThePayload",
            "AFileThatCannotBeOpenedIsUnreadableAndNeverHashMatched",
            "BytesThatAreNotTheDeclaredObjectAreNamedAsUnrelated",
            "AMissingFileIsAbsentAndSaysSoWithoutSpeculation",
        ):
            self.assertIn(f"public void {case}()", self.firmware_tests_cs,
                          f"the firmware probe's C# fixture case is missing: {case}")
        self.assertIn("Assert.Equal(FirmwareArtifactStatus.PresentHashMatches, report.Status)",
                      self.firmware_tests_cs)
        self.assertIn("Assert.Equal(FirmwareArtifactStatus.PresentHashNotComputed, report.Status)",
                      self.firmware_tests_cs)
        self.assertIn("Assert.Equal(PupContainer.MaxHashBytes, FirmwareArtifactProbe.MaxHashBytes)",
                      self.firmware_tests_cs)
        self.assertIn("Assert.Throws<ArgumentException>", self.firmware_tests_cs)
        self.assertIn("FileShare.None", self.firmware_tests_cs)
        self.assertIn("File.SetUnixFileMode(path, UnixFileMode.None)", self.firmware_tests_cs)
        self.assertIn("new LfsPointer(digest.ToUpperInvariant(), payload.LongLength)", self.firmware_tests_cs,
                      "valid uppercase SHA-256 declarations must compare as the same digest")
        describe = self.artifact[self.artifact.index("public static FirmwareArtifactReport Describe"):]
        expected_guard = describe.index("IsValidExpectedDeclaration(declared)")
        file_open = describe.index("File.OpenRead(path)")
        self.assertLess(expected_guard, file_open,
                        "an invalid expected pointer reaches file access before the declaration is refused")
        self.assertIn("string.Equals(sha256, declared.Sha256Oid, StringComparison.OrdinalIgnoreCase)", describe,
                      "valid uppercase SHA-256 must not be misreported as a mismatch")
        self.assertIn("readBytes == declared.Size", describe,
                      "the LFS declaration includes an expected payload byte count, not only an oid")
        self.assertIn("pointer.Size == declared.Size", describe,
                      "pointer-only agreement must compare both declaration fields without claiming payload bytes")
        self.assertIn("FirmwareArtifactStatus.PresentSizeDiffers", describe,
                      "a matching digest must not hide a contradictory declared byte count")
        self.assertIn("DeclaredSizeMatches = sizeMatches", describe,
                      "the report must carry the measured size comparison explicitly")
        self.assertIn("IncrementalHash.CreateHash(HashAlgorithmName.SHA256)", describe)
        self.assertIn("readBytes = checked(readBytes + count)", describe,
                      "the report must count bytes actually read, not a pre-read FileInfo.Length")
        self.assertIn("new MemoryStream(prefix, 0, prefixLength", describe,
                      "pointer parsing must use the same bytes as the digest rather than reopening the path")
        self.assertNotIn("File.ReadAllText(path)", describe,
                         "pointer classification must not reopen a path that may now name different bytes")
        self.assertIn("catch (FileNotFoundException)", describe)
        self.assertIn("catch (DirectoryNotFoundException)", describe)

    def test_the_container_dimension_is_added_and_separate(self):
        """Structure must not be folded into availability: they are different questions with different ceilings."""
        self.assertIn('findings.Add(ContainerStructure());', self.probe)
        self.assertIn('Name = "ps5-container-structure"', self.probe)
        input_index = self.probe.index('Name = "genuine-ps5-system-software-input"')
        container_index = self.probe.index('Name = "ps5-container-structure"')
        self.assertLess(input_index, container_index, "the two findings are no longer in the order the report prints")
        for word in ("ready to boot", "firmware verified", "system software understood", "can execute"):
            self.assertNotIn(word, self.probe, f"the container finding now asserts {word!r}")

    def test_the_report_surface_carries_a_ceiling_for_both_findings(self):
        """NotProven is what keeps a capability list from being read as a compatibility claim."""
        named = len(re.findall(r'Name = "[a-z0-9-]+",', self.probe))
        proven = len(re.findall(r"NotProven = ", self.probe))
        self.assertGreaterEqual(named, 5, "fewer findings than the probe declares: the counts stopped matching")
        self.assertEqual(named, proven,
                         f"{named} findings and {proven} NotProven lines: a finding without a ceiling")

    def test_the_integrity_api_has_a_production_caller(self):
        """Campaign 30 shipped `VerifyIntegrity` tested and uncalled; Campaign 31 made the gap a gate.

        A library API that no production path reaches is the most comfortable failure mode this repository
        has: it compiles, it is covered, its cases pass on a runner, and the application still reports
        something else. So this reads the wiring, not the API — that `WindowsHostProbe` calls it, that the
        expectation arrives from settings rather than from the file being checked, that the ceiling printed
        is the one the integrity record chose, and that every state has a meaning line.
        """
        self.assertIn("findings.Add(ContainerIntegrity());", self.probe,
                      "the integrity finding is no longer added by the probe that composes the report")
        self.assertIn('Name = "ps5-container-integrity"', self.probe)
        self.assertIn("PupContainer.VerifyIntegrity(", self.probe,
                      "the production path computes integrity by hand again, which is how a second opinion "
                      "about the same file gets to disagree with the first")
        self.assertIn("FirmwareExpectedSha256", self.probe,
                      "the expectation no longer reaches the call from configuration")
        self.assertIn("PupContainer.VerifyIntegrity(FirmwarePath ?? string.Empty, FirmwareExpectedSha256, container,",
                      self.probe,
                      "the integrity call no longer uses the configured path, digest and shared container probe")
        self.assertIn("expectedPayloadBytes: FirmwareExpectedSizeBytes", self.probe,
                      "the independently configured payload size no longer reaches the integrity API")
        self.assertIn("NotProven = integrity.Ceiling", self.probe,
                      "the finding prints an invented caveat instead of the ceiling the integrity record "
                      "carries, which is the substitution the record exists to prevent")
        # The probe's own container verdict must be handed to the integrity call rather than recomputed from
        # a second read, or the two rows can disagree about whether the file was opened at all.
        self.assertIn("PupContainer.Probe(FirmwarePath ?? string.Empty)", self.probe)
        self.assertLess(self.probe.index('Name = "ps5-container-structure"'),
                        self.probe.index('Name = "ps5-container-integrity"'),
                        "integrity is printed before structure, so the reader meets a comparison before "
                        "the thing being compared")
        states = self._enum_members(self.container, "public enum PupIntegrityState", "\n}")
        self.assertGreaterEqual(len(states), 5, "the integrity enum has no members to check")
        missing = [name for name in sorted(states) if f"PupIntegrityState.{name} =>" not in self.probe]
        self.assertEqual([], missing, "integrity states with no meaning line in the app: " + ", ".join(missing))

    def test_the_self_check_holds_the_wiring_to_its_own_ceiling(self):
        """The hosted proof that the wiring is the app's, not a test's.

        `PC5.exe --diagnostics` is the only production code path a runner can execute without a window, so
        the self-check is where the finding's existence and its bounding sentence are asserted by the shipped
        binary. The two strings it forbids are the two that would make the row readable as a verification:
        a missing `state=`/`subject=` field, and the container caveat on a comparison that never happened.
        """
        self.assertIn('"integrity-finding-is-wired-and-bounded"', self.selfcheck)
        self.assertIn('"ps5-container-integrity"', self.selfcheck)
        for needle in ('"state="', '"subject="', '"package version"'):
            self.assertIn(needle, self.selfcheck, f"the self-check no longer forbids or requires {needle}")

    def test_the_expected_digest_is_refused_at_the_settings_boundary(self):
        """A 40-hex-digit typo must not arrive as a `mismatch`, because a mismatch is a claim about bytes.

        The settings object is the only place a malformed expectation can be turned down without inventing a
        finding, and the property it is turned down for is the one the probe reads, so the rule and the
        caller are checked in the same case.
        """
        self.assertIn("FirmwareExpectedSha256", self.settings)
        self.assertIn("public static bool IsExpectedDigestShape(string? value)", self.settings,
                      "the shape rule moved somewhere this gate cannot read, and the report would then "
                      "silently accept `sha1:`")
        self.assertIn("IsExpectedDigestShape(FirmwareExpectedSha256)", self.settings,
                      "the validator is declared but not called by `Problems()`")
        self.assertIn("settings.FirmwareExpectedSha256", self.composition,
                      "the composition no longer passes the configured expectation to the probe")
        self.assertIn("FirmwareExpectedSizeBytes", self.settings,
                      "the expected payload size is not persisted as an independent settings field")
        self.assertIn("FirmwareExpectedSizeBytes", self.probe,
                      "the Windows probe has no route for the expected payload size")
        self.assertIn("firmwareExpectedSizeBytes", self.settings,
                      "size validation does not name the JSON setting a user would edit")
        self.assertRegex(self.composition,
                         r"new Platform\.WindowsHostProbe\(\s*settings\.FirmwarePath,\s*"
                         r"settings\.FirmwareExpectedSha256,\s*settings\.FirmwareExpectedSizeBytes\s*\)",
                         "the probe is constructed without the digest/size expectation again")
        verify_start = self.container.index("public static PupIntegrityReport VerifyIntegrity")
        verify_end = self.container.index("/// <summary>Both forms the callers use for one digest,", verify_start)
        verifier = self.container[verify_start:verify_end]
        self.assertIn("Pc5Settings.IsExpectedDigestShape(expectedOid)", verifier,
                      "the production hasher must refuse an invalid label before opening or hashing bytes")
        self.assertIn("PupIntegrityState.InvalidExpectation", verifier)
        self.assertIn("expectedPayloadBytes is < 0", verifier,
                      "negative expected sizes must be refused before opening or hashing bytes")
        self.assertIn("ExpectedPayloadBytes = expectedPayloadBytes", verifier,
                      "the report must preserve the independent size expectation")
        self.assertIn("MeasuredPayloadSizeMatches = measuredSizeMatches", verifier,
                      "a digest match must not hide an expected-size mismatch")
        self.assertIn("hashedBytes == expectedPayloadBytes.Value", verifier,
                      "the payload size contract must use bytes actually consumed by the complete hash")
        self.assertIn("var matched = digestMatches && measuredSizeMatches is not false", verifier,
                      "a digest-only match must not bypass a configured expected size")
        self.assertIn("DeclaredPayloadSizeMatches = declaredSizeMatches", verifier,
                      "pointer size agreement must remain a declaration-only comparison")
        self.assertIn("currentSize == expectedPayloadBytes.Value", verifier,
                      "pointer size comparison must use its payload claim, not pointer-text length")
        self.assertIn("AnExpectedPayloadSizeIsCheckedAlongsideTheDigestAndCannotStandAlone", self.tests_cs,
                      "the explicit expected-size regression cases are missing")
        self.assertIn("text.StartsWith(sha256Prefix, StringComparison.OrdinalIgnoreCase)", self.container,
                      "normalization must remove only the accepted SHA-256 prefix, never an arbitrary algorithm label")
        self.assertIn("AnInvalidDigestLabelCannotBeStrippedIntoASha256Match", self.tests_cs,
                      "the observable regression case for a false SHA-256 match is missing")
        self.assertIn('$"sha256 :{digest}"', self.tests_cs,
                      "whitespace before the digest-label colon must stay refused")
        self.assertIn('$"sha256: {digest}"', self.tests_cs,
                      "whitespace after the digest-label colon must stay refused")
        self.assertIn("AFileRemovedAfterTheProbeBecomesUnavailableInsteadOfThrowingOrClaimingAHash", self.tests_cs,
                      "the observable disappearance-between-probe-and-hash case is missing")
        self.assertIn("PointerReplacementBetweenProbeAndHashIsNeverReportedAsAPayloadMatch", self.tests_cs,
                      "the observable pointer replacement race case is missing")
        self.assertIn("IsExactPointerText(pointerPrefix.AsSpan(0, prefixLength)", verifier,
                      "the current opened bytes must be classified before they can become a payload hash match")
        self.assertIn("new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read)", verifier,
                      "integrity length and hash must come from one read-only handle that denies ordinary writers")
        self.assertNotIn("new FileInfo(path).Length", verifier,
                         "a path-based length read can describe different bytes from the opened hash stream")
        self.assertIn("while (bytesHashed < length)", verifier,
                      "hashing must stop at the opened handle's initial length, even if a concurrent writer appends")
        self.assertIn("var requested = checked((int)Math.Min(buffer.Length, length - bytesHashed));", verifier,
                      "each hash read must be capped by the remaining bytes under the configured ceiling")
        self.assertIn("var hashedBytes = stream.Position", verifier,
                      "the report must count the bytes actually consumed by the hash")
        self.assertIn("var finalLength = stream.Length", verifier,
                      "a length change during hashing must not be reported as a complete comparison")
        self.assertIn("finalLength != length", verifier,
                      "the integrity result must refuse a file whose length changed while the bounded read ran")
        self.assertNotIn("SHA256.HashData(stream)", verifier,
                         "the stream-wide helper can read appended bytes beyond the configured hash ceiling")
        self.assertIn("PupIntegrityState.InvalidExpectation => null", self.probe,
                      "an invalid expected digest must stay unknown, not become a mismatch or match")
        self.assertIn("PupIntegrityState.Unavailable => null", self.probe,
                      "an I/O failure must stay unknown, not escape into a false comparison")

    def test_a_pointer_that_disagrees_with_itself_is_refused_in_both_readers(self):
        """The C# pointer reader may be lenient about order, but it must not be lenient about contradiction.

        `LfsPointer.TryParse` looped over the lines and assigned, so a second `oid sha256:` line overwrote the
        first: a file declaring two different objects was read as declaring the last one, while
        `pup_format.parse_pointer` — an anchored pattern — called the same bytes not a pointer at all. Two
        readers of one file disagreeing about what the file *is* is the failure this subsystem keeps being
        caught in. The C# half cannot be compiled here, so the refusal is pinned as text with both of its
        messages; the behaviour belongs to
        `FirmwareArtifactTests.APointerThatContradictsItselfIsRefusedRatherThanReadLast` on the hosted runner
        and to `PointerRecognition.test_a_pointer_that_names_two_objects_is_not_a_pointer` on this side.
        """
        artifact = (self.REPO / "app" / "src" / "PC5.Core" / "Firmware" / "FirmwareArtifact.cs").read_text(
            encoding="utf-8")
        start = artifact.index("public static bool TryParse")
        body = artifact[start:artifact.index("\n    }\n", start)]
        self.assertIn("oid = declared", body, "the assignment this gate locates has moved, and an index "
                                               "error is a poor way to say so — name the shape it expects")
        self.assertIn("two different objects", body, "the C# reader is accumulating `oid sha256:` lines again, "
                                                     "so the last one wins and one pointer can name two "
                                                     "different payloads")
        self.assertIn("two sizes", body, "a duplicated `size` line overwrites the first again")
        self.assertIn("RepeatedFields", artifact, "an identical repetition is silent now; the parsed record is "
                                                  "what lets a report say the file was hand-edited")
        self.assertLess(body.index("two different objects"), body.index("oid = declared"),
                        "the refusal has to sit where the overwrite happens, or a later edit can move the "
                        "assignment above it and restore last-wins while both strings stay in the file")

    def test_the_settings_rule_honours_the_label_it_promises_in_three_places(self):
        """The case above checks that a validator exists; this one checks that it refuses what it says it refuses.

        Run `46719632065` compiled that validator and lost a hosted case on it. `IsExpectedDigestShape` stripped
        whatever preceded the first colon and then tested length and hex digits, so `sha1:` followed by sixty-four
        hex digits was accepted as a SHA-256 — while the rule's own doc comment named `sha1:…` as a typo to
        refuse, the `Problems()` sentence it shows the user promised `sha256:<64 hex>` was the only labelled form,
        and `pup_format --help` had said the same since it was written. A presence check passed the whole time.
        So this case reads the *body* of the method, requires the label test and the length test to both be
        there, and requires the two grammars' refusal sentences to carry the same clause — because in this
        subsystem the wording is the promise and the code is the only witness.
        """
        start = self.settings.index("public static bool IsExpectedDigestShape")
        depth, i = 0, self.settings.index("{", start)
        while i < len(self.settings):
            character = self.settings[i]
            depth += (character == "{") - (character == "}")
            if depth == 0:
                break
            i += 1
        body = self.settings[start:i + 1]

        self.assertIn("IndexOf(':')", body, "the prefix is no longer located, so a label cannot be tested")
        self.assertNotIn("text[..colon].Trim()", body,
                         "a space before the colon passes the shape check but fails normalization as a false mismatch")
        self.assertIn('"sha256"', body, "the prefix is stripped instead of read: any algorithm's digest would "
                                        "be adopted as this field's, and the report would print a comparison "
                                        "against digits its caller labelled otherwise")
        self.assertRegex(body, r"return\s+false\s*;", "the label test exists but cannot refuse anything")
        self.assertRegex(body, r"Length\s*!=\s*64", "the length rule was dropped while the label rule was added")

        clause = "neither 64 hex digits nor a `sha256:<64 hex>` pair"
        self.assertIn(clause, self.settings, "the sentence the user reads no longer matches the rule the code "
                                             "applies")
        self.assertIn(clause, self.py_format, "the command line and the settings boundary drifted apart, which "
                                              "is the drift this gate family exists to catch")

    def test_the_fixture_is_generated_and_the_generator_is_a_make_target(self):
        """A generated file that can be hand-edited is a generated file that will be."""
        self.assertIn("GENERATED FILE -- do not edit by hand", self.fixture)
        self.assertIn("tools/pup_fixture.py", self.fixture)
        makefile = self.MAKEFILE.read_text(encoding="utf-8")
        self.assertIn("pup-fixture-check:\n\t@python3 tools/pup_fixture.py --check", makefile,
                      "the staleness gate has no target to run it")


    def test_the_ceiling_sentences_are_one_string_in_two_grammars(self):
        """Three sentences, two languages, compared after parsing rather than by eyeball.

        The ceiling is the only part of a container report a user can act on, and it lives twice: as Python
        module constants and as C# `const` fields. A substring check would pass while one side quietly grew
        a clause, so each side is parsed properly — `ast.literal_eval` for the Python assignments, one regex
        over the C# declaration — and the two values are compared as data. `tests/test_pup_format.py` holds
        the matching half: that the sentences reach the reports.
        """
        sentences = {}
        for node in ast.parse(self.py_format).body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name.startswith("CEILING_") and name != "CEILING":
                    sentences[name] = ast.literal_eval(node.value)
        self.assertEqual({"CEILING_NOT_READ", "CEILING_UNREADABLE", "CEILING_POINTER", "CEILING_CONTAINER"},
                         set(sentences),
                         "the Python side no longer names the four ceilings the C# side mirrors")
        pairs = {"CEILING_NOT_READ": "CeilingNotRead", "CEILING_UNREADABLE": "CeilingUnreadable",
                 "CEILING_POINTER": "CeilingPointer", "CEILING_CONTAINER": "CeilingContainer"}
        # The integrity sentences are held apart from the verdict ceilings on purpose — a digest finding
        # bounds a comparison, not a format — and they are compared here for the same reason the verdict
        # sentences are: two wordings in circulation is how "verified" arrives by accident.
        integrity = {}
        for node in ast.parse(self.py_format).body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name.startswith("INTEGRITY_CEILING_"):
                    integrity[name] = ast.literal_eval(node.value)
        self.assertEqual({"INTEGRITY_CEILING_NOT_REQUESTED", "INTEGRITY_CEILING_NOT_COMPUTED",
                          "INTEGRITY_CEILING_NOT_A_PAYLOAD", "INTEGRITY_CEILING_HASHED"}, set(integrity),
                         "the integrity ceilings are no longer four named constants on the Python side")
        integrity_pairs = {"INTEGRITY_CEILING_NOT_REQUESTED": "CeilingIntegrityNotRequested",
                           "INTEGRITY_CEILING_NOT_COMPUTED": "CeilingIntegrityNotComputed",
                           "INTEGRITY_CEILING_NOT_A_PAYLOAD": "CeilingIntegrityNotAPayload",
                           "INTEGRITY_CEILING_HASHED": "CeilingIntegrityMatched"}
        for py_name, cs_name in integrity_pairs.items():
            found = re.findall(r"public const string " + cs_name + r"\s*=\s*(.*?);\s*$", self.container,
                               re.S | re.M)
            self.assertEqual(1, len(found),
                             f"{cs_name} must be declared exactly once in PupContainer.cs: the integrity "
                             "sentences are printed by the app and written by the analyst, and two wordings "
                             "in circulation is how \"verified\" arrives by accident")
            pieces = re.findall(r'"([^"]*)"', found[0])
            self.assertEqual(integrity[py_name], "".join(pieces),
                             f"{cs_name} and {py_name} have drifted apart")
        for py_name, cs_name in pairs.items():
            # Anchored on the semicolon that ends the *statement*, not the first one in the text: three of
            # these sentences contain a `;` inside the string, and a lazy `(.*?);` stops there and returns a
            # fragment with no closing quote — which reads as "the constant is missing" rather than as the
            # half-line it is.
            declarations = re.findall(r"public const string " + cs_name + r"\s*=\s*(.*?);\s*$", self.container,
                                      re.S | re.M)
            self.assertEqual(1, len(declarations),
                             f"{cs_name} must be declared exactly once in PupContainer.cs, found "
                             f"{len(declarations)}: a second copy is a second sentence in waiting")
            # Concatenated, not joined: where C# breaks a long sentence across two literals it keeps the
            # space at the end of the first one, so inserting a separator would invent a second space.
            cs_value = "".join(re.findall(r'"([^"]*)"', declarations[0]))
            self.assertEqual(sentences[py_name], cs_value,
                             f"{cs_name} and {py_name} have drifted apart; one of the two readers is now "
                             "warning about something the other does not")
        # And the map that decides which sentence a verdict gets must be the same on both sides.
        self.assertEqual(8, len(re.findall(r"^ +[A-Z_]+: CEILING_", self.py_format, re.M)),
                         "the Python verdict-to-ceiling map no longer covers all eight verdicts")
        # Counted by *which* sentence each branch attaches, not by how many attachments exist: the first
        # draft of this line counted `"NotProven = Ceiling"` and stayed green through the very regression it
        # claimed to catch, because the pointer branch's ceiling is also a `Ceiling…` constant. An assertion
        # that passes under the mutation it names is worse than no assertion.
        self.assertEqual(1, self.container.count("NotProven = CeilingNotRead"),
                         "the no-file ceiling is attached somewhere other than the branch that decides a "
                         "path is missing: the `d33fff4` regression was the reverse of this, and both directions "
                         "leave a report bounded by the wrong sentence")
        self.assertEqual(2, self.container.count("NotProven = CeilingUnreadable"),
                         "only one of the two refusal branches carries the not-read-here ceiling; the other "
                         "silently reverts to saying the file is missing, which is a different finding")

    def test_every_absent_branch_bounds_itself_as_nothing_was_read(self):
        """The one defect the platform caught, written as a rule instead of a fix.

        `Absent` has two ways to happen in the app — `File.Exists` says no, and the open throws — and the
        default ceiling on the report is a sentence about *containers*. Leaving the first branch with the
        default was therefore not a missing warning but a wrong one, claiming a container had been looked
        at. The gate reads the branch itself, so re-inheriting the default is red here and not only on a
        hosted runner eight minutes later.
        """
        branch = re.search(r"if \(!File\.Exists\(path\)\)\s*\{(.*?)\n        \}", self.container, re.S)
        self.assertIsNotNone(branch, "the missing-path branch of PupContainer.Probe is no longer shaped as "
                                     "this gate expects — update the gate and the reader together")
        body = branch.group(1)
        self.assertIn("NotProven = CeilingNotRead", body,
                      "the absent-because-no-file branch carries the container ceiling: it states that a "
                      "container was examined when nothing was opened")
        # The two not-read branches now carry two different sentences, because they are two findings. What
        # may not come back is the third option: either branch inheriting the *container* ceiling, which is
        # a sentence about bytes that were examined.
        self.assertNotIn("CeilingContainer", body,
                         "the missing-path branch is bounded by a sentence about containers again")

        # Scope is a property of a class, not of a file, and this is the line that pays for learning it: the
        # report's default ceiling names `PupContainer.CeilingContainer` explicitly because `PupContainerReport`
        # is declared above that class in the same file. An unqualified copy compiled as nothing at all —
        # `cfd229f67` printed `CS0103: The name 'CeilingContainer' does not exist in the current context` four
        # times, on the head whose entire purpose was to fix the sentence this constant holds.
        qualified = re.search(r"public string NotProven \{ get; init; \} = (PupContainer\.)?CeilingContainer;",
                              self.container)
        self.assertIsNotNone(qualified, "the report's default ceiling is no longer declared on one line this "
                                        "gate can read; a gate that stops matching is a gate that passes, so "
                                        "this one fails rather than skipping")
        self.assertEqual("PupContainer.", qualified.group(1) or "",
                         "the default must qualify its owner class: `CeilingContainer` is declared on "
                         "`PupContainer`, below this record, and the unqualified copy is the `CS0103` that "
                         "`cfd229f67` printed four times on the head whose whole job was to fix a sentence")


class HostCpuSurfaceGateTests(unittest.TestCase):
    """Host CPUID and JIT flags are reported separately from unknown guest CPU requirements.

    The gate holds the production probe, host-only CPUID reader and the boot map to their measured scope:
    actual raw host registers may be reported, but neither they nor JIT flags can become a claim about a
    virtual CPU or the genuine system's unpublished expectations.
    """

    """A sixth case, added when the graphics row was audited, applies this rule to the sibling finding in the
    same report: the host display adapter is a fact about a window PC5 renders into, the boot map may describe
    only that, and neither may drift into a statement about a console GPU. It lives here rather than in its own
    class because the failure it prevents is identical — a probe measuring one thing while prose nearby claims
    another — and because the file it reads, `app/src/PC5.App/Platform/WindowsHostProbe.cs`, is the same report
    these cases already hold to account.
    """

    ROOT = REPO
    SURFACE = REPO / "app" / "src" / "PC5.Core" / "Diagnostics" / "HostInstructionSetSurface.cs"
    PROBE = REPO / "app" / "src" / "PC5.Core" / "Diagnostics" / "RuntimeHostProbe.cs"
    SURFACE_TESTS = REPO / "app" / "tests" / "PC5.Core.Tests" / "HostInstructionSetSurfaceTests.cs"
    CPU_INVENTORY = REPO / "app" / "src" / "PC5.Core" / "Diagnostics" / "HostCpuInventory.cs"
    CPU_INVENTORY_TESTS = REPO / "app" / "tests" / "PC5.Core.Tests" / "HostCpuInventoryTests.cs"

    @classmethod
    def setUpClass(cls) -> None:
        for path in (cls.SURFACE, cls.PROBE, cls.SURFACE_TESTS, cls.CPU_INVENTORY, cls.CPU_INVENTORY_TESTS):
            if not path.is_file():
                raise AssertionError(f"missing file the CPU gate reads: {path.relative_to(cls.ROOT)}")
        cls.surface = cls.SURFACE.read_text(encoding="utf-8")
        cls.probe = cls.PROBE.read_text(encoding="utf-8")
        cls.surface_tests = cls.SURFACE_TESTS.read_text(encoding="utf-8")
        cls.cpu_inventory = cls.CPU_INVENTORY.read_text(encoding="utf-8")
        cls.cpu_inventory_tests = cls.CPU_INVENTORY_TESTS.read_text(encoding="utf-8")
        cls.map_json = json.loads((REPO / "docs" / "architecture" / "PS5_BOOT_DEPENDENCIES.json")
                                  .read_text(encoding="utf-8"))

    def _row(self, component_id: str) -> dict:
        for row in self.map_json["components"]:
            if row["id"] == component_id:
                return row
        raise AssertionError(f"no {component_id} row in the boot map")

    def test_the_surface_owns_one_ceiling_string(self):
        """One const, referenced by the report rather than restated: the same rule the container ceilings follow."""
        declarations = re.findall(r"public const string Ceiling =\s*(.*?);\s*$", self.surface, re.S | re.M)
        self.assertEqual(1, len(declarations),
                         "the CPU surface must declare its ceiling exactly once, found "
                         f"{len(declarations)}: a second copy is a second sentence in waiting")
        text = "".join(re.findall(r'"([^"]*)"', declarations[0]))
        self.assertIn("CPUID", text)
        self.assertIn("guest", text)
        for borrowed in ("container", "pointer", "was not read"):
            self.assertNotIn(borrowed, text,
                             f"the CPU ceiling has grown the container reader's wording ({borrowed!r}); the "
                                  "two findings bound different things and a reader cannot tell them apart once "
                                  "the sentences match")
        self.assertIn("Ceiling = Ceiling,", self.surface,
                      "`Read()` no longer hands the record the constant, so a report could print a ceiling that "
                        "drifted from the one the tests quote")
        self.assertIn("NotProven = HostInstructionSetSurface.Ceiling,", self.probe,
                      "the finding prints its own paraphrase of the ceiling instead of the surface's constant")

    def test_the_probe_keeps_host_identity_generic_guest_profile_and_genuine_requirements_distinct(self):
        """Host identity, selected generic guest CPU, and genuine requirements remain separate claims."""
        names = ('Name = "cpu-features",',
                 'Name = "host-cpuid-identification",',
                 'Name = "host-instruction-sets",')
        for name in names:
            self.assertIn(name, self.probe)
        self.assertEqual(sorted(self.probe.index(name) for name in names),
                         [self.probe.index(name) for name in names],
                         "the report order must keep the unknown requirement adjacent to its host-only evidence")
        start = self.probe.index(names[0])
        host_cpuid = self.probe.index(names[1])
        host_instruction_sets = self.probe.index(names[2])
        cpu_features = self.probe[start:host_cpuid]
        cpuid_finding = self.probe[host_cpuid:host_instruction_sets]
        instruction_sets = self.probe[host_instruction_sets:]
        self.assertIn("Supported = null,", cpu_features,
                      "genuine CPU requirements remain unknown even after host CPUID became measurable")
        self.assertIn("no comparison against genuine PS5 requirements", cpu_features)
        self.assertIn("generic QEMU profile is selected independently", cpu_features)
        self.assertIn("Supported = cpuInventory.Available,", cpuid_finding,
                      "host CPUID inventory availability must not be turned into compatibility")
        self.assertIn("Evidence = cpuInventory.EvidenceLine,", cpuid_finding)
        self.assertIn("NotProven = cpuInventory.Ceiling,", cpuid_finding)
        self.assertIn("Supported = false,", instruction_sets[:1200],
                      "the host JIT flags are not a guest feature mask, even though a generic model is selected separately")
        self.assertIn("not passed through as the guest CPU mask", instruction_sets)
        self.assertIn("record-backed generic guests select a QEMU model separately", instruction_sets)
        for token in ("X86Base.CpuId", "maximumBasicLeaf >= 1", "maximumBasicLeaf >= 7",
                      "maximumExtendedLeaf >= 0x80000001", "maximumExtendedLeaf >= 0x80000004",
                      "public const string Ceiling =", "Ceiling = Ceiling,",
                      "host-only-not-a-guest-or-compatibility-result"):
            self.assertIn(token, self.cpu_inventory,
                          f"host CPUID inventory is missing a bounded-read or ceiling guard: {token}")
        for case in ("ReadsVendorAndOnlyTheBasicAndExtendedLeavesAdvertisedByTheirRoots",
                     "AZeroMaximumLeafDoesNotCauseFeatureLeavesToBeRead",
                     "NonX86OrUnavailableCpuidProducesNoFabricatedRegisterValues",
                     "ActualReadIsHostScopedBoundedAndNeverClaimsPs5Compatibility"):
            self.assertIn(case, self.cpu_inventory_tests,
                          f"synthetic/runtime CPUID regressions are missing: {case}")
        self.assertNotIn("genuine PS5 CPU compatibility = true", self.cpu_inventory_tests)

    def test_the_boot_map_prose_separates_host_measurements_from_generic_guest_evidence(self):
        """Host probes, the generic QEMU profile, and the genuine requirement gap stay distinct in the map."""
        row = self._row("cpu")
        observed = row["capability"]["observed_here"]
        row = row["attributes"]
        self.assertNotIn("PC5's own guest needs", observed,
                         "the map is back to describing a measurement of guest needs nobody takes")
        self.assertIn("CPUID", observed,
                      "the map's own ceiling sentence has to say what is still unmeasured, or it reads as a "
                      "completed comparison")
        implemented = row["implemented_in_pc5"]
        self.assertTrue(any(entry.endswith("HostInstructionSetSurface.cs") for entry in implemented["evidence"]),
                        "the JIT-enabled host ISA measurement is no longer cited")
        self.assertTrue(any(entry.endswith("HostCpuInventory.cs") for entry in implemented["evidence"]),
                        "the raw host CPUID measurement is no longer cited")
        self.assertNotIn("app_evidence.py", implemented["evidence"],
                         "the CPU row's evidence is back to citing the ceiling writer, which is about "
                         "evidence levels and not about a CPU")
        self.assertIn("host-cpuid-identification", implemented["note"])
        self.assertIn("host-instruction-sets", implemented["note"],
                      "the note no longer names both distinct findings a reader can inspect")

    def test_the_surface_asks_the_runtime_and_not_the_vector_types(self):
        """`Vector128.IsSupported` does not exist, and only a compiler can say so — so this says it locally.

        Run `46717066851` at `b8808e67f` printed `CS0117: 'Vector256' does not contain a definition for
        'IsSupported'` four times, five lines after the head that fixed the previous hosted red. The members on
        those static classes are `IsHardwareAccelerated` and `Count`; `IsSupported` belongs to the ISA classes.
        A sandbox with no .NET cannot discover that by reading documentation it does not have, but it can
        refuse the exact mistake, which is what a case like this is for: the next author who reaches for a
        vector-width `IsSupported` is told at `make check` instead of by a runner twelve minutes later.
        """
        offenders = sorted({
            path.relative_to(REPO).as_posix()
            for path in (REPO / "app" / "src").rglob("*.cs")
            if re.search(r"\bVector(?:128|256|512)\.IsSupported\b", path.read_text(encoding="utf-8"))
        })
        self.assertEqual([], offenders,
                         "the runtime has no `IsSupported` on those types (CS0117, run `46717066851`); derive "
                         "the register width from the ISA classes the surface already reads: "
                         + ", ".join(offenders))
        self.assertIn('vectorRegisterBytes = 0;', self.surface)
        self.assertIn('if (enabled.Contains("Avx512BW"))', self.surface,
                      "the width stopped being derived from the classes the report lists, so the two can "
                      "disagree about the same process")

    def test_the_surface_tests_pin_shape_rather_than_a_host(self):
        """No assertion may depend on which CPU runs the suite, and the shape still has to be checked."""
        for needle in ("EveryClassTheSurfaceClaimsToQueryIsAccountedForExactlyOnce",
                       "TheCeilingNamesCpuidAndBorrowsNoOtherSubsystemsCaveat",
                       "TheEvidenceLineIsTheSameOnTwoReadsOfOneProcess"):
            self.assertIn(needle, self.surface_tests, f"the surface lost {needle}, which is the case that "
                                                       "keeps a composed report line honest")
        self.assertNotIn('Assert.Equal(true, report.X86BaseSupported', self.surface_tests,
                         "a case now asserts a feature the runner happens to have, which fails on the other "
                         "kind of host and means nothing on this one")
        self.assertNotIn("DoesNotContain(", re.sub(r"//[^\n]*", "", self.surface_tests),
                         "an xUnit overload that varies by image version is back: §113")


    def test_the_display_adapter_row_names_the_key_it_read(self) -> None:
        """The graphics finding may claim an adapter, not an order, not a capability, and not a console.

        `GraphicsSurface()` used to walk `GetSubKeyNames()` and keep the first yield that began with `0`, while
        its meaning line said "the host's *first* display adapter reports itself as X" — a claim about registry
        ordering that the platform does not make, in the one report whose rule since §115 is that a finding
        states what it actually read. The fix is to order the class keys and to put the key in the evidence, and
        the map's `gpu` row is pinned here to the narrower statement so the two cannot drift apart again:
        `no GPU backend` stays true only if the row also says the adapter description exists.
        """
        probe = (REPO / "app" / "src" / "PC5.App" / "Platform" / "WindowsHostProbe.cs").read_text(encoding="utf-8")
        start = probe.index("private static CapabilityFinding GraphicsSurface()")
        body = probe[start:probe.index("\n    }\n", start)]

        self.assertIn("DisplayClassKey", body, "the class path is inline again, so a reader cannot see that "
                                               "there is exactly one of it")
        self.assertRegex(body, r"OrderBy\(name => name, StringComparer\.Ordinal\)",
                         "the adapter is chosen by enumeration order again, which is the assumption the "
                         "meaning line used to assert as fact")
        self.assertNotIn("int.Parse(", body, "a culture-sensitive parse was reintroduced into the ordering; "
                                             "the keys are fixed-width numerals and ordinal order is numeric order")
        self.assertIn("registry class {classIndex} DriverDesc", body,
                      "the evidence line no longer names which class it read, so the claim cannot be checked "
                      "against the registry by anyone reading the report")
        self.assertIn("no RDNA2 command stream was decoded", body,
                      "the finding's own ceiling moved, and this row is about keeping it where the reader can "
                      "see that a host adapter is not a guest GPU")

        gpu = next(c for c in self.map_json["components"] if c["id"] == "gpu")
        note = gpu["attributes"]["implemented_in_pc5"]["note"]
        self.assertEqual("none", gpu["attributes"]["implemented_in_pc5"]["state"],
                         "the map is being flattered: PC5 still has no GPU backend")
        self.assertIn("adapter", note, "the `gpu` row now says PC5 reports *nothing* about graphics, which the "
                                       "probe contradicts by printing an adapter description")
        self.assertIn("not a guest", note, "the narrowing has to travel with the fact, or the next reader "
                                            "re-widens one or the other")

class BootDependencyMapTests(unittest.TestCase):
    """The per-component dependency map, gated as data.

    The document exists to make one specific error expensive: answering one of eight attributes and letting
    a reader infer the other seven. A prose table cannot be held to that, so the table is generated from a
    table in `tools/boot_dependencies.py` and every rule below is a check on the generated JSON. The point
    is not a tidy file: rows 3 and 6 are closed by policy, and a gate is what keeps a future campaign from
    quietly re-opening them by editing a sentence.
    """

    REPO = Path(__file__).resolve().parents[1]
    MAP = REPO / "docs" / "architecture" / "PS5_BOOT_DEPENDENCIES.json"
    DOC = REPO / "docs" / "architecture" / "PS5_BOOT_DEPENDENCIES.md"
    TOOL = REPO / "tools" / "boot_dependencies.py"
    MATRIX = REPO / "docs" / "architecture" / "COMPATIBILITY_READINESS.json"
    CHAIN = REPO / "docs" / "playstation" / "BOOT_FEASIBILITY.md"

    @classmethod
    def setUpClass(cls):
        for path in (cls.MAP, cls.DOC, cls.TOOL, cls.MATRIX, cls.CHAIN):
            if not path.exists():
                raise unittest.SkipTest(f"{path.relative_to(cls.REPO)} is not in the checkout")
        cls.doc = json.loads(cls.MAP.read_text(encoding="utf-8"))
        cls.tool = cls.TOOL.read_text(encoding="utf-8")
        cls.matrix = json.loads(cls.MATRIX.read_text(encoding="utf-8"))

    def _states(self):
        for component in self.doc["components"]:
            for name, attribute in component["attributes"].items():
                yield component, name, attribute

    def test_the_document_is_the_tools_own_output(self):
        """A generated file that nobody regenerates is a second source of truth, and it always loses.

        `--check` re-renders from the table and compares text, so an edit to the Markdown alone — the
        tempting kind, five minutes before a report — fails here and on the same rule in CI.
        """
        result = subprocess.run([sys.executable, str(self.TOOL), "--check"], cwd=self.REPO,
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(0, result.returncode,
                         "the committed map is not what the tool writes: " + (result.stdout + result.stderr)[-400:])

    def test_every_row_carries_all_eight_attributes_with_a_state_and_a_note(self):
        attributes = tuple(self.doc["attributes"])
        self.assertEqual(8, len(attributes), "the campaign asked for eight attributes; the count is the spec")
        vocabulary = {key: set(value) for key, value in self.doc["vocabulary"].items()}
        self.assertEqual(set(vocabulary), set(attributes), "an attribute has no vocabulary, or has an extra one")
        for component, name, attribute in self._states():
            with self.subTest(row=component["id"], attribute=name):
                self.assertEqual({"state", "note", "evidence"}, set(attribute),
                                 "an attribute grew a field no rule reads")
                self.assertIn(attribute["state"], vocabulary[name],
                              f"{component['id']}.{name} uses a state the vocabulary does not allow")
                self.assertTrue(attribute["note"].strip(), f"{component['id']}.{name} has a state and no reason")
        for component in self.doc["components"]:
            with self.subTest(component["id"]):
                # Compared as sets: the JSON is written with sorted keys, so the *file's* order is
                # alphabetical and only the document's `attributes` list carries the order the campaign
                # asked for. Requiring the rendered order would pin the encoder, not the data.
                self.assertEqual(set(attributes), set(component["attributes"]),
                                 "a row dropped an attribute or invented one")

    def test_every_cited_evidence_path_exists(self):
        """A citation that rots is worse than none, because it still reads like a source.

        The paths are checked here as well as in the generator so the rule survives someone running only the
        test suite: the generator's `--check` is a rendering comparison, and this is the one that notices a
        file that moved.
        """
        missing = []
        for component, name, attribute in self._states():
            for path in attribute["evidence"]:
                if not (self.REPO / path).exists():
                    missing.append(f"{component['id']}.{name}: {path}")
        self.assertEqual([], missing, "evidence paths in the map no longer resolve")

    def test_a_link_that_is_not_public_may_not_be_marked_implemented(self):
        """The exact drift this document exists to block, written as an implication.

        `publicly_established: not-established` next to `implemented_in_pc5: partial` is the sentence "we
        built something against our own guess". Where a row is genuinely in that shape — PC5 boots *its own*
        platform initialisation, which the console's does not resemble — the row says so in the note, and the
        rule allows only `none` for the two attributes that describe the console's behaviour.
        """
        offenders = []
        for component in self.doc["components"]:
            attributes = component["attributes"]
            if (attributes["publicly_established"]["state"] == "not-established"
                    and attributes["implemented_in_pc5"]["state"] != "none"):
                offenders.append(component["id"])
        self.assertEqual([], offenders,
                         "rows claiming implementation against an unpublished contract: " + ", ".join(offenders))

    def test_a_row_needing_silicon_and_a_secret_is_not_lawfully_reproducible(self):
        """The policy row, enforced structurally.

        The condition is deliberately the conjunction: needing console hardware alone does not make a
        sub-investigation unlawful (reading a host's storage is legal and useful), and needing a secret alone
        does not either (the *pointer* to the secret is public). A row that needs both, and still says
        `lawfully_reproducible: yes`, has quietly changed what it means to reproduce something.
        """
        for component in self.doc["components"]:
            attributes = component["attributes"]
            both = (attributes["needs_hardware"]["state"] == "yes"
                     and attributes["needs_proprietary"]["state"] == "yes")
            with self.subTest(component["id"]):
                if both:
                    self.assertNotEqual("yes", attributes["lawfully_reproducible"]["state"],
                                        "lawful reproduction of this row would mean obtaining the console's "
                                        "secret, which the project rules out regardless of capability")

    def test_the_capability_rows_name_what_is_unknown_as_unknown(self):
        """Four rows carry a capability model; each one has to admit the half it cannot see.

        The check is a substring test on purpose. A capability model for a kernel nobody has read is only
        honest while it says so, and "unknown" is the word a reader carries away. Replacing it with a
        confident number is exactly the edit this assertion is written to make fail.
        """
        self.assertEqual(list(self.doc["capability_rows"]),
                         [c["id"] for c in self.doc["components"] if "capability" in c],
                         "a row grew or lost its capability block without the document saying so")
        declared = re.search(r"UNKNOWN_MARKERS = \(([^)]*)\)", self.tool, re.S)
        self.assertIsNotNone(declared, "the unknown-vocabulary could not be read from the tool; a gate that "
                                       "cannot find its list is a gate that passes")
        markers = tuple(word.lower() for word in re.findall(r'"([^"]+)"', declared.group(1)))
        self.assertGreaterEqual(len(markers), 3, "the unknown-vocabulary is too short to mean anything")
        for component in self.doc["components"]:
            if "capability" not in component:
                continue
            with self.subTest(component["id"]):
                for key in self.doc["capability_keys"]:
                    self.assertTrue(component["capability"][key].strip(), f"empty {key}")
                if component["attributes"]["publicly_established"]["state"] != "established":
                    required = component["capability"]["required_by_the_genuine_system"].lower()
                    self.assertTrue(any(marker in required for marker in markers),
                                    f"{component['id']} states a requirement for software nobody has read, "
                                    "without saying that the requirement is not public")

    def test_the_chain_covers_every_step_the_feasibility_document_numbers(self):
        """The two documents describe one chain, and this is the only thing keeping them one chain.

        The step numbers are read out of the prose table's first column, so a renumbering there has to be
        followed here or the gate says so. The reverse direction — a map row invented without a chain step —
        cannot happen: `chain_step` is required and must land inside the prose table's range.
        """
        text = self.CHAIN.read_text(encoding="utf-8")
        section = text.split("## 1. The dependency chain", 1)[1].split("## 2.", 1)[0]
        steps = {int(row) for row in re.findall(r"^\|\s*(\d+)\s*\|", section, re.M)}
        self.assertGreaterEqual(len(steps), 8, "the prose chain shrank; the map and the chain are not one thing")
        mapped = {component["chain_step"] for component in self.doc["components"]}
        self.assertEqual(steps, mapped,
                         f"the map and the chain disagree: only in the map {sorted(mapped - steps)}, "
                         f"only in the chain {sorted(steps - mapped)}")

    def test_the_level_is_mirrored_and_not_owned(self):
        """The ceiling has exactly one owner, and it is not this file."""
        self.assertEqual(self.matrix["level"], self.doc["level"],
                         "the dependency map carries a progress level of its own, which is a second ceiling "
                         "for someone to pick the flattering one of")

    def test_the_document_refuses_to_become_a_score(self):
        """No aggregates, at any depth, under any name.

        The campaign's rule is ten separate measurements and never one percentage. A `totals` field would be
        convenient, and convenience is how an average creeps in: 1 of 12 links "implemented" reads as 8%
        towards booting a console, which is a number with no meaning attached to it.
        """
        banned = {"totals", "total", "score", "percent", "percentage", "progress", "completion", "summary"}

        def walk(node, path=""):
            if isinstance(node, dict):
                for key, value in node.items():
                    self.assertNotIn(key.lower(), banned, f"{path}{key} is an aggregate; this file may not have one")
                    walk(value, f"{path}{key}.")
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    walk(value, f"{path}{index}.")

        walk(self.doc)

    def test_the_rendered_table_has_one_row_per_component(self):
        """The Markdown is a rendering, so its row count is a fact about the generator, not prose to trust."""
        lines = self.DOC.read_text(encoding="utf-8").splitlines()
        matrix = lines.index(next(line for line in lines if line.startswith("| Link |")))
        rows = 0
        for line in lines[matrix + 2:]:
            if not line.startswith("|"):
                break
            rows += 1
            self.assertEqual(len(line.split("|")) - 2, 1 + len(self.doc["attributes"]),
                             "a table row lost a column, which in Markdown means a cell silently moved left")
        self.assertEqual(len(self.doc["components"]), rows,
                         f"the rendered table has {rows} rows for {len(self.doc['components'])} components")


class CompatibilityReadinessGateTests(unittest.TestCase):
    """The machine-readable readiness matrix, gated as data rather than trusted as prose.

    The matrix exists to make one kind of mistake impossible: raising one dimension because another
    succeeded. A page can say "the dimensions are independent" and be false; a file with twelve named
    forbidden inferences and a per-dimension evidence list can be *checked*, which is why this class
    reads the JSON the way the app reads it. Every case below is a rule the matrix would break if a
    future campaign quietly made an answer easier to over-read.
    """

    REPO = Path(__file__).resolve().parents[1]
    MATRIX = REPO / "docs" / "architecture" / "COMPATIBILITY_READINESS.json"
    LEDGER = REPO / "docs" / "research" / "SOURCE_LEDGER.md"
    FINDINGS = REPO / "docs" / "research" / "PUP_FORMAT_FINDINGS.md"
    EVIDENCE = REPO / "docs" / "evidence" / "2026-12-01-pup-identity" / "record.json"

    @classmethod
    def setUpClass(cls):
        for path in (cls.MATRIX, cls.LEDGER, cls.FINDINGS, cls.EVIDENCE):
            if not path.exists():
                raise unittest.SkipTest(f"{path.relative_to(cls.REPO)} is not in the checkout")
        cls.matrix = json.loads(cls.MATRIX.read_text(encoding="utf-8"))
        cls.evidence_record = json.loads(cls.EVIDENCE.read_text(encoding="utf-8"))

    def test_every_dimension_can_be_checked_rather_than_believed(self):
        dimensions = self.matrix["dimensions"]
        self.assertEqual(10, len(dimensions), "the dimension count moved: the matrix and the campaign brief disagree")
        ids = [d["id"] for d in dimensions]
        self.assertEqual(len(ids), len(set(ids)), "two dimensions share an id")
        for dimension in dimensions:
            with self.subTest(dimension["id"]):
                for key in ("statement", "state", "acceptance_criteria", "evidence", "next_dependency",
                            "ceiling_at_this_state"):
                    self.assertIn(key, dimension, f"no {key}")
                self.assertTrue(dimension["acceptance_criteria"], "acceptance criteria with no criteria")
                self.assertTrue(dimension["next_dependency"].strip(), "a next dependency that defers nothing")
                self.assertEqual("application-builds (E1)", dimension["ceiling_at_this_state"],
                                 "a dimension claims a ceiling the ceiling owner has not granted")
                for path in dimension["evidence"]:
                    resolved = self.REPO / path
                    self.assertTrue(resolved.exists(), f"evidence path does not exist: {path}")

    def test_ready_to_boot_stays_false_and_stays_underived(self):
        """The field is present so its derivation can be refused; the refusal is the assertion."""
        flag = self.matrix["ready_to_boot"]
        self.assertFalse(flag["value"])
        self.assertTrue(flag["derivation"].startswith("none"), "a derivation appeared for the boot flag")
        text = self.MATRIX.read_text(encoding="utf-8")
        for forbidden in ("hash_match => ", "-> true", "=> true"):
            self.assertNotIn(forbidden, text, f"the matrix now computes a claim from an input: {forbidden!r}")

    def test_the_forbidden_inferences_are_pairs_of_claims_not_prose(self):
        pairs = self.matrix["forbidden_inferences"]
        self.assertGreaterEqual(len(pairs), 10, "the list shrank below the claims this project had to retract")
        for pair in pairs:
            self.assertEqual(2, len(pair), "an inference with only one half is a sentence, not a pair")
            self.assertTrue(all(isinstance(half, str) and half.strip() for half in pair))

    def test_the_ceiling_is_mirrored_and_not_owned(self):
        """One owner for the ceiling; the matrix copies it, and the copy is checked against the original."""
        self.assertEqual(self.matrix["level"], "application-builds (E1)")
        tool = (self.REPO / "tools" / "app_evidence.py").read_text(encoding="utf-8")
        self.assertIn('MAXIMUM_CLAIM = "application-builds (E1); no guest of any kind ran here"', tool,
                      "the ceiling owner changed and the matrix was not regenerated")

    def test_the_pup_dimension_matches_the_measured_record(self):
        """The matrix may not read more favourably than the record it cites.

        Aimed at the specific temptation this campaign created: a store attestation is a real advance, and
        an advance in *availability* is not an advance in *understanding*. So the dimension's state is
        compared with the verdict the tool actually produced.
        """
        dimension = next(d for d in self.matrix["dimensions"] if d["id"] == "pup_verification")
        self.assertEqual("pointer-only", self.evidence_record["container_verdict"])
        self.assertFalse(self.evidence_record["payload_available_in_this_checkout"])
        self.assertIs(None, self.evidence_record["firmware_version_verified"])
        self.assertIn("attested", str(self.evidence_record.get("size_status", "")))
        self.assertIn("partially-met", dimension["state"])
        for word in ("payload verified", "firmware confirmed", "ready to boot"):
            self.assertNotIn(word, json.dumps(dimension), f"the dimension asserts {word!r}")

    def test_the_format_dimension_records_the_boundary_it_hitting(self):
        dimension = next(d for d in self.matrix["dimensions"] if d["id"] == "format_understanding")
        self.assertIn("met-for-what-is-documentable", dimension["state"])
        joined = json.dumps(dimension)
        for phrase in ("mutation-proved", "same verdict", "encrypted"):
            self.assertIn(phrase, joined, f"the dimension no longer names its own limit: {phrase}")

    def test_the_ledger_grades_every_source_it_relies_on(self):
        """A claim with no graded row is a claim with no provenance, whatever the prose says."""
        ledger = self.LEDGER.read_text(encoding="utf-8")
        graded = re.findall(r"^\| \d+ \|", ledger, re.M)
        self.assertGreaterEqual(len(graded), 12, "the ledger shrank below the campaign's claims")
        for confidence in ("high", "medium", "low", "suspicion"):
            self.assertIn(confidence, ledger, f"the ledger no longer uses {confidence}")
        # The row that must exist: a claim considered and refused, so it stays refused.
        self.assertIn("excluded from every status line", ledger)


class LaunchEvidenceTests(unittest.TestCase):
    # Historical evidence keeps the case names that existed when it was recorded. A renamed current
    # assertion is connected here rather than rewriting the evidence artifact as though it were rerun.
    CASE_NAME_ALIASES = {
        "test_the_csharp_integrity_enum_and_the_python_states_are_one_to_one":
            "test_the_python_integrity_states_map_to_csharp_and_local_refusals_are_explicit",
        "test_the_compiled_payload_carries_the_nonce_and_two_separate_lines":
            "test_the_compiled_payload_carries_the_nonce_and_three_separate_lines",
        "test_the_boot_map_prose_describes_the_measurement_that_exists":
            "test_the_boot_map_prose_separates_host_measurements_from_generic_guest_evidence",
        "test_the_probe_adds_a_measured_row_without_weakening_the_unknown_one":
            "test_the_probe_keeps_host_identity_generic_guest_profile_and_genuine_requirements_distinct",
        "test_an_emulator_is_accepted_on_its_banner_and_never_on_its_name":
            "test_qemu_provisioning_is_pinned_and_validates_the_installed_executable",
        "test_the_emulator_refusal_names_the_absent_locations_as_well_as_the_rejected_ones":
            "test_qemu_provisioning_refusal_records_measured_integrity_facts_and_stays_fatal",
    }

    @staticmethod
    def step_body(text, name):
        """One step's `run:` block, found by step name.

        Every gate in this class used to re-type the search regex, which meant a change to the
        workflow's indentation silently turned an assertion into a comparison against `None` — and a
        `None` body makes `assertIn` pass on a step that has been deleted.
        """
        m = re.search("  - name: " + re.escape(name) + r"[^\n]*\n(.*?)(?=\n      - name: )", text, re.S)
        assert m, "no step named %r in the Windows job" % name
        return m.group(1)


    """The headless launch path, and the two claims it must keep apart.

    Before these existed, the Windows job's most capable statement was that a compiler accepted the
    code and a suite passed. Nothing in the repository could tell "the process did not start", "it
    started and died in the bootstrap", and "it started and initialized its services" — and a single
    `exit 0` from a GUI executable flattens all three. The gates below hold the seam that separates
    them: the application's own marker in its own log, and nothing else, counts as initialization.
    """
    def test_the_guest_claim_block_is_filed_whole_because_the_annotation_channel_caps_at_ten(self) -> None:
        """A truncated evidence channel has to be measurable, and the measurement has to be in the repo.

        The service keeps ten annotations per step, and the guest job's claim block is longer than ten lines, so
        the readable copy of the run's own verdict loses its tail — on every run, red or green, which is why
        reading the annotations alone once reported a boot claim as complete when two of its thirteen items were
        simply absent. The fix is not to compress the claim to fit a limit nobody here controls: it is to keep the
        whole block, file it, and print its line count and digest from a step with fresh budget, so a reader can
        tell how much the channel dropped. This gate pins the four parts that make that true, because each one is
        separately removable without any test noticing — and a silently-removable evidence path is the failure
        this file exists for.
        """
        text = WORKFLOW.read_text(encoding="utf-8")
        claim = self.step_body(text, "Say what this job proved, and what it did not")
        self.assertIn("$script:claim += $line", claim,
                      "the claim step has to accumulate what it prints: printing alone is what the cap truncates")
        self.assertIn("build/guest-boot/claim.txt", claim,
                      "and it has to file the accumulation under the directory this job already treats as evidence")
        self.assertIn("Set-Content -LiteralPath $claimFile", claim,
                      "the whole-block write, not another annotation")

        digest = self.step_body(text, "Say how many lines the annotation channel could not carry")
        self.assertIn("$sha = (Get-FileHash -LiteralPath $claimFile -Algorithm SHA256).Hash", digest,
                      "the digest is what makes the truncation checkable against the artifact")
        self.assertIn("$($lines.Count)", digest,
                      "the line count has to be measured in the step, not written into it: a literal is how a "
                      "count survives a change that made it false")
        self.assertIn("no build/guest-boot/claim.txt", digest,
                      "and a job that said the thing without filing it has to say that, rather than go green quietly")
        self.assertIn("claim_lines=", digest, "the step exports the count, so a later step can gate on it")
        self.assertNotIn("::notice::claim block filed whole: 14", digest,
                         "no annotation may hardcode how many lines there are")

        marker = "name: Upload the claim block"
        self.assertIn(marker, text,
                      "the complete block needs an upload step of its own; the job's other upload runs before the claim")
        # `step_body` stops at the next `- name:`, and this step is last in the job, so its body is read as the tail.
        body = text[text.index(marker):]
        self.assertIn("name: pc5-app-guest-claim", body, "under a name a reader of the run can ask for")
        self.assertIn("build/guest-boot/claim.txt", body, "and carrying exactly the file the claim step wrote")
        self.assertIn("if-no-files-found: error", body,
                      "a job that filed nothing must not be able to finish green on the strength of an empty upload")
        self.assertIn("steps.exe.conclusion != ''", body,
                      "and it follows the existing upload's guard, so a job that never named a binary is not "
                      "answered with a second failure about missing files")
    def test_the_launch_step_quotes_the_way_powershell_parses(self):
        """Four silent red runs were a quoting error in the step, not a defect in PC5.

        A backtick in PowerShell escapes the next character; it does not quote a string. A
        backtick-wrapped operand with no spaces in it parses by luck, and one with a space in it
        aborts the whole script before line one runs. The consequence is the residue this project
        kept getting: the step is red, its only annotation is `Process completed with exit code 1`,
        and the result file it was supposed to write does not exist.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        body = self.step_body(run, "Launch PC5.exe headlessly")
        bt = chr(96)
        # Comments are scanned out: a backtick in prose cannot break a parse, and pairing them across
        # lines would make this rule fire on English rather than on PowerShell.
        code = "\n".join(l for l in body.split("\n") if not l.strip().startswith("#"))
        for span in re.findall(re.escape(bt) + "[^" + re.escape(bt) + "\n]*" + re.escape(bt), code):
            self.assertNotIn(" ", span.strip(bt),
                             "the launch step wraps a bare word containing a space in backticks, which "
                             "PowerShell cannot parse; quote the operand with single characters instead: "
                             + repr(span))
        for operand in ("-Pattern " + chr(39) + "pc5.selfcheck.result" + chr(39) + " -SimpleMatch",
                        "-like " + chr(39) + "*pc5.selfcheck.result ok*" + chr(39)):
            self.assertIn(operand, body,
                          "the marker has to be read as a literal string, and only single quotes are "
                          "both literal and parseable: " + operand)
        # One step further than the two operands this repository actually stumbled on: any line of the
        # step whose single quotes do not balance cannot parse, and a step that cannot parse reports
        # nothing at all. Counting quotes is not a PowerShell parser, so the rule is deliberately narrow
        # — lines with an odd number of them, ignoring the ones that are only comment or double-quoted
        # text, which is where a stray `'` from an edit tends to appear.
        sq = chr(39)
        for n, line in enumerate(body.split("\n"), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.count(sq) % 2:
                self.fail(f"launch step line {n} has an unbalanced single quote, so the script cannot "
                          f"parse and the step will file nothing: {stripped[:70]!r}")

    def test_no_pwsh_message_interpolates_a_bare_variable_before_a_colon(self):
        """Run `46237827081` is the parse gate paying for itself, and this gate is the local half of it.

        Three of the step'  "s message strings read `Say "… at $exePathFile: the deliverable step …"`. In a
        PowerShell double-quoted string `$name:` opens a *scope-qualified* variable reference, so a colon
        followed by a space is not punctuation — it is a malformed reference, the script does not parse, and
        the step files nothing. That is the same silence the backtick produced (`EXP-AH`), reached from the
        other direction, and it survived four runs until a step was added that asks the runner'  "s own
        parser. This assertion is the version that can run here: it flags a `$name` immediately followed by
        `:` and then anything that cannot continue a variable name, inside a double-quoted string, on a
        non-comment line of any `pwsh` block. It deliberately ignores `$label::`, where the next character is
        another colon, because the workflow-command idiom uses that form and hosted runs prove it parses.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        bad = []
        for n, line in enumerate(run.split("\n"), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            for quoted in re.findall(r'"[^"]*"', line):
                for m in re.finditer(r"\$[A-Za-z_][A-Za-z0-9_]*:[^A-Za-z0-9_{:]", quoted):
                    bad.append((n, m.group(0)))
        self.assertEqual([], bad,
                         "PowerShell reads `$name:` as a scoped variable, so a colon after a bare "
                         "interpolation inside double quotes aborts the parse and the step reports nothing; "
                         "brace it — `${out}` — or move the colon outside the string")

    @staticmethod
    def _pwsh_blocks(text):
        """Every `run: |` body belonging to a `shell: pwsh` step, with its first line number.

        A step is skipped rather than guessed at: `shell: bash` blocks are scanned by the same three rules in
        `EXP-AH`'s own way, and a PowerShell-shaped check applied to a bash script produces a false alarm about a
        `case` pattern. The indentation it reads is the shape both jobs are written in, which is also what
        `step_body` above depends on: one convention, three readers of it.
        """
        lines = text.splitlines()
        blocks, cur, indent, shell = [], None, 0, None
        for n, ln in enumerate(lines, 1):
            shell_at = re.match(r"^\s*shell:\s*(\S+)\s*$", ln)
            if shell_at:
                shell = shell_at.group(1)
            opener = re.match(r"^(\s*)run: \|\s*$", ln)
            if opener:
                if cur is not None and cur[2] == "pwsh":
                    blocks.append(cur)
                cur, indent = ([], n, shell), len(opener.group(1))
                continue
            if cur is None:
                continue
            if ln.strip() and (len(ln) - len(ln.lstrip())) <= indent:
                if cur[2] == "pwsh":
                    blocks.append(cur)
                cur = None
            else:
                cur[0].append(ln)
        if cur is not None and cur[2] == "pwsh":
            blocks.append(cur)
        return [(b[0], b[1]) for b in blocks]

    @staticmethod
    def _mask_pwsh(script):
        """`script` with every string body and comment replaced by spaces, quote characters kept.

        Everything portable about the PowerShell checks in this class comes from reading the script the way the
        parser roughly does: a `'` inside `"…"` is literal text, a `#` inside a string is not a comment, and a
        doubled quote inside a single-quoted string is one character. Getting that backwards is how a check
        written to find a quote bug ends up reporting one.
        """
        out, i, n = [], 0, len(script)
        while i < n:
            char = script[i]
            if char == "#" and (i == 0 or script[i - 1] in "\n \t;("):
                end = script.find("\n", i)
                end = n if end < 0 else end
                out.append(" " * (end - i))
                i = end
                continue
            if char in "\"'":
                j = i + 1
                while j < n and script[j] != char:
                    if char == '"' and script[j] == "`":
                        j += 1
                    if script[j] == "\n":
                        break
                    j += 1
                out.append(char + " " * max(0, j - i - 1) + (char if j < n and script[j] == char else ""))
                i = j + 1
                continue
            out.append(char)
            i += 1
        return "".join(out)

    def test_pwsh_blocks_hold_the_three_things_a_parser_would_reject(self):
        """Three structural rules over every PowerShell step in the workflow, checked here because no host can check them.

        The reason is RUN 30's fourth attempt (`46461278388` push, `46461298572` PR, at `48b60d836`): the step
        written to report parse errors could not itself parse — `Add-Content -Value 'parsed=' + $blocks.Count`
        puts a bare `+` where a command argument ends, so the block was rejected, no statement ran, no annotation
        was filed, and the job's only substantive red was the artifact step complaining about files that never
        existed. A step that cannot parse cannot report that about itself, so the check has to live somewhere that
        runs without a runner: here.

        The three rules are the three hazards this branch has actually hit, all of them invisible to a
        line-at-a-time regex unless strings and comments are masked first: an unbalanced quote, bracket or brace
        in a block; an operator left in command-argument position by an unparenthesised expression; and — kept as
        a second assertion rather than a repeat — the possessive that closes a single-quoted string, whose own
        case is `test_no_pwsh_single_quoted_string_is_closed_by_a_possessive`.
        """
        text = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        blocks = self._pwsh_blocks(text)
        self.assertGreater(len(blocks), 10,
                           f"only {len(blocks)} pwsh blocks were read; the guest job alone has 10, so the "
                           "extraction is not seeing the file and a pass here would certify nothing")
        quotes = chr(39) + chr(34)   # the two quote characters, named rather than nested: this pattern
        argument_operator = re.compile("-\w+\s+[" + quotes + "] *[" + quotes + "]\s*[+*/-]\s")
        bad = []
        for script, first in blocks:
            masked = self._mask_pwsh("\n".join(script))
            for a, c in (("\(", "\)"), ("\{", "\}"), ("\[", "\]")):
                if masked.count(a) != masked.count(c):
                    bad.append(f"line {first}: unbalanced {a}({c}")
            if masked.count("'") % 2:
                bad.append(f"line {first}: an odd number of single quotes")
            for offset, line in enumerate(masked.splitlines()):
                if argument_operator.search(line):
                    bad.append(f"line {first + offset}: a command argument is followed by an operator, so the "
                               "argument ends at the literal and the parser rejects the block -- parenthesise it")
        self.assertEqual([], bad, "; ".join(bad[:8]) if bad else "clean")

    def test_the_image_step_parses_what_the_builder_actually_prints(self):
        """Every pattern this job uses to read the builder's record, run against a record the builder wrote.

        Run `46509046726` built the image, passed the builder's own `--check`, and then reported that no nonce could
        be read — because the step asked for `[0-9a-f]{32}` where `tools/guest_image.py` derives sixteen hex digits
        (the width every bundle in `docs/evidence/real-guest/` carries, `bd373591f7400efa` among them). That was the
        whole of the defect. An earlier draft of this case also asserted that the step's pattern had carried a doubled
        backslash, inferred from an annotation printing `\s` -- which is that annotation's own JSON escaping, not the
        file's bytes; `git show 4d513ab` line 2052 reads `"nonce":` then one backslash, `s`, a star, and a working
        escape class. The claim is retracted where it was printed and the check below stays, because a doubled
        backslash inside a single-quoted PowerShell string is a genuine trap for whoever edits next -- a rule, not a
        recovered fact. A parser that matches nothing and a parser that matches too little both print an empty string,
        which is why the patterns are not restated here: they are
        extracted from the workflow and applied to the output of the real tool, which is the only arrangement in which
        an edit to either side breaks a test instead of a hosted run.
        """
        text = WORKFLOW.read_text(encoding="utf-8")
        start = text.index("      - name: Build the guest image with PC5")
        body = text[start:text.index("\n      - name: ", start + 10)]
        code = "\n".join(l for l in body.splitlines() if not l.strip().startswith("#"))
        self.assertNotIn("{32}", code,
                         "the step must not settle a nonce's width in advance: the builder owns that field, and an "
                         "invented width is what refused a good image on run `46509046726`")
        self.assertIn("--print-env", code,
                      "the nonce is asked for where it is defined, in the emission the harness hands to `dotnet test`")
        # Either quote style, because the nonce pattern has to be double-quoted in PowerShell -- its own text
        # contains the single quotes that delimit the value in the builder's `export X='…'` line.
        patterns = [m.group(2) for m in re.finditer(r"\[regex\]::Match\([^,]+, ([\x22\x27])(.+?)\1\)", code)]
        self.assertEqual(2, len(patterns),
                         f"expected the nonce and completion-line patterns to be readable in the step, got {patterns}")
        for pattern in patterns:
            self.assertNotIn("\\\\", pattern,
                             f"a doubled backslash in {pattern!r} is a literal backslash to .NET, not an escape "
                             f"class; the image step never carried one (see the retraction in §94), and this "
                             f"assertion guards the next edit rather than correcting the last")
        self.assertIn("PC5_GUEST_NONCE", patterns[0], "the first read is the builder's own export line")
        self.assertIn("expected_line", patterns[1], "the second is the record's completion line")

        import shutil
        import subprocess
        import sys
        import tempfile

        if not shutil.which("gcc"):
            self.fail("this case is the correspondence between the step and the builder; without a compiler it cannot "
                      "produce a record, so the suite requires gcc rather than skipping the check into silence")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kernel = root / "vmlinuz-6.6.134-0-virt"
            kernel.write_bytes(_bzimage_with_banner())
            run = [sys.executable, str(REPO / "tools" / "guest_image.py")]
            built = subprocess.run([*run, "--out", str(root / "guest"), "--kernel", str(kernel)],
                                   capture_output=True, text=True, check=False)
            self.assertEqual(0, built.returncode, built.stdout + built.stderr)
            printed = subprocess.run([*run, "--out", str(root / "guest"), "--print-env"],
                                     capture_output=True, text=True, check=False)
            self.assertEqual(0, printed.returncode, printed.stdout + printed.stderr)
            record = (root / "guest" / "guest-evidence.json").read_text(encoding="utf-8")
            nonce = re.search(patterns[0], printed.stdout)
            self.assertIsNotNone(nonce, "the step's nonce pattern matched nothing in the builder's real output")
            line = re.search(patterns[1], record)
            self.assertIsNotNone(line, "the step's completion-line pattern matched nothing in a real record")
            self.assertRegex(nonce.group(1), r"^[0-9a-f]{16,}$",
                             "and the value it yields is one the step accepts rather than refuses")
            self.assertIn(f"nonce={nonce.group(1)} bootid=", line.group(1),
                          "the record's completion line carries the nonce the step read, which is the property a "
                          "launch depends on and the only one worth asserting here")

    def test_the_kernel_step_asks_the_builder_instead_of_reading_bytes_itself(self):
        """Run `46483729943` provisioned a QEMU, downloaded a third-party kernel, and refused the kernel on a
        three-byte test the step had typed for itself: bytes at 0x202 compared against `HDR`, where the boot
        protocol writes `HdrS`. The file was almost certainly fine -- and the step that invented the test also
        wrote that the builder reads the same header, which is a claim about another program's code that turned
        out to be false: `kernel_version` looks for a version string in a window, not for a signature. Two
        implementations of one rule is not redundancy, it is a disagreement waiting to be filed as a red run, so
        the question goes to `--identify-kernel`, and this case keeps it there: the step must ask, must carry the
        answer into its outputs, must refuse on the tool's exit code and on its own digest disagreeing with the
        tool's, and must not read header bytes at an offset anywhere in its own script.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        m = re.search(r"  - name: Provision a third-party Linux kernel[^\n]*\n(.*?)(?=\n      - name: )",
                      run, re.S)
        self.assertIsNotNone(m, "no kernel provisioning step")
        body = m.group(1)
        self.assertIn("--identify-kernel", body, "the identity question is asked of the tool that builds")
        # Comments stay: the sentence "this step used to compare bytes at 0x202 against `HDR`" is the reason
        # the rule exists, and a gate that deletes the record of a mistake is how the mistake comes back. The
        # code is what must not read offsets.
        code = [l for l in body.splitlines() if not l.strip().startswith("#")]
        code_text = "\n".join(code)
        # An offset literal may *describe* and may not *decide*. The step must not carry a second identity rule
        # (that is what run `46483729943` was: bytes at 0x202 compared against a mistyped signature, refusing a
        # file the builder never judges that way), and it must be allowed to quote the boot-protocol window into a
        # refusal, because the harness's own E2 record at `981a2733f` names the runner's kernel by `filename`
        # rather than by the header -- so a header that says nothing is a common fact about real kernels and the
        # bytes, not the reader's confidence, are what a reviewer needs to see to judge a refusal.
        decides = re.compile(r"-eq\b|-ne\b|-match\b|-lt\b|-gt\b|-le\b|-ge\b|-and\b|-or\b|-not\b|if\s*\(")
        for line in code:
            for offset in ("0x202", "0x201", "0x1f1", "0x236", "0x1ff"):
                if offset in line.lower():
                    allowed = (".Seek(" in line or line.strip().startswith('"') or "+=" in line)
                    self.assertTrue(allowed and not decides.search(line),
                                    f"an offset literal is used to decide, not to describe: {line.strip()[:100]}")
        for field in ("version=", "identity_source=", "sha256=", "bytes=", "path="):
            self.assertIn(field, body, f"the step must file the {field[:-1]} it was given, not display it")
        self.assertIn("Get-FileHash", body, "and read the file once more itself, so a change between the two "
                                            "readings is a red rather than a booted mystery")
        self.assertRegex(body, r"\$identityExit -ne 0", "the tool's refusal has to become the step's refusal")
        # Run `46489234210` is why the refusal must carry the file and not only the verdict: it said the builder
        # could not name the path, and left the size, the digest and the leading bytes -- the three facts that tell
        # an error page from a real kernel this tool's reading rule cannot name -- in an artifact nobody can read.
        self.assertIn("$said", body, "the tool's own report is quoted into the error annotation, so the reason "
                                     "survives the log")
        self.assertIn("$head", body, "and the first bytes of the file are quoted with it, because kind and size "
                                     "are the difference between a mirror that served HTML and a kernel that this "
                                     "tool cannot name")
        self.assertIn("::notice::fetched", body, "and the size is filed on arrival, before any verdict is reached")
        # The window is the half that separates "a Linux kernel whose version field is empty" from "not a Linux
        # kernel", which the leading bytes alone cannot do -- and the harness's own E2 record at `981a2733f` names
        # the runner's kernel by *filename*, proving the header field is not a reliable source on modern distro
        # builds, so a refusal must show the bytes rather than argue about them.
        self.assertIn("0x1f1", code_text,
                      "the refusal must quote the boot-protocol window, not only the file's start")
        self.assertIn("$window", code_text,
                      "and carry it into both the annotation and the refusal log")
        self.assertGreaterEqual(body.count("Add-Content -Path $notes"), 3,
                                "every way this step can end writes into the log the upload carries")
        self.assertIn("exit 1", code_text,
                      "and each refusal is fatal: an unreadable kernel is a red, never a skip")
        tool = (REPO / "tools/guest_image.py").read_text(encoding="utf-8")
        self.assertIn("def identify_kernel(", tool, "the mode the step calls has to exist")
        self.assertIn('"--identify-kernel"', tool, "and be reachable by name, not by an accident of argparse")
        tests = (REPO / "tests" / "test_guest_image.py").read_text(encoding="utf-8")
        self.assertIn("test_identify_kernel_names_the_same_file_the_builder_names", tests,
                      "the agreement between the mode and the build is a claim, and a claim without a test is "
                      "the mistake this case exists to stop repeating")
        image = re.search(r"  - name: Build the guest image[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(image)
        self.assertIn("steps.kernel.outputs.version", image.group(1),
                      "and the version reaches the image record as the builder's reading, not as a sentence "
                      "about the mirror it came from")

    def test_qemu_provisioning_is_pinned_and_validates_the_installed_executable(self):
        """The last Windows guest run exposed two different gaps: package-manager success did not mean a usable
        QEMU existed, and a version-shaped stdout line did not establish that the candidate was x64 QEMU. The
        provisioning route is now a direct x64 installer from an immutable WinGet-manifest revision. It hashes
        the download before execution, then asks the bounded probe helper to validate the installed PE, exact
        version, process exit and executable digest. The application has its own bounded version probe; neither
        probe nor a package-manager exit or filename stands in for a guest result.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        m = re.search(r"  - name: Provision QEMU[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(m, "no `Provision QEMU` step")
        body = m.group(1)
        self.assertIn("timeout-minutes: 10", body,
                      "QEMU provisioning must stop before consuming the prior 40-minute job window")
        self.assertIn("qemu-provision.log", body,
                      "timestamped phase marks must travel with the guest-boot artifact")
        self.assertIn("function Mark-QemuPhase", body)
        self.assertIn("$env:ImageOS", body,
                      "the mutable windows-latest label is not the host that actually ran")
        self.assertIn("$env:ImageVersion", body,
                      "the image revision must be captured alongside the guest attempt")
        self.assertIn("windows-qemu-host.json", body,
                      "runner facts must travel with the QEMU and guest diagnostics")
        self.assertIn("$qemuVersion = '11.1.0'", body)
        self.assertIn("$qemuManifestCommit = '02c9c16f7669b3683e8dae6db8addcaccd141209'", body)
        self.assertIn("https://qemu.weilnetz.de/w64/2026/qemu-w64-setup-20260811.exe", body)
        self.assertIn("$qemuInstallerSha256 = 'F98A8AEB5F7FAEA9765B6DEE28316C266CD179D80354A2FED8E50176F9A2E59F'", body)
        architecture_gate_at = body.index("$env:RUNNER_ARCH -ne 'X64'")
        self.assertIn("RuntimeInformation]::OSArchitecture", body)
        download_at = body.index("Invoke-WebRequest -Uri $qemuInstallerUrl")
        try_at = body.rfind("          try {", 0, architecture_gate_at)
        catch_at = body.index("          } catch {", architecture_gate_at)
        self.assertLess(try_at, architecture_gate_at,
                        "runner architecture refusal must enter the same durable failure-record path")
        self.assertLess(architecture_gate_at, catch_at,
                        "runner architecture refusal must be caught and filed, not exit before the record is written")
        self.assertLess(architecture_gate_at, download_at,
                        "an x64-only installer must not be downloaded or run on an unsupported host")
        self.assertIn("runnerArchitecture = $env:RUNNER_ARCH", body)
        self.assertIn("runtimeArchitecture = $runtimeArchitecture", body)
        hash_at = body.index("Get-FileHash -LiteralPath $installer")
        hash_gate_at = body.index("pinned installer SHA-256 mismatch")
        execute_at = body.index("Start-Process -FilePath $installer")
        self.assertLess(hash_at, hash_gate_at,
                        "the installer is not measured before its integrity verdict")
        self.assertLess(hash_gate_at, execute_at,
                        "the installer can execute before the pinned hash comparison refuses mismatched bytes")
        self.assertIn("OrdinalIgnoreCase", body,
                      "the measured installer digest is not compared with the pinned manifest digest")
        self.assertIn("-ArgumentList '/S'", body,
                      "the hash-verified installer must run silently on the hosted Windows runner")
        self.assertIn("Join-Path $env:ProgramFiles 'qemu\\qemu-system-x86_64.exe'", body)
        self.assertIn("function Test-QemuCandidate", body,
                      "the installed executable must use the same candidate validator as the Windows fixture")
        test_fn = body[body.index("function Test-QemuCandidate"):]
        test_fn = test_fn[:test_fn.index("\n          function ") + 1]
        self.assertIn("--require-pe-architecture x86_64", test_fn,
                      "version output alone must not accept a non-x64 or non-PE candidate")
        self.assertIn("& python $probeScript --candidate $candidate", test_fn)
        self.assertIn("ConvertFrom-Json", test_fn)
        self.assertIn("$probe.accepted", test_fn)
        self.assertIn("$probe.banner", test_fn)
        self.assertIn("$probe.elapsed_ms", test_fn,
                      "a refused bounded process must retain its elapsed time")
        self.assertIn("$probe.stdout_bytes", test_fn,
                      "a refused bounded process must say how much output arrived before termination")
        self.assertIn("$probe.architecture", test_fn)
        self.assertIn("$probe.sha256", test_fn)
        self.assertIn("$probe.size_bytes", test_fn)
        self.assertIn("$requiredVersion", test_fn,
                      "the downloaded version must match exactly, not only look numeric")
        version_pattern_match = re.search(
            r"\$versionMatch = \[regex\]::Match\(\$first, '([^']+)'\)", test_fn,
        )
        self.assertIsNotNone(version_pattern_match,
                             "the workflow must bind its version decision to one explicit regex")
        powershell_version_pattern = version_pattern_match.group(1)
        self.assertIn(r"(?:\.[0-9]+)+", powershell_version_pattern,
                      "dotted QEMU versions require a literal dot escape in PowerShell's single-quoted pattern")
        self.assertNotIn(r"(?:\\.[0-9]+)+", powershell_version_pattern,
                         "a doubled backslash would match a backslash plus wildcard, rejecting 11.1.0")
        python_version_pattern = powershell_version_pattern.replace("(?<version>", "(?P<version>")
        pinned_banner = re.match(python_version_pattern, "QEMU emulator version 11.1.0")
        self.assertIsNotNone(pinned_banner, "the workflow regex must accept the pinned dotted version banner")
        self.assertEqual("11.1.0", pinned_banner.group("version"))
        self.assertIsNone(re.match(python_version_pattern, "QEMU emulator version 11x1x0"),
                          "the numeric separator must not degrade to a wildcard")
        self.assertNotIn("& $candidate --version", test_fn,
                         "PowerShell must not invoke an unbounded candidate process directly")
        self.assertNotIn("Out-String", test_fn,
                         "an output-capture pipeline can buffer arbitrary hostile version output")
        self.assertEqual(1, test_fn.count("QEMU emulator version"),
                         "the helper response is matched once, never synthesized by the workflow")
        self.assertIn("$rejections.Add(", test_fn,
                      "a candidate refusal must be retained with its structured probe reason")
        finder = body[body.index("function Find-Qemu"):]
        finder = finder[:finder.index("\n          # Always install one x64 QEMU")]
        self.assertIn("Test-QemuCandidate", finder)
        self.assertEqual(0, len(re.findall(r"Select-Object -First 1|\[0\]", finder)),
                         "the adversarial selector may not silently accept its first filename match")
        self.assertGreaterEqual(finder.count("$candidates.Add("), 3)
        self.assertNotIn("choco install qemu", body,
                         "the package's success code must not substitute for the integrity-checked installer")
        self.assertNotIn("$winget.Source install", body,
                         "the mutable package-manager catalog is not a second unpinned success route")
        self.assertIn("qemu-provision.json", body,
                      "the installer digest and executable identity need a durable per-run record")
        self.assertIn("guestExecution = 'not established", body,
                      "provisioning must remain explicitly separate from an executed guest")
        self.assertIn("exit 1", body, "an unavailable or unverified emulator remains a hard failure")
        upload = re.search(r"  - name: Upload the three runs[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(upload, "the failed QEMU job must always upload its guest-boot diagnostics")
        self.assertIn("build/guest-boot", upload.group(1))

        self.assertIn("python -m unittest discover -s tests -p test_qemu_version_probe.py -v", body)
        self.assertIn("$fixturePick = Find-Qemu", body,
                      "the Windows self-test must exercise its adversarial candidate selector")
        self.assertIn("$fixtureRejections.Count -lt 3", body)
        self.assertIn(
            "if ($fixtureRejections.Count -lt 3 -or $rejectionText -notmatch 'stdout-limit-exceeded' "
            "-or $rejectionText -notmatch 'stderr-limit-exceeded' -or $rejectionText -notmatch 'nonzero-exit:23') {",
            body,
            "keep the Windows selector condition parseable by the runner's PowerShell parser",
        )
        self.assertIn("$fixturePidFile", body)
        self.assertIn("WaitForExit(5000)", body)
        self.assertIn("$fixtureGood", body)
        self.assertIn("Install Python for the Windows QEMU probe tests", run)
        self.assertIn("python-version: '3.12'", run)
        self.assertIn("global-json-file: app/global.json", run,
                      "the Windows adversarial fixture must build with the pinned repository SDK")
        self.assertEqual(2, run.count("'tools/qemu-probe-fixture/**'"),
                         "changes to the executable fixture must continue to trigger both Windows workflows")
        build = re.search(
            r"  - name: Build the adversarial QEMU candidate executable[^\n]*\n(.*?)(?=\n      - name: )",
            run,
            re.S,
        )
        self.assertIsNotNone(build)
        self.assertIn("PC5.QemuProbeFixture.csproj", build.group(1))
        fixture = (REPO / "tools/qemu-probe-fixture/Program.cs").read_text(encoding="utf-8")
        self.assertIn("StreamLimit + 1 - prefix.Length", fixture)
        self.assertIn("OpenStandardOutput", fixture)
        self.assertIn("OpenStandardError", fixture)
        self.assertIn("RecordProcessTree", fixture)
        self.assertIn("--fixture-descendant", fixture)
        self.assertIn("Thread.Sleep(TimeSpan.FromSeconds(30))", fixture)
        self.assertIn('Path.Combine("program-files-x86", "qemu")', fixture,
                      "the named-location positive control must differ from both hostile candidates")
        self.assertIn("&& namedControlPath)", fixture)
        self.assertIn('Console.WriteLine("QEMU emulator version 9.9.0 fixture-selected");', fixture)
        self.assertLess(fixture.index("&& namedControlPath)"), fixture.index("var stderrCandidate"),
                        "the positive control must return before the generic QEMU-name path floods stdout")
        self.assertIn('Console.WriteLine("QEMU emulator version 9.9.0 fixture-unexpected-path");', fixture)
        self.assertIn("return 29;", fixture,
                      "paths outside the one named positive control must fail closed")
        self.assertIn("return 23;", fixture)
        self.assertIn("$selectionDetail", body,
                      "a selector self-test failure must carry rejected and absent candidates")
        self.assertIn("$selfTestNote = 'Windows selector fixture:", body)
        self.assertIn("$selfTestNote | Add-Content -Path $notes", body,
                      "the successful self-test result must be filed with its notes")
        helper = (REPO / "tools/qemu_version_probe.py").read_text(encoding="utf-8")
        self.assertIn("def inspect_pe_identity(", helper)
        self.assertIn("_PE_ARCHITECTURES =", helper)
        self.assertIn("binary-identity-changed-during-version-probe", helper)
        probe_tests = (REPO / "tests/test_qemu_version_probe.py").read_text(encoding="utf-8")
        self.assertIn("test_pe_identity_reports_the_x64_machine_size_and_sha256", probe_tests)
        self.assertIn("test_cli_refuses_a_non_x64_pe_before_running_its_version_probe", probe_tests)

    def test_no_pwsh_single_quoted_string_is_closed_by_a_possessive(self):
        """A step that cannot parse files nothing at all, so the workflow has to be readable as a script here.

        Run `46456886621` died in the first provisioning step of `app-guest-boot` with one annotation,
        `Process completed with exit code 1`, and nothing else: the step's script contained
        `'… so PC5's own probe would refuse it …'`, and in PowerShell a single quote ends a single-quoted
        string, so the parser rejected the *whole* block before its first statement ran. No `::error::` was
        written, no file was left in the artifact directory, and the artifact step then reported a second,
        louder red about missing files. A parse error is invisible from outside a parser, and this sandbox has
        no `pwsh` — `test_the_launch_script_is_parsed_before_it_is_allowed_to_run` covers the launch step by
        asking the runner's parser and *skips* here. This is the portable half of the same rule, and it is the
        half that would have caught this before a runner did.

        The rule is PowerShell's own: a `'` inside `'…'` closes the string unless it is doubled. So the scan
        walks each `run: |` block, skipping `#` comments and `"…"` strings (where a backtick escapes and an
        apostrophe is inert), and flags a closing quote with a letter immediately after it — the shape a stray
        possessive leaves behind. Verified non-vacuous: it flags both lines of `aacc214` and finds nothing in
        the workflow as it now stands, across every `pwsh` step in both jobs.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")

        def blocks(text):
            out, cur, indent = [], None, 0
            for line in text.splitlines():
                opener = re.match(r"^(\s*)run: \|\s*$", line)
                if opener:
                    if cur is not None:
                        out.append("\n".join(cur))
                    cur, indent = [], len(opener.group(1))
                    continue
                if cur is None:
                    continue
                if line.strip() and len(line) - len(line.lstrip()) <= indent:
                    out.append("\n".join(cur))
                    cur = None
                else:
                    cur.append(line)
            if cur is not None:
                out.append("\n".join(cur))
            return out

        def hazards(script):
            found, i, line, n = [], 0, 1, len(script)
            while i < n:
                char = script[i]
                if char == "\n":
                    line, i = line + 1, i + 1
                    continue
                if char == "#" and (i == 0 or script[i - 1] in " \t;("):
                    end = script.find("\n", i)
                    i = n if end < 0 else end
                    continue
                if char == '"':
                    j = i + 1
                    while j < n and script[j] != '"':
                        if script[j] == "`":
                            j += 1
                        if j < n and script[j] == "\n":
                            break
                        j += 1
                    i = j + 1
                    continue
                if char == "'":
                    j = i + 1
                    while j < n:
                        if script[j] == "'":
                            if j + 1 < n and script[j + 1] == "'":
                                j += 2
                                continue
                            break
                        j += 1
                    if j < n and script[j + 1:j + 2].isalpha():
                        found.append(script.splitlines()[line - 1].strip())
                    i = j + 1
                    continue
                i += 1
            return found

        seen, bad = set(), []
        for block in blocks(run):
            for line in hazards(block):
                if line not in seen:
                    seen.add(line)
                    bad.append(line)
        self.assertEqual([], bad,
                         "a single-quoted PowerShell string holding an apostrophe closes early and the parser "
                         "rejects the whole step, so nothing in it runs and nothing is filed: " + bad[0][:120]
                         if bad else "clean")
        # And the runner-side half has to exist in this job, in order: parse, then provision.
        names = re.findall("^      - name: (.+)$", run, re.M)
        gate = "Parse every PowerShell step of this job before letting any of them run"
        self.assertIn(gate, names, "app-guest-boot has no parse gate of its own")
        provision = next(i for i, n in enumerate(names) if n.startswith("Provision QEMU"))
        self.assertLess(names.index(gate), provision,
                        "the parse gate runs after the step it was meant to protect")
        parse_body = self.step_body(run, gate)
        self.assertIn(r"|^ *\r?\n", parse_body,
                      "the gate must consume truly empty YAML literal-block lines instead of truncating scripts")

        job = re.search(r"(?ms)^  app-guest-boot:.*?(?=^  [a-z][a-z0-9-]*:|\Z)", run)
        self.assertIsNotNone(job, "the app-guest-boot job must exist")
        block_pattern = re.compile(
            r"(?m)^        shell: pwsh\r?\n        run: \|\r?\n"
            r"((?:^          .*(?:\r?\n)?|^ *\r?\n)*)")
        blocks = [match.group(1) for match in block_pattern.finditer(job.group(0))]
        self.assertGreaterEqual(len(blocks), 6, "the parser gate requires all six PowerShell scripts")
        qemu = next((block for block in blocks if "$qemuVersion = '11.1.0'" in block), None)
        self.assertIsNotNone(qemu, "the pinned QEMU provisioning script must be captured")
        self.assertIn("$installerProcess.ExitCode -ne 0", qemu)
        self.assertIn("          } catch {", qemu,
                      "the outer failure record must not be cut off by a blank line")
        self.assertIn("          } finally {", qemu,
                      "the installer cleanup must remain in the extracted script")

    def test_the_launch_script_is_parsed_before_it_is_allowed_to_run(self):
        """The diagnosis needs the runner's own parser, because a parse error is invisible outside it.

        Every other failure of this step was read out of what the step chose to file; a step that
        never starts files nothing, so there is nothing to read. The gate closes that hole by
        extracting the launch step's script from the workflow and handing it to
        `System.Management.Automation.Language.Parser`, then annotating each error. A Python-side
        guess about PowerShell syntax would have been wrong four times over.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        names = re.findall("^      - name: (.+)$", run, re.M)
        gate_name = "Parse the launch step before letting it run"
        self.assertIn(gate_name, names, "the job has no step that validates the launch script")
        launch = next(i for i, n in enumerate(names) if n.startswith("Launch PC5.exe headlessly"))
        self.assertLess(names.index(gate_name), launch,
                        "the parse gate runs after the step it validates, which is too late to matter")
        gate = self.step_body(run, gate_name)
        self.assertIn("System.Management.Automation.Language.Parser]::ParseInput($script", gate,
                      "the validator must call the PowerShell parser itself")
        self.assertIn("Launch PC5" + chr(92) + ".exe headlessly", gate,
                      "and read the step out of the workflow file, never a copy of its text")
        i = gate.index("if ($errors -and $errors.Count) {")
        self.assertIn("exit 1", gate[i:i + 900],
                      "a reported parse error has to fail the job, or the gate is a print statement")
        self.assertIn("::error::$($msg -replace", gate,
                      "the parser's message has to reach the annotations, because the log body is "
                      "unreachable (EXP-T)")
        self.assertIn("::notice::launch step parses", gate,
                      "and a clean parse has to be recorded, so a later silence means something else")
        self.assertNotIn("if: always()", gate,
                         "validating a script after a failed build certifies nothing")
        for refusal in ("no launch step found in this workflow", "produced an empty script"):
            self.assertIn(refusal, gate,
                          "the gate must say so when it cannot see the step, rather than pass quietly: "
                          + refusal)

    def test_a_path_read_back_from_the_settings_file_is_decoded_before_it_is_matched(self):
        """A path scraped out of JSON arrives with its separators escaped, and then matches nothing anyone writes.

        Run `46512428130` refused the emulator leg with `the guest run's record path is
        'D:\\\\a\\\\PC5\\\\PC5\\\\build\\\\guest\\\\guest-evidence.json', not the image this job built and re-checked`.
        The first explanation — a forward-slash pattern meeting a backslash path — was wrong in a way this file is
        supposed to have stopped: it was read off the annotation's escaping instead of the value's. Run `46518917219`
        at `d726887` shipped both-separator matchers and *still* refused both legs, because `record_read_back` is
        scraped out of `settings.json` as text, and inside JSON a Windows path is written with every backslash escaped
        — so the string the check received had two of every separator, satisfying no comparison worth the name.
        `backend`, scraped by the identical line one above, read back perfectly: a bare token like
        `qemu-generic-guest` has nothing to escape. That is what a hand-written parser does to a reader's confidence —
        half the block works, so the other half looks like the world's fault.

        `ConvertFrom-Json` is the source now. The separator class stays and is still checked, because `Join-Path`
        passes its second argument through verbatim, so a path the step composes itself is legitimately mixed: the two
        record paths the homes step builds have to satisfy every matcher in either shape, and the raw-text scrape is
        asserted gone rather than assumed absent.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        code = self.step_body(run, "Start, hold, stop and report")
        self.assertIn("$written | ConvertFrom-Json", code,
                      "the read-back has to come from the JSON parser: scraped text keeps the escapes, and a path "
                      "with two of every separator satisfies no comparison a person would defend")
        self.assertNotIn("record_read_back = ([regex]::Match($written", code,
                         "the scrape is back — it is the line that made four runs refuse a correctly aimed leg while "
                         "the bare token beside it read back fine")
        self.assertIn("is not valid JSON", code)
        self.assertIn("no settings.json was written under this PC5_HOME", code)
        root = "D:\\a\\PC5\\PC5"  # the checkout root, spelled as a Windows path would be
        quoted = []
        # Scanned over the whole job rather than the launch step: the two paths are composed in the homes
        # step and matched in the launch step, and that split is precisely why nobody noticed the two sides
        # spelling the same path differently.
        for line in run.splitlines():
            head, tick, rest = line.partition("Join-Path $root '")
            if tick and "guest-evidence.json" in rest and ("$good =" in head or "$bad =" in head):
                quoted.append(rest.split("'")[0])
        paths = quoted
        self.assertEqual(2, len(paths), "the step must compose exactly two record paths, the guest's and the "
                                       "control's, or this gate has nothing to check against")
        patterns = re.findall(r"record_read_back -notmatch '([^']+)'", code)
        self.assertEqual(2, len(patterns), "both guest legs must settle the record they were aimed at, or the "
                                          "launch could belong to an image this job never built")
        for pattern in patterns:
            settled = [q for q in paths if re.search(pattern, root + "\\" + q.replace("/", "\\"))]
            self.assertEqual(1, len(settled),
                             "this matcher must settle exactly one of the two records the step composes, as the "
                             "decoded settings file reports it: " + pattern)
            for quote in settled:
                self.assertNotEqual(None, re.search(pattern, root + "/" + quote),
                                    "and the same answer has to hold for the path spelled the way a reader types it: "
                                    + pattern)
        self.assertIsNone(
            re.search(r"build/guest/guest-evidence\.json", root + "\\" + paths[0].replace("/", "\\")),
            "an escaped path still defeats a single-separator pattern, which is the trap this case exists for: if "
            "that ever matched, the check below would be vacuous",
        )
        # The leg's own words come from the file the application writes, and the captured console tail rides in the
        # per-leg notice, so a refusal that reached only stdout is still visible to whoever reads the red.
        self.assertIn("logs/pc5.log", code)
        self.assertIn("stdout/stderr tail", code)

    def test_the_headless_path_is_taken_before_any_xaml_is_touched(self):
        app = (SHELL / "App.xaml.cs").read_text(encoding="utf-8")
        ctor = app[app.index("public App()"):app.index("/// <summary>The composed host")]
        self.assertIn("StartupSelfCheck.Requested()", ctor,
                      "the argument is read too late: a WinUI host with no interactive desktop fails "
                      "inside the XAML runtime, so a check that runs after it measures the runtime")
        self.assertLess(ctor.index("StartupSelfCheck.Requested()"), ctor.index("InitializeComponent()"),
                        "`InitializeComponent()` first would put the failure back where the check "
                        "was supposed to look")
        launched = app[app.index("protected override void OnLaunched"):]
        # Both headless modes, and the same rule for each: the window is declined explicitly rather than left to
        # lose a race with `Environment.Exit`. A guard that read only `headless` would let `--guest-boot` fall
        # through into `new MainWindow(...)`, which is the flake this case was written against.
        declined = launched[:launched.index("FileLog? log")]
        self.assertIn("if (headless || guestBoot)", declined,
                      "the window path must be declined explicitly; relying on Environment.Exit to "
                      "win a race with OnLaunched is a flake waiting to be filed as a Windows defect")
        self.assertIn("GuestBootRun.Requested()", app[:app.index("protected override void OnLaunched")],
                      "the second headless mode has to be recognised in the constructor, before `InitializeComponent`"
                      " -- the ordering is the whole property of this file")
        self.assertIn("GuestBootRun.RunAsync(host).GetAwaiter().GetResult()", app,
                      "and it has to run to completion inside the constructor, like the first")

    def test_the_headless_check_runs_to_completion_before_the_constructor_returns(self):
        """A fire-and-forget self-check is a race, and run `46209871954` lost it.

        `RunSelfCheckAsync()` dispatched the composition onto the thread pool and returned. With no
        window activated there is nothing holding the message loop, so the process was free to exit —
        reporting a clean exit code and no marker — before the composition had written a word. The step
        then honestly recorded "started without initializing", which was true and useless: it could not
        distinguish "PC5 died" from "PC5 had not been asked yet". Blocking in the constructor removes the
        ambiguity, and only a real Windows run can prove the blocking is safe (every await the check uses
        ends in ConfigureAwait(false)), so the third assertion below is the guard against re-introducing
        the race by accident.
        """
        app = (SHELL / "App.xaml.cs").read_text(encoding="utf-8")
        self.assertNotIn("_ = RunSelfCheck", app,
                         "discarding the task is how the check becomes optional: the constructor "
                         "returns, the loop ends, and the marker never has to be written")
        self.assertRegex(app, r"private void RunSelfCheck\(\)",
                         "the headless entry point must be synchronous; an `async void` method on a "
                         "constructor is unobservable failure as well as a race")
        self.assertIn("StartupSelfCheck.RunAsync(host).GetAwaiter().GetResult()", app,
                      "and it has to block on the check, not on a task that merely starts it")
        self.assertRegex(app, r"finally\s*\{\s*\n\s*log\?\.Dispose\(\);",
                         "the log is closed before Environment.Exit, or the last lines — the verdict "
                         "among them — are still in a buffer when the process ends")
        self.assertIn("log?.Error(\"app.005\"", app,
                      "and a failure inside composition is written to the log as well as the console, "
                      "because on a CI runner the log is the only channel anyone can read")

    def test_the_self_check_reads_state_and_never_advances_it(self):
        text = (SHELL / "Diagnostics" / "StartupSelfCheck.cs").read_text(encoding="utf-8")
        code = "\n".join(code_lines(text))
        for mutation in ("InitializeAsync(", "StartAsync(", "StopAsync(", "PauseAsync(", "MoveTo("):
            self.assertNotIn(mutation, code,
                             f"a self-check that calls {mutation} reports on its own side effects")
        self.assertIn("ProbeAsync(", code, "and it must call the real members, not describe them")
        self.assertIn("GetStatusAsync(", code)
        self.assertIn("DetectAsync(", code)
        self.assertIn("ExitCheckFailed", code, "a failed check needs its own exit code: 0 or crash "
                                                "is the only other pair, and it hides which half broke")

    def test_the_launch_step_can_fail_and_names_the_two_claims_separately(self):
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        m = re.search(r"  - name: Launch PC5\.exe[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(m, "no headless launch step in the Windows job: PC5.exe has never been started")
        body = m.group(1)
        self.assertNotIn("if: always()", body, "launching a build that failed certifies nothing")
        # Every fact the step learns goes out as an annotation, because the log *body* is unreachable
        # (EXP-T) and run `46209871954` proved what a step that prints instead of files looks like: a
        # single `Process completed with exit code 1` for a step that also knew the exit code, the pid,
        # whether the application's log existed, and what that log contained.
        self.assertRegex(body, r"function Say[^\n]+\n[\s\S]*?::notice::",
                         "the step needs one channel for what it knows, and it has to be the annotation")
        self.assertIn('::error::$flat', body,
                      "and a second level for what it refuses, or a diagnosis and a finding look alike")
        printed = body.count("          Say \"")
        self.assertGreaterEqual(printed, 8,
                                f"the step files {printed} facts; a launch step that annotates one line "
                                "leaves the next diagnosis blind")
        # Both guards must be live and both must be `::error::` — the two claims stay separate.
        self.assertRegex(body, r"if \(-not \$started\) \{\s*\n\s*Say [^\n]*-Bad\s*\n\s*exit 1",
                         "the process-creation claim needs its own refusal, or a step that launches "
                         "nothing is a green step")
        self.assertRegex(body, r"if \(-not \$initialized\) \{\s*\n\s*Say [^\n]*-Bad\s*\n\s*exit 1",
                         "the initialization claim needs its own refusal: a step that only fails when no "
                         "process appeared cannot tell 'it did not start' from 'it started and died before "
                         "initializing', and those are the two facts this step exists to separate")
        # The exact bounded wait: `WaitForExit(10000)` after the kill is spelled almost identically.
        self.assertIn("$proc.WaitForExit(300000)", body,
                      "a GUI executable under a service account may never return; without a bounded "
                      "first wait the job hangs to its own timeout and reports nothing")
        self.assertIn("$proc.Kill($true)", body, "and the timeout has to actually stop the child, or the "
                                                 "log the next step reads is written by a running process")
        self.assertIn("$timedOut = $true", body, "`timedOut` must default to true and be cleared only by "
                                                 "a wait that returned")
        self.assertRegex(body, r"if \(\$proc\.WaitForExit\(300000\)\) \{\s*\n\s*\$timedOut = \$false",
                         "the wait's success branch must clear the flag it just tested; a step that only "
                         "ever sets it true records every launch as a timeout, permanently red")
        self.assertIn(
            "$initialized = ($marker -like " + chr(39) + "*pc5.selfcheck.result ok*" + chr(39) + ") -and (-not $timedOut)",
            body,
            "the initialization verdict must be the conjunction of PC5's own marker line and the absence "
            "of a timeout; drop either half and a hung or silent process is filed as a launch")
        self.assertIn("-Pattern " + chr(39) + "pc5.selfcheck.result" + chr(39) + " -SimpleMatch", body,
                      "the marker is read with a literal match: a regex with unescaped dots matches "
                      "anything, which is how a launch test starts reporting success for a crash")
        self.assertRegex(
            body,
            r"if \(\$procPid -ne 0\) \{\s*\n\s*\$readThrew = ",
            "a caught exception has to be filed as a start failure only when no pid exists; without "
            "that branch a pipe read that throws after a kill is recorded as 'PC5 never started', "
            "which is a different defect in a different component")
        self.assertIn('Say "pipe read threw: $(Esc $readThrew)"', body,
                      "the read failure needs its own annotation, not just its own variable")
        self.assertIn("read_threw      = $readThrew", body,
                      "and it needs its own field in the record the tool reads")
        self.assertIn("process created=$started", body,
                      "process creation and initialization are separate words in the annotation, because "
                      "they are separate facts")
        self.assertIn("$exe = (Get-Content $exePathFile -Raw).Trim()", body,
                      "the step must launch the file the hash step measured, not re-discover a binary by "
                      "globbing: two paths means the digest and the launched file can diverge")
        self.assertIn("Copy-Item $log (Join-Path $root 'build/logs/pc5-launch.log') -Force", body,
                      "and the log the verdict rests on has to leave the runner, or the annotation is the "
                      "only copy of a claim nobody can re-check")

    def test_the_launch_record_is_written_before_anything_can_refuse_it(self):
        """`build/app-launch.json` missing is a step defect, and it must not read as an app finding.

        Run `46209871954` did exactly that: the launch step wrote its JSON *after* its guards and its own
        diagnostics went only to the unreachable log body, so the record step filed
        `launch record: not_run: … no such file exists`. A reviewer would have read that as "PC5 never
        launched", when the truth was "the step never got to write". The record is therefore written
        before the first guard, and its own existence is read back and annotated.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        body = re.search(r"  - name: Launch PC5\.exe[^\n]*\n(.*?)(?=\n      - name: )", run, re.S).group(1)
        self.assertIn("$out = Join-Path $root 'build/app-launch.json'", body,
                      "one absolute path, so the writer and the reader cannot disagree about the file")
        write_at = body.index("ConvertTo-Json")
        guard_at = body.index("if (-not $started)")
        self.assertLess(write_at, guard_at,
                        "the record has to exist before any guard can end the step, or every refusal "
                        "erases the evidence that explains it")
        self.assertIn("launch record written to ${out}: exists=$(Test-Path $out)", body,
                      "braced because a bare `$out:` inside double quotes is a malformed scope "
                      "reference to PowerShell, and that is what silenced four runs; and the step has to "
                      "say whether its own write worked, because `not_run` in the record means either "
                      "thing and only one of them is about PC5")
        self.assertRegex(body, r"step_lines\s+= @\(\$script:diags",
                         "the facts it printed travel into the JSON too, so the record can be read "
                         "without the log body")
        self.assertRegex(body, r"ConvertTo-Json[^\n]*\n[\s\S]{0,600}catch",
                         "and a write that throws is caught and reported, not left as a missing file")

    def test_an_absent_log_is_a_consequence_and_not_a_mystery(self):
        # The step reads its verdict out of one file. If that file does not exist the step still has
        # to fail for the right reason — no marker, therefore not initialized — rather than print a
        # sentence and fall through to a generic exit-code complaint, which is what an unannotated
        # `else` branch looks like from the outside.
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        m = re.search(r"  - name: Launch PC5\.exe[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        body = m.group(1)
        self.assertRegex(body, r"\$marker = ''",
                         "the marker starts empty, so a missing log and an unreadable log both land on "
                         "the same honest verdict: nothing was reported")
        # Three cases, not two: absent from PC5_HOME is not the same as absent from the world.
        # Run `46238536254` found no log at PC5_HOME, and `Pc5Paths.Root()` honours PC5_HOME only
        # when the child can see it, so a step that searched one directory would let the record
        # claim the application never ran when the step had simply looked in the wrong place.
        self.assertIn("Join-Path $env:LOCALAPPDATA 'PC5\\logs\\pc5.log'", body,
                      "the step must look at the root PC5 falls back to, not only the one it set")
        self.assertIn("Join-Path $env:APPDATA 'PC5\\logs\\pc5.log'", body,
                      "and at the roaming fallback, which is what the app uses without LOCALAPPDATA")
        self.assertRegex(body,
                         r"PC5 wrote its log somewhere else[\s\S]{0,300}the step is the thing that is wrong",
                         "a log found elsewhere must be reported as a defect of the step, not a verdict on the app")
        self.assertRegex(body,
                         r"no log at PC5_HOME and none at the fallback roots[\s\S]{0,320}above PC5",
                         "and an absence everywhere must name the layer it points at — not the composition")

    def test_the_step_audits_its_own_measurements_before_filing_them(self):
        """Every notice in the launch step must be able to fail loudly, including about itself.

        Two silences cost this workflow two runs: a `pwsh` block whose `exit 1` was swallowed by
        `2>&1 | Out-File`, and a `bytes=` notice whose interpolation yields nothing in PowerShell.
        Neither could be told apart from a fact about PC5 from the outside. The step therefore re-reads
        the record it just wrote and reports what it cannot confirm, so that "the tool refused" and
        "the step never measured" cannot arrive at the same place.
        """
        body = self.step_body(WORKFLOW.read_text(encoding="utf-8"),
                              "Launch PC5.exe headlessly and read its own verdict")
        self.assertIn("$rt = $raw0 | ConvertFrom-Json", body,
                      "the step must parse the record it wrote, not just write it")
        # The key list is checked against both files it claims to describe, because the first version
        # of it was written from memory and named `mode` and `started`, which the step never wrote and
        # the recorder never read. An audit of invented keys reports a defect that does not exist, so
        # the list is only allowed to contain names that appear on both sides of the boundary.
        listed = re.search(r"foreach \(\$key in (@\([^)]*\))", body, re.S)
        assert listed, "the step must audit its record against a named key list"
        keys = re.findall(r"'([a-z_]+)'", listed.group(1))
        self.assertTrue(keys, "the audited key list must not be empty")
        tool = (REPO / "tools" / "app_evidence.py").read_text(encoding="utf-8")
        read_by_tool = set(re.findall(r'raw\.get\("([a-z_]+)"', tool))
        written_by_step = set(re.findall(r"^ {12}([a-z_]+)\s*=\s", body, re.M))
        for key in keys:
            self.assertIn(key, read_by_tool,
                          f"{key!r} is audited but tools/app_evidence.py never reads it: the audit and "
                          "the consumer would disagree about what a complete record is")
            self.assertIn(key, written_by_step,
                          f"{key!r} is audited but the step never writes it, so every run would be "
                          "filed defective")
        measurement = re.search(r"MEASUREMENT_KEYS = \(([^)]*)\)", tool, re.S)
        assert measurement, "the tool must name the fields that may never arrive blank"
        for key in re.findall(r'"([a-z_]+)"', measurement.group(1)):
            self.assertIn(key, read_by_tool, f"{key!r} is audited for blankness but never read")
        for invented in ("mode", "started"):
            self.assertNotIn(invented, keys, f"{invented!r} was the invented name this gate exists to stop")
        self.assertTrue({"exit_code", "timed_out", "marker", "cpu_at_deadline"} <= set(keys),
                        "the four facts the verdict is built from must all be audited")
        # The notice grew a second clause (the step's own state) and the assertion grew with it, deliberately
        # written as a prefix: the audit sentence still has to be said out loud, and the channel's 30-annotation
        # cap forbids a second notice to say it beside. A gate that pins the exact string would be defeated by
        # the very thing that keeps this step audible.
        self.assertRegex(body, r'Say "record self-check: \$selfCheck',
                         "and the result must be said out loud, not only exit-coded")
        self.assertRegex(body, r'Say "record self-check: \$selfCheck ;; launch step state: \$stepState"',
                         "the state clause rides this notice, where it survives, and is built once so the record "
                         "and the sentence cannot drift apart")
        self.assertIn('$stepState = "started=', body,
                      "the state has to exist as a value, not only as text inside a notice")
        self.assertRegex(body, r"defective: ",
                         "a self-check has to name the defect class it found, or it reads as a pass")
        # The interpolation that printed nothing is not allowed back.
        self.assertNotIn("bytes=$((", body,
                         "`$((...))` is not a PowerShell interpolation form; it yields an empty notice")

    def test_the_step_asks_the_trace_whether_managed_code_ever_began(self):
        """The seam after the loader: hostfxr writes about `managed` things when it hands over.

        Run `46244990459` carried the loader's own words out of the trace — `Microsoft.WindowsAppRuntime
        .Bootstrap.Net.dll` matched and TPA-registered, `[Microsoft.WindowsAppSDK, 1.6.240829007,
        runtimes/win-x64/native]` being processed — and the file was 223,313 bytes on both that run and the one
        before it, byte-identical in size, so where the trace stops is a fact rather than a sample. What it does
        not say is whether the handover happened, and that is the boundary between "PC5 never got control" and
        "PC5 got control and stopped before its own first statement". So the step counts the trace's `managed`
        lines, keeps the last, and records whether `Microsoft.WinUI` was ever named.

        The interpolation is a regression guard as much as a style rule: every value is computed into a
        variable and interpolated bare, because `$(if …)` inside a string has never executed on a runner here,
        and an untested idiom in a notice is how `bytes=` arrived empty.
        """
        body = self.step_body(WORKFLOW.read_text(encoding="utf-8"),
                              "Launch PC5.exe headlessly and read its own verdict")
        self.assertRegex(body, r"Select-String -Path \$trace -Pattern 'managed'",
                         "the handover seam must be read out of the trace, not inferred from its size")
        self.assertIn("corehost_managed_count = $managedCount", body,
                      "and filed, because the step's own tail notices have been lost on two runs")
        self.assertIn("corehost_winui_named = $winuiNamed", body, "including whether WinUI was ever named")
        self.assertRegex(body, r'Say "corehost managed: lines=\$\{managedCount\} winui-in-tpa=\$\{tpaWinui\}',
                         "said with bare braced interpolation, and named for what it measures")
        # Run `46246196080` is the reason these two lines exist: the bare pattern `managed` matched the host's
        # TRUSTED_PLATFORM_ASSEMBLIES dump, so `managed lines: 8` was a measurement of line length. A probe may
        # only be described by what its pattern can see.
        self.assertIn("$l -match 'TRUSTED_PLATFORM_ASSEMBLIES' -and $l -match 'Microsoft\\.WinUI\\.dll'", body,
                      "the TPA claim must be tied to the line that actually supports it")
        self.assertIn("$psi.EnvironmentVariables['DOTNET_LogFile'] = $clrLog", body,
                      "and the handover question must be asked of CoreCLR, which cannot log before it starts")
        self.assertIn("$psi.EnvironmentVariables['DOTNET_LogLevel'] = '3'", body,
                      "at a level that records loader traffic without a full verbose dump")
        self.assertIn("coreclr_log_bytes = $clrBytes", body, "filed, not only said")
        self.assertRegex(body, r"'Could not load', 'File not found'",
                         "the loader's own refusals are what the log is searched for")
        for line in body.split("\n"):
            if "corehost managed:" in line:
                self.assertNotIn("$(", line,
                                 "no command substitution in this notice: `$(if …)` has never run here")

    def test_the_step_reads_the_decisive_lines_out_of_the_trace_instead_of_quoting_its_tail(self):
        r"""A quarter of a megabyte of host trace is not evidence until something reads the right lines.

        Run `46242258185` answered the question the CPU sample opened: hostfxr wrote 223,313 bytes and got as
        far as resolving `coreclr.dll` under `Microsoft.NETCore.App\8.0.34`, which retires "the apphost could
        not find a runtime" and leaves the loader's probes for the Windows App SDK as the next sentence. Quoting
        a tail is how that sentence gets truncated at 300 characters in an annotation, so the step pulls the
        named lines out of the file itself and files them, and the local lints that guard this step's quoting
        apply to the new patterns as they do to every other line.
        """
        body = self.step_body(WORKFLOW.read_text(encoding="utf-8"),
                              "Launch PC5.exe headlessly and read its own verdict")
        self.assertRegex(body, r"Select-String -Path \$trace -Pattern 'Microsoft\\.WinUI', 'WindowsAppSDK',",
                         "the probe must be a named pattern list, not a grep a reader has to trust")
        self.assertIn("'WindowsAppRuntime', 'MicrosoftUIXaml'", body,
                      "and it must name every form the SDK's assemblies appear under in a host trace")
        self.assertIn("Select-Object -Last 6", body,
                      "the last probes are the interesting ones: earlier ones describe directories that existed")
        self.assertIn("corehost_sdk_lines = @($sdkLines", body,
                      "the lines go into the record, where they survive; the annotation truncates them")
        self.assertIn("Say \"corehost sdk lines: $(Esc $sdkAll)\"", body,
                      "and are said out loud, escaped, for whoever reads the step's log")
        # The patterns are single-quoted regexes: the class of defect that discarded this step twice came
        # from an operand quoted with a backtick and from a bare `$name` before a colon.
        for line in body.split("\n"):
            if "Select-String -Path $trace" in line:
                self.assertNotIn("`", line, "no backtick quoting in a pattern list")
                self.assertIn("'", line, "patterns are single-quoted")

    def test_the_step_asks_the_host_to_witness_what_pc5_cannot(self):
        """`COREHOST_TRACE` is set on the child, and what it wrote is filed, not only printed.

        Run `46240557562` established `process created=True`, `child cpu at the deadline: 62.5 ms`, and no
        log at `PC5_HOME` or at any fallback root. That leaves the question "how far did the .NET host get",
        which no amount of reading PC5's own output can answer — the application never spoke. hostfxr
        answers this variable before any managed code runs and writes as it goes, so the trace's size and
        tail are the boundary between a host that never loaded the runtime and a process the shell took
        aside. It goes into the record because this step's notices demonstrably get lost at its tail.
        """
        body = self.step_body(WORKFLOW.read_text(encoding='utf-8'),
                              'Launch PC5.exe headlessly and read its own verdict')
        self.assertIn("$psi.EnvironmentVariables['COREHOST_TRACE'] = '1'", body,
                      "the variable must be set on the child, not on the step")
        self.assertIn("$psi.EnvironmentVariables['COREHOST_TRACEFILE'] = $trace", body,
                      "and it must name a file inside the workspace, which is the only place this step reads")
        self.assertIn("corehost_trace_bytes = $traceBytes", body,
                      "the size is filed, because a trace that stopped at 300 bytes and one that reached "
                      "30 KB describe different failures")
        self.assertIn("corehost_trace_tail =", body, "and so is the tail, truncated rather than dropped")
        self.assertRegex(body, r'Say "corehost trace: exists=\$\{traceSeen\} bytes=\$\{traceBytes\}; ',
                         "the notice uses braced interpolation and precomputed values, the lesson of "
                         "the empty `bytes=` and of the two notices this step lost")
        self.assertNotIn('Say "corehost trace: exists=$traceSeen', body,
                         "an unbraced `$traceSeen:` is the scope-colon defect that discarded this step twice")

    def test_the_three_instruments_are_all_filed_and_gated(self):
        """The step may not read a component's silence as that component's verdict unless it has shown the
        instrument can speak. Run `46249003046` answered the handover question with `0 bytes` and nothing to
        calibrate it against, so the launch step now carries three instruments and files all three: a
        managed positive control (with a native process and a missing assembly as negatives), a CoreCLR log
        observation that distinguishes absent from empty from unreadable, and a module list read from outside
        the child before it is killed.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        body = self.step_body(run, "Launch PC5.exe")
        # A: the control is built from a file in the tree, run with the same two variables, and its marker
        # is searched for in its own stdout -- not in a log someone else wrote.
        self.assertIn("tools/startup-control/PC5.StartupControl.csproj", body)
        self.assertIn("dotnet build $ctrlProj", body)
        for variable in ("DOTNET_LogFile'] = $ctrlClrLog", "DOTNET_LogLevel'] = '3'"):
            self.assertIn(variable, body, "the control must be started under the variables being tested")
        self.assertIn("--control-id ", body, "the control is invoked with an identity the step chose")
        self.assertIn("--hold 15000", body,
                      "the control has to still be running when the parent looks at its modules *and* when it "
                      "attaches a stack reader, whose handshake is not instantaneous")
        self.assertIn("control_log_instrument", body)
        self.assertIn("$logInstrument = 'void'", body,
                      "entry without a log must be classified as an instrument that cannot fire")
        self.assertIn("cmd.exe /c 'exit 7'", body, "the native negative separates a process from a managed run")
        self.assertIn("no-such-control.dll", body, "the missing-assembly negative separates a launch failure")
        # B: existence, readability and digest are three facts, and the collector's own failure is a fourth.
        for key in ("coreclr_log_exists", "coreclr_log_state", "coreclr_log_readable", "coreclr_log_sha256",
                    "coreclr_log_observed_at", "coreclr_log_collection_status"):
            self.assertIn(key + " =", body, f"{key} is not filed in the record")
        self.assertIn("observation failed", body)
        # C: the snapshot is taken before the kill, from outside, and an access failure is filed as such.
        self.assertLess(body.index("foreach ($mod in $proc.Modules)"), body.index("$proc.Kill($true)"),
                        "a module list taken after the child is dead describes nothing")
        self.assertIn("access failure: ", body)
        self.assertIn("child_modules_coreclr", body)
        self.assertIn("child_modules_hostfxr", body)
        self.assertIn("child_modules_appsdk", body)
        self.assertIn("modules-at-deadline.json", body, "the full list needs a durable artifact")
        self.assertIn("child_modules_key_names", body,
                      "flags alone cannot be checked by a reader: the names have to be in the record")
        self.assertIn("child_modules_appsdk_names", body)
        # Run `46253068873` printed `WindowsAppRuntime=yes` with `Microsoft.WindowsAppRuntime.Bootstrap.dll` as
        # the only name behind it, which hostpolicy maps from deps.json before any managed code runs. The SDK
        # flag therefore cannot say the bootstrapper was called, and the record answers by filing the assemblies
        # that only map when the runtime goes looking for them.
        for key in ("child_modules_entry_names", "child_modules_entry_assembly", "child_modules_winui_mapped"):
            self.assertIn(key + " =", body, f"{key} is not filed in the record")
        self.assertLess(body.index("$modEntryNames += $mm"), body.index("$proc.Kill($true)"),
                        "the opened-assembly names come from the same snapshot, before the child dies")
        self.assertIn("^pc5", body, "anchored, so a longer path cannot raise a false yes")
        # Instrument D, added because run `46256975019` narrowed the stop to inside PC5's own managed startup
        # path and the one hypothesis left that fits a parked, silent, non-exiting process is a modal dialog
        # belonging to somebody else. It is read from outside both processes, at the same deadline, before the
        # kill, and it files its own collection status.
        for key in ("host_window_status", "host_window_count", "host_windows_at_deadline",
                    "child_main_window_title"):
            self.assertIn(key + " =", body, f"{key} is not filed in the record")
        self.assertLess(body.index("foreach ($other in Get-Process)"), body.index("$proc.Kill($true)"),
                        "a window list taken after the child is dead describes a different moment")
        self.assertIn("'access failure'", body, "a process whose title cannot be read is recorded as such")
        self.assertIn("what the child had opened", (REPO / "tools/app_evidence.py").read_text(encoding="utf-8"),
                      "and the notice has to print them, not merely file them")
        self.assertIn("build/pc5-home", run.split("Upload the application artifacts")[1],
                      "the traces, the control's record and the module snapshot have to leave the runner")
        # An instrument has to report its own failure. Run `46251321443` filed `control_project_build` and
        # `control_exit` in `build/app-launch.json` and printed neither, so "the control found no marker" and
        # "the control never built" reached the reader as one sentence.
        self.assertIn('Say "instrument control: build=${ctrlBuild}', body,
                      "the control's own build status has to be in the step's notice as well as in the record")
        # The startup log is a one-directional witness: a file means the runtime logged, an absent file means
        # nothing, because the same run mapped `coreclr.dll` into the child while the probe answered `0 bytes`.
        # So the sentence the recorder falls back to may not read the absence as a verdict on the host.
        self.assertNotIn("the runtime was never launched", body)
        self.assertIn("the module snapshot is what says whether the runtime was loaded", body,
                      "the fallback names the witness that can settle a load instead of condemning this one")

    def test_the_control_itself_touches_nothing_it_should_not(self):
        """The control is a fixture, not a product: no package, no Windows-only API, no reference to PC5."""
        project = (REPO / "tools/startup-control/PC5.StartupControl.csproj").read_text(encoding="utf-8")
        self.assertNotIn("PackageReference", project,
                         "a control that needs a package restore can fail for a reason unrelated to the runtime")
        self.assertNotIn("WindowsAppSDK", project)
        self.assertIn("<TargetFramework>net8.0</TargetFramework>", project)
        program = (REPO / "tools/startup-control/Program.cs").read_text(encoding="utf-8")
        self.assertIn("pc5.control.entry", program)
        self.assertIn("clr_log_state_at_entry", program,
                      "the log is read from inside the child too, so the parent's timing cannot explain it away")
        self.assertNotIn("Pc5.Core", program, "the control must not depend on the application it is calibrating")

    def test_the_control_is_written_so_this_host_can_check_it_at_all(self):
        """The fixture that failed run `46253068873` failed before it could measure anything: its first version
        put top-level statements under a file-scoped namespace (CS8803) and named `RuntimeInformation` with no
        `System.Runtime.InteropServices` in scope (CS0103), so `dotnet build` exited 1 and the control's whole
        purpose — saying whether the other instruments could speak — went unanswerable. This host has no .NET
        SDK, so no gate here could have caught it by compiling. These checks are what stand in for the compiler
        the runner has and the branch does not: they are narrow on purpose, because a fixture is allowed to be
        plain and is not allowed to be unauditable.
        """
        program = (REPO / "tools/startup-control/Program.cs").read_text(encoding="utf-8")
        project = (REPO / "tools/startup-control/PC5.StartupControl.csproj").read_text(encoding="utf-8")
        code = "\n".join(line for line in program.split("\n") if not line.strip().startswith("//"))
        self.assertNotIn("namespace Pc5.Tools.StartupControl;", program,
                         "top-level statements cannot share a file with a namespace declaration (CS8803)")
        self.assertIn("static int Main(", code,
                      "an explicit entry point, so the shape cannot drift back without a test noticing")
        self.assertIn("<ImplicitUsings>disable</ImplicitUsings>", project,
                      "the control may not rely on SDK-injected usings: they are exactly how a type ends up "
                      "named in a file that imports nothing a reader can see")
        # Every BCL type the fixture names must be imported by the file that names it. This is not a compiler,
        # it is the absence of one: the check fails for the class of defect that cost the run, and says nothing
        # about the rest of the language.
        for type_name, namespace in (
                ("RuntimeInformation", "System.Runtime.InteropServices"),
                ("Process", "System.Diagnostics"), ("ProcessModule", "System.Diagnostics"),
                ("JsonSerializer", "System.Text.Json"), ("JsonSerializerOptions", "System.Text.Json"),
                ("Thread", "System.Threading"), ("File", "System.IO"), ("Path", "System.IO"),
                ("Directory", "System.IO"), ("FileInfo", "System.IO"),
                ("List", "System.Collections.Generic"), ("Dictionary", "System.Collections.Generic"),
                ("IReadOnlyList", "System.Collections.Generic"),
                ("StringComparer", "System"), ("StringSplitOptions", "System"), ("AppContext", "System"),
                ("Environment", "System"), ("Console", "System"), ("Math", "System"),
                ("DateTimeOffset", "System"), ("Exception", "System"), ("Array", "System"),
                ("IDisposable", "System")):
            if re.search(r"\b" + type_name + r"\b", code):
                self.assertIn(f"using {namespace};", code,
                              f"{type_name} needs `using {namespace};` or the build says CS0103")
        for opener, closer in (("{", "}"), ("(", ")"), ("[", "]")):
            self.assertEqual(code.count(opener), code.count(closer),
                             f"unbalanced {opener} in the control's source")

    def test_no_startup_stage_is_proven_on_a_field_no_run_filed(self):
        """`startup_sequence` is the table this branch gets read for, so its one exploitable seam is a promotion
        that cites a field no run ever produced. Run `46256975019` moved `coreclr initialisation` to `proven`, and
        the move is legitimate only because the run it cites filed `child_modules_entry_assembly` — had the stage
        cited `coreclr_log_state` instead, or cited a field from a commit the list does not include, the table
        would be asserting what an instrument could not see. This is that rule made executable: a `proven` row may
        name record keys, and every key it names has to appear in the measurements of a run the sequence lists.
        """
        data = json.loads((LAUNCH_RECORD_DIR / "record.json").read_text(encoding="utf-8"))
        seq = data["startup_sequence"]
        vocabulary = {"proven", "unknown", "not reached on the evidence available", "no"}
        filed = set()
        listed = {int(r) for r in seq["runs"]}
        for run in data["runs"]:
            if int(run["id"]) in listed:
                filed |= set(run.get("measurements", {}))
        self.assertTrue(filed, "the sequence lists runs this record does not carry")
        for stage in seq["stages"]:
            self.assertIn(stage["verdict"], vocabulary, f"{stage['stage']} has an undefined verdict")
            self.assertTrue(stage["evidence"].strip(), f"{stage['stage']} has no evidence line")
            cited = set(re.findall(r"(?:child_modules|coreclr_log|control|corehost|host_window)"
                                   r"_[a-z_]+|process_created_pid", stage["evidence"]))
            if stage["verdict"] == "proven":
                self.assertFalse(cited - filed,
                                 f"{stage['stage']} is proven on {sorted(cited - filed)}, which no listed run filed")

        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        m = re.search(r"  - name: Launch PC5\.exe[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertRegex(body, r"window_shown\s+= \$false",
                      "the literal false is the runner's honesty written down: no interactive desktop, "
                      "no window claim")
        self.assertNotRegex(body, r"window_shown\s+= \$true")
        tool = (REPO / "tools" / "app_evidence.py").read_text(encoding="utf-8")
        self.assertIn("def read_launch(", tool, "and the tool has to refuse a claim that arrives anyway")
        self.assertIn("interactive desktop", tool[tool.index("def read_launch("):],
                      "the refusal must say why, pointing at the human procedure rather than at itself")

    def test_the_step_asks_the_same_assembly_without_an_apphost(self):
        """Run `46258872821` found the child sitting in a titled window of its own —
        `PC5.exe - This application could not be started` — with coreclr and PC5.dll already mapped. That is a
        host-level refusal shown as a dialog, and it is the first named candidate cause this branch has had; it is
        also the reason fifteen `WaitForExit(300000)` calls could never produce a verdict. The route that turns the
        refusal into text is `dotnet PC5.dll --diagnostics`: the same hostfxr, the same hostpolicy, no apphost, and
        its complaint goes to stderr where the step is already listening.
        """
        body = self.step_body(WORKFLOW.read_text(encoding='utf-8'),
                              'Launch PC5.exe headlessly and read its own verdict')
        self.assertIn("dotnet_route_status", body, "the route's own state has to be filed, not implied")
        for key in ("dotnet_route_exit", "dotnet_route_marker", "dotnet_route_dll",
                    "dotnet_route_stdout", "dotnet_route_stderr"):
            self.assertIn(key + " =", body, f"{key} is not filed in the record")
        self.assertIn("""'"' + $routeDll + '" --diagnostics'""", body,
                      "the route asks the same argument the apphost was given, quoted the way the step quotes")
        self.assertIn("no dotnet on PATH", body, "a route that could not be started is a finding about the step")
        self.assertIn("no answer in 120 s", body,
                      "a parked route is filed as no answer, and its pipes are not read afterwards")
        self.assertIn("'no managed entry assembly beside the apphost'", body,
                      "and so is a route with nothing to run")
        self.assertLess(body.index("$rp.WaitForExit(120000)"), body.index("child_main_window_title ="),
                        "the route runs while the apphost's window is still on record, in the same step")
        tool = (REPO / "tools/app_evidence.py").read_text(encoding="utf-8")
        self.assertIn("the same assembly through `dotnet` instead of the apphost", tool,
                      "and the notice has to print it, beside the box it is meant to explain")
        self.assertIn("a box, not the application's window", tool,
                      "so a titled window can never be read as the window M23 asks for")


    def test_the_step_reads_stacks_and_calibrates_the_reader_in_the_same_run(self):
        """A reader that cannot report its own blindness is how instrument B lost nine runs.

        So the launch step is checked for three things at once: the tool is installed before any target
        exists, into a directory the step chose and by a path it then tests; the same call is made on the
        control, whose managed frames are known to exist; and every reading happens before the kill that
        would end it. The hold on the control is part of the instrument, not of the control, and is
        asserted here because an attach that outlives the hold would otherwise read as a blind tool.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        body = self.step_body(run, "Launch PC5.exe")
        for needle in ("& $dotnetPath tool install --tool-path $stackToolDir dotnet-stack 2>&1",
                       "Test-Path -LiteralPath $stackToolExe",
                       "$stackToolStatus = 'no dotnet on PATH'",
                       "$stackToolStatus = 'install produced no executable'",
                       "$stackToolStatus = 'install threw: '",
                       "function Get-ManagedStack($targetPid)",
                       "& $stackToolExe report -p $targetPid"):
            self.assertIn(needle, body, f"the stack instrument is missing {needle!r}")
        # installed before the first target is started, and read while each target is still alive
        self.assertLess(body.index("tool install --tool-path"), body.index("$cp = [System.Diagnostics.Process]::Start"))
        self.assertLess(body.index("$ctrlStack = Get-ManagedStack $ctrlPid"),
                        body.index("Start-Sleep -Milliseconds 1500"),
                        "the calibration has to run while the control still holds")
        self.assertLess(body.index("$childStack = Get-ManagedStack $procPid"), body.index("$proc.Kill($true)"),
                        "a stack read after the kill is a stack read of nothing")
        self.assertLess(body.index("$routeStack = Get-ManagedStack $rp.Id"), body.index("$rp.Kill($true)"),
                        "the route is parked, which is the only moment its stack is evidence")
        self.assertIn(" --hold 15000'", body,
                      "the control must outlive an attach, or a blind reader and a finished process look identical")
        for key in ("stack_tool_status", "stack_tool_note", "control_stack_status", "control_stack_frames",
                    "control_stack_top", "child_stack_status", "child_stack_frames", "child_stack_top",
                    "route_stack_status", "route_stack_frames", "route_stack_top"):
            self.assertIn(key + " =", body, f"{key} is not filed in the record")
        for line in ('Say "stack reader: ', 'Say "calibration, same call on the control: ',
                     'Say "stack of the parked child: ', 'Say "stack of the parked route: '):
            self.assertIn(line, body, f"the notice is missing {line!r}")

    def test_a_stack_reading_that_never_happened_cannot_be_filed_as_a_zero(self):
        # Every field of this instrument is read through one function that returns a state for a null slot, so
        # `frames = 0` can only arrive from a reading that actually ran. The initialisers are asserted as a
        # set because a slot that is only assigned inside a try-block silently means "not taken" nowhere.
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        body = self.step_body(run, "Launch PC5.exe")
        self.assertIn("function StackText($slot, $key)", body)
        self.assertIn("return 'not taken'", body)
        for slot in ("$ctrlStack", "$childStack", "$routeStack"):
            self.assertIn(slot + " = $null", body, f"{slot} has no explicit not-taken state")
            self.assertIn(f"StackText {slot} 'status'", body, f"{slot} status is not read through StackText")
            self.assertIn(f"StackText {slot} 'frames'", body, f"{slot} frames are not read through StackText")
            self.assertNotIn(slot + "['frames']", body,
                             f"{slot} is read directly, so a null slot would throw instead of filing a state")

    def test_the_step_reads_the_body_of_the_box_and_files_its_own_blindness(self):
        """The caption is read by `MainWindowTitle`; the sentence is under it, in the dialog's controls.

        Instrument G walks those controls at the same deadline, without a callback — a delegate is the part
        this host cannot marshal — and every state it can end in is a filed value: no handle, a reader that
        could not be built, a walk that found nothing. The last one matters most, because an empty list from a
        working reader is evidence and an empty list from a broken one is the same shape of nothing.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        body = self.step_body(run, "Launch PC5.exe")
        for needle in ("Add-Type -Namespace 'Pc5' -Name 'Win32' -MemberDefinition",
                       "GetWindow($proc.MainWindowHandle, 5)",
                       "[Pc5.Win32]::GetWindow($bodyH, 2)",
                       "[Pc5.Win32]::GetWindowTextLength($bodyH)",
                       "[Pc5.Win32]::GetWindowText($bodyH, $bodySb, $bodySb.Capacity)",
                       "$dialogBodyStatus = 'no window handle'",
                       "$dialogBodyStatus = 'access failure: '",
                       "while ($bodyH -ne [IntPtr]::Zero -and $bodyGuard -lt 12)"):
            self.assertIn(needle, body, f"instrument G is missing {needle!r}")
        self.assertLess(body.index("$childWindow = ('' + $proc.MainWindowTitle)"),
                        body.index("[Pc5.Win32]::GetWindow($proc.MainWindowHandle, 5)"),
                        "the walk starts from the handle the caption was read from")
        self.assertLess(body.index("$dialogBodyJoined = (@($dialogBodyTexts)"), body.index("$proc.Kill($true)"),
                        "the dialog is destroyed by the kill, so a later read is a read of nothing")
        for key in ("dialog_body_status", "dialog_child_count", "dialog_body_texts"):
            self.assertIn(key + " =", body, f"{key} is not filed in the record")
        for init in ("$dialogBodyStatus = 'not attempted'", "$dialogChildCount = 0", "$dialogBodyTexts = @()",
                     "$dialogBodyJoined = ''"):
            self.assertLess(body.index(init), body.index("$childWindow = ('' + $proc.MainWindowTitle)"),
                            f"{init} has to be set before the block that can skip it")
        self.assertIn('Say "refusal box: ', body, "the reading has to reach the notice, not only the payload")
        self.assertEqual(body.count("$dialogBodyStatus = 'not attempted'"), 1,
                         "the state is initialised once, before the try, or a skipped block fakes an answer")

    def test_the_application_carries_the_runtime_the_box_asked_to_install(self):
        """§10's smallest justified correction, and the sentence that justifies it, in one gate.

        Two runs read one park from two sides: the child's managed stack bottoms out in this assembly's own
        module initializer calling `Bootstrap.TryInitialize`, and the dialog's controls say the Windows App
        Runtime is not installed and ask a person to install it now. The correction that follows from those two
        facts is a deployment mode, not a version bump: carry the runtime. The gate reads the property, the
        evidence sentence and the pin, and refuses any change to the SDK version or the package identity in the
        same file — because the fix is "no machine-wide package needed", and if that stops being true this test
        has to be re-argued from a new run rather than quietly widened.
        """
        proj = (REPO / "app/src/PC5.App/PC5.App.csproj").read_text(encoding="utf-8")
        self.assertIn("<WindowsAppSDKSelfContained>true</WindowsAppSDKSelfContained>", proj,
                      "the run's own dialog asked to install the runtime; this is the property that makes that "
                      "question not exist")
        self.assertIn("<SelfContained>true</SelfContained>", proj,
                      "the downloadable direct-launch test build must carry the .NET runtime too")
        self.assertIn("Do you want to install a compatible Windows App Runtime now?", proj,
                      "the correction has to quote the sentence it answers")
        self.assertIn("46265659235", proj, "and name the run that read it")
        self.assertIn("BootstrapCS.AutoInitialize", proj,
                      "the module-initializer frame is why fifteen waits produced no stdout at all")
        self.assertIn('<PackageReference Include="Microsoft.WindowsAppSDK" Version="1.6.2" />', proj,
                      "the verified pin is unchanged by this fix")
        self.assertNotIn("PackageFamilyName", proj, "this correction is a deployment mode, not an identity")
        self.assertLess(proj.index("<WindowsPackageType>None</WindowsPackageType>"),
                        proj.index("<WindowsAppSDKSelfContained>"),
                        "self-contained is only coherent for the unpackaged form declared above it")
        body = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        for witness in ("child_stack_top", "dialog_body_texts"):
            self.assertIn(witness, body, f"the re-run is measured by {witness}, which has to be filed")

    def test_an_instrument_never_reports_a_state_it_could_not_have_measured(self):
        """Run 46267691162: the child answered in milliseconds, and two instruments called that their own failure.

        The dialog reader printed `the reader could not look (None)` and the record's audit called the verified
        launch incomplete for wanting `cpu_at_deadline` — both the same mistake, one generation later than
        instrument B: an instrument whose *branch* did not run has no answer to give, and a field only a parked
        process can fill is not a defect of a process that never parked. So the states are hoisted above every
        conditional, the filed values are cast, and the CPU sample is demanded only when there was a deadline to
        sample at. A green run that never reached an instrument must read as `not taken`, never as `0` and never
        as a broken reader.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        body = self.step_body(run, "Launch PC5.exe")
        for state in ("$dialogBodyStatus = 'not attempted'", "$dialogChildCount = 0", "$dialogBodyTexts = @()",
                      "$dialogBodyJoined = ''", "$ctrlStack = $null", "$childStack = $null", "$routeStack = $null"):
            self.assertIn(state, body, f"{state} has no unconditional initialiser")
            self.assertLess(body.index(state), body.index("$proc = [System.Diagnostics.Process]::Start("),
                            f"{state} is set after the process exists, so a fast exit can skip it")
        for key in ("dialog_body_status", "dialog_child_count", "dialog_body_texts"):
            self.assertRegex(body, key + r" = \('' \+ \$\w+\)",
                             f"{key} is filed raw, so a skipped branch reaches the record as JSON null")
        self.assertIn("launch step state: $stepState", body,
                      "the step has to announce how far its own tail got, or `exit 1` is the whole report")
        state = [l for l in body.splitlines() if "launch step state:" in l and l.strip().startswith("Say")]
        self.assertEqual(1, len(state),
                         "the step states how far its own tail got, exactly once: `exit 1` alone is not a report")
        self.assertTrue(state[0].count("record self-check:") == 1,
                        "and it must ride the notice the step already writes: the job's channel is 30 annotations "
                        "deep, run `46240557562` lost the two in the middle, and a reading that displaces another "
                        "reading has not added evidence but traded it")

    def test_the_step_files_its_state_where_the_channel_cannot_lose_it(self):
        """Run `46271956955`: the step went red while the recorder called the launch verified, and the sentences
        that explained the difference were among the annotations the job's 30-deep channel kept.

        So the state is filed, not announced: `step_state`, `step_self_check` and `step_tail_error` are written
        back into the launch record and the recorder prints them into `launch record:` — the notice that has
        arrived from every run since the channel was mapped. A tail that can throw has to catch and name itself,
        because `Process completed with exit code 1` reports a failure and never a cause.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        body = self.step_body(run, "Launch PC5.exe")
        self.assertIn('$stepState = "started=$started exit=$exit', body,
                      "the state string is built once, from the step's own variables")
        for field in ("step_state", "step_self_check", "step_tail_error"):
            self.assertRegex(body, r"\$record\['" + field + r"'\] = \('' \+",
                             f"the record has to carry {field} as a string, added through the indexer an ordered"
                             " dictionary really does support")
        self.assertIn("$tailErr = ''", body, "the error slot exists before the block that may fill it")
        self.assertIn("step audit threw", body,
                      "and a caught error in the audit is named, not swallowed by the terminating-error path; the "
                      "message carries no apostrophe because a quote the parser cannot balance loses the step")
        self.assertIn("record state write threw", body,
                      "and the write-back that carries the state has to fail loudly: an error annotation is the"
                      " one thing this channel has never lost")
        self.assertEqual(1, body.count("$stepState = \"started="),
                         "one builder for the sentence, so the notice and the filed field cannot drift")
        tool = (REPO / "tools/app_evidence.py").read_text(encoding="utf-8")
        for key in ("step_state", "step_self_check", "step_tail_error"):
            self.assertIn(f'raw.get("{key}"', tool, f"the recorder never reads {key} the step filed")
        self.assertIn("the step's own state:", tool, "and the notice has to print it")
        self.assertIn("no dialog was opened before the answer", tool,
                      "`not attempted` is an absence the run produced, not a reader that failed")

    def test_the_launch_step_exits_on_its_own_verdict_not_on_a_leftover_code(self):
        """`shell: pwsh` ends the step with whatever `$LASTEXITCODE` the last native command left behind.

        Run `46282286945` proved the consequence: `started=True exit=0 timedOut=False initialized=True`, the filed
        self-check clean, no tail error, and no error annotation from either `exit 1` branch — and the step still
        read `Process completed with exit code 1.` because an instrument probe, not a verdict, set the code. So
        the last statement of the step has to be an `exit` computed from the two claims the step actually makes.
        """
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        body = self.step_body(run, "Launch PC5.exe").rstrip()
        self.assertTrue(body.endswith("if ($started -and $initialized) { exit 0 } else { exit 1 }"),
                        "the step's final act must be its own verdict, or the colour belongs to a probe")
        self.assertNotIn("$LASTEXITCODE\n", body + "\n")

    def test_the_record_understates_no_gate_of_its_own(self):
        """Every `gates_added` entry in the launch record claims a number of cases, and until now nothing
        counted them: a patcher that swallowed a method whole — which happened on this branch, when
        `test_the_launch_step_cannot_claim_a_window` was deleted by an edit whose anchor it was, leaving the
        suite green because the property still held — moved a claimed count out of step with reality and nothing
        noticed. The claim is now an invariant in both directions, so a gate added without the record, or a gate
        lost without anyone meaning to lose it, is red on the next run of `make check`.
        """
        data = json.loads((LAUNCH_RECORD_DIR / "record.json").read_text(encoding="utf-8"))
        for gate in data["gates_added"]:
            source, klass = gate["gate"].split("::")
            text = (REPO / source).read_text(encoding="utf-8")
            segment = re.search(r"class " + klass + r"\b.*?(?=\nclass |\Z)", text, re.S)
            self.assertIsNotNone(segment, f"{gate['gate']} does not exist in this tree")
            found = sorted(re.findall(r"    def (test_\w+)\(", segment.group(0)))
            self.assertEqual(gate["cases"], len(found),
                             f"{gate['gate']} is recorded as {gate['cases']} cases and the file holds {len(found)}")
            # A count alone can be kept honest by an accident: an edit that deletes one gate and adds another
            # leaves the number right, and this branch did exactly that to this test's own sibling. The names are
            # the invariant a compensating error cannot cancel.
            if "case_names" in gate:
                expected_names = sorted(self.CASE_NAME_ALIASES.get(name, name) for name in gate["case_names"])
                self.assertEqual(expected_names, found,
                                 f"{gate['gate']} and the file disagree about which cases exist: "
                                 f"{sorted(set(expected_names) ^ set(found))}")

    def test_the_launch_step_cannot_claim_a_window(self):
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        m = re.search(r"  - name: Launch PC5\.exe[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertRegex(body, r"window_shown\s+= \$false",
                      "the literal false is the runner's honesty written down: no interactive desktop, "
                      "no window claim")
        self.assertNotRegex(body, r"window_shown\s+= \$true")
        tool = (REPO / "tools" / "app_evidence.py").read_text(encoding="utf-8")
        self.assertIn("def read_launch(", tool, "and the tool has to refuse a claim that arrives anyway")
        self.assertIn("interactive desktop", tool[tool.index("def read_launch("):],
                      "the refusal must say why, pointing at the human procedure rather than at itself")

    def test_the_deliverable_is_identified_by_its_full_digest(self):
        # A 16-hex prefix separates two builds; it cannot prove that a copy is this build, and equal
        # sizes are explicitly not identity. The full digest is therefore filed in its own annotation
        # and in the record's artifacts, so a reviewer with another copy can compare them.
        run = (REPO / ".github/workflows/windows-app.yml").read_text(encoding="utf-8")
        m = re.search(r"  - name: Confirm the deliverable[^\n]*\n(.*?)(?=\n      - name: )", run, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("::notice::PC5.exe sha256 (full): $hash", body,
                      "the whole 64 hex digits must reach the one channel a reviewer can always read")
        self.assertNotIn("$hash.Substring(0,16)) under", body.replace("sha256 $($hash.Substring(0,16))", ""),
                         "a prefix must not be the only digest in the step")
        self.assertIn("build/app-sha256.txt", body, "and it must reach the record, not only the log")
        self.assertIn('--artifact "sha256:$((Get-Content build/app-sha256.txt', run,
                      "the record carries the digest too, so prose and JSON cannot disagree about it")

    def test_no_leg_is_asked_to_hold_as_long_as_the_step_is_willing_to_wait(self):
        """A deadline equal to the hold is how a refusal gets filed as a mystery.

        The default leg spent twenty-one attempts reporting nothing: `PC5_GUEST_HOLD_SECONDS` was 120 and its
        `-Limit` was 120, so the session could not finish holding before the step stopped waiting, and the leg that
        exists to answer in its own name answered with a stdout tail and a kill. The rule is general and it is
        arithmetic: for every leg, the hold asked of the application has to be strictly less than the patience asked
        of the process. The two negative controls hold nothing at all, because their verdict is a refusal and a
        refusal that is killed before it is written proves only that the clock was set wrong; the emulator leg keeps
        its hold, since a lifecycle held across a real boot is M24's question, inside a 600 s limit.
        """
        body = self.step_body(WORKFLOW.read_text(encoding="utf-8"), "Start, hold, stop and report")
        default_hold = re.search(r"\[int\]\$Hold = (\d+)", body)
        self.assertIsNotNone(default_hold, "the hold has to be a parameter with a default, not a constant: a "
                                          "constant hold inside a per-leg limit is the collision this case exists "
                                          "to prevent")
        self.assertIn('$psi.EnvironmentVariables[\'PC5_GUEST_HOLD_SECONDS\'] = "$Hold"', body,
                      "and it has to reach the child through the parameter, or the default is the only value that "
                      "is ever honoured")
        calls = re.findall(r"Invoke-Pc5 -Name '([\w-]+)'\s+-Limit (\d+)(?:\s+-Hold (\d+))?", body)
        self.assertEqual(3, len(calls), "the three legs are what this job runs; a fourth needs its own deadline")
        for name, limit, hold in calls:
            effective = int(hold if hold else default_hold.group(1))
            self.assertLess(effective, int(limit),
                            f"leg {name!r} is asked to hold for {effective} s inside a {limit} s wait: it can only "
                            "finish by being killed, and a killed leg reports nothing about why it was refused")
        self.assertIn("$failures += \"the shipped default's leg was still alive at the limit", body,
                      "the collision is also a hosted assertion, so a future edit that re-shares the number shows "
                      "up as a red and not as another silent timeout")
        self.assertIn("if ($d.log -notmatch 'pc5\\.guestboot\\.result failed: engine-is-not-the-test-workload')",
                      body, "and the control is stated positively: the refusal has to arrive as a verdict")

    def test_the_guest_job_greps_only_for_outcomes_the_application_can_write(self):
        """A matcher has to name a string the producer can write.

        The guest job's own verdict check asked the emulator leg for `pc5.guestsession.result booted-held-and-stopped`,
        and `GuestSession` has never written that word: its five endings are declared constants, and the booted one is
        `booted-observed-and-stopped`. No run could have satisfied the check, so `46559496930` and its push twin came
        back red on a vocabulary bug in the fixture while the leg beside the red printed `pc5.guestboot.result ok`
        with 308 serial frames behind it. That is the shape of defect this gate exists for: not a weak assertion, but
        an assertion that cannot be answered, which is worse -- a weak assertion under-reports, an unanswerable one
        reports falsely and then teaches the reader to distrust the red.

        The rule is a set difference rather than a pin, because the fix is not "expect this token instead": the step
        may name any token the application declares and may not name one it does not. The declared set is asserted
        in full so that a fifth outcome in `GuestSession` shows up here as a decision about whether the hosted job
        should notice it, and not as a silent widening of what counts as a booted guest.
        """
        declared = set(re.findall(
            r'public const string Outcome\w+ = "([a-z0-9-]+)"',
            (APP / "src" / "PC5.Core" / "Execution" / "GuestSession.cs").read_text(encoding="utf-8")))
        self.assertEqual({"booted-observed-and-stopped", "booted-observed-and-running",
                          "cancelled-by-request", "refused-before-start", "started-and-failed"}, declared,
                         "the endings a session can end in are a closed set, and this gate reads them from the "
                         "source that writes them; a new one is a decision about the hosted checks, not a detail")
        step = self.step_body(WORKFLOW.read_text(encoding="utf-8"), "Start, hold, stop and report")
        used = set(GUEST_OUTCOME_TOKEN.findall(step))
        self.assertTrue(used, "the step is expected to name at least one session outcome; finding none means the "
                              "matcher this gate protects has been deleted, which is not a pass")
        self.assertEqual([], sorted(used - declared),
                         "the guest job greps for outcome words `GuestSession` cannot write; the job would then be "
                         "red for a reason the application has no way to fix")

    def test_the_launch_step_files_the_reason_and_not_only_the_failed_names(self):
        """`pc5.guestboot.result failed: <names>` says which checks failed; the sentence beside it says why.

        Nineteen attempts were read at the names. The result line is a join of failed check names, and one name
        alone means PC5's session threw before it completed — which is what the launch legs have been reporting
        since the first run that reached them — while the reason, `[guestboot] <check> failed: <exception>`, went
        into `verdict-<leg>.txt`, an artifact file no reader here has ever opened. So the same selection that fills
        that file has to reach the annotation stream, which is the only half of a hosted job this repository can
        read; and it must reach it *as a notice*, because §95 is the record of what happens when a diagnostic can
        touch a verdict.
        """
        body = self.step_body((REPO / ".github" / "workflows" / "windows-app.yml").read_text(encoding="utf-8"),
                              "Start, hold, stop and report")
        self.assertIn(r"Where-Object { $_ -match '\[guestboot\] \S+ failed:' }", body,
                      "the reason lines have to be selected by their own pattern, not by the result line's")
        self.assertIn(r"Where-Object { $_ -match 'pc5\.guestboot\.result' }", body,
                      "and the result selection must stay separate, or the verdict starts depending on prose")
        start = body.index("$said = @(")
        said = body[start:body.index("\n          }", start)]
        self.assertIn("Set-Content", said, "the instrument sits in the loop that already files the artifact")
        self.assertNotIn("$failures", said,
                         "the instrument cannot add a failure: it reports, it does not judge")
        for forbidden in ("throw", "exit ", "$LASTEXITCODE"):
            self.assertNotIn(forbidden, said, f"a diagnostic that can carry {forbidden!r} can silence the step")
        self.assertIn('Say "$($r.name): PC5 said -- $(if ($said)', said,
                      "the reason has to be emitted inside this block, not merely computed: a variable nobody "
                      "prints is how `verdict-<leg>.txt` stayed unread for nineteen attempts")
        self.assertIn('"verdict-" + $r.name + ".txt"', body,
                      "and the artifact copy stays, so the full log is still filed for whoever can open it")
        # The second half of the same lesson, learned from what attempt 21 answered: naming the exception is not
        # the end of the trace, because the emulator's own sentence travels on the child's unredirected stderr.
        # It has been held for every leg and printed for none of them; a notice per leg is the whole change.
        self.assertIn('Say ' + '"$($r.name): emulator stdout/stderr -- ', body,
                         "QEMU's words have to reach the annotation stream for every leg, not only the one whose "
                         "verdict line is missing")
        tail_at = body.index("$tail = ('' + $r.stdout")
        gate_at = body.index("if (-not $line) {")
        self.assertLess(tail_at, gate_at,
                        "$tail must be computed outside the missing-verdict branch, or it exists only for the leg "
                        "that never needed it")
        self.assertIn("(stdout/stderr tail: $tail)", body,
                      "and the existing failure message must keep using the same value, so the eight-line shape "
                      "a reader compares across runs does not drift")
    def test_qemu_provisioning_refusal_records_measured_integrity_facts_and_stays_fatal(self):
        """A package-manager success message did not establish that a usable executable existed. The pinned route
        now records the downloaded installer bytes/hash, its exit status, runner architecture and any rejected
        executable identity, then fails the job instead of falling through to an unpinned provider or skipping the
        real guest test. A refusal that says what was measured and still exits nonzero is the invariant here."""
        text = WORKFLOW.read_text(encoding="utf-8")
        body = self.step_body(text, "Provision QEMU (fail, never skip, when it cannot)")
        self.assertIn("$absent", body, "the expected executable path is no longer classified as absent")
        self.assertIn("$rejections", body, "a rejected executable no longer carries its probe reason")
        self.assertIn("$installerBytes", body)
        self.assertIn("$qemuInstallerSha256", body)
        self.assertIn("$measuredInstallerSha256", body)
        self.assertIn("installerExitCode = $installerExit", body)
        self.assertIn("runnerArchitecture = $env:RUNNER_ARCH", body)
        self.assertIn("runtimeArchitecture = $runtimeArchitecture", body)
        self.assertIn("$failureRecord | ConvertTo-Json", body,
                      "a failed download/hash/install must still leave a structured artifact record")
        self.assertIn("Pinned QEMU $qemuVersion provisioning failed closed", body)
        self.assertIn("exit 1", body,
                      "an unavailable or unverified emulator must end the job, not produce a green note")
        self.assertIn("guest test did not run", body,
                      "provision failure must not be dressed up as a successful or skipped guest result")
        self.assertNotIn("continue-on-error", body)
        self.assertNotIn("choco install qemu", body)
        self.assertNotIn("$winget.Source install", body)


    def test_the_naming_step_describes_the_file_and_not_the_jobs_outcome(self):
        """A step that runs on `always()` may not print a sentence about a red that may not exist.

        `format_failures`' empty-result branch used to read `… so the red is not a test assertion`, and because
        both naming steps are `if: always()` it printed that on green jobs too: `PC5.Core builds and tests
        cross-platform` at `91fae4494` concluded `success` with the notice filed anyway. The comment above the
        Windows step meanwhile promised "a green is silent", which the code had never done — a false statement
        about a step, in the file a future reader trusts to describe it. Both halves are pinned here so the
        instrument stays usable and stops overreaching: the conditional wording, the non-gating `if:`, and no
        silence claim in the comment.
        """
        tool = (REPO / "tools" / "app_evidence.py").read_text(encoding="utf-8")
        body = tool[tool.index("def format_failures"):]
        body = body[:body.index("\ndef ")]
        # The *printed* sentence, not the phrase anywhere in the function: the comment above the return explains
        # the wording and repeats it, so `assertIn("holds no Failed case", body)` stays green when only the
        # comment survives. Mutation M2 — the notice reworded to `no case data was found` — is what found that.
        self.assertRegex(body, r'::notice::the result file holds no Failed case',
                         "the notice no longer states the fact the tool can see, which is the half that has to "
                         "survive any rewording of the other two")
        self.assertIn("if this job is red", body, "the empty-file notice lost the condition that makes it true "
                                                  "on a green run")
        self.assertIn("if it is green", body, "and the other half of it")
        self.assertNotIn("so the red is not", body, "the bare assertion that a red exists is back; this step "
                                                    "runs on always() and cannot know")
        # Both naming steps live in `windows-app.yml` — one per job, since only that workflow runs `dotnet test`
        # and only its two jobs write a `.trx`. `build.yml` has no test project of its own to name cases from.
        for path, label in ((REPO / ".github/workflows/windows-app.yml", label)
                            for label in ("Name the failed cases from the result file (reported, never gating)",
                                          "Name the failed cases from the Windows result file "
                                          "(reported, never gating)")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("a green is silent", text,
                             f"{path.name} promises its naming step stays quiet on green, which it does not")
            self.assertIn(f"- name: {label}", text, f"{path.name} lost the step that names the cases")
            head = text[text.index(f"- name: {label}"):]
            self.assertRegex(head[:200], r"if: always\(\)",
                             f"{label} changed its trigger; if it is no longer unconditional, the conditional "
                             "wording in `format_failures` can go back to a plain statement — the two are one "
                             "decision")

    def test_the_hosted_test_run_names_its_failed_cases_from_the_result_file(self):
        """A red `dotnet test` is only actionable when the failing case is named, and the name must not come
        from console prose.

        Both build jobs were red at `56e6f38` with `Failed! Failed: 1, Passed: 163` and nothing else: the
        annotation pass reads prose, `dotnet test` is free to change its shape, and the raw log that does hold
        the name is unreachable from this environment (`gh run view --log` returns zero bytes, and the artifact
        host behind it is outside the sandbox's egress). So the instrument is the `.trx` the runner writes for
        machines, read by `tools/app_evidence.py --name-failures`, and the two steps are `if: always()` with the
        exit code swallowed — a step that reports a red must not be able to cause one. Mutation-checked: deleting
        either step turns this case red, and so does pointing the reader at the result record's console tail
        instead of the XML.
        """
        text = WORKFLOW.read_text(encoding="utf-8")
        tool = (REPO / "tools/app_evidence.py").read_text(encoding="utf-8")
        for label, path in (("Name the failed cases from the result file (reported, never gating)",
                            "build/app-trx/core.trx"),
                           ("Name the failed cases from the Windows result file (reported, never gating)",
                            "build\\app-trx\\core-windows.trx")):
            self.assertIn(f"- name: {label}", text, f"{label} is gone: a red hosted test would name no case again")
            head = text[text.index(f"- name: {label}"):]
            self.assertRegex(head[:200], r"if: always\(\)",
                             f"{label} is gated, so a job that died earlier would answer with a second red")
            self.assertIn(path, head[:600], f"{label} does not read this job's own result file")
            self.assertIn("--name-failures", head[:600], f"{label} reads something other than the naming mode")
        self.assertIn("|| true", text[text.index("Name the failed cases from the result file"):],
                      "the Linux step can fail the job it is only meant to explain")
        self.assertIn("exit 0", text[text.index("Name the failed cases from the Windows result file"):],
                      "the Windows step can fail the job it is only meant to explain")
        self.assertIn("UnitTestResult", tool, "the reader is no longer reading the result file's cases")
        reader = tool[tool.index("def failed_tests"):]
        reader = reader[:reader.index("\ndef ")]
        self.assertIn('"Failed"', reader, "the reader no longer filters to failures, so a green run prints "
                                          "every case as though it were a finding")
        branch = tool[tool.index("if args.name_failures"):tool.index("    record = build(args)")]
        self.assertIn("return 0", branch, "the naming mode can change a verdict, which is the one thing "
                                          "it is forbidden to do")
        self.assertNotIn("return 1", branch, "and an exit 1 here would be a second, unrelated reason for the "
                                              "job to be red")

    def test_an_unfinished_run_may_be_filed_only_saying_that_it_is_unfinished(self):
        """`in_progress` is admissible in the record's vocabulary, so a row has to earn it.

        Citing a run that has not ended is legitimate — a preservation ref that fires a build, or a PR twin enqueued
        while a fix is being prepared, are both facts about the platform worth recording the moment they happen. What
        is not legitimate is the drift those rows invite: an unfinished run read as coverage, a status word softened
        into a conclusion, or a row that says the run is `in_progress` in a sentence that then claims something about
        what it proved. So the rule is paired: the status word must appear, and the same outcome must say in words
        that it is not a conclusion — the row has to carry one of `not as coverage`, `no conclusion`, `unfinished`,
        `not a guess`, `when this was read`, `was still running`. The last of those is what an older entry already
        said (`… were still `in_progress` on both twins when this was read`), and the rule is written to cover it,
        because a check that only fits the filing that invented it is a check on one sentence. Mutation-checked by stripping that clause from a filed row, which turns the case red while
        `test_the_record_claims_no_hosted_measurement` stays green — the two checks are different, and only the pair
        makes an early filing safe.
        """
        data = json.loads((LAUNCH_RECORD_DIR / "record.json").read_text(encoding="utf-8"))
        status = re.compile(r"\bin_progress\b|\bqueued\b", re.I)
        admits = re.compile(r"not as coverage|no conclusion|not a conclusion|unfinished|not a guess|in progress|"
                            r"when this was read|was still running|no conclusion of its own", re.I)
        for run in data["runs"]:
            outcome = run["outcome"]
            if status.search(outcome):
                self.assertTrue(admits.search(outcome),
                                f"run {run.get('id')} reports a status without saying it is not a conclusion: "
                                + outcome[:120])
        self.assertTrue(any(status.search(r["outcome"]) for r in data["runs"]),
                        "no row is filed as unfinished, so this case has nothing to hold: delete it together with "
                        "the widening in the rule above rather than leaving a check that proves nothing")


    def test_the_changelog_is_a_list_of_bullets_under_one_heading_each(self) -> None:
        """Four structural rules for `docs/CHANGELOG.md`, three of which it broke.

        This file is the one a reader trusts to say what happened, and it is edited by anchored string
        replacement — the same operation that, in `b8808e67f`, ate the `- **lead**` line of the integrity-wiring
        bullet and left a one-space continuation that markdown renders as the tail of the *previous* entry. Two
        `### Changed`/`### Fixed` headings then sat adjacent, from the same class of insertion, which gives the
        rendered page two anchors named `#changed` and an empty section. Nothing in a renderer complains about
        either, and `docs_check.py` resolves anchors without caring that one of them is ambiguous. The preamble
        compounded it by locating bullets positionally ("the newest `### Added`", "six bullets now sit above
        those"): four entries were filed above the items it enumerated, so the sentences were false while still
        reading plausibly — the worst failure this repository keeps meeting.
        """
        text = (REPO / "docs" / "CHANGELOG.md").read_text(encoding="utf-8")
        lines = text.splitlines()

        lost = [f"line {i + 1}: {line[:70]}" for i, line in enumerate(lines)
                if line.startswith(" ") and not line.startswith("  ")]
        self.assertEqual([], lost, "a bullet that lost its `- **lead**` line reads as the previous entry's tail; "
                                   "an indented continuation is two spaces, never one")

        dupes = [f"line {i + 1}" for i in range(len(lines) - 1)
                 if lines[i].startswith("### ") and lines[i] == lines[i + 1]]
        self.assertEqual([], dupes, "the same heading twice in a row is an insertion that did not land where it "
                                   "thought, and it duplicates the anchor every link in this file resolves to")

        for i, line in enumerate(lines):
            if not line.startswith("#"):
                continue
            nxt = next((lines[j] for j in range(i + 1, len(lines)) if lines[j].strip()), "")
            self.assertFalse(nxt.startswith("#"),
                             f"{line.strip()} at line {i + 1} has no content under it: {nxt.strip()!r}")

        preamble = text[:text.index("### Added")]
        for phrase in ("newest `###", "sit above those", "below the newest", "after the budget"):
            self.assertNotIn(phrase, preamble, "the preamble is locating bullets by position again, which is "
                                                "how it went false last time; a `§` number is the only locator "
                                                "that survives an insertion at the top")


class GuestEvidenceTests(unittest.TestCase):
    """EXP-BF: the ladder's E2 rung may only be reached by a guest that wrote its own completion line.

    The defect this class exists to keep out was real and shipped: `Pc5TestBackend` declared
    `EvidenceLevel.GenericGuest` while its own tick loop ran, so the E2 sentence in `Contracts.cs` —
    `a generic guest ran under {BackendId}; this is not PS5 execution` — was printable by a process that
    had never started a guest of any kind. The correction lowers that backend to E1 and puts the promotion
    rule in exactly one place, in `EmulatedGuestBackend`. A test suite can pin behaviour; this gate pins
    the *shape*, so a future edit cannot re-open the hole by accident.
    """

    CORE = REPO / "app" / "src" / "PC5.Core"
    TEST_PROJECT = REPO / "app" / "tests" / "PC5.Core.Tests"

    @staticmethod
    def _read(path):
        return (GuestEvidenceTests.CORE / path).read_text(encoding="utf-8")

    def test_the_test_backend_earns_less_than_it_is_capped_at(self):
        source = self._read(Path("Execution") / "Pc5TestBackend.cs")
        self.assertIn(
            "MaximumEvidenceLevel => EvidenceLevel.GenericGuest", source,
            "M24 requires the shipped backend to declare the generic-guest ceiling; that line is a limit "
            "and it stays")
        self.assertIn(
            "var level = EvidenceLevel.ApplicationBuilds;", source,
            "and the *earned* level is E1: EXP-BF's correction is that a workload no longer tracks the "
            "ceiling it happens to be capped at")
        self.assertNotIn(
            "? EvidenceLevel.GenericGuest : EvidenceLevel.ApplicationBuilds", source,
            "the conditional that handed the E2 sentence to a tick loop must not come back")
        self.assertIn("as the ceiling M24 requires of it", source,
                      "the ceiling/earned distinction has to be written where the code lives, or the next "
                      "reader collapses them and re-inflates the claim")

    def test_the_promotion_rule_lives_in_exactly_one_place(self):
        backend = self._read(Path("Execution") / "EmulatorGuestBackend.cs")
        self.assertIn("running && completion is not null && kind == GuestKind.GenericGuest", backend,
                      "E2 needs a generic guest *and* an observed completion; if either half can promote "
                      "on its own, the run is not evidence")
        promotion_sites = [
            path for path in (self.CORE / "Execution").glob("*.cs")
            if "EvidenceLevel.GenericGuest" in path.read_text(encoding="utf-8")
            and not path.name.endswith("Pc5TestBackend.cs")
        ]
        naming = sorted(p.name for p in promotion_sites)
        self.assertEqual(
            ["Contracts.cs", "EmulatorGuestBackend.cs"], naming,
            "only the contract (which defines the rung) and the guest backend (which can earn it) may "
            "name `GenericGuest` in PC5.Core")

    def test_no_backend_can_volunteer_a_boot(self):
        offenders = []
        for path in (self.CORE / "Execution").glob("*.cs"):
            text = path.read_text(encoding="utf-8")
            for needle in ("booted = true", "BootCompleted = true", "guestBooted = true", "Level = EvidenceLevel.GenericGuest"):
                if needle in text:
                    offenders.append(f"{path.name}: {needle}")
        self.assertEqual([], offenders,
                         "a boot is an observation of the guest's output, never an assignment; the "
                         "completion is built from a scanned line and the level is derived from it")

    def test_the_completion_is_an_observation_and_not_a_flag(self):
        contracts = self._read(Path("Execution") / "Contracts.cs")
        start = contracts.index("record GuestCompletionEvidence")
        record = contracts[start:start + 600]
        for field in ("Marker", "ObservedLine", "AtUtc", "Source"):
            self.assertIn(field, record,
                          f"`GuestCompletionEvidence` has to carry {field}: a record a reader can audit "
                          "needs the line, the clock and the stream it came from")
        self.assertIn("record GuestImageEvidence", contracts,
                      "the image being run is evidence too: path, digest, size and kind, or nothing is attributable")

    def test_the_emulator_version_is_read_or_left_null(self):
        launcher = self._read(Path("Execution") / "GuestProcess.cs")
        backend = self._read(Path("Execution") / "EmulatorGuestBackend.cs")
        self.assertIn('startInfo.ArgumentList.Add("--version")', launcher,
                      "the banner has to come from the binary; a version string typed into a record is "
                      "exactly the kind of confident detail that has cost this project retracted remedies")
        self.assertIn("StandardOutputEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true)",
                      launcher)
        self.assertIn("StandardErrorEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true)",
                      launcher)
        self.assertIn("or DecoderFallbackException", launcher,
                      "malformed redirected output must be refused, not replacement-decoded into an accepted banner")
        probe_tests = (self.TEST_PROJECT / "ProcessGuestLauncherTests.cs").read_text(encoding="utf-8")
        self.assertIn("VersionProbeRefusesMalformedUtf8RatherThanAcceptingReplacementCharacters", probe_tests)
        self.assertIn("emulatorVersion = banner", backend)
        self.assertIn("version unread", backend,
                      "and the status says so when nothing was read")

    def test_guest_session_stop_cancels_before_waiting_for_its_lifecycle_gate(self):
        session = self._read(Path("Execution") / "GuestSession.cs")
        stop_start = session.index("public async Task<string> StopAsync(")
        stop_end = session.index("public void StopOnClose(", stop_start)
        stop = session[stop_start:stop_end]
        self.assertLess(stop.index("stopPending = true"), stop.index("Cancel(current)"),
                        "reserve the stop before cancellation so a new start cannot evade it")
        self.assertIn("await gate.WaitAsync(CancellationToken.None)", stop,
                      "after accepting Stop, do not abandon process cleanup when its caller token is cancelled")
        self.assertIn("StopCoreAsync(CancellationToken.None)", stop)
        begin = session[session.index("private CancellationTokenSource BeginActive("):
                       session.index("private void Cancel(", session.index("private CancellationTokenSource BeginActive("))]
        self.assertIn("if (stopPending)", begin)
        self.assertIn("if (active is not null)", begin)
        run = session[session.index("private async Task<GuestSessionOutcome> RunAsyncCoreAsync("):
                     session.index("private static string Classify(")]
        self.assertIn("await gate.WaitAsync(lifecycle.Token)", run)
        self.assertIn("await engine.StartAsync(lifecycle.Token)", run)
        self.assertIn("if (stage is (\"boot-wait\" or \"started\" or \"hold\") "
                      "&& IsLifecycleInProgress() && !IsStopPending())", " ".join(run.split()),
                      "failures only request backend teardown while an active lifecycle exists and no accepted Stop owns it")
        self.assertIn("var mayNeedExplicitStop = stage is", run)
        self.assertIn("&& IsLifecycleInProgress();", run,
                      "a non-active failure must release its source instead of blocking a retry")
        self.assertIn("if (!teardownCompleted", run,
                      "a record that predates an accepted Stop must be finalized after its teardown completes")
        self.assertIn("await StopCoreAsync(CancellationToken.None)", run,
                      "an owned lifecycle must still tear down after cancellation or a post-boot failure")

    def test_execution_inputs_have_central_limits_and_boundary_cases(self):
        limits = self._read(Path("Execution") / "ExecutionInputLimits.cs")
        for declaration in (
            "GuestRecordMaxBytes = 1_048_576",
            "SerialTailMaxBytes = 262_144",
            "DiagnosticOutputMaxCharactersPerStream = 8_192",
            "EmulatorVersionBannerMaxCharacters = 512",
            "DiagnosticLineMaxCharacters = 512",
            "EmulatorVersionProbeTimeout = TimeSpan.FromSeconds(5)",
            "EmulatorVersionKillGrace = TimeSpan.FromSeconds(1)",
        ):
            self.assertIn(declaration, limits, f"the central input policy lost `{declaration}`")

        record = self._read(Path("Execution") / "GuestImageRecord.cs")
        self.assertIn("ReadBoundedRecordBytes(path)", record)
        self.assertIn("GuestRecordMaxBytes + 1", record,
                      "the record reader has to detect a concurrent one-byte overrun without reading an unbounded file")
        backend = self._read(Path("Execution") / "EmulatorGuestBackend.cs")
        self.assertIn("var maximum = ExecutionInputLimits.SerialTailMaxBytes", backend)
        self.assertIn("var start = length - count", backend)
        self.assertIn("stream.Seek(start, SeekOrigin.Begin)", backend)
        self.assertIn("serialTruncated && !startsAtLineBoundary", backend)
        self.assertIn("if (completeLine && found is null && CarriesMarker", backend,
                      "partial serial writes must not be accepted as guest completion lines")
        launcher = self._read(Path("Execution") / "GuestProcess.cs")
        self.assertEqual(launcher.count("BoundedTextCaptureReader.ReadAsync("), 2,
                         "both redirected streams must be drained concurrently through the same bounded reader")
        self.assertIn("this.versionProbeTimeout = versionProbeTimeout ?? ExecutionInputLimits.EmulatorVersionProbeTimeout", launcher)
        self.assertIn("Task.Delay(versionProbeTimeout)", launcher)
        self.assertIn("processExited && stdout.IsCompleted && stderr.IsCompleted", launcher,
                      "an exited parent is not enough if a descendant still holds a redirected pipe open")
        self.assertIn("Task.WhenAll(new Task[] { waitForExit, drain })", launcher,
                      "process and redirected-reader cleanup must both be bounded by the grace period")
        self.assertIn("process.Kill(entireProcessTree: true)", launcher)
        cases = (self.TEST_PROJECT / "ExecutionInputLimitsTests.cs").read_text(encoding="utf-8")
        for case in (
            "DiagnosticCaptureAcceptsTheLimitAndDetectsOneCharacterOverWithoutRetainingIt",
            "DiagnosticCaptureCancelsAReaderThatDoesNotProduceOutput",
        ):
            self.assertIn(case, cases, f"the bounded diagnostic reader lost `{case}`")

    def test_the_shipped_app_checks_the_ceiling_and_the_earned_level(self):
        self_check = (self.CORE.parent / "PC5.App" / "Diagnostics" / "StartupSelfCheck.cs").read_text(encoding="utf-8")
        self.assertIn("engine.MaximumEvidenceLevel == EvidenceLevel.GenericGuest", self_check,
                      "the app certifies the declared ceiling, because M24 asks for it by name")
        self.assertIn("ceiling-is-a-limit-not-a-claim", self_check,
                      "and it certifies the distinction too: the same engine declares E2 as its cap and "
                      "earns E1 as its status, and a self-check that reads only one of the two cannot tell "
                      "a limit from a claim")
        self.assertIn("status.Level == EvidenceLevel.ApplicationBuilds", self_check)

    def test_a_ps5_image_through_this_backend_is_refused_not_promoted(self):
        backend = self._read(Path("Execution") / "EmulatorGuestBackend.cs")
        self.assertIn("GuestKind.Ps5Component or GuestKind.Ps5SystemSoftware", backend,
                      "routing a PS5 image through an emulator must be a refusal with a reason, not a "
                      "level the infrastructure hands out for free")
        self.assertIn("PS5_SYSTEM_SOFTWARE_MAP.md", backend,
                      "and the refusal has to point at the dependency analysis behind it")

    def test_the_guest_tests_exist_and_name_their_own_cases(self):
        tests = "\n".join(
            (self.TEST_PROJECT / name).read_text(encoding="utf-8")
            for name in ("EmulatedGuestBackendTests.cs", "EmulatedGuestBackendLifecycleTests.cs")
        )
        for case in (
            "AGenericGuestThatWritesItsOwnLineEarnsE2AndSaysWhatItIsNot",
            "AWorkloadThatBootsPerfectlyIsStillNotAGuest",
            "StartingTheEmulatorAloneIsNotABoot",
            "ASerialFileLeftByAnEarlierRunCannotLaunderThisOne",
            "ADigestThatDisagreesStopsTheRunBeforeTheEmulatorStarts",
            "ASizeThatDisagreesStopsTheRunAndNamesBothNumbers",
            "AnInitramfsDigestThatDisagreesStopsTheRunBeforeTheEmulatorStarts",
            "ARecordedInitramfsThatIsMissingIsRefusedBeforeTheEmulatorStarts",
            "AnInitramfsSubstitutedAfterInitializationIsRefusedBeforeTheEmulatorStarts",
            "AnInitramfsChangedDuringArgumentCompositionIsRecheckedBeforeLaunch",
            "ARecordBackedLaunchRefusesArgumentsThatPointElsewhereThanTheVerifiedInitramfs",
            "AGuestImageSubstitutedAfterInitializationIsRefusedBeforeTheEmulatorStarts",
            "AGuestImageChangedDuringArgumentCompositionIsRecheckedBeforeLaunch",
            "ARecordBackedLaunchRefusesArgumentsThatPointElsewhereThanTheVerifiedKernel",
            "ARecordBackedLaunchRefusesAlternateKernelAndInitramfsSwitchesAfterVerifiedPairs",
            "ARecordBackedLaunchRefusesDuplicateKernelSwitchesEvenWhenBothNameTheVerifiedFile",
            "ARecordBackedLaunchRefusesAnUnsupportedProfileOrAnyQemuProfileOverride",
            "ARecordBoundCompletionAcceptsOnlyItsExactNonceAndACanonicalBootId",
            "ARecordBoundCompletionRefusesAWrongNonceOrMalformedBootId",
            "ATailBoundaryCannotCreateAFalseWholeWordMarker",
            "AMarkerWithoutItsLineTerminatorIsNotACompletionEvent",
            "InvalidUtf8CannotCreateAMarkerWordBoundaryOrStartACompletion",
            "ABackendCannotRenameItsConcreteImplementationWithAnOptionsId",
            "AConfigurationCannotNameADifferentBackendThanTheOneTheFactorySelected",
            "SerialPollingKeepsOnlyTheConfiguredTailAtAndAboveItsByteLimit",
            "AMissingImageBlocksTheLifecycleInsteadOfInventingOne",
            "NoImageNoMarkerAndNoKindAreEachRefusedAsConfiguration",
            "ABackendNeverStartsAGuestBeforeItHasBeenConfigured",
            "AGuestThatExitsEarlyReportsItsCodeAndItsLastLine",
            "AGuestThatHangsIsKilledAndFiledAsATimeout",
            "ALongerWordThatBeginsWithTheMarkerIsNotTheCompletionEvent",
            "TheCompletionItQuotesIsTheMarkerLineAndNotTheNoticeThatGotThereFirst",
            "ACancellationKillsTheEmulatorAndFailsTheLifecycle",
            "ACancellationAlreadyAskedForBeforeTheStartIsStillACancellation",
            "StopDuringBootCancelsAndReapsTheProcessBeforeReturning",
            "AStopRaceWithACompletedBootRefusesTheSecondMoveAndNotTheFirst",
            "PAUSEAndResumeAreRefusedRatherThanSimulated",
            "AStopWithAMonitorIsReportedAsGracefulAndLeavesNothing",
            "TheSameEmulatorBackendCanOwnMoreThanOneCompleteGuestLifecycle",
            "AFailedReinitializationDoesNotLeakThePreviousLifecycleEvidence",
            "AStopWithoutAMonitorIsAKillAndIsNamedAsOne",
            "AGuestProcessThatSurvivesAKillIsFiledAsAnOrphan",
            "ABackendWithASuspectedOrphanRefusesToOverwriteItsUnresolvedProcess",
            "AHostWithoutTheEmulatorIsUnsupportedAndCeilsAtE1",
            "ABackendRecoversFromAnUnavailableProbeWhenQemuBecomesAvailable",
            "TheVersionBannerIsOnlyEverWhatWasRead",
            "AVersionBannerAtTheLimitIsAcceptedAndOneCharacterOverIsRefused",
            "CancellingAnEmulatorVersionProbePropagatesWithoutClaimingHostSupport",
            "AMissingEmulatorBinaryCannotBeStartedAndSaysSo",
            "NothingRunsAndNothingIsClaimedBeforeAnythingHappens",
            "TheRecordCarriesGuestIdentityBackendIdentityAndImageIdentity",
            "TheRealLauncherIsHonestAboutAHostWithNoEmulator",
        ):
            self.assertIn(case, tests, f"the guest contract lost its case `{case}`")
        self.assertEqual(tests.count("[Fact]"), 51,
                         "51 cases, all of them named above; a case that disappears is a rule that stopped being "
                         "enforced. The repeat-lifecycle case prevents the one composed backend from failing on a "
                         "second attempt, the failed-retry case prevents prior completion/shutdown facts from leaking "
                         "into a new attempt, the recovery case makes a repaired QEMU selection usable without restart, "
                         "and the orphan case prevents a suspected live process from being overwritten by a new run")

    def test_the_image_record_reader_has_its_own_cases_enumerated(self):
        """The reader that refuses to invent an image is only as good as the cases that make it refuse.

        The enumeration exists because of run `937d48b3d`, the first head on which this project compiled at all:
        two of the then-eight cases failed, and both were the *tests* asserting sentences the reader had never
        written — an origin string that named a filename instead of the builder's declaration, and a digest
        fixture that was invalid JSON rather than an invalid digest. A case list pinned here is what makes the
        next deletion or silent weakening cost somebody a red gate.
        """
        tests = (self.TEST_PROJECT / "GuestImageRecordTests.cs").read_text(encoding="utf-8")
        for case in (
            "ABuilderRecordLoadsIntoAnImageAMarkerAndACommandLine",
            "TheArgumentsFollowTheRecordAndNotTheCdromShapeTheOptionsDefaultTo",
            "ARecordMissingAnyHalfOfItsIdentityIsRefusedByName",
            "ARecordWithAnUnsupportedGenericQemuProfileIsRefusedByField",
            "ASizeOrDigestThatCannotBeCheckedIsRefusedRatherThanRepaired",
            "AnOriginThatIsNotRecordedNamesTheRecordAndNotAProvenance",
            "ARecordNamingPs5MaterialIsRefusedBeforeAnEmulatorIsNamed",
            "AnAbsentUnreadableOrUnparsableFileGivesThreeDifferentSentences",
            "ARecordCarriesThePairTheBackendComparesAndEditsNeitherHalf",
            # The ninth, added by the run that finally read QEMU's own stderr: a rule not about what the reader may
            # refuse but about what it may hand over. A path the emulator has to resolve for itself is a second
            # resolution of the same file, and a second resolution is how a verified kernel became "No such file or
            # directory" on both twins of 46552859422.
            "ARecordWithRelativePathsStillHandsTheEmulatorAbsoluteOnes",
            "AGuestImageRecordExactlyAtItsByteLimitIsReadable",
            "AGuestImageRecordOneByteOverItsLimitIsRefusedBeforeParsing",
            "AUtf8BomIsAcceptedButInvalidUtf8IsRefusedAsAnEncodingError",
            "TheApplicationLaunchPlanCarriesTheRecordInitramfsAndExactMarkerLineIntoTheBackend",
            "AnInitramfsDigestOrSizeThatCannotBeCheckedIsRefused",
            "AnUppercaseNonceIsRefusedInsteadOfBeingRewrittenAtRuntime",
            "QemuCannotBePointedAtAFileOtherThanTheHashedKernel",
            "QemuCannotBePointedAtAFileOtherThanTheHashedInitramfs",
        ):
            self.assertIn(case, tests, f"the reader lost its case `{case}`")
        self.assertEqual(tests.count("[Fact]"), 18,
                         "18 cases, all named above; a nineteenth is a new rule about what this reader may refuse or "
                         "pass on, and it has to be written down to be kept")
        for needle in ("\"the xunit fixture itself\"", "declared by the record at", "`kernel.sha256`",
                       "`kernel.bytes`"):
            self.assertIn(needle, tests, f"the case list no longer pins `{needle}`: the origin is the builder's "
                                         "sentence and the refusals name the key and the value")

    def test_the_launch_read_entry_headings_are_unique_and_contiguous_by_position(self):
        """The renumber that was asserted to have fixed the duplicated headings had itself duplicated two.

        Entry 78's prose records a repair: three headings read `## Entry 64`, so the numbering was shifted
        `43..78` and the proof was described as mechanical. Measured here, the shipped file carries `77` twice
        and `78` three times while `65` and `66` name nothing at all — the script raised the numbers from 65
        onward by two and left the two blocks it was meant to free sitting on `67` and `68`, which is exactly
        what a collision looks like when only the tail is checked. Nothing caught it because nothing enforced
        it: `make docs-check` resolves links, anchors and cited paths, and this file's only numbering gate
        recomputes the closing count line. A reference to "entry 78" in that state does not name one entry, and
        a claim of having fixed the numbering is worth precisely the mechanism that checks it — so the rule is
        derived from file order rather than remembered: numbers strictly ascending, no duplicate, no gap, from
        the first numbered heading to the last.
        """
        readme = (LAUNCH_RECORD_DIR / "README.md").read_text(encoding="utf-8")
        found = [int(m.group(1)) for m in re.finditer(r"^## Entry (\d+) —", readme, re.M)]
        self.assertTrue(found, "no numbered entries at all: the file's own numbering scheme has changed shape")
        self.assertEqual(len(found), len(set(found)),
                         f"duplicated entry headings {sorted({n for n in found if found.count(n) > 1})}: a "
                         "reference to 'entry N' cannot resolve while two headings carry it")
        self.assertEqual(found, sorted(found),
                         "entry numbers run backwards somewhere: the file order is the chronology, so a number "
                         "below its predecessor is an entry filed out of its place")
        self.assertEqual(found, list(range(found[0], found[-1] + 1)),
                         f"the numbers {found[0]}..{found[-1]} are not contiguous: a gap is a heading that was "
                         "raised past, which is how the two collisions above were made")

    def test_the_readmes_closing_count_line_is_recomputed_not_remembered(self):
        """The README's last sentence claims its numbers are derived, so a gate has to derive them.

        Entry 54 found that sentence carrying `7 commits with the marker line filed and 20 with a process
        creation` while the record it says it derives from held 10 and 23 such entries. Neither number was wrong
        when it was written; both were written once, and then the file grew underneath them. That is the failure
        this cycle keeps meeting in three different costumes — a test method nobody runs, a bundle nobody filed, a
        count in prose with nothing between it and the file — and a sentence that *advertises* its derivation is
        the worst of them, because it invites the reader to skip the check it just promised. So the definitions are
        spelled out (entries, and distinct heads, over the whole `runs` array) and this gate recomputes all eight
        numbers from `record.json` (the third tally being `workflow_dispatch` runs, which `windows app` needs at an evidence-only head because its `on:push` is path-gated), which is the only way the promise is worth anything.
        """
        readme = (LAUNCH_RECORD_DIR / "README.md").read_text(encoding="utf-8")
        line = readme.rstrip("\n").splitlines()[-1]
        data = json.loads((LAUNCH_RECORD_DIR / "record.json").read_text(encoding="utf-8"))
        runs = data["runs"]
        pattern = (r"^(\d+) PR runs, (\d+) push twins and (\d+) dispatched runs, (\d+) entries in "
                   r"`record\.json`, (\d+) of them quoting `pc5\.selfcheck\.result ok` \((\d+) distinct "
                   r"heads\) and (\d+) recording `process created=True` \((\d+) distinct heads\)")
        found = re.match(pattern, line)
        self.assertIsNotNone(found,
                             "the closing sentence no longer has the shape this gate can recompute — rewrite the "
                             "sentence and this gate together, which is the pair that keeps a number honest")

        def counted(needle):
            hits = [run for run in runs if needle in json.dumps(run, ensure_ascii=False)]
            return len(hits), len({run.get("at") for run in hits})

        marker, created = counted("pc5.selfcheck.result ok"), counted("process created=True")
        expected = (sum(1 for r in runs if r["kind"] == "pull_request"),
                    sum(1 for r in runs if r["kind"] == "push"),
                    sum(1 for r in runs if r["kind"] not in ("pull_request", "push")), len(runs),
                    marker[0], marker[1], created[0], created[1])
        self.assertEqual(expected, tuple(int(x) for x in found.groups()),
                         f"record.json says {expected} and the README's closing line says otherwise; the counts "
                         "here are recomputed on every `make check`, so the sentence has to be regenerated rather "
                         "than edited by hand")
        self.assertEqual(expected[0] + expected[1] + expected[2], expected[3],
                         "a filed run is a pull request, a push or a dispatch: a total that does not add up means a "
                         "`kind` was invented or an entry was half-written")

    def test_a_stop_names_which_kind_of_stop_it_was(self):
        backend = self._read(Path("Execution") / "EmulatorGuestBackend.cs")
        for clause in (
            "still alive after Kill, orphan suspected",
            "process ownership ended without an observed exit; orphan suspected",
            "emulator honoured its monitor and exited",
            "the monitor was not acknowledged; process exit was observed",
            "shutdown has not been requested",
        ):
            self.assertIn(clause, backend,
                          f"the status detail has to be able to say `{clause}`: a kill described as a "
                          "graceful stop is the same class of error as a workload described as a guest")
        self.assertIn("stopAcknowledged = stoppingProcess.ShutdownWasGraceful && !orphanSuspected", backend,
                      "graceful is derived from what the process reported, never from what the backend attempted")
        # The other half of the same rule, one file down: what the process *asks*. The wording above came out
        # of a hosted finding — runs `46361381311` and `46363632540` failed the real-guest case on `graceful`
        # for eight boots in a row, all of them healthy, because `system_powerdown` is the only thing ever
        # written and a distribution kernel answers it through an ACPI button driver that lives in a module
        # the initramfs cannot load. A request that cannot be honoured is not a shutdown policy.
        process = self._read(Path("Execution") / "GuestProcess.cs")
        request = re.search(r'StandardInput\.Write\("([^"]+)"\)', process)
        self.assertIsNotNone(request, "the graceful shutdown request is no longer one literal write")
        # The C# source spells its escapes, and this gate reads the source: the delimiter here is the two
        # characters a C reader sees, not the byte the compiled program sends.
        lines = re.split(r"\\n", request.group(1))
        self.assertEqual(["system_powerdown", "quit", ""], lines,
                         "the monitor is asked for the guest's own power-down first and for the emulator's "
                         f"`quit` second, in that order, in one write; the request read is {lines}")

    def test_the_shutdown_vocabulary_is_not_filed_twice(self):
        """The phrases a stop is described with are asserted by the C# case *and* by this gate's clauses.

        Both lists were written from the same backend string, which means a rewording that updates only one of
        them goes green locally and red on the runner — the failure shape this file exists to prevent. Pinning
        the harness's own `Assert.Contains` against the backend's clause makes the two edit together or not at
        all, and it is cheap because both are literals.
        """
        backend = self._read(Path("Execution") / "EmulatorGuestBackend.cs")
        harness = APP / "tests" / "PC5.Core.RealGuest.Tests" / "RealGuestBootTests.cs"
        phrase = "emulator honoured its monitor and exited"
        self.assertIn(f'? "{phrase}"', backend,
                      "the graceful clause of the shutdown detail is no longer the one asserted by the harness")
        self.assertIn(f'Assert.Contains("{phrase}", stopped.Detail', harness.read_text(encoding="utf-8"),
                      "the real-guest case asserts a different sentence from the one the backend writes")

    def test_the_ladder_words_and_the_code_sentence_still_match(self):
        vision = (REPO / "docs" / "PRODUCT_VISION.md").read_text(encoding="utf-8")
        self.assertIn("`E2` a generic guest boots", vision,
                      "the rung's definition is the thing the code sentence has to be checked against")
        contracts = self._read(Path("Execution") / "Contracts.cs")
        self.assertIn("a generic guest ran under {BackendId}; this is not PS5 execution", contracts,
                      "the E2 claim string is unchanged: EXP-BF made the sentence harder to earn, it did "
                      "not soften it")

    def test_the_emulator_is_never_handed_a_path_it_has_to_resolve_itself(self):
        """The argv must name files outright, because QEMU resolves a relative path from its own directory.

        The cause that twenty-one attempts could not see and one printed sentence settled: the guest image builder
        records the `--out` it is handed, CI hands it a relative one, and `ProcessGuestLauncher.Start` starts the
        emulator in the serial log's directory rather than the workspace. So `-kernel build\\guest\\guest-kernel`
        pointed at nothing while the reader had verified that very file seconds earlier — QEMU's own words, on both
        twins of run 46552859422: `could not open kernel file 'build\\guest\\guest-kernel': No such file or
        directory`. The fix is one resolution applied where the command is composed, and this gate holds the shape
        of it because a C# case cannot be compiled here: the behaviour case
        `ARecordWithRelativePathsStillHandsTheEmulatorAbsoluteOnes` is pinned to exist so the day the suite runs on
        a host with dotnet, it is the one that bites.
        """
        source = self._read(Path("Execution") / "GuestImageRecord.cs")
        start = source.index("public IReadOnlyList<string> BuildArguments(")
        body = source[start:source.index("return arguments;", start)]
        self.assertIn("Path.GetFullPath(Image.Path)", body,
                      "the kernel path has to be resolved before it is handed over, or the emulator decides "
                      "which file was meant")
        self.assertIn("Path.GetFullPath(Initramfs.Path)", body,
                      "and the recorded initramfs with it, so the loaded path is the one whose digest was compared")
        for pair in ('"-kernel", kernelPath', '"-initrd", initrdPath'):
            self.assertIn(pair, body, f"the argv must carry the resolved value ({pair}); a `Path.GetFullPath` "
                                      "call whose result is never used is a comment with a semicolon")
        self.assertNotIn('"-kernel", Image.Path', body,
                        "the raw record value must not reach the argument list again")

        backend = self._read(Path("Execution") / "EmulatorGuestBackend.cs")
        self.assertIn('arguments[index].StartsWith(option + "=", StringComparison.Ordinal)', backend,
                      "a later joined `-kernel=...` or `-initrd=...` spelling must not override a checked pair")
        self.assertIn('arguments[index].StartsWith("-" + option + "=", StringComparison.Ordinal)', backend,
                      "also refuse long-option joined spellings instead of treating them as unrelated argv text")
        self.assertIn('string.Equals(arguments[index], "-" + option, StringComparison.Ordinal)', backend,
                      "also refuse a long-option pair rather than ignoring it beside the verified pair")

        fixture = (REPO / "app" / "tests" / "PC5.Core.Tests" / "GuestImageRecordTests.cs").read_text(
            encoding="utf-8")
        self.assertIn("[Fact]\n    public void ARecordWithRelativePathsStillHandsTheEmulatorAbsoluteOnes()",
                      fixture,
                      "the behaviour case has to be a Fact the runner executes, not a method that exists")
        self.assertIn("kernelOverride: Path.Combine(\"from-the-cwd\"", fixture,
                      "and it has to exercise the relative shape the builder actually writes, since every other "
                      "record in that file is absolute -- which is why the defect survived twenty-one runs")



class GenericGuestCpuProfileGateTests(unittest.TestCase):
    """Keep the generic QEMU selection wired separately from host CPUID and genuine PS5 requirements."""

    CORE = REPO / "app" / "src" / "PC5.Core"
    TEST_PROJECT = REPO / "app" / "tests" / "PC5.Core.Tests"

    def _read(self, path):
        return (self.CORE / path).read_text(encoding="utf-8")

    def test_generic_guest_cpu_profile_flows_from_record_to_checked_launch(self):
        record = self._read(Path("Execution") / "GuestImageRecord.cs")
        session = self._read(Path("Execution") / "GuestSession.cs")
        backend = self._read(Path("Execution") / "EmulatorGuestBackend.cs")
        builder = (REPO / "tools" / "guest_image.py").read_text(encoding="utf-8")
        real_guest = (REPO / "app" / "tests" / "PC5.Core.RealGuest.Tests" / "RealGuestBootTests.cs").read_text(
            encoding="utf-8")
        workflow = (REPO / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")

        for field in ("qemu.machine", "qemu.accel", "qemu.cpu"):
            self.assertIn(f'("{field}"', record, f"the C# reader does not require {field}")
        for assignment in (
            "QemuMachine = qemuMachine,",
            "QemuAcceleration = qemuAcceleration,",
            "QemuCpuModel = qemuCpuModel,",
            '"-machine", QemuMachine',
            '"-accel", QemuAcceleration',
            '"-cpu", QemuCpuModel',
        ):
            self.assertIn(assignment, record, f"the image record does not preserve/launch {assignment!r}")
        for assignment in (
            "GuestMachine = Record.QemuMachine,",
            "GuestAcceleration = Record.QemuAcceleration,",
            "GuestCpuModel = Record.QemuCpuModel,",
        ):
            self.assertIn(assignment, session, f"the application launch plan drops {assignment!r}")
        for guard in (
            'ArgumentsSpecifyExactly(arguments, "machine", configuration.GuestMachine!)',
            'ArgumentsSpecifyExactly(arguments, "accel", configuration.GuestAcceleration!)',
            'ArgumentsSpecifyExactly(arguments, "cpu", configuration.GuestCpuModel!)',
            '"machine" => new[] { "-machine", "--machine", "-M" }',
            '"accel" => new[] { "-accel", "--accel" }',
            '"cpu" => new[] { "-cpu", "--cpu" }',
            '"-enable-kvm"',
        ):
            self.assertIn(guard, backend, f"the backend does not enforce {guard!r}")
        for key, env_name in (("machine", "PC5_GUEST_MACHINE"),
                              ("accel", "PC5_GUEST_ACCEL"),
                              ("cpu", "PC5_GUEST_CPU_MODEL")):
            self.assertIn(f'"{key}": QEMU_', builder)
            self.assertIn(f'"{env_name}"', builder)
            self.assertIn(f'Variable("{env_name}")', real_guest)
        self.assertIn('eval "$(python3 tools/guest_image.py --out "$dir" --print-env)"', workflow,
                      "the real-guest job must pass the recorded QEMU profile from the builder into the harness, "
                      "not substitute another hand-maintained selection")
        self.assertIn("PC5_GUEST_MACHINE", workflow)
        self.assertIn("PC5_GUEST_ACCEL", workflow)
        self.assertIn("PC5_GUEST_CPU_MODEL", workflow)
        self.assertIn("ARecordBackedLaunchRefusesAnUnsupportedProfileOrAnyQemuProfileOverride",
                      (self.TEST_PROJECT / "EmulatedGuestBackendTests.cs").read_text(encoding="utf-8"))
        self.assertIn("ARecordWithAnUnsupportedGenericQemuProfileIsRefusedByField",
                      (self.TEST_PROJECT / "GuestImageRecordTests.cs").read_text(encoding="utf-8"))


class SettingsStartupSourceTests(unittest.TestCase):
    """Pin the real composition path for corrupt settings without pretending to run WinUI on Linux.

    The core tests exercise the malformed-file result; this source-level check makes sure normal `OnLaunched`
    still routes that result through its production catch-and-rethrow rather than activating a window or silently
    converting a failed first launch into a recovery claim. A Windows desktop run remains separate evidence.
    """

    REPO = Path(__file__).resolve().parents[1]

    def test_corrupt_settings_abort_normal_startup_before_window_activation(self):
        settings = (self.REPO / "app" / "src" / "PC5.Core" / "Configuration" / "SettingsStore.cs").read_text(
            encoding="utf-8")
        quarantine = (self.REPO / "app" / "src" / "PC5.App" / "Platform" / "WindowsSettingsFileQuarantine.cs").read_text(
            encoding="utf-8")
        settings_tests = (self.REPO / "app" / "tests" / "PC5.Core.Tests" / "SettingsAndLogTests.cs").read_text(
            encoding="utf-8")
        app = (self.REPO / "app" / "src" / "PC5.App" / "App.xaml.cs").read_text(encoding="utf-8")
        main_window = (self.REPO / "app" / "src" / "PC5.App" / "MainWindow.xaml.cs").read_text(
            encoding="utf-8")
        catch_start = settings.index("catch (JsonException exception)")
        malformed = settings[catch_start:settings.index("if (loaded is null)", catch_start)]
        launched = app[app.index("protected override void OnLaunched"):app.index("public sealed class HostComposition")]

        self.assertIn("throw new Pc5Exception(", malformed,
                      "a malformed settings file must be an explicit configuration failure")
        self.assertIn("application startup aborted", malformed,
                      "the settings log must describe the failed launch, not claim defaults were used")
        self.assertNotIn("defaults used", malformed,
                         "a refused launch cannot report that the application started on defaults")
        self.assertIn("QuarantineCorruptSettings(stream)", malformed,
                      "quarantine must remain bound to the open handle whose bytes failed JSON parsing")
        self.assertIn("ArgumentNullException.ThrowIfNull(fileQuarantine)", settings,
                      "the core must not silently fall back to a path-only Windows quarantine implementation")
        self.assertRegex(main_window,
                         r"new Pc5\.Core\.Configuration\.SettingsStore\(\s*"
                         r"new WindowsSettingsFileQuarantine\(\),",
                         "the settings save path must satisfy the new explicit Windows quarantine constructor")
        self.assertIn("SameFile(parsedInfo, currentInfo)", quarantine,
                      "Windows must reject a replacement pathname before quarantine")
        self.assertIn("FileFlagOpenReparsePoint", quarantine,
                      "Windows quarantine must open the source reparse point itself rather than follow it")
        self.assertIn("FileAttributeReparsePoint", quarantine,
                      "Windows quarantine must refuse a source carrying the reparse-point attribute")
        self.assertIn("SetFileInformationByHandle(fileHandle, FileRenameInfo", quarantine,
                      "Windows quarantine must rename the checked handle rather than re-resolve the source path")
        self.assertIn("WindowsQuarantineDoesNotMoveAReplacementInsteadOfTheParsedFile", settings_tests,
                      "the Windows pathname-replacement regression case is missing")
        self.assertIn("WindowsQuarantineRefusesASettingsFileThatIsAReparsePoint", settings_tests,
                      "the Windows reparse-point refusal regression case is missing")
        self.assertIn('$"sha256 :{Oid}"', settings_tests,
                      "whitespace before the digest-label colon needs a settings regression case")
        self.assertIn('$"sha256: {Oid}"', settings_tests,
                      "whitespace after the digest-label colon needs a settings regression case")
        self.assertIn("new WindowsSettingsFileQuarantine()", launched,
                      "normal app startup must inject the Windows identity-bound quarantine")
        self.assertEqual(2, app.count("new WindowsSettingsFileQuarantine()"),
                         "headless and interactive startup must use the same Windows quarantine implementation")
        load = launched.index("new SettingsStore(new WindowsSettingsFileQuarantine(),")
        activation = launched.index("window.Activate();")
        self.assertLess(load, activation,
                        "the application activates its window before the production settings load completes")
        failure = launched[launched.index("catch (Exception exception)", load):]
        self.assertIn('log?.Error("app.003"', failure)
        self.assertIn("throw;", failure,
                      "OnLaunched must not swallow the settings exception and misreport a successful launch")


class RuntimeReadinessUiSourceTests(unittest.TestCase):
    """Pin the shared preflight contract and the operation-specific Windows controls without claiming a GUI run."""

    REPO = Path(__file__).resolve().parents[1]

    def test_runtime_preflight_is_shared_by_guest_start_and_the_user_report(self):
        preflight = (self.REPO / "app/src/PC5.Core/Execution/ExecutionPreflight.cs").read_text(encoding="utf-8")
        report = (self.REPO / "app/src/PC5.Core/Diagnostics/RuntimeReadinessReport.cs").read_text(encoding="utf-8")
        session = (self.REPO / "app/src/PC5.Core/Execution/GuestSession.cs").read_text(encoding="utf-8")
        view_model = (self.REPO / "app/src/PC5.App/ViewModels/LifecycleViewModel.cs").read_text(encoding="utf-8")
        window = (self.REPO / "app/src/PC5.App/MainWindow.xaml.cs").read_text(encoding="utf-8")
        xaml = (self.REPO / "app/src/PC5.App/MainWindow.xaml").read_text(encoding="utf-8")
        tests = (self.REPO / "app/tests/PC5.Core.Tests/ExecutionPreflightTests.cs").read_text(encoding="utf-8")
        tests += (self.REPO / "app/tests/PC5.Core.Tests/RuntimeReadinessReportTests.cs").read_text(encoding="utf-8")
        lifecycle_tests = (self.REPO / "app/tests/PC5.Core.Tests/GuestSessionTests.cs").read_text(encoding="utf-8")

        self.assertIn("ExecutionPreflight.CaptureAsync(engine, lifecycle.Token)", session,
                      "the Start path must consume the same engine probe/status assessment shown to the user")
        self.assertIn("backend initialization did not complete", session,
                      "an initialization exception must leave the shared state machine recoverable, not stuck in Initializing")
        self.assertIn("preflight.Refusal()", session,
                      "the lifecycle cannot ignore a probe/status ceiling violation")
        self.assertIn("ExecutionPreflight.CaptureAsync(engine, cancellationToken)", report)
        self.assertIn("hostProbe.DetectAsync(cancellationToken)", report)
        self.assertIn("await Task.WhenAll(hostTask, executionTask)", report,
                      "the independent host and selected-backend probes should share one user action")
        self.assertIn('schema = "pc5.runtime-readiness/1"', report)
        self.assertIn("GuestImageRecordRequired", report)
        self.assertIn("GuestEngineFactory.BackendId", report,
                      "an omitted record argument must not make the selected emulator look startable")
        self.assertIn("not a guest and not PS5 execution", preflight)
        self.assertIn("generic guest execution only; not PS5 execution", preflight)
        self.assertIn("File.WriteAllTextAsync(textPath, report.ToText())", view_model)
        self.assertIn("File.WriteAllTextAsync(jsonPath, report.ToJson())", view_model)
        self.assertIn("StartButton.Content = viewModel.StartActionText", window)
        self.assertIn("StartButton.IsEnabled = viewModel.StartActionEnabled", window)
        self.assertIn("StopButton.IsEnabled = viewModel.StopActionEnabled", window)
        self.assertIn("!host.GuestLifecycle.HasActiveAttempt", view_model,
                      "Start and Probe must also be disabled during preflight, before the state machine enters Initializing")
        self.assertIn("host.GuestLifecycle.HasActiveAttempt && State is not ExecutionState.Stopping", view_model,
                      "Stop must remain available during preflight but be disabled while teardown is already stopping")
        self.assertIn("Changed?.Invoke();\n        return starting;", view_model,
                      "the controls must redraw after GuestSession registers its active attempt")
        self.assertIn("public bool HasActiveAttempt", session)
        self.assertIn("State is not (ExecutionState.Initializing or ExecutionState.Starting", view_model)
        self.assertIn("State is ExecutionState.Initializing or ExecutionState.Starting", view_model)
        self.assertIn("!HasActiveAttempt && machine.Current is not (ExecutionState.Initializing", session)
        self.assertIn('Content="Probe runtime readiness"', xaml)
        self.assertIn("Start generic guest (not PS5)", view_model)
        self.assertIn("Start PC5 test workload (not a guest)", view_model)
        self.assertIn('Assert.False(root.TryGetProperty("overallPercentage", out _))', tests,
                      "the JSON regression must reject an aggregate percentage field")
        for case in (
            "TheShippedTestBackendPreflightDoesNotInitializeOrStartAWorkload",
            "AProbeCannotExceedTheCeilingItsBackendDeclared",
            "AStatusCannotExceedTheCeilingItsBackendDeclared",
            "AReadableQemuProbeWithNoImageRecordIsNotReportedAsAStartableGuest",
        ):
            self.assertIn(case, tests, f"missing runtime-preflight regression: {case}")
        for case in (
            "AnInitializationExceptionCannotLeaveTheSharedStateMachineStuckInitializing",
            "NonActiveStartFailuresDoNotStopTheEngineOrStrandTheSession",
            "StopOnCloseLogsTeardownFaultsInsteadOfThrowingFromTheClosedHandler",
            "StopOnCloseCancelsASelectedEnginePreflightBeforeInitialization",
            "StopOnCloseCancelsAnInitializationInProgress",
            "StopDuringInitializationCancelsTheAttemptWithoutStoppingAnUnstartedBackend",
        ):
            self.assertIn(case, lifecycle_tests, f"missing lifecycle cancellation/failure regression: {case}")


if __name__ == "__main__":
    unittest.main()
