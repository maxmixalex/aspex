"""Bounded application decoder with synthetic files; no original firmware."""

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
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        str(ROOT / "sdk/src/ax_object_reader.c"),
        str(ROOT / "sdk/tests/object_reader_test.c"),
        "-o",
        str(output),
    ]


class ObjectReader(unittest.TestCase):
    def test_stream_bounds_copies_and_identity_failures(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-object-reader-") as temporary:
            output = Path(temporary) / "test"
            built = subprocess.run(
                compile_command(output), capture_output=True, text=True, check=False
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)


if __name__ == "__main__":
    unittest.main()
