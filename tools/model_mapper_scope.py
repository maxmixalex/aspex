"""Check one native mapper checkpoint in the qualified decoded NAND model.

This accepts two newly programmed mapping pages only. It rechecks every
out-of-System byte, live OOB owner and free block; a metadata signature alone
never exempts a write. It makes no physical ECC or device-admission claim.
"""

from __future__ import annotations

import hashlib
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


def _inspect(before: Reader, after: Reader, selected_tag: int) -> JSON:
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
    bitmap = physical[24:152]
    free = {block for block in range(BLOCKS) if bitmap[block // 8] & (1 << (block % 8))}
    _require(all(block >= DATA_START for block in free), "System block is marked free")
    erased = b"\xff" * BLOCK_BYTES
    for block in range(DATA_START, BLOCKS):
        actual_erased = _read(after, block * BLOCK_BYTES, BLOCK_BYTES) == erased
        _require(
            (block in free) == actual_erased,
            "Free bitmap differs from the complete raw erased-block set",
        )
    _require(
        not free.intersection(set(mapping.values()) | {193, 194}),
        "Mapped or metadata block is marked free",
    )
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


def review_mapper_checkpoint(source: Path, closed: Path, selected_tag: int) -> JSON:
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
        )
        result["source_sha256"] = _sha(before)
        result["closed_sha256"] = _sha(after)
    _require(
        (_identity(source), _identity(closed)) == (old_state, new_state),
        "NAND changed during mapper review",
    )
    return result
