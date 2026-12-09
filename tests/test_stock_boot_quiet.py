"""Reject queued/dequeued original work before the read-only boot census."""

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
            "finalizer/tests/stock_boot_quiet_test.c",
        ],
        (),
        executable,
    )
    for include in ("finalizer/include", "finalizer/transaction"):
        command[1:1] = ["-I", str(ROOT / include)]
    return command


class StockBootQuiet(unittest.TestCase):
    def test_native_queue_retirement_and_fail_stop(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-boot-") as directory:
            executable = Path(directory) / "stock-boot"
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
            self.assertIn("Original boot queue retirement fixture passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
