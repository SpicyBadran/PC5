"""The BIOS boot gate must read the ESP that was paired with its isolated ISO build."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class BootTestBuildIsolationTests(unittest.TestCase):
    def test_make_passes_the_matching_build_esp_to_the_boot_harness(self) -> None:
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        recipe = re.search(r"(?m)^boot-test:([^\n]*)\n((?:\t[^\n]*\n)+)", makefile)
        self.assertIsNotNone(recipe, "the boot-test target and its recipe must remain explicit")
        prerequisites, commands = recipe.groups()
        self.assertIn("$(ISO)", prerequisites)
        self.assertIn("$(ESP_IMAGE)", prerequisites)
        self.assertIn("tests/boot_test.py --iso $(ISO) --esp-image $(ESP_IMAGE)", commands)
        self.assertIn("--out-dir $(BUILD)/test --json-out $(BUILD)/test/boot-evidence.json", commands)

        harness = (ROOT / "tests" / "boot_test.py").read_text(encoding="utf-8")
        self.assertIn('ap.add_argument("--esp-image"', harness)
        self.assertIn("esp_kernel_copies(args.iso, args.esp_image)", harness)
        self.assertIn('os.path.join(ROOT, "build", "efi.img")', harness,
                      "direct harness invocations retain the repository build-directory default")


if __name__ == "__main__":
    unittest.main()
