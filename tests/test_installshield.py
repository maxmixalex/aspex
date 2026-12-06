"""Reject incomplete package headers before creating an extraction directory."""

from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path

from tools.installshield import extract


class InstallShieldHeaders(unittest.TestCase):
    def test_truncated_headers_are_format_errors(self) -> None:
        outside_pe = bytearray(0x40)
        outside_pe[:2] = b"MZ"
        struct.pack_into("<I", outside_pe, 0x3C, 0xFFFFFFF0)

        short_pe = bytearray(0x50)
        short_pe[:2] = b"MZ"
        struct.pack_into("<I", short_pe, 0x3C, 0x40)
        short_pe[0x40:0x44] = b"PE\0\0"

        short_overlay = bytearray(0x100 + 14)
        short_overlay[:2] = b"MZ"
        struct.pack_into("<I", short_overlay, 0x3C, 0x40)
        short_overlay[0x40:0x44] = b"PE\0\0"
        struct.pack_into("<H", short_overlay, 0x46, 1)
        struct.pack_into("<II", short_overlay, 0x68, 1, 0xFF)
        short_overlay[0x100:] = b"ISSetupStream\0"

        for label, data in (
            ("short DOS", b"MZ"),
            ("out of range PE", outside_pe),
            ("short PE", short_pe),
            ("short overlay", short_overlay),
        ):
            with self.subTest(header=label), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                source, destination = directory / "sample.exe", directory / "extracted"
                source.write_bytes(data)
                with self.assertRaises(ValueError):
                    extract(source, destination)
                self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
