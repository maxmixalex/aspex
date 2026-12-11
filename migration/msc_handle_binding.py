"""Optional original-handle evidence; existing v2 streams do not emit it yet."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from migration.msc_format import SUPPORTED_REVISIONS
from migration.msc_v2_records import Identity, OpenObservation, decode_open, u32

BINDING_BYTES = 224


@dataclass(frozen=True)
class HandleBinding:
    raw: bytes
    directory: int
    descriptor: int
    table: int
    count: int
    address: int
    thread: int
    handle: bytes


def decode_handle_binding(
    data: bytes,
    identity: Identity,
    opened: OpenObservation,
    directory: int,
    *,
    revision: int = 19148,
) -> HandleBinding:
    """Independently join the raw identity, actual open return and native record.

    This validates evidence only. It does not authenticate a producer, take a
    device mutex, establish allocation ownership or upgrade a legacy receipt.
    """
    if (
        revision not in SUPPORTED_REVISIONS
        or len(data) != BINDING_BYTES
        or data[:8] != b"AXHNDL01"
        or struct.unpack_from("<4I", data, 8) != (BINDING_BYTES, 1, revision, identity.ordinal)
        or not 0 <= directory < 8
        or u32(data, 24) != directory
        or u32(data, 76)
        or u32(data, 156)
        or data[160:192] != identity.sha256
        or data[192:224] != hashlib.sha256(opened.raw).digest()
    ):
        raise ValueError("Original handle record header or source hashes differ")
    actual_open = decode_open(opened.raw, identity)
    descriptor, table, count, address, thread, fs_pointer, magic, depth, owner = struct.unpack_from(
        "<9I", data, 28
    )
    selected = (
        actual_open.long_result if actual_open.selected_kind == 1 else actual_open.alias_result
    )
    if (
        descriptor != selected
        or descriptor == directory
        or count != 8
        or not 0 <= descriptor < count
        or directory >= count
        or table != 0x1A704
        or address != table + descriptor * 44
        or not 0x1000 <= thread <= 0x80000 - 156
        or thread % 4
        or (fs_pointer, magic, depth, owner) != (0x1F84C, 0x4D555445, 1, thread)
    ):
        raise ValueError("Original descriptor table or filesystem owner differs")
    first = identity.slots[0]
    if (
        struct.unpack_from("<3I", data, 64)
        != (identity.sfn_slot, first.token_low, first.token_high)
        or data[80:112] != first.raw
    ):
        raise ValueError("Original handle was sampled against a different raw slot")
    handle = data[112:156]
    cluster = int.from_bytes(first.raw[20:22], "little") << 16 | int.from_bytes(
        first.raw[26:28], "little"
    )
    within = u32(handle, 32)
    if (
        handle[0] != 1
        or handle[1] >= 128
        or handle[2] != 1
        or u32(handle, 4) != cluster
        or u32(handle, 12) != cluster
        or u32(handle, 8)
        or u32(handle, 20)
        or u32(handle, 28) != first.token_low
        or within >= 4096
        or (handle[1] << 12 | within) != first.token_high
        or u32(handle, 40) != identity.size
    ):
        raise ValueError("Read-only handle mode, position, cluster or size differs")
    return HandleBinding(data, directory, descriptor, table, count, address, thread, handle)
