"""Check retained-tree metadata using the existing archive codec and SHA implementation."""

import hashlib
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as catalog_compile_command


def compile_command(output: Path) -> list[str]:
    command = catalog_compile_command(
        [
            "finalizer/transaction/stock_tree.c",
            "migration/src/archive_v2.c",
            "bootstrap/src/sha256.c",
            "finalizer/tests/stock_tree_test.c",
        ],
        (),
        output,
    )
    for include in ("finalizer/include", "finalizer/transaction"):
        command[1:1] = ["-I", str(ROOT / include)]
    return command


def directory_vector() -> str:
    encoded = bytearray(b"AXDIRS01" + struct.pack("<III", 17818, 10, 0))
    for index in range(3):
        raw = bytearray(32)
        if index < 2:
            raw[:11] = b"." + (b"." if index else b" ") + b" " * 9
            raw[11] = 0x10
            struct.pack_into("<H", raw, 26, 0 if index else 10)
        encoded += struct.pack("<III", index, 1000, index * 32) + raw
    encoded += struct.pack("<I", 2)
    return hashlib.sha256(encoded).hexdigest()


class StockTree(unittest.TestCase):
    def test_retained_metadata_topology_aliases_and_global_chains(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-tree-") as directory:
            binary = Path(directory) / "tree"
            compiled = subprocess.run(
                compile_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            result = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Retained stock tree metadata fixture passed", result.stdout)
            self.assertIn("DIRECTORY_SHA=" + directory_vector(), result.stdout)


if __name__ == "__main__":
    unittest.main()
