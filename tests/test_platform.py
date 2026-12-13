"""Verify direct FAT executable loading and bounded package inspection."""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from runtime.tools.axf import checksum
from tests.test_axrt import package as runtime_package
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
            preview = directory / "preview.axf"
            runtime = directory / "runtime.axrt"
            runtime.write_bytes(
                runtime_package(
                    module_version=0x3010A,
                    shell=runtime_package(
                        image=bytes.fromhex("1eff2fe109000000"),
                        bss=8,
                        sites=(4,),
                        module_version=0x3010A,
                    ),
                )
            )
            first.write_bytes(executable())
            data = bytearray(executable())
            struct.pack_into("<I", data, 68, 1024 * 1024)
            struct.pack_into("<I", data, 76, 1024 * 1024 + 8)
            struct.pack_into("<I", data, 84, checksum(data))
            large.write_bytes(data)
            # The maximum preview metadata precedes a much larger image and
            # declared execution allocation. A thumbnail must not read either.
            metadata = bytearray(struct.pack("<HHI", 1, 0, 7) + b"Preview\0")
            icon = struct.pack("<HHI", 32, 16, 1) + bytes([0xAA]) * 64
            metadata += struct.pack("<HHI", 3, 0, len(icon)) + icon
            remaining = 4096 - len(metadata) - 8
            metadata += struct.pack("<HHI", 0x77, 0, remaining) + bytes(remaining)
            data = bytearray(executable()[:128]) + metadata + bytes(65536)
            struct.pack_into("<IIII", data, 40, 65536, 4, 65532, 0)
            struct.pack_into("<I", data, 56, 0x80000)
            struct.pack_into("<I", data, 68, 0x80000)
            struct.pack_into("<I", data, 76, 65536 + 0x100000)
            struct.pack_into("<I", data, 120, len(metadata))
            struct.pack_into("<I", data, 84, checksum(data))
            preview.write_bytes(data)
            result = subprocess.run(
                [str(binary), str(first), str(large), str(preview), str(runtime)],
                check=False,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
