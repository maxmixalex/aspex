"""Host contract for immutable diagnostics, never an uninstall grant."""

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
        "-O1",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-I",
        str(ROOT / "finalizer/include"),
        str(ROOT / "finalizer/src/fence.c"),
        str(ROOT / "finalizer/tests/fence_test.c"),
        "-o",
        str(output),
    ]


class FinalizerFence(unittest.TestCase):
    def test_readiness_failures_and_keys_remain_fenced(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-finalizer-host-") as temporary:
            output = Path(temporary) / "fence-test"
            built = subprocess.run(
                compile_command(output), capture_output=True, text=True, check=False
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            checked = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("65536 diagnostic keys passed", checked.stdout)


if __name__ == "__main__":
    unittest.main()
