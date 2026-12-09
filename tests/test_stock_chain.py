"""Check complete original allocation chains and fail-stop owner retention."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as catalog_compile_command


def compile_command(output: Path) -> list[str]:
    command = catalog_compile_command(
        ["finalizer/transaction/stock_chain.c", "finalizer/tests/stock_chain_test.c"],
        (),
        output,
    )
    for include in ("finalizer/include", "finalizer/transaction"):
        command[1:1] = ["-I", str(ROOT / include)]
    return command


class StockChain(unittest.TestCase):
    def test_original_allocation_and_freed_cluster_postconditions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-chain-") as directory:
            executable = Path(directory) / "stock-chain"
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
            self.assertIn("Original FAT chain evidence fixture passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
