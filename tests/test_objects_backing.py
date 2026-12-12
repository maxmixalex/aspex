"""Original lazy backing remains read-only, identity-bound, and scope-owned."""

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
        "-DASPEX_EXPERIMENTAL_OBJECTS=1",
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        str(ROOT / "services/src/objects.c"),
        str(ROOT / "services/src/resources.c"),
        str(ROOT / "services/tests/objects_backing_test.c"),
        "-o",
        str(output),
    ]


class OriginalBacking(unittest.TestCase):
    def test_readonly_identity_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-object-backing-") as temporary:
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
