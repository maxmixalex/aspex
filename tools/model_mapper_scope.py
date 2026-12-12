"""Check one native mapper checkpoint in the qualified decoded NAND model.

This accepts two new mapping pages, with an optional retained, exactly
reconstructed native initialization. It rechecks every out-of-System byte,
active mapping selection, live OOB owner and free block. A signature alone
never exempts a write. It makes no physical ECC or device-admission claim.
"""

from __future__ import annotations

import hashlib
import json
import mmap
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any

PAGE_BYTES = 2112
DATA_BYTES = 2048
PAGES_PER_BLOCK = 64
BLOCKS = 1024
BLOCK_BYTES = PAGE_BYTES * PAGES_PER_BLOCK
NAND_BYTES = BLOCK_BYTES * BLOCKS
DATA_START = 193
SYSTEM_START = {0x50: 1408, 0x60: 5056, 0x70: 8704}
SYSTEM_PAGES = 3648
Reader = Callable[[int, int], bytes]
JSON = dict[str, Any]


def _require(value: bool, message: str) -> None:
    if not value:
        raise ValueError(message)


def _sha(data: bytes | mmap.mmap) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(reader: Reader, offset: int, size: int) -> bytes:
    result = reader(offset, size)
    _require(len(result) == size, "Short decoded NAND read")
    return result


def _page(reader: Reader, page: int) -> bytes:
    return _read(reader, page * PAGE_BYTES, PAGE_BYTES)


def _zone(data: bytes, count: int, start: int) -> dict[int, int]:
    _require(
        struct.unpack_from("<6I", data) == (2020434288, 2054123109, 512, 2, count, start),
        "Unsupported native zone-map header",
    )
    values = struct.unpack_from(f"<{count}H", data, 24)
    return {start + i: value for i, value in enumerate(values) if value != 0xFFFF}


def _model_oob(tag: bytes) -> bytes:
    result = bytearray(b"\xff" * 64)
    result[2:6] = tag
    result[16] = 0
    return bytes(result)


def _empty_zone(count: int, start: int) -> bytes:
    result = bytearray(b"\xff" * PAGE_BYTES)
    struct.pack_into("<6I", result, 0, 2020434288, 2054123109, 512, 2, count, start)
    result[DATA_BYTES:] = _model_oob(b"LBAM")
    return bytes(result)


def _metadata_blocks(reader: Reader, tag: bytes) -> list[int]:
    return [
        block
        for block in range(DATA_START, BLOCKS)
        if _page(reader, block * PAGES_PER_BLOCK)[DATA_BYTES + 2 : DATA_BYTES + 6] == tag
    ]


def _active_zone_pages(reader: Reader) -> dict[int, int]:
    # Fixed updater 471915a7...: 0x1507e scans forwards; 0x1470e overwrites
    # the section slot. 0x14d92 reads that slot or searches backwards.
    # See docs/development/native-mapper-checkpoints.md for exact scope.
    _require(_metadata_blocks(reader, b"LBAM") == [193], "Competing zone metadata blocks")
    selected: dict[int, int] = {}
    ended = False
    for index in range(PAGES_PER_BLOCK):
        page = 193 * PAGES_PER_BLOCK + index
        data = _page(reader, page)
        if data == b"\xff" * PAGE_BYTES:
            ended = True
            continue
        _require(not ended, "Non-erased zone page after the first empty page")
        _require(data[DATA_BYTES:] == _model_oob(b"LBAM"), "Unexpected zone model OOB")
        count, start = struct.unpack_from("<2I", data, 16)
        _require((count, start) in ((1012, 0), (12, 1012)), "Unsupported zone section")
        mapping = _zone(data, count, start)
        _require(start == 0 or not mapping, "Unsupported populated high zone section")
        selected[start // 1012] = page
    _require(set(selected) == {0, 1}, "Incomplete native zone section table")
    return selected


def _bitmap(
    reader: Reader, page: int, mapping: dict[int, int], metadata: set[int]
) -> tuple[bytes, set[int]]:
    data = _page(reader, page)
    _require(
        struct.unpack_from("<6I", data) == (2020434288, 1885895027, 512, 2, 64, 0)
        and data[DATA_BYTES:] == _model_oob(b"EXMA"),
        "Unsupported native physical-map header or model OOB",
    )
    _require(
        _metadata_blocks(reader, b"EXMA") == [page // PAGES_PER_BLOCK],
        "Competing physical metadata blocks",
    )
    _require(
        page % PAGES_PER_BLOCK == 0
        and all(_page(reader, page + i) == b"\xff" * PAGE_BYTES for i in range(1, PAGES_PER_BLOCK)),
        "Unexpected extra physical-map pages",
    )
    bitmap = data[24:152]
    free = {block for block in range(BLOCKS) if bitmap[block // 8] & (1 << (block % 8))}
    _require(all(block >= DATA_START for block in free), "System block is marked free")
    for block in range(DATA_START, BLOCKS):
        erased = _read(reader, block * BLOCK_BYTES, BLOCK_BYTES) == b"\xff" * BLOCK_BYTES
        _require(
            (block in free) == erased,
            "Free bitmap differs from the complete raw erased-block set",
        )
    _require(
        not free.intersection(set(mapping.values()) | metadata)
        and not set(mapping.values()).intersection(metadata),
        "Mapped or metadata block is marked free or aliased",
    )
    return bitmap, free


def _reader_digest(reader: Reader) -> str:
    result = hashlib.sha256()
    for block in range(BLOCKS):
        result.update(_read(reader, block * BLOCK_BYTES, BLOCK_BYTES))
    return result.hexdigest()


def _overlay(reader: Reader, pages: dict[int, bytes]) -> Reader:
    def read(offset: int, size: int) -> bytes:
        data = bytearray(_read(reader, offset, size))
        for page, replacement in pages.items():
            start = page * PAGE_BYTES
            lo, hi = max(offset, start), min(offset + size, start + PAGE_BYTES)
            if lo < hi:
                data[lo - offset : hi - offset] = replacement[lo - start : hi - start]
        return bytes(data)

    return read


def _inspect(
    before: Reader, after: Reader, selected_tag: int, initialization: JSON | None = None
) -> JSON:
    if initialization is None:
        return _inspect_checkpoint(before, after, selected_tag)
    _require(
        set(initialization)
        == {
            "source_nand_sha256",
            "initialized_sha256",
            "changed_pages",
            "native_initialization_is_not_host_rewrite",
        }
        and initialization["native_initialization_is_not_host_rewrite"] is True,
        "Invalid retained native initialization",
    )
    source_sha = _reader_digest(before)
    _require(
        initialization["source_nand_sha256"] == source_sha,
        "Native initialization source hash differs",
    )
    changes = initialization["changed_pages"]
    if changes == []:
        _require(
            initialization["initialized_sha256"] == source_sha,
            "Empty initialization hash differs",
        )
        return _inspect_checkpoint(before, after, selected_tag)
    zone0, zone1, old_phys = 12352, 12353, 12480
    source_zones = _metadata_blocks(before, b"LBAM")
    _require(
        source_zones in ([193], [194]),
        "Competing or unsupported original zone blocks",
    )
    source_zone = source_zones[0] * PAGES_PER_BLOCK
    originals = _page(before, source_zone), _page(before, source_zone + 1)
    mapping = _zone(originals[0], 1012, 0)
    _require(
        bool(mapping)
        and originals[0][DATA_BYTES:] == _model_oob(b"LBAM")
        and not _zone(originals[1], 12, 1012)
        and originals[1][DATA_BYTES:] == _model_oob(b"TTPN")
        and all(_page(before, source_zone + i) == b"\xff" * PAGE_BYTES for i in range(2, 64)),
        "Source is not the qualified populated zone/TTPN state",
    )
    old_bitmap, old_free = _bitmap(before, old_phys, mapping, {source_zones[0], 195})
    expected = {
        zone0: _empty_zone(1012, 0),
        zone1: _empty_zone(12, 1012),
        old_phys: b"\xff" * PAGE_BYTES,
    }
    if source_zone != zone0:
        _require(
            _read(before, zone0 * PAGE_BYTES, BLOCK_BYTES) == b"\xff" * BLOCK_BYTES,
            "Relocated zone destination was not wholly erased",
        )
        expected[source_zone] = b"\xff" * PAGE_BYTES
        expected[source_zone + 1] = b"\xff" * PAGE_BYTES
    _require(
        isinstance(changes, list)
        and len(changes) == len(expected)
        and all(isinstance(row, dict) for row in changes)
        and [row.get("page") for row in changes] == sorted(expected),
        "Initialization is not the qualified native metadata pages",
    )
    records = []
    for row in changes:
        page = row["page"]
        _require(
            set(row) == {"page", "before_sha256", "after_hex"}
            and row["before_sha256"] == _sha(_page(before, page))
            and isinstance(row["after_hex"], str)
            and len(row["after_hex"]) == PAGE_BYTES * 2,
            "Native initialization page identity differs",
        )
        data = bytes.fromhex(row["after_hex"])
        _require(data == expected[page], "Unexpected native initialization page bytes")
        records.append(
            {"page": page, "before_sha256": row["before_sha256"], "after_sha256": _sha(data)}
        )
    initialized = _overlay(before, expected)
    initialized_sha = _reader_digest(initialized)
    _require(
        initialization["initialized_sha256"] == initialized_sha,
        "Reconstructed native initialization hash differs",
    )
    result = _inspect_checkpoint(initialized, after, selected_tag)
    _require(
        result["outside_pages"] == [12354, 12416] and _page(after, 12354) == originals[0],
        "Rebuilt checkpoint does not preserve the complete original zone",
    )
    result.update(
        {
            "source_sha256": source_sha,
            "initialized_sha256": initialized_sha,
            "outside_pages": sorted(set(expected) | set(result["outside_pages"])),
            "old_zone_pages_unchanged": False,
            "reinitialized_metadata_pages": records,
            "source_physical_bitmap_sha256": _sha(old_bitmap),
            "source_free_blocks": len(old_free),
            "active_zone_pages": {str(k): v for k, v in _active_zone_pages(after).items()},
            "persisted_zone_contents_unchanged": True,
        }
    )
    return result


def _inspect_checkpoint(before: Reader, after: Reader, selected_tag: int) -> JSON:
    _require(selected_tag in SYSTEM_START, "Unknown selected System tag")
    start = SYSTEM_START[selected_tag]
    end = start + SYSTEM_PAGES
    outside = [
        page
        for page in range(BLOCKS * PAGES_PER_BLOCK)
        if not start <= page < end and _page(before, page) != _page(after, page)
    ]
    _require(
        len(outside) == 2 and {page // PAGES_PER_BLOCK for page in outside} == {193, 194},
        "Changes are not exactly two native mapper pages",
    )
    zone_page = next(page for page in outside if page // PAGES_PER_BLOCK == 193)
    phys_page = next(page for page in outside if page // PAGES_PER_BLOCK == 194)
    _require(zone_page >= 193 * PAGES_PER_BLOCK + 2, "Original zone pages were changed")
    for index, count, base in ((0, 1012, 0), (1, 12, 1012)):
        page = 193 * PAGES_PER_BLOCK + index
        original = _page(before, page)
        _require(original == _page(after, page), "Original zone pages changed")
        _zone(original, count, base)

    records = []
    for page, tag in ((zone_page, b"LBAM"), (phys_page, b"EXMA")):
        old, new = _page(before, page), _page(after, page)
        expected_oob = bytearray(b"\xff" * 64)
        expected_oob[2:6] = tag
        expected_oob[16] = 0
        _require(
            old == b"\xff" * PAGE_BYTES and new[DATA_BYTES:] == expected_oob,
            "Mapper checkpoint overwrites a page or has unexpected model OOB",
        )
        records.append(
            {
                "page": page,
                "kind": tag.decode("ascii"),
                "before_sha256": _sha(old),
                "after_sha256": _sha(new),
            }
        )
    zone_data = _page(after, zone_page)
    mapping = _zone(zone_data, 1012, 0)
    _require(bool(mapping), "A populated source requires a populated checkpoint")
    _require(
        all(DATA_START <= logical < 1012 for logical in mapping)
        and all(DATA_START + 2 <= physical < BLOCKS for physical in mapping.values())
        and len(set(mapping.values())) == len(mapping),
        "Zone mapping aliases metadata or is outside the supported range",
    )

    owners: dict[int, set[int]] = {}
    for block in range(DATA_START, BLOCKS):
        block_owners = set()
        for index in range(PAGES_PER_BLOCK):
            oob = _read(before, (block * PAGES_PER_BLOCK + index) * PAGE_BYTES + DATA_BYTES, 4)
            logical = struct.unpack_from("<H", oob, 2)[0]
            if oob[:2] == b"\xff\xff" and logical < BLOCKS:
                _require(logical >= DATA_START, "Unexpected original logical block owner")
                block_owners.add(logical)
        _require(len(block_owners) <= 1, "One original block has multiple owners")
        for logical in block_owners:
            owners.setdefault(logical, set()).add(block)
    _require(
        set(owners) == set(mapping)
        and all(owners[logical] == {physical} for logical, physical in mapping.items()),
        "New checkpoint differs from the complete original OOB ownership",
    )
    # The full comparison above found only mapper pages. Every mapped block is
    # outside System and outside both metadata blocks, so every data/OOB byte is
    # already proven unchanged; do not read the same blocks a second time.
    physical = _page(after, phys_page)
    _require(
        struct.unpack_from("<6I", physical) == (2020434288, 1885895027, 512, 2, 64, 0),
        "Unsupported native physical-map header",
    )
    _require(
        physical[152:DATA_BYTES] == zone_data[152:DATA_BYTES],
        "Unexplained bytes in native physical-map padding",
    )
    before_sections = _active_zone_pages(before)
    after_sections = _active_zone_pages(after)
    _require(
        after_sections[0] == zone_page and after_sections[1] == before_sections[1],
        "New checkpoint is not the selected native zone section",
    )
    bitmap, free = _bitmap(after, phys_page, mapping, {193, 194})
    packed = b"".join(struct.pack("<HH", key, mapping[key]) for key in sorted(mapping))
    return {
        "schema": "aspex.model-native-mapper-checkpoint.v1",
        "model_only": True,
        "physical_admission": False,
        "selected_tag": selected_tag,
        "selected_pages": [start, end],
        "outside_pages": outside,
        "raw_outside_unchanged": False,
        "native_mapper_checkpoint_validated": True,
        "mapped_user_blocks": len(mapping),
        "mapping_sha256": _sha(packed),
        "all_original_oob_owners_matched": True,
        "all_mapped_blocks_whole_raw_unchanged": True,
        "old_zone_pages_unchanged": True,
        "new_metadata_pages": records,
        "free_blocks": len(free),
        "physical_bitmap_sha256": _sha(bitmap),
        "physical_padding_matches_zone": True,
        "physical_padding_sha256": _sha(physical[152:DATA_BYTES]),
        "free_bitmap_matches_complete_raw_erased_blocks": True,
    }


def _identity(path: Path) -> tuple[int, int, int, int, int]:
    value = path.stat()
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns


def review_mapper_checkpoint(
    source: Path,
    closed: Path,
    selected_tag: int,
    initialization: Path | None = None,
) -> JSON:
    _require(
        source.is_file()
        and closed.is_file()
        and not source.is_symlink()
        and not closed.is_symlink(),
        "Mapper review requires two regular decoded NAND files",
    )
    old_state, new_state = _identity(source), _identity(closed)
    _require(
        old_state[:2] != new_state[:2] and old_state[2] == new_state[2] == NAND_BYTES,
        "Mapper review requires separate full-size model media",
    )
    init_record: JSON | None = None
    init_state: tuple[int, int, int, int, int] | None = None
    init_sha = ""
    if initialization is not None:
        _require(
            initialization.is_file() and not initialization.is_symlink(),
            "Native initialization must be a regular retained JSON file",
        )
        init_state = _identity(initialization)
        _require(0 < init_state[2] <= 24 * 1024, "Native initialization JSON is too large")
        init_raw = initialization.read_bytes()
        value = json.loads(init_raw)
        if not isinstance(value, dict):
            raise ValueError("Native initialization must be a JSON object")
        init_record = value
        init_sha = _sha(init_raw)
    with (
        source.open("rb") as left,
        closed.open("rb") as right,
        mmap.mmap(left.fileno(), 0, access=mmap.ACCESS_READ) as before,
        mmap.mmap(right.fileno(), 0, access=mmap.ACCESS_READ) as after,
    ):
        result = _inspect(
            lambda offset, size: before[offset : offset + size],
            lambda offset, size: after[offset : offset + size],
            selected_tag,
            init_record,
        )
        result["source_sha256"] = _sha(before)
        result["closed_sha256"] = _sha(after)
    _require(
        (_identity(source), _identity(closed)) == (old_state, new_state),
        "NAND changed during mapper review",
    )
    if initialization is not None:
        _require(
            _identity(initialization) == init_state,
            "Native initialization changed during mapper review",
        )
    if init_record is not None and init_record["changed_pages"]:
        result["initialization_sha256"] = init_sha
    return result
