"""Original delayed-suspension ownership and failure retention."""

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
            "finalizer/transaction/stock_worker_lease.c",
            "finalizer/tests/stock_worker_lease_test.c",
        ],
        (),
        executable,
    )
    for include in ("finalizer/include", "finalizer/transaction"):
        command[1:1] = ["-I", str(ROOT / include)]
    return command


class StockWorkerLease(unittest.TestCase):
    def test_native_ownership_and_failure_retention(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-worker-") as directory:
            executable = Path(directory) / "stock-worker"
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
            self.assertIn(
                "Original worker lease ownership and failure retention passed", result.stdout
            )


if __name__ == "__main__":
    unittest.main()
