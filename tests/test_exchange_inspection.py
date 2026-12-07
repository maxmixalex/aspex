"""Real FatFs no-repair lifecycle; source writes must remain zero."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from storage.check import ROOT, compile_command
from storage.fetch_fatfs import fetch


class ExchangeInspection(unittest.TestCase):
    def test_no_repair_parser_readonly_lifecycle_and_faults(self) -> None:
        fetch(ROOT / "external/fatfs")
        with tempfile.TemporaryDirectory(prefix="aspex-inspection-") as temporary:
            executable = Path(temporary) / "inspection"
            command = compile_command(executable, "inspection")
            command[1:1] = [
                "-g",
                "-fsanitize=address,undefined",
                "-fno-omit-frame-pointer",
                "-no-pie",
            ]
            compiled = subprocess.run(
                command, cwd=ROOT, check=False, capture_output=True, text=True
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            checked = subprocess.run(
                [str(executable)],
                check=False,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)


if __name__ == "__main__":
    unittest.main()
