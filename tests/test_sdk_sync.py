"""Caller-owned synchronization on a concurrent, bounded ID6 host adapter."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(
    output: Path, *, sanitizer: str = "address,undefined", example: bool = False
) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-O1",
        "-g",
        "-pthread",
        "-fsanitize=" + sanitizer,
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-I" + str(ROOT / "sdk/include"),
        "-I" + str(ROOT / "services/include"),
        str(ROOT / "sdk/src/ax_sync.c"),
        *([str(ROOT / "sdk/src/ax_ui.c")] if example else []),
        str(ROOT / "sdk/tests" / ("sync_example_test.c" if example else "sync_test.c")),
        "-o",
        str(output),
    ]


class SynchronizationContracts(unittest.TestCase):
    def check_adapter(self, sanitizer: str, *, example: bool = False) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-sync-") as temporary:
            binary = Path(temporary) / "contract"
            built = subprocess.run(
                compile_command(binary, sanitizer=sanitizer, example=example),
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            result = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                check=False,
                timeout=40,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0", TSAN_OPTIONS="halt_on_error=1"),
            )
            if (
                sanitizer == "thread"
                and "FATAL: ThreadSanitizer: unexpected memory mapping" in result.stderr
            ):
                self.skipTest("Host address-space layout cannot run ThreadSanitizer")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(
                "retained join/create" if example else "2000 concurrent FIFO items", result.stdout
            )

    def test_queue_contention_cancellation_and_lifetime(self) -> None:
        self.check_adapter("address,undefined")

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux ThreadSanitizer adapter")
    def test_data_races(self) -> None:
        self.check_adapter("thread")

    def test_example_completion_cancel_and_allocation_failures(self) -> None:
        self.check_adapter("address,undefined", example=True)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux ThreadSanitizer adapter")
    def test_example_data_races(self) -> None:
        self.check_adapter("thread", example=True)


if __name__ == "__main__":
    unittest.main()
