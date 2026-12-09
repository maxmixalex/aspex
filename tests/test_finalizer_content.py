"""Bounded original file content fixtures; no firmware execution."""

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
        "-O1",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-I",
        str(ROOT / "finalizer/include"),
        str(ROOT / "finalizer/src/content.c"),
        str(ROOT / "finalizer/tests/content_test.c"),
        "-o",
        str(output),
    ]


class FinalizerContent(unittest.TestCase):
    def test_exact_content_eof_and_failed_original_reads(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-file-content-") as temporary:
            output = Path(temporary) / "file-content"
            compiled = subprocess.run(
                compile_command(output), capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            checked = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("no implicit close passed", checked.stdout)


if __name__ == "__main__":
    unittest.main()
