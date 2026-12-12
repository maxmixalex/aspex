"""Bind real encoded journal cutpoints to the immutable finalizer admission."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from aspex_manager.initial_cleanup import _ready
from firmware.layout import image_layout
from tests.test_catalog_control import ROOT
from tests.test_manager_initial_cleanup import evidence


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
            # Feed the actual host generator's bytes to the same production C
            # recovery routine, rather than mirroring its expected generation.
            segments, wires = evidence()
            _, prefix = _ready(
                segments,
                wires,
                original_sha256=image_layout(17818).original_sha256,
                transaction=bytes(range(1, 17)),
                capture_sequence=8,
                boot_sequence=2,
            )
            generated = Path(directory) / "generated-prefix.bin"
            generated.write_bytes(b"".join(prefix))
            result = subprocess.run(
                [str(output), str(generated)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Generated host READY matches", result.stdout)


if __name__ == "__main__":
    unittest.main()
