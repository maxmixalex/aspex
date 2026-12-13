"""Experimental original-task provider ownership and return-transition guards."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-DASPEX_EXPERIMENTAL_THREADS=1",
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        *[
            str(ROOT / source)
            for source in (
                "services/src/resources.c",
                "services/src/threads.c",
                "services/tests/threads_test.c",
            )
        ],
        "-o",
        str(output),
    ]


class ThreadContracts(unittest.TestCase):
    def test_return_transition_and_foreground_ownership(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-threads-") as temporary:
            binary = Path(temporary) / "contract"
            built = subprocess.run(
                compile_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)


if __name__ == "__main__":
    unittest.main()
