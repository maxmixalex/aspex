"""Exercise production native migration with original-file and power-loss boundaries."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.check import ROOT, native_compile_command


class NativeMigration(unittest.TestCase):
    def test_private_workspace_inventory_and_interrupted_retirement(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-native-migration-") as directory:
            output = Path(directory) / "native-migration"
            command = native_compile_command(output)
            command[1:1] = ["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-no-pie"]
            compiled = subprocess.run(
                command, cwd=ROOT, capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            tested = subprocess.run(
                [str(output)],
                cwd=ROOT,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(tested.returncode, 0, tested.stdout + tested.stderr)


if __name__ == "__main__":
    unittest.main()
