"""Read a captured Aspex FAT16 container without mounting, repairing or writing it.

The complete container remains the recovery authority. This bounded secondary
inventory also preserves every file byte, exact raw entry and allocation chain.
Unsupported or ambiguous media are rejected; no deletion permission is returned.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import tempfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from migration.msc_tree import folded_name, path_bytes
from migration.msc_v2_records import SFN_ONLY, VALID_LFN, derive_lfn, short_alias


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def inspect_header(data: bytes) -> dict[str, int | str]:
    """Match the original no-repair header/selector contracts for bank zero."""
    require(4096 <= len(data) <= 0x7FFFFFFF, "Container extent is outside its original bound")
    records = []
    for offset in (0, 2048):
        raw = data[offset : offset + 512]
        words = struct.unpack_from("<8I", raw)
        magic, version, size, generation, sectors, flags, limit, boot_crc = words
        require(
            magic == 0x32535841
            and version == 2
            and size == 32
            and generation != 0
            and 128 <= sectors <= limit <= (0x7FFFFFFF - 4096) // 512
            and not flags & ~3
            and not any(raw[32:508])
            and struct.unpack_from("<I", raw, 508)[0] == zlib.crc32(raw[:508])
            and 4096 + sectors * 512 <= len(data) <= 4096 + limit * 512
            and (len(data) - 4096) % 512 == 0,
            "Invalid Aspex capacity header, extent, reserved bytes or CRC",
        )
        require(not boot_crc and not flags & 2, "Growing or interrupted volume is not inspectable")
        records.append((generation, sectors, flags, limit))
    require(abs(records[0][0] - records[1][0]) == 1, "Capacity generations are not adjacent")
    newest = max(records)
    require(newest[2] == 0, "Latest capacity header is dirty")
    require(records[0][1::2] == records[1][1::2], "Capacity geometry disagrees")
    selectors = (data[1024:1536], data[3072:3584])
    generation = 0
    if any(selectors[0]) or any(selectors[1]):
        selections = []
        for raw in selectors:
            magic, version, sequence, bank = struct.unpack_from("<4I", raw)
            require(
                magic == 0x33534C41
                and version == 1
                and sequence != 0
                and bank == 0
                and not any(raw[16:508])
                and struct.unpack_from("<I", raw, 508)[0] == zlib.crc32(raw[:508]),
                "Container selector does not identify bank zero without ambiguity",
            )
            selections.append(sequence)
        require(abs(selections[0] - selections[1]) == 1, "Selector generations disagree")
        generation = max(selections)
    return {
        "bytes": len(data),
        "sha256": sha(data),
        "volume_generation": newest[0],
        "sectors": newest[1],
        "capacity_sectors": newest[3],
        "selector_generation": generation,
        "selected_bank": 0,
        "header_sha256": sha(data[:4096]),
    }


@dataclass(frozen=True)
class Entry:
    path: str
    alias: str
    attributes: int
    raw: bytes
    lfn: tuple[bytes, ...]
    clusters: tuple[int, ...]
    data: bytes
    directory: bool

    def manifest(self) -> dict[str, object]:
        return {
            "path": self.path,
            "path_utf16_hex": self.path.encode("utf-16le").hex(),
            "alias": self.alias,
            "attributes": self.attributes,
            "directory": self.directory,
            "raw_entry_hex": self.raw.hex(),
            "lfn_slots_hex": [raw.hex() for raw in self.lfn],
            "clusters": list(self.clusters),
            "bytes": len(self.data),
            "sha256": sha(self.data),
        }


class Inventory:
    """All traversal is bounded by one explicit FAT16 allocation table."""

    def __init__(self, data: bytes) -> None:
        self.header = inspect_header(data)
        self.data = data
        self.sectors = int(self.header["sectors"])
        boot = data[4096:4608]
        sector_bytes, per_cluster, reserved, fats, root_entries, short_total, media, fat_sectors = (
            struct.unpack_from("<HBHBHHBH", boot, 11)
        )
        long_total = struct.unpack_from("<I", boot, 32)[0]
        total = short_total or long_total
        require(
            boot[510:512] == b"\x55\xaa"
            and sector_bytes == 512
            and fats == 2
            and per_cluster != 0
            and per_cluster <= 128
            and not per_cluster & (per_cluster - 1)
            and reserved != 0
            and root_entries != 0
            and root_entries % 16 == 0
            and fat_sectors != 0
            and total == self.sectors
            and not (short_total and long_total)
            and struct.unpack_from("<I", boot, 28)[0] == 0,
            "Unsupported FAT16 geometry or partition offset",
        )
        root_sectors = root_entries // 16
        self.cluster_bytes = per_cluster * 512
        root_sector = reserved + fats * fat_sectors
        self.first_data_sector = root_sector + root_sectors
        require(self.first_data_sector < total, "FAT regions exceed the declared volume")
        self.cluster_count = (total - self.first_data_sector) // per_cluster
        require(4085 <= self.cluster_count < 65525, "Only a bounded FAT16 volume is supported")
        fat0 = self.span(reserved * 512, fat_sectors * 512)
        fat1 = self.span((reserved + fat_sectors) * 512, fat_sectors * 512)
        require(fat0 == fat1, "FAT copies disagree")
        require((self.cluster_count + 2) * 2 <= len(fat0), "FAT cannot represent its data region")
        self.fat = struct.unpack_from(f"<{self.cluster_count + 2}H", fat0)
        require(
            self.fat[0] == 0xFF00 | media and self.fat[1] >= 0xFFF8, "FAT reserved entries differ"
        )
        self.claimed: set[int] = set()
        self.entries: list[Entry] = []
        self._directory(self.span(root_sector * 512, root_sectors * 512), "", 0, 0, 0)
        self.orphans = tuple(
            i for i in range(2, len(self.fat)) if self.fat[i] and i not in self.claimed
        )

    def span(self, offset: int, size: int) -> bytes:
        require(
            0 <= offset <= self.sectors * 512 and 0 <= size <= self.sectors * 512 - offset,
            "FAT read is outside the captured volume",
        )
        return self.data[4096 + offset : 4096 + offset + size]

    def _chain(self, first: int, size: int) -> tuple[tuple[int, ...], bytes]:
        require(0 <= size <= self.sectors * 512, "File length exceeds volume")
        if first == 0:
            require(size == 0, "Nonempty file has no allocation chain")
            return (), b""
        chain = []
        cluster = first
        while True:
            require(
                2 <= cluster < len(self.fat) and cluster not in self.claimed,
                "FAT chain is cyclic, cross-linked, free or outside geometry",
            )
            self.claimed.add(cluster)
            chain.append(cluster)
            following = self.fat[cluster]
            if following >= 0xFFF8:
                break
            require(following < 0xFFF0, "Reserved or bad FAT cluster in live allocation")
            cluster = following
        payload = b"".join(
            self.span(
                self.first_data_sector * 512 + (i - 2) * self.cluster_bytes, self.cluster_bytes
            )
            for i in chain
        )
        require(size <= len(payload), "FAT chain cannot contain the declared file bytes")
        return tuple(chain), payload

    def _directory(self, data: bytes, prefix: str, first: int, parent: int, depth: int) -> None:
        require(depth <= 32, "FAT directory nesting exceeds the recovery bound")
        if first:
            require(
                len(data) >= 64 and data[:11] == b".          " and data[32:43] == b"..         ",
                "Directory lacks its original dot records",
            )
        pending: list[bytes] = []
        seen: set[bytes] = set()
        for offset in range(0, len(data), 32):
            raw = data[offset : offset + 32]
            if raw[0] == 0:
                require(not pending, "Orphan LFN precedes the directory terminator")
                break
            if raw[0] == 0xE5:
                require(not pending, "Live LFN has no corresponding SFN")
                continue
            if raw[11] == 0x0F:
                require(len(pending) < 20, "LFN exceeds the 255-unit name bound")
                pending.append(raw)
                continue
            require(not raw[11] & 0xC0 and raw[20:22] == b"\0\0", "Unsupported FAT16 entry flags")
            cluster = struct.unpack_from("<H", raw, 26)[0]
            size = struct.unpack_from("<I", raw, 28)[0]
            if raw[:11] in (b".          ", b"..         "):
                require(
                    first != 0
                    and offset in (0, 32)
                    and not pending
                    and raw[11] == 0x10
                    and size == 0
                    and cluster == (first if offset == 0 else parent)
                    and raw[:11] == (b".          " if offset == 0 else b"..         "),
                    "Directory dot/parent identity differs",
                )
                continue
            if raw[11] & 8:
                require(
                    not prefix and raw[11] == 8 and not pending and not cluster and not size,
                    "Unexpected volume label",
                )
                continue
            neutral = raw[:11] + bytes((raw[11] & ~0x10,)) + raw[12:]
            require(all(value < 128 for value in raw[:11]), "Unsupported non-ASCII short alias")
            alias = short_alias(neutral).decode("utf-16le")
            kind, name, _ = derive_lfn(raw, tuple(reversed(pending)))
            require(kind in (SFN_ONLY, VALID_LFN), "Invalid FAT long-name chain")
            if kind == SFN_ONLY:
                require(not raw[12] & ~0x18, "Unsupported short-name case flags")
                base, dot, ext = alias.partition(".")
                alias = (
                    (base.lower() if raw[12] & 8 else base)
                    + dot
                    + (ext.lower() if raw[12] & 16 else ext)
                )
                name = alias.encode("utf-16le")
            component = name.decode("utf-16le")
            path = prefix + component
            path_bytes(path)
            keys = {folded_name(component), folded_name(alias)}
            require(not keys & seen, "FAT long/short names have an ambiguous alias")
            seen.update(keys)
            directory = bool(raw[11] & 0x10)
            require(not directory or (size == 0 and cluster != 0), "Directory extent is invalid")
            clusters, payload = self._chain(cluster, size)
            entry = Entry(
                path,
                alias,
                raw[11],
                raw,
                tuple(pending),
                clusters,
                b"" if directory else payload[:size],
                directory,
            )
            pending.clear()
            require(len(self.entries) < 65536, "FAT tree exceeds the recovery entry bound")
            self.entries.append(entry)
            if directory:
                self._directory(payload, path + "/", cluster, first, depth + 1)
        require(not pending, "Directory ends inside an LFN chain")

    def manifest(self) -> dict[str, object]:
        return {
            "schema": "aspex.captured-container-inventory.v1",
            "container": self.header,
            "fat_type": 16,
            "cluster_bytes": self.cluster_bytes,
            "cluster_count": self.cluster_count,
            "claimed_clusters": len(self.claimed),
            "unreferenced_allocated_clusters": list(self.orphans),
            "files": sum(not row.directory for row in self.entries),
            "directories": sum(row.directory for row in self.entries),
            "entries": [row.manifest() for row in self.entries],
            "source_writes": False,
            "deletion_authorized": False,
        }


def verify_export(path: Path) -> dict[str, object]:
    """Reopen all archived bytes and rederive the full tree from its raw media."""
    with zipfile.ZipFile(path) as archive:
        inventory = Inventory(archive.read("container.bin"))
        manifest = inventory.manifest()
        require(
            json.loads(archive.read("inventory.json")) == manifest,
            "Export inventory differs from independently reopened container",
        )
        expected = {"container.bin", "inventory.json"}
        for index, entry in enumerate(inventory.entries):
            if entry.directory:
                continue
            name = f"files/{index:06d}.bin"
            expected.add(name)
            require(archive.read(name) == entry.data, "Exported file bytes differ from FAT chain")
        require(
            len(archive.namelist()) == len(expected) and set(archive.namelist()) == expected,
            "Export has unexpected, missing or duplicate members",
        )
        return {
            "schema": "aspex.container-export-verification.v1",
            "verified": True,
            "container": inventory.header,
            "inventory_sha256": sha(archive.read("inventory.json")),
            "files": manifest["files"],
            "directories": manifest["directories"],
            "unreferenced_allocated_clusters": list(inventory.orphans),
            "raw_container_and_every_file_reopened": True,
            "deletion_authorized": False,
        }


def write_export(path: Path, inventory: Inventory) -> dict[str, object]:
    """Publish a complete before-only recovery artifact, never arbitrary paths."""
    require(not path.exists(), "Recovery output already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".aspex-container-", dir=path.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("container.bin", inventory.data)
            archive.writestr("inventory.json", json.dumps(inventory.manifest(), indent=2) + "\n")
            for index, entry in enumerate(inventory.entries):
                if not entry.directory:
                    archive.writestr(f"files/{index:06d}.bin", entry.data)
        verified = verify_export(temporary)
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())
        os.link(temporary, path)
        if os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return {
            **verified,
            "archive_bytes": path.stat().st_size,
            "archive_sha256": sha(path.read_bytes()),
        }
    finally:
        temporary.unlink(missing_ok=True)
