"""Verify the Shell's text bridge, language resources and persistent settings UI."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_shell import shell_compile_command


def compile_command(binary: Path) -> list[str]:
    return [
        argument.replace("runtime/tests/test_shell.c", "runtime/tests/test_shell_localization.c")
        for argument in shell_compile_command(binary)
    ]


class ShellLocalization(unittest.TestCase):
    def test_bridge_resources_settings_cache_and_utf8_preview(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-shell-localization-") as temporary:
            directory = Path(temporary)
            binary = directory / "localization-test"
            built = subprocess.run(
                compile_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            checked = subprocess.run(
                [str(binary), str(directory)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)


if __name__ == "__main__":
    unittest.main()
