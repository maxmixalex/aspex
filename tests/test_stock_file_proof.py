"""Validate the read-only reader through the real journal/borrow state machines."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_stock_fs_borrow import compile_command as borrow_command


def compile_command(output: Path) -> list[str]:
    command = borrow_command(output)
    command.insert(-2, str(ROOT / "finalizer/transaction/stock_file_proof.c"))
    command.insert(-2, str(ROOT / "migration/src/archive_directory.c"))
    return [
        part.replace(
            "finalizer/tests/stock_fs_borrow_test.c", "finalizer/tests/stock_file_proof_test.c"
        )
        for part in command
    ]


class StockFileProof(unittest.TestCase):
    def test_read_only_identity_cursor_and_cleanup_boundaries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-file-") as directory:
            binary = Path(directory) / "file-proof"
            built = subprocess.run(
                compile_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            result = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Read-only stock file proof fixture passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
