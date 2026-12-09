"""Bounded read-only Rev19148 pool/pager observations at stopped checkpoints.

The caller verifies the current model/image receipt and supplies only a read
callback. No paged virtual address, guest call, write, lock or allocator is used.
Captured data belongs in private run evidence, never the source repository.
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Callable
from dataclasses import asdict, dataclass

KERNEL_SHA256 = "ab82f41ddb963389621fbd77154101fbaf9fb93707fbaf6b37fe4f6b7c6b688b"
HVMI_SHA256 = "7ffc5ddfa8990b8e282c660f5dd42f14eb00a956493e29a99a7d8493e0d0d602"
RAM_BYTES = 0x80000
PAGE_BYTES = 4096
PHYSICAL_PAGES = 75


@dataclass(frozen=True)
class MemoryIdentity:
    firmware_revision: int
    original_kernel_sha256: str
    original_hvmi_sha256: str
    current_image_sha256: str
    runtime_sha256: str
    primary_ram_bytes: int


def _digest(value: str) -> bool:
    return len(value) == 64 and all(character in "0123456789abcdef" for character in value)


def capture(
    read: Callable[[int, int], bytes], *, identity: MemoryIdentity, stopped: bool
) -> dict[str, object]:
    """Capture only this adapter's low-RAM extents; invalid pointers stay unread.

    Identity fields must come from the verified run manifest. Matching source
    pins selects the address adapter; passing them does not itself identify a
    running guest. The caller must stop the model for the entire capture.
    """
    if (
        not stopped
        or identity.firmware_revision != 19148
        or identity.original_kernel_sha256 != KERNEL_SHA256
        or identity.original_hvmi_sha256 != HVMI_SHA256
        or identity.primary_ram_bytes != RAM_BYTES
        or not _digest(identity.current_image_sha256)
        or not _digest(identity.runtime_sha256)
    ):
        raise ValueError("verified stopped Rev19148/512-KiB source-model identity required")
    errors: list[str] = []
    reads: list[dict[str, object]] = []

    def bounded(address: int, count: int, label: str) -> bytes | None:
        if address <= 0 or address & 3 or count < 1 or address > RAM_BYTES - count:
            errors.append(f"{label}: pointer/extent outside aligned primary RAM")
            return None
        try:
            data = read(address, count)
            if len(data) != count:
                raise ValueError("short observation")
        except (OSError, RuntimeError, ValueError) as error:
            errors.append(f"{label}: {error}")
            return None
        reads.append(
            {
                "label": label,
                "address": address,
                "bytes": count,
                "sha256": hashlib.sha256(data).hexdigest(),
                "hex": data.hex(),
            }
        )
        return data

    regions = bounded(0x1D0B4, 56, "allocation-regions")
    pointers = bounded(0x57D8, 20, "class-pointers")
    bitmaps = bounded(0x1D1B4, 80, "fixed-page-bitmaps")
    bounded(0x1F068, 76, "allocator-counters")
    classes: list[dict[str, object]] = []
    # Unused classes 1/3 are deliberately not followed. Known bitmap ownership
    # is checked against the fixed startup storage, not an arbitrary pointer.
    for index, pages, primary, secondary, size in (
        (0, 75, 0x1D1B4, 0x1D1C4, 16),
        (2, 75, 0x1D1D4, 0x1D1E4, 16),
        (4, 64, 0x1D1F4, 0x1D1FC, 8),
    ):
        record: dict[str, object] = {"class": index, "available": False}
        classes.append(record)
        if pointers is None or bitmaps is None:
            continue
        pointer = struct.unpack_from("<I", pointers, index * 4)[0]
        descriptor = bounded(pointer, 28, f"class-{index}-descriptor")
        if descriptor is None:
            continue
        p, s = struct.unpack_from("<2I", descriptor)
        highest, free, unlocked = struct.unpack_from("<3H", descriptor, 16)
        if (p, s, highest + 1) != (primary, secondary, pages) or max(free, unlocked) > pages:
            errors.append(f"class-{index}: unexpected descriptor/bitmap ownership")
            continue
        locked_bits = int.from_bytes(
            bitmaps[secondary - 0x1D1B4 : secondary - 0x1D1B4 + size], "little"
        )
        locked = [page for page in range(pages) if locked_bits & (1 << page)]
        if len(locked) + unlocked != pages:
            errors.append(f"class-{index}: locked bitmap/count disagreement")
            continue
        record.update(
            available=True,
            descriptor=pointer,
            pages=pages,
            primary_free_count=free,
            not_locked_count=unlocked,
            locked_page_indices=locked,
        )
        if index == 0:
            record["locked_physical_pages"] = [0x35000 + PAGE_BYTES * page for page in locked]

    global_state = bounded(0x1C7E4, 20, "pager-backing-and-range")
    io_state = bounded(0x1C94C, 20, "pager-io-state")
    sector_data = bounded(0x57AC, 4, "pager-sector-size")
    pager: dict[str, object] = {"available": False}
    begin = end = sector_bytes = 0
    if global_state is not None and io_state is not None and sector_data is not None:
        identifier, device, end, begin, cache = struct.unpack("<5I", global_state)
        sector_bytes = struct.unpack("<I", sector_data)[0]
        if (
            identifier != 0x68766D69
            or device != 0x50
            or begin != 0xE8000
            or not 0x6B9000 <= end <= 0x700000
            or end % PAGE_BYTES
            or sector_bytes not in (512, 1024, 2048, 4096)
        ):
            errors.append("pager: unexpected fixed-image backing/range/sector size")
        else:
            pager.update(
                available=True,
                identifier=identifier,
                device=device,
                begin=begin,
                end=end,
                sector_bytes=sector_bytes,
                ready=io_state[0],
                read_window=struct.unpack_from("<I", io_state, 4)[0],
                section_sector=struct.unpack_from("<I", io_state, 16)[0],
            )
            metadata = bounded(cache, PHYSICAL_PAGES * 16, "pager-cache-records")
            if metadata is not None:
                pager["cache_records"] = [
                    {
                        "physical_page": 0x35000 + PAGE_BYTES * index,
                        "words": list(struct.unpack_from("<4I", metadata, 16 * index)),
                    }
                    for index in range(PHYSICAL_PAGES)
                ]
    queues: list[dict[str, object]] = []
    for address, storage, capacity in ((0x1D0EC, 0x1C960, 4), (0x1D0FC, 0x1C9D0, 10)):
        queue: dict[str, object] = {"address": address, "available": False}
        queues.append(queue)
        header = bounded(address, 16, f"pager-queue-{capacity}-header")
        if header is None:
            continue
        pointer = struct.unpack_from("<I", header)[0]
        head, occupied = header[6], header[7]
        if pointer != storage or header[4] != capacity or head >= capacity or occupied > capacity:
            errors.append(f"pager-queue-{capacity}: unexpected ring layout")
            continue
        ring = bounded(storage, capacity * 28, f"pager-queue-{capacity}-records")
        if ring is None:
            continue
        records = []
        for index in range(capacity):
            words = struct.unpack_from("<7I", ring, 28 * index)
            expected = None
            if pager["available"] and begin <= words[0] < end:
                expected = ((words[0] - begin) // PAGE_BYTES) * (PAGE_BYTES // sector_bytes)
            records.append(
                {
                    "slot": index,
                    "active": (index - head) % capacity < occupied,
                    "virtual_address": words[0],
                    "relative_sector": words[1],
                    "physical_buffer": words[2],
                    "words": list(words),
                    "fixed_image_sector_matches": None
                    if expected is None
                    else words[1] == expected,
                }
            )
        queue.update(available=True, capacity=capacity, active_count=occupied, records=records)
    pager["queues"] = queues
    return {
        "schema": "aspex.original-memory-checkpoint.v1",
        "identity": asdict(identity),
        "stopped": True,
        "complete": not errors,
        "errors": errors,
        "reads": reads,
        "allocation_regions_available": regions is not None,
        "classes": classes,
        "pager": pager,
        "interpretation": "Not-locked is not malloc capacity. Inactive ring slots are historical. "
        "This is a stopped source-model observation, not physical-device RAM.",
    }
