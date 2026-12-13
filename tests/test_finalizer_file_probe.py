"""Strict original SFN open/close boundary fixtures; no firmware execution."""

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
        str(ROOT / "finalizer/src/file_probe.c"),
        str(ROOT / "finalizer/tests/file_probe_test.c"),
        "-o",
        str(output),
    ]


class FinalizerFileProbe(unittest.TestCase):
    def test_exact_readonly_components_and_file_owner_failures(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-file-probe-") as temporary:
            output = Path(temporary) / "file-probe"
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
            self.assertIn("retained uncertainty passed", checked.stdout)


if __name__ == "__main__":
    unittest.main()
