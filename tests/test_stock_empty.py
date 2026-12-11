"""Read-only empty scope through the real FS/chain/reference state machines."""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(output: Path, revision: int = 17818) -> list[str]:
    sources = (
        "finalizer/transaction/stock_empty.c",
        "finalizer/transaction/stock_chain.c",
        "finalizer/transaction/stock_fs_borrow.c",
        "finalizer/transaction/stock_journal.c",
        "migration/src/archive_directory.c",
        "migration/src/archive_cache_read.c",
        "migration/src/archive_empty.c",
        "migration/src/archive_v2.c",
        "migration/src/removal_codec.c",
        "migration/src/removal_journal.c",
        "migration/src/removal_owner.c",
        "bootstrap/src/sha256.c",
        "finalizer/tests/stock_empty_test.c",
    )
    defines = (
        f"ASPEX_STOCK_REVISION={revision}",
        "ASPEX_STOCK_READONLY_MODEL=1",
        "ASPEX_STOCK_CHAIN_TRIAL=1",
        "ASPEX_STOCK_BOOT_QUIET=1",
        "ASPEX_STOCK_WORKER_CONTINUITY=1",
        "ASPEX_STOCK_PRODUCER_FENCE=1",
        "ASPEX_STOCK_POWER_LIVE=1",
    )
    return [
        *shlex.split(os.environ.get("CC", "cc")),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-g",
        *("-D" + value for value in defines),
        *(
            "-I" + str(ROOT / name)
            for name in (
                "finalizer/include",
                "finalizer/transaction",
                "migration/include",
                "bootstrap/include",
                "services/include",
                "runtime/src",
                "runtime/include",
                "include",
            )
        ),
        *(str(ROOT / name) for name in sources),
        "-o",
        str(output),
    ]


class StockEmptyTests(unittest.TestCase):
    def test_empty_scope_and_retained_unknown_owners(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "stock-empty"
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
