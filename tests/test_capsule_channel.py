"""The fixed RAM protocol cannot call an original filesystem or journal backend."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as base_compile_command


def compile_command(binary: Path) -> list[str]:
    command = base_compile_command(
        [
            "migration/src/removal_codec.c",
            "migration/src/removal_journal.c",
            "migration/src/removal_purge.c",
            "bootstrap/src/sha256.c",
            "finalizer/transaction/capsule_channel.c",
            "finalizer/tests/capsule_channel_test.c",
        ],
        (),
        binary,
    )
    command[1:1] = [
        "-I",
        str(ROOT / "runtime/src"),
        "-I",
        str(ROOT / "finalizer/include"),
    ]
    return command


class CapsuleChannel(unittest.TestCase):
    def test_fixed_envelope_owner_and_hostile_transfer_boundaries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-capsule-channel-") as temporary:
            binary = Path(temporary) / "channel"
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
            self.assertIn("no filesystem or USB hardware callbacks", checked.stdout)


if __name__ == "__main__":
    unittest.main()
