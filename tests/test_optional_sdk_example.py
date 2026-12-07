"""Bounded ARM926 execution of the independent optional SDK demonstration."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class OptionalSdkExampleTest(unittest.TestCase):
    def test_editor_services_and_scope_exit_within_budget(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-optional-sdk-") as temporary:
            folder = Path(temporary)
            build = folder / "build"
            subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "apps/build.py"),
                    "--manifest",
                    str(ROOT / "sdk/examples/optional-libraries/manifest.json"),
                    "--toolchain-prefix",
                    os.environ.get("CROSS_COMPILE", "arm-none-eabi-"),
                    "--out",
                    str(build),
                    "--dist",
                    str(build / "dist"),
                ],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            application = json.loads((build / "build-report.json").read_text())["applications"][0]
            self.assertLessEqual(application["memory_bytes"] + 31, 50 * 1024)
            artifact = application["artifact"]
            output = folder / "arm"
            subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "sdk/examples/optional-libraries/tests/check_optional_arm.py"),
                    "--axf",
                    str(build / "dist" / (artifact + ".axf")),
                    "--elf",
                    str(build / (artifact + ".elf")),
                    "--out",
                    str(output),
                ],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            report = json.loads((output / "arm-contract.json").read_text())
            self.assertEqual(report["status"], "passed")
            self.assertEqual(len(report["scenarios"]), 14)
            self.assertEqual({row["peak_heap_bytes"] for row in report["scenarios"]}, {0})
            self.assertFalse(report["original_os_execution"])


if __name__ == "__main__":
    unittest.main()
