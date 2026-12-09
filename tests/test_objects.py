"""Read-only original root, list, string and matrix copying contracts."""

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
        "-ffunction-sections",
        "-fdata-sections",
        "-Wl,--gc-sections",
        "-DASPEX_EXPERIMENTAL_OBJECTS=1",
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        str(ROOT / "services/src/objects.c"),
        str(ROOT / "sdk/examples/original-objects/main.c"),
        str(ROOT / "sdk/src/ax_ui.c"),
        str(ROOT / "sdk/src/ax_object_reader.c"),
        str(ROOT / "services/tests/objects_test.c"),
        "-o",
        str(output),
    ]


class OriginalObjects(unittest.TestCase):
    def test_borrowed_roots_and_copied_values(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-objects-") as temporary:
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
