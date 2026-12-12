"""Prove retained trees through actual inventory, scope, cache and file engines."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_stock_empty import ROOT
from tests.test_stock_empty import compile_command as empty_command


def compile_command(output: Path, revision: int = 17818) -> list[str]:
    command = empty_command(output, revision)
    for source in (
        "stock_file_proof.c",
        "stock_inventory.c",
        "stock_inventory_tree.c",
        "stock_tree.c",
        "stock_tree_native.c",
    ):
        command.insert(-2, str(ROOT / "finalizer/transaction" / source))
    return [
        part.replace(
            "finalizer/tests/stock_empty_test.c", "finalizer/tests/stock_inventory_tree_test.c"
        )
        for part in command
    ]


class StockInventoryTree(unittest.TestCase):
    def test_complete_retained_trees_and_unknown_owners(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-native-tree-") as directory:
            executable = Path(directory) / "inventory-tree"
            for revision in (17818, 19148):
                with self.subTest(revision=revision):
                    subprocess.run(compile_command(executable, revision), check=True)
                    result = subprocess.run(
                        [str(executable)],
                        check=True,
                        capture_output=True,
                        text=True,
                        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                    )
                    self.assertIn("Retained native tree inventory", result.stdout)


if __name__ == "__main__":
    unittest.main()
