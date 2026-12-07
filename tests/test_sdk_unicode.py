"""Check bounded Unicode helpers without original firmware or device calls."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(binary: Path, *, compiler: str | None = None) -> list[str]:
    """Return the real host harness command for tests and CI evidence collectors."""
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
        str(ROOT / "sdk/src/unicode.c"),
        str(ROOT / "sdk/tests/unicode_test.c"),
        "-o",
        str(binary),
    ]


class UnicodeContracts(unittest.TestCase):
    def test_vectors_all_scalars_and_bounded_errors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-unicode-") as temporary:
            binary = Path(temporary) / "unicode-test"
            compiled = subprocess.run(
                compile_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            checked = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                check=False,
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("1112064 scalars", checked.stdout)


if __name__ == "__main__":
    unittest.main()
