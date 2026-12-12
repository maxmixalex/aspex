"""Sparse original-logical-sector fixtures for bounded FAT16 census reads."""

from __future__ import annotations

import hashlib
import struct
import unittest

from finalizer.inventory_plan import EOF_CLUSTER
from finalizer.native_volume import Fat16Volume

SECTOR = 2048
CAPACITY = 106561536
PARTITION = 32
TOTAL = 48864
FAT_SECTORS = 24
ROOT = 49
DATA = 65
CLUSTER_SECTORS = 8
CLUSTER_BYTES = SECTOR * CLUSTER_SECTORS


class SparseVolume:
    """Only requested metadata and explicitly supplied live sectors exist."""

    def __init__(self) -> None:
        self.mbr = bytearray(SECTOR)
        self.mbr[510:512] = b"\x55\xaa"
        self.mbr[450] = 6
        struct.pack_into("<II", self.mbr, 454, PARTITION, TOTAL)
        self.boot = bytearray(SECTOR)
        struct.pack_into(
            "<HBHBHHBH",
            self.boot,
            11,
            SECTOR,
            CLUSTER_SECTORS,
            1,
            2,
            1024,
            TOTAL,
            0xF8,
            FAT_SECTORS,
        )
        struct.pack_into("<II", self.boot, 28, PARTITION, 0)
        self.boot[510:512] = b"\x55\xaa"
        self.fat = bytearray(FAT_SECTORS * SECTOR)
        self.fat[:4] = bytes.fromhex("f8ffffff")
        self.secondary = bytearray(self.fat)
        self.sectors: dict[int, bytes] = {}
        self.calls: list[tuple[int, int]] = []
        self.short_at: int | None = None
        self.error_at: int | None = None
        self.malformed_at: int | None = None

    def link(self, cluster: int, following: int) -> None:
        struct.pack_into("<H", self.fat, cluster * 2, following)

    def cluster_start(self, cluster: int) -> int:
        return PARTITION + DATA + (cluster - 2) * CLUSTER_SECTORS

    def sector_data(self, address: int) -> bytes:
        if address == 0:
            return bytes(self.mbr)
        if address == PARTITION:
            return bytes(self.boot)
        if PARTITION + 1 <= address < PARTITION + 1 + FAT_SECTORS:
            offset = (address - PARTITION - 1) * SECTOR
            return bytes(self.fat[offset : offset + SECTOR])
        if PARTITION + 1 + FAT_SECTORS <= address < PARTITION + 1 + 2 * FAT_SECTORS:
            offset = (address - PARTITION - 1 - FAT_SECTORS) * SECTOR
            return bytes(self.secondary[offset : offset + SECTOR])
        if address not in self.sectors:
            raise AssertionError(f"Unexpected read of absent/unallocated/slack sector {address}")
        data = self.sectors[address]
        assert len(data) == SECTOR
        return data

    def read(self, start: int, count: int) -> bytes:
        assert type(start) is int and type(count) is int
        assert 1 <= count <= 4 and 0 <= start <= CAPACITY // SECTOR - count
        self.calls.append((start, count))
        if self.error_at is not None and start <= self.error_at < start + count:
            raise OSError("original logical read failed")
        result = b"".join(self.sector_data(i) for i in range(start, start + count))
        if self.short_at is not None and start <= self.short_at < start + count:
            return result[:-1]
        if self.malformed_at is not None and start <= self.malformed_at < start + count:
            return result + b"unexpected"
        return result

    def open(self) -> Fat16Volume:
        return Fat16Volume(self.read, sector_bytes=SECTOR, capacity_bytes=CAPACITY)


def entry(name: bytes, *, first: int = 0, size: int = 0, attributes: int = 0x20) -> bytes:
    raw = bytearray(32)
    raw[:11] = name.ljust(11, b" ")
    raw[11] = attributes
    struct.pack_into("<H", raw, 26, first)
    struct.pack_into("<I", raw, 28, size)
    return bytes(raw)


class NativeVolumeTests(unittest.TestCase):
    def test_actual_geometry_and_metadata_reads_are_bounded(self) -> None:
        source = SparseVolume()
        volume = source.open()
        layout = volume.layout
        self.assertEqual(
            (
                layout.partition_start,
                layout.total_sectors,
                layout.cluster_sectors,
                layout.root_sector,
                layout.data_sector,
                layout.cluster_count,
            ),
            (32, 48864, 8, 49, 65, 6099),
        )
        self.assertEqual(layout.cluster_bytes, 16384)
        self.assertEqual(
            source.calls,
            [(0, 1), (32, 1)] + [(i, 4) for i in range(33, 81, 4)],
        )
        result = volume.finish()
        self.assertTrue(result["metadata_recheck_equal"])
        self.assertFalse(result["writes_performed"])
        before = len(source.calls)
        with self.assertRaises(ValueError):
            volume.sector(49)
        with self.assertRaises(ValueError):
            volume.finish()
        self.assertEqual(len(source.calls), before)

    def test_fragmented_file_exact_tail_and_no_gap_or_slack_reads(self) -> None:
        source = SparseVolume()
        source.link(2, 5)
        source.link(5, 7)
        source.link(7, 0xFFFF)
        first = source.cluster_start(2)
        for i in range(CLUSTER_SECTORS):
            source.sectors[first + i] = bytes((65 + i,)) * SECTOR
        tail = b"actual file tail!"
        source.sectors[source.cluster_start(5)] = tail.ljust(SECTOR, b"S")
        expected = b"".join(source.sectors[first + i] for i in range(CLUSTER_SECTORS)) + tail
        volume = source.open()
        self.assertEqual(volume.chain(2), ((2, 5), (5, 7), (7, EOF_CLUSTER)))
        source.calls.clear()
        chunks = list(volume.chunks(2, CLUSTER_BYTES + len(tail)))
        self.assertEqual(b"".join(chunks), expected)
        self.assertEqual(source.calls, [(97, 4), (101, 4), (121, 1)])
        self.assertEqual(len(chunks[-1]), len(tail))
        source.calls.clear()
        self.assertEqual(volume.digest(2, len(expected)), hashlib.sha256(expected).digest())
        self.assertEqual(source.calls, [(97, 4), (101, 4), (121, 1)])

    def test_empty_and_zero_length_allocated_files_read_no_content(self) -> None:
        source = SparseVolume()
        source.link(2, 0xFFF8)
        volume = source.open()
        source.calls.clear()
        self.assertEqual(volume.chain(0), ())
        self.assertEqual(list(volume.chunks(0, 0)), [])
        self.assertEqual(volume.digest(0, 0), hashlib.sha256(b"").digest())
        self.assertEqual(list(volume.chunks(2, 0)), [])
        self.assertEqual(source.calls, [])
        with self.assertRaises(ValueError):
            list(volume.chunks(0, 1))
        with self.assertRaises(ValueError):
            list(volume.chunks(2, CLUSTER_BYTES + 1))
        self.assertEqual(source.calls, [])

    def test_root_raw_slots_and_tokens_are_partition_relative(self) -> None:
        source = SparseVolume()
        rows = [entry(b"FILE    BIN", first=2, size=17), b"\xe5" + bytes(31), bytes(32)]
        source.sectors[PARTITION + ROOT] = b"".join(rows).ljust(SECTOR, b"X")
        volume = source.open()
        source.calls.clear()
        slots = volume.directory()
        self.assertEqual([s.raw for s in slots], rows)
        self.assertEqual(
            [(s.index, s.token_low, s.token_high) for s in slots],
            [(0, 49, 0), (1, 49, 32), (2, 49, 64)],
        )
        self.assertEqual(source.calls, [(81, 1)])

    def test_fragmented_directory_visits_chain_and_stops_at_first_eof(self) -> None:
        source = SparseVolume()
        source.link(2, 5)
        source.link(5, 0xFFFF)
        deleted = b"\xe5" + bytes(31)
        for i in range(CLUSTER_SECTORS):
            source.sectors[source.cluster_start(2) + i] = deleted * 64
        dots = entry(b".", first=2, attributes=0x10) + entry(b"..", attributes=0x10)
        source.sectors[source.cluster_start(2)] = dots + deleted * 62
        last = entry(b"LAST    TXT", first=8, size=7)
        source.sectors[source.cluster_start(5)] = (last + bytes(32)).ljust(SECTOR, b"X")
        volume = source.open()
        source.calls.clear()
        slots = volume.directory(2)
        self.assertEqual(len(slots), 514)
        self.assertEqual((slots[0].token_low, slots[0].token_high), (65, 0))
        self.assertEqual((slots[64].token_low, slots[64].token_high), (66, 0))
        self.assertEqual(
            (slots[512].index, slots[512].token_low, slots[512].token_high), (512, 89, 0)
        )
        self.assertEqual(slots[512].raw, last)
        self.assertEqual(slots[513].raw, bytes(32))
        self.assertEqual(source.calls, [(i, 1) for i in range(97, 105)] + [(121, 1)])

    def test_directory_requires_real_eof_within_allocated_extent(self) -> None:
        for first in (0, 2):
            source = SparseVolume()
            source.link(2, 0xFFFF)
            begin, count = (81, 16) if first == 0 else (97, 8)
            for i in range(begin, begin + count):
                source.sectors[i] = (b"\xe5" + bytes(31)) * 64
            volume = source.open()
            source.calls.clear()
            with self.subTest(first=first), self.assertRaisesRegex(ValueError, "EOF"):
                volume.directory(first)
            self.assertEqual(source.calls, [(i, 1) for i in range(begin, begin + count)])

    def test_invalid_reserved_bad_and_cyclic_chains_never_read_file_data(self) -> None:
        for following in (0, 1, 6101, 0xFFF0, 0xFFF6, 0xFFF7, 2):
            source = SparseVolume()
            source.link(2, following)
            volume = source.open()
            source.calls.clear()
            with self.subTest(following=following), self.assertRaises(ValueError):
                volume.chain(2)
            with self.assertRaises(ValueError):
                list(volume.chunks(2, 1))
            self.assertEqual(source.calls, [])
        source = SparseVolume()
        source.link(2, 5)
        source.link(5, 2)
        volume = source.open()
        source.calls.clear()
        with self.assertRaisesRegex(ValueError, "cyclic"):
            volume.directory(2)
        self.assertEqual(source.calls, [])

    def test_invalid_first_clusters_and_file_sizes_stop_before_io(self) -> None:
        source = SparseVolume()
        volume = source.open()
        source.calls.clear()
        for first in (-1, 1, 6101, True):
            with self.subTest(first=first), self.assertRaises(ValueError):
                volume.chain(first)
        for size in (-1, 0x80000000, True):
            with self.subTest(size=size), self.assertRaises(ValueError):
                list(volume.chunks(0, size))
        for relative in (-1, TOTAL, True):
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                volume.sector(relative)
        self.assertEqual(source.calls, [])

    def test_mbr_partition_extent_is_checked_before_boot_read(self) -> None:
        for start, sectors in (
            (0, TOTAL),
            (CAPACITY // SECTOR, 1),
            (32, CAPACITY // SECTOR),
            (32, 0),
        ):
            source = SparseVolume()
            struct.pack_into("<II", source.mbr, 454, start, sectors)
            with self.subTest(start=start, sectors=sectors), self.assertRaises(ValueError):
                source.open()
            self.assertEqual(source.calls, [(0, 1)])
        source = SparseVolume()
        source.mbr[466] = 6
        with self.assertRaises(ValueError):
            source.open()
        self.assertEqual(source.calls, [(0, 1)])

    def test_bpb_rejects_geometry_extent_or_fat_capacity_before_metadata_reads(self) -> None:
        changes = [
            (11, "H", 512),
            (13, "B", 3),
            (14, "H", 0),
            (16, "B", 1),
            (17, "H", 1023),
            (19, "H", TOTAL - 1),
            (21, "B", 0xF0),
            (22, "H", 1),
            (22, "H", 65),
            (28, "I", 33),
            (32, "I", TOTAL),
            (510, "H", 0),
        ]
        for offset, form, value in changes:
            source = SparseVolume()
            struct.pack_into("<" + form, source.boot, offset, value)
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                source.open()
            self.assertEqual(source.calls, [(0, 1), (32, 1)])

    def test_bad_primary_fat_reserved_entries_are_not_repaired(self) -> None:
        source = SparseVolume()
        source.fat[0] = 0
        with self.assertRaisesRegex(ValueError, "reserved entries"):
            source.open()
        self.assertEqual(source.fat[0], 0)
        self.assertEqual(source.secondary[:4], bytes.fromhex("f8ffffff"))

    def test_short_excess_and_failed_read_permanently_stop_further_io(self) -> None:
        for fault in ("short_at", "malformed_at", "error_at"):
            source = SparseVolume()
            source.link(2, 0xFFFF)
            source.sectors[97] = b"A" * SECTOR
            volume = source.open()
            setattr(source, fault, 97)
            source.calls.clear()
            with self.subTest(fault=fault), self.assertRaises((ValueError, OSError)):
                volume.digest(2, 1)
            self.assertTrue(volume.failed)
            before = len(source.calls)
            with self.assertRaises(ValueError):
                volume.sector(ROOT)
            with self.assertRaises(ValueError):
                volume.finish()
            self.assertEqual(len(source.calls), before)

    def test_finish_detects_changes_to_mbr_boot_or_either_fat(self) -> None:
        for field in ("mbr", "boot", "fat", "secondary"):
            source = SparseVolume()
            volume = source.open()
            getattr(source, field)[100] ^= 1
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "metadata changed"):
                volume.finish()
            self.assertTrue(volume.failed)
            count = len(source.calls)
            with self.assertRaises(ValueError):
                volume.finish()
            self.assertEqual(len(source.calls), count)

    def test_existing_secondary_fat_differences_are_reported_without_repair(self) -> None:
        source = SparseVolume()
        source.link(2, 5)
        source.link(5, 0xFFFF)
        source.secondary[100:250] = b"\xa5" * 150
        before = bytes(source.fat), bytes(source.secondary)
        volume = source.open()
        self.assertEqual(volume.chain(2), ((2, 5), (5, EOF_CLUSTER)))
        result = volume.finish()
        self.assertEqual(result["fat_copy_difference_bytes"], 153)
        self.assertEqual(result["primary_fat_sha256"], hashlib.sha256(before[0]).hexdigest())
        self.assertEqual(result["secondary_fat_sha256"], hashlib.sha256(before[1]).hexdigest())
        self.assertEqual((bytes(source.fat), bytes(source.secondary)), before)
        self.assertFalse(result["writes_performed"])
        self.assertNotIn("filesystem_healthy", result)

    def test_actual_geometry_inputs_reject_before_transport(self) -> None:
        for sector, capacity in (
            (512, CAPACITY),
            (2048, 0),
            (2048, CAPACITY + 1),
            (2048, 2**30),
            (True, CAPACITY),
        ):
            source = SparseVolume()
            with self.subTest(sector=sector, capacity=capacity), self.assertRaises(ValueError):
                Fat16Volume(source.read, sector_bytes=sector, capacity_bytes=capacity)
            self.assertEqual(source.calls, [])


if __name__ == "__main__":
    unittest.main()
