"""Exercise the concrete original I/O adapter through faultable ABI boundaries."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as catalog_compile_command


def compile_command(output: Path) -> list[str]:
    command = catalog_compile_command(
        [
            "finalizer/transaction/stock_journal.c",
            "migration/src/archive_v2.c",
            "migration/src/removal_codec.c",
            "migration/src/removal_journal.c",
            "migration/src/removal_owner.c",
            "bootstrap/src/sha256.c",
            "finalizer/tests/stock_journal_test.c",
        ],
        (),
        output,
    )
    for include in ("finalizer/include", "finalizer/transaction", "runtime/src"):
        command[1:1] = ["-I", str(ROOT / include)]
    return command


class StockJournal(unittest.TestCase):
    def test_original_abi_adapter_lifecycle_and_retained_failures(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-journal-") as directory:
            executable = Path(directory) / "stock-journal"
            command = compile_command(executable)
            compiled = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            result = subprocess.run(
                [str(executable)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Original ABI boundary fixture passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
