"""Read-only archive FS outer ownership, independent of transport and Core."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import compile_command as host_command


def compile_command(output: Path) -> list[str]:
    return host_command(
        ["migration/src/archive_fs_owner.c", "migration/tests/archive_fs_owner_test.c"],
        (),
        output,
    )


class ArchiveFSOwner(unittest.TestCase):
    def test_original_outer_mutex_responsibility(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-archive-owner-") as directory:
            output = Path(directory) / "owner"
            build = subprocess.run(
                compile_command(output), capture_output=True, text=True, check=False
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            checked = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("Archive FS owner preserves uncertain", checked.stdout)


if __name__ == "__main__":
    unittest.main()
