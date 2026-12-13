"""Bounded ARM926 execution of the independent optional SDK demonstration."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class OptionalSdkExampleTest(unittest.TestCase):
    def test_editor_services_and_scope_exit_within_budget(self) -> None:
        prefix = os.environ.get("CROSS_COMPILE", "arm-none-eabi-")
        if not shutil.which(prefix + "gcc"):
            self.skipTest("ARM GCC/newlib unavailable; this execution gate runs in the ARM profile")
        with tempfile.TemporaryDirectory(prefix="aspex-optional-sdk-") as temporary:
            folder = Path(temporary)
            build = folder / "build"
            built = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "apps/build.py"),
                    "--manifest",
                    str(ROOT / "sdk/examples/optional-libraries/manifest.json"),
                    "--toolchain-prefix",
                    prefix,
                    "--out",
                    str(build),
                    "--dist",
                    str(build / "dist"),
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            application = json.loads((build / "build-report.json").read_text())["applications"][0]
            self.assertLessEqual(application["memory_bytes"] + 31, 50 * 1024)
            artifact = application["artifact"]
            output = folder / "arm"
            checked = subprocess.run(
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
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            report = json.loads((output / "arm-contract.json").read_text())
            self.assertEqual(report["status"], "passed")
            self.assertEqual(len(report["scenarios"]), 14)
            self.assertEqual({row["peak_heap_bytes"] for row in report["scenarios"]}, {0})
            self.assertFalse(report["original_os_execution"])


class OptionalSdkToolchainAvailability(unittest.TestCase):
    def test_host_only_profile_skips_before_building(self) -> None:
        result = unittest.TestResult()
        with (
            patch.object(shutil, "which", return_value=None) as compiler,
            patch.object(subprocess, "run") as run,
        ):
            OptionalSdkExampleTest("test_editor_services_and_scope_exit_within_budget").run(result)
        compiler.assert_called_once_with(os.environ.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc")
        run.assert_not_called()
        self.assertEqual(len(result.skipped), 1)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.failures, [])


if __name__ == "__main__":
    unittest.main()
