"""GraphPad imports copied original L1 data without changing the source list."""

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
        str(ROOT / "apps/tests/graphpad_objects_test.c"),
        "-o",
        str(output),
    ]


class GraphPadObjects(unittest.TestCase):
    def test_finite_scaling_sampling_undo_and_failed_read(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-graphpad-") as temporary:
            binary = Path(temporary) / "contract"
            subprocess.run(compile_command(binary), capture_output=True, text=True, check=True)
            result = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
