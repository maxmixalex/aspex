"""Exercise the built-in Shell using real host files and faulting services."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT, compile_command


def shell_compile_command(binary: Path) -> list[str]:
    command = compile_command(
        [
            "runtime/tests/test_shell.c",
            "runtime/src/shell_settings.c",
            "runtime/src/shell_locale.c",
            "runtime/src/shell_strings_en.c",
            "runtime/src/shell_strings_zh_cn.c",
        ],
        (),
        binary,
    )
    command[1:1] = ["-I", str(ROOT / "sdk/include")]
    return command


class ResidentShell(unittest.TestCase):
    def test_paging_file_operations_keyboard_and_application_return(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-shell-") as temporary:
            directory = Path(temporary)
            binary = directory / "shell-test"
            command = shell_compile_command(binary)
            compiled = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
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
