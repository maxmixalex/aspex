"""Core maintenance ownership across BUSY USB/archive retirement."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import compile_command as catalog_compile_command


def compile_command(binary: Path) -> list[str]:
    argv = catalog_compile_command(
        ["integration/maintenance.c", "integration/tests/maintenance_lease.c"],
        ["ASPEX_SPLIT_MAINTENANCE=1", "ASPEX_MAINTENANCE_VERSION=0x30123"],
        binary,
    )
    # The private ARM export contract requires at least word-aligned code.
    argv[1:1] = ["-falign-functions=8"]
    return argv


class MaintenanceLease(unittest.TestCase):
    def test_busy_retains_module_source_scope_and_callbacks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-maintenance-lease-") as temporary:
            binary = Path(temporary) / "lease-contract"
            compiled = subprocess.run(
                compile_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            ran = subprocess.run(
                [str(binary)],
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                check=False,
            )
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)


if __name__ == "__main__":
    unittest.main()
