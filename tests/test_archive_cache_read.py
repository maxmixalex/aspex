"""Actual cache reference/owner logic with only the native boundary replaced."""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFINES = (
    "ASPEX_STOCK_REVISION=17818",
    "ASPEX_STOCK_READONLY_MODEL=1",
    "ASPEX_STOCK_CHAIN_TRIAL=1",
    "ASPEX_STOCK_BOOT_QUIET=1",
    "ASPEX_STOCK_WORKER_CONTINUITY=1",
    "ASPEX_STOCK_PRODUCER_FENCE=1",
    "ASPEX_STOCK_POWER_LIVE=1",
)


def compile_command(output: Path, revision: int = 17818) -> list[str]:
    return [
        *shlex.split(os.environ.get("CC", "cc")),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-g",
        *(
            "-D"
            + (
                f"ASPEX_STOCK_REVISION={revision}"
                if value.startswith("ASPEX_STOCK_REVISION=")
                else value
            )
            for value in DEFINES
        ),
        *(
            "-I" + str(ROOT / name)
            for name in ("migration/include", "services/include", "bootstrap/include")
        ),
        str(ROOT / "migration/src/archive_directory.c"),
        str(ROOT / "migration/src/archive_cache_read.c"),
        str(ROOT / "migration/tests/archive_cache_read_test.c"),
        "-o",
        str(output),
    ]


class ArchiveCacheReadTests(unittest.TestCase):
    def test_actual_reference_owner_and_failures(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "archive-cache-read"
            for revision in (17818, 19148):
                with self.subTest(revision=revision):
                    subprocess.run(compile_command(output, revision), check=True)
                    subprocess.run(
                        [str(output)],
                        check=True,
                        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                    )


if __name__ == "__main__":
    unittest.main()
