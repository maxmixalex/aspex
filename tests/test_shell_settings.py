"""Run actual settings persistence logic with deterministic storage failures."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(binary: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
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
        str(ROOT / "runtime/include"),
        str(ROOT / "runtime/src/shell_settings.c"),
        str(ROOT / "runtime/tests/test_shell_settings.c"),
        "-o",
        str(binary),
    ]


class ShellSettings(unittest.TestCase):
    def test_records_and_storage_failure_boundaries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-settings-") as temporary:
            binary = Path(temporary) / "settings-test"
            built = subprocess.run(
                compile_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            checked = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)


if __name__ == "__main__":
    unittest.main()
