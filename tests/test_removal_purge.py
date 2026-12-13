"""Compile the real v2 journal/owner/purge engine with faulting host callbacks."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.check_removal_purge import compile_command


class RemovalPurge(unittest.TestCase):
    def test_ordering_restart_proofs_and_physical_owners(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-removal-purge-") as temporary:
            binary = Path(temporary) / "purge"
            command = compile_command(binary)
            compiled = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            checked = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("abstract callbacks only", checked.stdout)


if __name__ == "__main__":
    unittest.main()
