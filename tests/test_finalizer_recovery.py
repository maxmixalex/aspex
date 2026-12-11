"""Bind real encoded journal cutpoints to the immutable finalizer admission."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT


def compile_command(output: Path) -> list[str]:
    return [
        "cc",
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-Ifinalizer/transaction",
        "-Imigration/include",
        "-Ibootstrap/include",
        "-Iruntime/src",
        "-Iruntime/include",
        "-Isdk/include",
        "-Iservices/include",
        "finalizer/tests/finalizer_recovery_test.c",
        "finalizer/transaction/finalizer_recovery.c",
        "migration/src/removal_codec.c",
        "migration/src/removal_journal.c",
        "bootstrap/src/sha256.c",
        "-o",
        str(output),
    ]


class FinalizerRecovery(unittest.TestCase):
    def test_durable_phase_and_cursor_binding(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-finalizer-recovery-") as directory:
            output = Path(directory) / "recovery"
            result = subprocess.run(
                compile_command(output), cwd=ROOT, capture_output=True, text=True, check=False
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("preserves durable phase", result.stdout)


if __name__ == "__main__":
    unittest.main()
