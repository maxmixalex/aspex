"""Separate original worker delivery and bounded collector lifecycle."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as native_command


def compile_command(executable: Path) -> list[str]:
    command = native_command(
        [
            "finalizer/transaction/stock_boot_quiet.c",
            "finalizer/transaction/stock_worker_continuity.c",
            "finalizer/transaction/stock_journal.c",
            "migration/src/removal_owner.c",
            "finalizer/tests/stock_worker_continuity_test.c",
        ],
        (),
        executable,
    )
    command[1:1] = ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections"]
    for include in ("finalizer/include", "finalizer/transaction"):
        command[1:1] = ["-I", str(ROOT / include)]
    return command


class StockWorkerContinuity(unittest.TestCase):
    def test_anchored_delivery_and_bounded_original_release(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-continuity-") as directory:
            executable = Path(directory) / "stock-continuity"
            compiled = subprocess.run(
                compile_command(executable), capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            result = subprocess.run(
                [str(executable)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Anchored worker continuity", result.stdout)


if __name__ == "__main__":
    unittest.main()
