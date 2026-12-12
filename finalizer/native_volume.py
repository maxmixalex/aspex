"""Bounded FAT16 reads from the original updater's actual logical data drive.

This module neither decodes raw NAND/OOB nor repairs a filesystem. The original
updater supplies logical sectors while the ordinary OS is stopped. Its primary
FAT projection must subsequently match the native archive's directory, slot and
file evidence; a plausible BPB alone does not qualify an uninstall transaction.
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from finalizer.inventory_plan import EOF_CLUSTER
from migration.msc_v2_records import RawSlot

MAX_FAT_BYTES = 131072
MAX_DIRECTORY_SLOTS = 65536


@dataclass(frozen=True)
class Layout:
    sector_bytes: int
    partition_start: int
    total_sectors: int
    cluster_sectors: int
    reserved_sectors: int
    fat_sectors: int
    root_entries: int
    root_sector: int
    data_sector: int
    cluster_count: int

    @property
    def cluster_bytes(self) -> int:
        return self.sector_bytes * self.cluster_sectors


class Fat16Volume:
    """A read-only primary-FAT view with bounded transfers and metadata recheck."""

    def __init__(
        self,
        read_sectors: Callable[[int, int], bytes],
        *,
        sector_bytes: int,
        capacity_bytes: int,
    ) -> None:
        if (
            type(sector_bytes) is not int
            or sector_bytes != 2048
            or type(capacity_bytes) is not int
            or not 0 < capacity_bytes <= 256 * 1024 * 1024
            or capacity_bytes % sector_bytes
        ):
            raise ValueError("Unsupported original logical-drive geometry")
        self._reader = read_sectors
        self.sector_bytes = sector_bytes
        self.sector_count = capacity_bytes // sector_bytes
        self.failed = False
        self.closed = False
        self._mbr = self._read(0, 1)
        if self._mbr[510:512] != b"\x55\xaa":
            raise ValueError("Original data drive has no complete MBR signature")
        partitions = [self._mbr[446 + 16 * i : 462 + 16 * i] for i in range(4)]
        used = [entry for entry in partitions if any(entry)]
        if len(used) != 1 or used[0][0] not in (0, 0x80) or used[0][4] not in (6, 14):
            raise ValueError("Expected one independently bounded FAT16 data partition")
        start, sectors = struct.unpack_from("<2I", used[0], 8)
        if not 1 <= start < self.sector_count or not 0 < sectors <= self.sector_count - start:
            raise ValueError("Data partition exceeds the actual logical drive")
        self._boot = self._read(start, 1)
        bps, cluster, reserved, fats, roots, total16, media, fat_sectors = struct.unpack_from(
            "<HBHBHHBH", self._boot, 11
        )
        hidden, total32 = struct.unpack_from("<2I", self._boot, 28)
        total = total16 or total32
        root_sectors = (roots * 32 + bps - 1) // bps if bps else 0
        root_sector = reserved + 2 * fat_sectors
        data_sector = root_sector + root_sectors
        clusters = (total - data_sector) // cluster if cluster and total > data_sector else 0
        if (
            self._boot[510:512] != b"\x55\xaa"
            or bps != sector_bytes
            or not 1 <= cluster <= 128
            or cluster & (cluster - 1)
            or not reserved
            or fats != 2
            or not roots
            or roots * 32 % sector_bytes
            or (bool(total16) + bool(total32)) != 1
            or total != sectors
            or hidden != start
            or media != 0xF8
            or not 0 < fat_sectors * bps <= MAX_FAT_BYTES
            or not 4085 <= clusters < 65525
            or (clusters + 2) * 2 > fat_sectors * bps
            or data_sector >= total
        ):
            raise ValueError("Original FAT16 BPB, extent or bounded cluster count differs")
        self.layout = Layout(
            bps,
            start,
            total,
            cluster,
            reserved,
            fat_sectors,
            roots,
            root_sector,
            data_sector,
            clusters,
        )
        self._fat = self._span(start + reserved, fat_sectors)
        self._secondary = self._span(start + reserved + fat_sectors, fat_sectors)
        if self._fat[:4] != b"\xf8\xff\xff\xff":
            raise ValueError("Primary FAT16 reserved entries differ")

    def _read(self, start: int, count: int) -> bytes:
        if self.failed or self.closed:
            raise ValueError("Logical-volume read session has already stopped")
        if (
            type(start) is not int
            or type(count) is not int
            or not 1 <= count <= 4
            or not 0 <= start < self.sector_count
            or count > self.sector_count - start
        ):
            raise ValueError("Logical-volume read exceeds the actual drive")
        try:
            result = self._reader(start, count)
            if type(result) is not bytes or len(result) != count * self.sector_bytes:
                raise ValueError("Short or malformed original logical-sector response")
            return result
        except Exception:
            self.failed = True
            raise

    def _span(self, start: int, count: int) -> bytes:
        if not 0 < count * self.sector_bytes <= MAX_FAT_BYTES:
            raise ValueError("Bounded metadata span required")
        return b"".join(
            self._read(start + offset, min(4, count - offset)) for offset in range(0, count, 4)
        )

    def sector(self, relative: int) -> bytes:
        if type(relative) is not int or not 0 <= relative < self.layout.total_sectors:
            raise ValueError("Native sector token exceeds the selected partition")
        return self._read(self.layout.partition_start + relative, 1)

    def chain(self, first: int) -> tuple[tuple[int, int], ...]:
        if type(first) is not int or not 0 <= first < self.layout.cluster_count + 2:
            raise ValueError("Native first cluster exceeds the actual FAT16 volume")
        if first == 0:
            return ()
        result: list[tuple[int, int]] = []
        seen: set[int] = set()
        current = first
        while True:
            if not 2 <= current < self.layout.cluster_count + 2 or current in seen:
                raise ValueError("Free, reserved, out-of-range or cyclic live FAT16 chain")
            seen.add(current)
            following = struct.unpack_from("<H", self._fat, current * 2)[0]
            if following >= 0xFFF8:
                result.append((current, EOF_CLUSTER))
                return tuple(result)
            if not 2 <= following < self.layout.cluster_count + 2 or following >= 0xFFF0:
                raise ValueError("Live FAT16 chain references a free, bad or reserved cluster")
            result.append((current, following))
            current = following

    def _cluster_sector(self, cluster: int) -> int:
        if not 2 <= cluster < self.layout.cluster_count + 2:
            raise ValueError("Cluster outside the selected FAT16 data range")
        return self.layout.data_sector + (cluster - 2) * self.layout.cluster_sectors

    def directory(self, first: int = 0) -> tuple[RawSlot, ...]:
        """Return actual slots through the first EOF, including native token words."""
        sectors: Iterator[int]
        if first:
            chain = self.chain(first)
            sectors = (
                self._cluster_sector(cluster) + within
                for cluster, _ in chain
                for within in range(self.layout.cluster_sectors)
            )
            limit = MAX_DIRECTORY_SLOTS
        else:
            sectors = iter(range(self.layout.root_sector, self.layout.data_sector))
            limit = self.layout.root_entries
        result: list[RawSlot] = []
        for relative in sectors:
            data = self.sector(relative)
            for at in range(0, self.sector_bytes, 32):
                if len(result) >= limit:
                    raise ValueError("Original directory exceeds its bounded slot count")
                slot = RawSlot(len(result), 0, relative, at, data[at : at + 32])
                result.append(slot)
                if not slot.raw[0]:
                    return tuple(result)
        raise ValueError("Original directory lacks the native archive's required zero-entry EOF")

    def chunks(self, first: int, size: int) -> Iterator[bytes]:
        """Read the complete declared file, never slack or another file's cluster."""
        if type(size) is not int or not 0 <= size <= 0x7FFFFFFF:
            raise ValueError("Invalid original file extent")
        chain = self.chain(first)
        if size > len(chain) * self.layout.cluster_bytes:
            raise ValueError("Original FAT16 chain is shorter than its declared file")
        remaining = size
        for cluster, _ in chain:
            start = self._cluster_sector(cluster)
            sectors = min(
                self.layout.cluster_sectors,
                (remaining + self.sector_bytes - 1) // self.sector_bytes,
            )
            for within in range(0, sectors, 4):
                count = min(4, sectors - within)
                data = self._read(self.layout.partition_start + start + within, count)
                take = min(remaining, len(data))
                yield data[:take]
                remaining -= take
            if not remaining:
                return
        if remaining:
            raise ValueError("Incomplete original file content")

    def digest(self, first: int, size: int) -> bytes:
        result = hashlib.sha256()
        for data in self.chunks(first, size):
            result.update(data)
        return result.digest()

    def finish(self) -> dict[str, object]:
        """Recheck exact geometry and both FAT copies; never choose or repair a mirror."""
        layout = self.layout
        try:
            if (
                self._read(0, 1) != self._mbr
                or self._read(layout.partition_start, 1) != self._boot
                or self._span(layout.partition_start + layout.reserved_sectors, layout.fat_sectors)
                != self._fat
                or self._span(
                    layout.partition_start + layout.reserved_sectors + layout.fat_sectors,
                    layout.fat_sectors,
                )
                != self._secondary
            ):
                raise ValueError("Logical volume metadata changed during its read-only census")
        except Exception:
            self.failed = True
            raise
        self.closed = True
        return {
            "mbr_sha256": hashlib.sha256(self._mbr).hexdigest(),
            "boot_sha256": hashlib.sha256(self._boot).hexdigest(),
            "primary_fat_sha256": hashlib.sha256(self._fat).hexdigest(),
            "secondary_fat_sha256": hashlib.sha256(self._secondary).hexdigest(),
            "fat_copy_difference_bytes": sum(
                a != b for a, b in zip(self._fat, self._secondary, strict=True)
            ),
            "metadata_recheck_equal": True,
            "writes_performed": False,
        }
