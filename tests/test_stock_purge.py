"""Exercise native purge glue with real ownership engines and fake ABI boundaries."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_stock_inventory import compile_command as inventory_command


def compile_command(output: Path) -> list[str]:
    command = inventory_command(output)
    command[1:1] = ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections"]
    for source in (
        "finalizer/transaction/stock_boot_quiet.c",
        "finalizer/transaction/stock_worker_continuity.c",
        "finalizer/transaction/stock_producer_fence.c",
        "finalizer/transaction/stock_purge.c",
        "finalizer/transaction/stock_inventory_tree.c",
        "finalizer/transaction/stock_tree.c",
        "finalizer/transaction/stock_tree_native.c",
        "finalizer/transaction/stock_empty.c",
        "migration/src/archive_empty.c",
        "migration/src/archive_cache_read.c",
        "migration/src/archive_cache_read_native.c",
        "finalizer/transaction/finalizer_admission.c",
        "finalizer/tests/finalizer_admission_fixture.c",
        "migration/src/removal_purge.c",
    ):
        command.insert(-2, str(ROOT / source))
    return [
        value.replace(
            "finalizer/tests/stock_inventory_test.c", "finalizer/tests/stock_purge_test.c"
        )
        for value in command
    ]


class StockPurge(unittest.TestCase):
    def test_actual_native_state_engines_and_uncertain_removal(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-purge-") as directory:
            output = Path(directory) / "purge"
            build = subprocess.run(
                compile_command(output), capture_output=True, text=True, check=False
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            result = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Stock purge uses real durable journal", result.stdout)


if __name__ == "__main__":
    unittest.main()
