"""Physical ownership failures remain visible through the pure v2 journal."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.check_removal_owner import compile_command


class RemovalOwner(unittest.TestCase):
    def test_callback_ownership_and_journal_failure_paths(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-removal-owner-") as directory:
            executable = Path(directory) / "owner"
            compiled = subprocess.run(
                compile_command(executable), check=False, capture_output=True, text=True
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
            self.assertIn("abstract callbacks only", checked.stdout)


if __name__ == "__main__":
    unittest.main()
