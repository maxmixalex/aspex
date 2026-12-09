"""Bounded private resource selection inside an unchanged AXRT v2 bank."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as catalog_compile_command


def compile_command(binary: Path) -> list[str]:
    argv = catalog_compile_command(
        [
            "runtime/src/module.c",
            "runtime/src/module_resource.c",
            "runtime/tests/test_module_resource.c",
        ],
        (),
        binary,
    )
    argv[1:1] = ["-DASPEX_SPLIT_MAINTENANCE=1", "-I", str(ROOT / "runtime/src")]
    return argv


class ModuleResource(unittest.TestCase):
    def test_crc_directory_extents_and_relocation_exclusion(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-module-resource-") as temporary:
            binary = Path(temporary) / "resource-contract"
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
