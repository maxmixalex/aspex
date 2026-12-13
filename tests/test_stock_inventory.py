"""Check complete inventory through the real journal, borrow, reader and chain engines."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_stock_file_proof import compile_command as file_command


def compile_command(output: Path) -> list[str]:
    command = file_command(output)
    for name in ("stock_chain.c", "stock_inventory.c"):
        command.insert(-2, str(ROOT / "finalizer/transaction" / name))
    return [
        part.replace(
            "finalizer/tests/stock_file_proof_test.c", "finalizer/tests/stock_inventory_test.c"
        )
        for part in command
    ]


class StockInventory(unittest.TestCase):
    def test_complete_readonly_inventory_and_retained_owners(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-inventory-") as directory:
            executable = Path(directory) / "inventory"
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
            self.assertIn("Complete read-only stock inventory fixture passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
