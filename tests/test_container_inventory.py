"""Recover complete payloads without mounting or repairing captured FAT media."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from migration.container_inventory import Inventory, verify_export, write_export
from migration.msc_v2_records import LFN_OFFSETS, lfn_checksum


def medium() -> bytearray:
    # Independent minimal FAT16 disk: two FATs, one fixed root, 4096 clusters.
    sectors = 4132
    data = bytearray(4096 + sectors * 512)
    for offset, generation, dirty in ((0, 1, 1), (2048, 2, 0)):
        struct.pack_into(
            "<8I", data, offset, 0x32535841, 2, 32, generation, sectors, dirty, sectors, 0
        )
        struct.pack_into("<I", data, offset + 508, zlib.crc32(data[offset : offset + 508]))
    struct.pack_into("<HBHBHHBH", data, 4096 + 11, 512, 1, 1, 2, 16, sectors, 0xF8, 17)
    data[4096 + 510 : 4096 + 512] = b"\x55\xaa"
    for start in (4096 + 512, 4096 + 18 * 512):
        struct.pack_into("<5H", data, start, 0xFFF8, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF)

    def entry(name: bytes, cluster: int, size: int, attr: int = 0x20) -> bytes:
        raw = bytearray(32)
        raw[:11] = name
        raw[11] = attr
        struct.pack_into("<H", raw, 26, cluster)
        struct.pack_into("<I", raw, 28, size)
        return bytes(raw)

    root = 4096 + 35 * 512
    data[root : root + 32] = entry(b"TEST    TXT", 2, 5)
    data[root + 32 : root + 64] = entry(b"DIRECTRY   ", 3, 0, 0x10)
    content = 4096 + 36 * 512
    data[content : content + 5] = b"hello"
    directory = content + 512
    data[directory : directory + 32] = entry(b".          ", 3, 0, 0x10)
    data[directory + 32 : directory + 64] = entry(b"..         ", 0, 0, 0x10)
    raw = entry(b"RESUME~1TXT", 4, 7)
    long_name = bytearray(b"\xff" * 32)
    long_name[0], long_name[11], long_name[12] = 0x41, 15, 0
    long_name[13] = lfn_checksum(raw)
    long_name[26:28] = b"\0\0"
    units = [ord(c) for c in "résumé.txt"] + [0, 0xFFFF, 0xFFFF]
    for offset, unit in zip(LFN_OFFSETS, units, strict=True):
        struct.pack_into("<H", long_name, offset, unit)
    data[directory + 64 : directory + 96] = long_name
    data[directory + 96 : directory + 128] = raw
    data[content + 1024 : content + 1031] = b"private"
    return data


def fat(data: bytearray, cluster: int, value: int) -> None:
    for start in (4096 + 512, 4096 + 18 * 512):
        struct.pack_into("<H", data, start + cluster * 2, value)


class ContainerInventory(unittest.TestCase):
    def test_full_payload_and_safe_export_round_trip(self) -> None:
        raw = bytes(medium())
        inventory = Inventory(raw)
        self.assertEqual(
            [(e.path, e.data) for e in inventory.entries if not e.directory],
            [("TEST.TXT", b"hello"), ("DIRECTRY/résumé.txt", b"private")],
        )
        self.assertEqual(inventory.orphans, ())
        self.assertEqual(inventory.claimed, {2, 3, 4})
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "recovery.zip"
            report = write_export(path, inventory)
            self.assertTrue(report["raw_container_and_every_file_reopened"])
            self.assertFalse(report["deletion_authorized"])
            self.assertTrue(verify_export(path)["verified"])
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(archive.read("container.bin"), raw)
                self.assertEqual(archive.read("files/000002.bin"), b"private")
            with self.assertRaises(ValueError):
                write_export(path, inventory)
            damaged = Path(temporary) / "damaged.zip"
            with zipfile.ZipFile(path) as source, zipfile.ZipFile(damaged, "w") as target:
                for name in source.namelist():
                    value = source.read(name)
                    target.writestr(name, b"changed" if name == "files/000002.bin" else value)
            with self.assertRaises(ValueError):
                verify_export(damaged)
        self.assertEqual(inventory.data, raw)

    def test_complete_fat_chain_rejections(self) -> None:
        for following in (0, 1, 2, 0xFFF7, 0xFFF0, 5000):
            with self.subTest(following=following):
                data = medium()
                fat(data, 2, following)
                with self.assertRaises(ValueError):
                    Inventory(bytes(data))
        data = medium()
        data[4096 + 18 * 512 + 4] ^= 1
        with self.assertRaisesRegex(ValueError, "FAT copies disagree"):
            Inventory(bytes(data))
        data = medium()
        struct.pack_into("<I", data, 4096 + 35 * 512 + 28, 513)
        with self.assertRaisesRegex(ValueError, "declared file bytes"):
            Inventory(bytes(data))
        data = medium()
        struct.pack_into("<H", data, 4096 + 37 * 512 + 96 + 26, 2)
        with self.assertRaisesRegex(ValueError, "cross-linked"):
            Inventory(bytes(data))
        data = medium()
        fat(data, 5, 0xFFFF)
        self.assertEqual(Inventory(bytes(data)).orphans, (5,))

    def test_names_geometry_and_header_are_not_repaired(self) -> None:
        for offset in (4096 + 510, 4096 + 11, 4096 + 37 * 512, 4096 + 37 * 512 + 64 + 13):
            data = medium()
            data[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                Inventory(bytes(data))
        data = medium()
        struct.pack_into("<I", data, 2048 + 20, 1)
        struct.pack_into("<I", data, 2048 + 508, zlib.crc32(data[2048 : 2048 + 508]))
        with self.assertRaisesRegex(ValueError, "dirty"):
            Inventory(bytes(data))
        data = medium()
        root = 4096 + 35 * 512
        data[root + 32 : root + 64] = data[root : root + 32]
        with self.assertRaisesRegex(ValueError, "ambiguous alias"):
            Inventory(bytes(data))
        result = Inventory(bytes(medium())).manifest()
        self.assertFalse(result["source_writes"])
        self.assertFalse(json.loads(json.dumps(result))["deletion_authorized"])


if __name__ == "__main__":
    unittest.main()
