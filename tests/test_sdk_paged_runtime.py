"""Real FatFs/runtime/SDK ownership integration and permanent media errors."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(binary: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O1",
        "-g",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        *[
            "-I" + str(ROOT / p)
            for p in (
                "services/include",
                "sdk/include",
                "storage/include",
                "storage",
                "external/fatfs",
            )
        ],
        *[
            str(ROOT / p)
            for p in (
                "services/src/resources.c",
                "services/src/exchange.c",
                "storage/src/exchange.c",
                "storage/src/inspect.c",
                "external/fatfs/ff.c",
                "external/fatfs/ffunicode.c",
                "sdk/src/paged.c",
                "sdk/src/paged_api.c",
                "sdk/tests/paged_runtime_test.c",
            )
        ],
        "-o",
        str(binary),
    ]


class PagedRuntimeContracts(unittest.TestCase):
    def test_real_fatfs_cleanup_and_permanent_errors(self) -> None:
        if not (ROOT / "external/fatfs/ff.c").is_file():
            self.skipTest("Pinned FatFs dependency unavailable")
        with tempfile.TemporaryDirectory(prefix="aspex-paged-runtime-") as temporary:
            binary = Path(temporary) / "runtime-test"
            compiled = subprocess.run(
                compile_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            checked = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("orphan boundary PASS", checked.stdout)


if __name__ == "__main__":
    unittest.main()
