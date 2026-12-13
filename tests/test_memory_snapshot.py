"""Synthetic stopped snapshots exercise read bounds and pager ownership labels."""

from __future__ import annotations

import struct
import unittest
from dataclasses import replace

from emulator.memory_snapshot import HVMI_SHA256, KERNEL_SHA256, RAM_BYTES, MemoryIdentity, capture
from tools.json_data import list_value, object_value


class MemorySnapshot(unittest.TestCase):
    def setUp(self) -> None:
        self.ram = bytearray(RAM_BYTES)
        self.reads: list[tuple[int, int]] = []
        self.identity = MemoryIdentity(
            19148, KERNEL_SHA256, HVMI_SHA256, "a" * 64, "b" * 64, RAM_BYTES
        )
        struct.pack_into("<5I", self.ram, 0x57D8, 0x5800, 0, 0x5820, 0, 0x5840)
        for at, first, second, pages, locked in (
            (0x5800, 0x1D1B4, 0x1D1C4, 75, 20),
            (0x5820, 0x1D1D4, 0x1D1E4, 75, 0),
            (0x5840, 0x1D1F4, 0x1D1FC, 64, 0),
        ):
            struct.pack_into("<2I", self.ram, at, first, second)
            struct.pack_into("<3H", self.ram, at + 16, pages - 1, 3, pages - locked)
            self.ram[second : second + 8] = ((1 << locked) - 1).to_bytes(8, "little")
        struct.pack_into("<5I", self.ram, 0x1C7E4, 0x68766D69, 0x50, 0x6DC000, 0xE8000, 0x230E0)
        struct.pack_into("<I", self.ram, 0x57AC, 2048)
        struct.pack_into("<I", self.ram, 0x1C950, 0x800C0000)  # Must never be followed.
        for at, base, capacity in ((0x1D0EC, 0x1C960, 4), (0x1D0FC, 0x1C9D0, 10)):
            struct.pack_into("<I", self.ram, at, base)
            self.ram[at + 4] = capacity
        for index, address in enumerate((0x106000, 0xF6DBA, 0xF3ACA, 0x3B02E8)):
            relative = ((address - 0xE8000) // 4096) * 2
            struct.pack_into("<3I", self.ram, 0x1C960 + index * 28, address, relative, 0x35000)

    def read(self, address: int, size: int) -> bytes:
        self.assertLessEqual(address + size, RAM_BYTES)
        self.reads.append((address, size))
        return bytes(self.ram[address : address + size])

    def take(self) -> dict[str, object]:
        return capture(self.read, identity=self.identity, stopped=True)

    def test_stopped_identity_gate_precedes_every_read(self) -> None:
        for identity in (
            replace(self.identity, firmware_revision=17818),
            replace(self.identity, original_kernel_sha256="0" * 64),
            replace(self.identity, original_hvmi_sha256="0" * 64),
            replace(self.identity, primary_ram_bytes=0x100000),
            replace(self.identity, current_image_sha256="unknown"),
        ):
            with self.assertRaises(ValueError):
                capture(self.read, identity=identity, stopped=True)
        with self.assertRaises(ValueError):
            capture(self.read, identity=self.identity, stopped=False)
        self.assertEqual(self.reads, [])

    def test_pool_counts_and_empty_ring_history_are_distinct(self) -> None:
        result = self.take()
        self.assertTrue(result["complete"], result["errors"])
        physical = object_value(list_value(result["classes"])[0])
        self.assertEqual(physical["primary_free_count"], 3)
        self.assertEqual(physical["not_locked_count"], 55)
        self.assertEqual(len(list_value(physical["locked_physical_pages"])), 20)
        queue = object_value(list_value(object_value(result["pager"])["queues"])[0])
        self.assertEqual(queue["active_count"], 0)
        self.assertFalse(
            any(object_value(record)["active"] for record in list_value(queue["records"]))
        )
        self.assertTrue(
            all(
                object_value(record)["fixed_image_sector_matches"]
                for record in list_value(queue["records"])
            )
        )
        self.assertLessEqual(sum(size for _, size in self.reads), 1984)
        self.assertNotIn(0x800C0000, [address for address, _ in self.reads])

    def test_active_ring_wrap_is_decoded_from_head_and_occupancy(self) -> None:
        self.ram[0x1D0EC + 6 : 0x1D0EC + 8] = bytes((3, 2))
        result = self.take()
        queue = object_value(list_value(object_value(result["pager"])["queues"])[0])
        records = [object_value(record) for record in list_value(queue["records"])]
        self.assertEqual([record["slot"] for record in records if record["active"]], [0, 3])

    def test_invalid_cache_pointer_is_not_read(self) -> None:
        for pointer in (0, 1, RAM_BYTES - 16, 0xE8000, 0xFFFFFFFF):
            with self.subTest(pointer=pointer):
                self.reads.clear()
                struct.pack_into("<I", self.ram, 0x1C7F4, pointer)
                result = self.take()
                self.assertFalse(result["complete"])
                self.assertNotIn("cache_records", object_value(result["pager"]))
                self.assertNotIn((pointer, 1200), self.reads)

    def test_unexpected_backing_and_ring_pointer_are_not_followed(self) -> None:
        struct.pack_into("<I", self.ram, 0x1C7E4, 0)
        struct.pack_into("<I", self.ram, 0x1D0EC, 0xE8000)
        result = self.take()
        self.assertFalse(result["complete"])
        self.assertFalse(object_value(result["pager"])["available"])
        self.assertFalse(
            object_value(list_value(object_value(result["pager"])["queues"])[0])["available"]
        )
        self.assertNotIn((0x230E0, 1200), self.reads)
        self.assertNotIn((0x1C960, 112), self.reads)

    def test_short_reads_and_inconsistent_descriptors_are_unavailable(self) -> None:
        struct.pack_into("<H", self.ram, 0x5800 + 20, 74)
        result = self.take()
        self.assertFalse(result["complete"])
        self.assertFalse(object_value(list_value(result["classes"])[0])["available"])
        result = capture(lambda _address, _size: b"", identity=self.identity, stopped=True)
        self.assertFalse(result["complete"])
        self.assertEqual(result["reads"], [])


if __name__ == "__main__":
    unittest.main()
