"""Verify direct FAT executable loading and bounded package inspection."""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from runtime.tools.axf import checksum
from tests.test_catalog_control import ROOT, compile_command
from tests.test_distribution import executable


def platform_compile_command(binary: Path) -> list[str]:
    command = compile_command(
        [
            "runtime/src/loader.c",
            "runtime/src/manager.c",
            "services/src/platform.c",
            "services/src/maintenance.c",
            "bootstrap/src/sha256.c",
            "services/tests/platform_test.c",
        ],
        (),
        binary,
    )
    command[1:1] = ["-I", str(ROOT / "runtime/src"), "-I", str(ROOT / "storage/include")]
    return command


class FileInstallation(unittest.TestCase):
    def test_direct_file_loading_and_inspection_failures(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-file-install-") as temporary:
            directory = Path(temporary)
            binary = directory / "platform"
            subprocess.run(
                platform_compile_command(binary), check=True, capture_output=True, text=True
            )
            first = directory / "first.axf"
            large = directory / "large.axf"
            first.write_bytes(executable())
            data = bytearray(executable())
            struct.pack_into("<I", data, 68, 1024 * 1024)
            struct.pack_into("<I", data, 76, 1024 * 1024 + 8)
            struct.pack_into("<I", data, 84, checksum(data))
            large.write_bytes(data)
            result = subprocess.run(
                [str(binary), str(first), str(large)],
                check=False,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
