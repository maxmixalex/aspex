"""Exercise the actual bounded text core and private font adapter with synthetic data."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(binary: Path, *, compiler: str | None = None) -> list[str]:
    """Expose the actual compilation command to the central evidence collector."""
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
        str(ROOT / "services/src/text.c"),
        str(ROOT / "services/src/text19148.c"),
        str(ROOT / "services/src/text19148_call.c"),
        str(ROOT / "sdk/src/unicode.c"),
        str(ROOT / "services/tests/text_test.c"),
        "-o",
        str(binary),
    ]


class TextContracts(unittest.TestCase):
    def test_synthetic_font_layout_and_ownership(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-text-") as temporary:
            binary = Path(temporary) / "text-test"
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
            self.assertIn("owner restoration passed", checked.stdout)


if __name__ == "__main__":
    unittest.main()
