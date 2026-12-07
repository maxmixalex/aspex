"""Explicit SDK paging contracts, using real host files and injected failures."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(binary: Path, *, compiler: str | None = None) -> list[str]:
    return [
        compiler or os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic",
        "-O2",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-I",
        str(ROOT / "services/include"),
        "-I",
        str(ROOT / "sdk/include"),
        str(ROOT / "sdk/src/paged.c"),
        str(ROOT / "sdk/tests/paged_test.c"),
        "-o",
        str(binary),
    ]


class PagedContracts(unittest.TestCase):
    def test_real_files_eviction_and_fault_recovery(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-paged-") as temporary:
            folder = Path(temporary)
            binary = folder / "paged-test"
            compiled = subprocess.run(
                compile_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            checked = subprocess.run(
                [str(binary), str(folder / "backstore.tmp")],
                capture_output=True,
                text=True,
                # This runner uses ptrace; explicit fixture ownership counts
                # check leaks while ASan/UBSan check memory access behavior.
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                check=False,
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("cleanup PASS", checked.stdout)
            self.assertFalse((folder / "backstore.tmp").exists())


if __name__ == "__main__":
    unittest.main()
