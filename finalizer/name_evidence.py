"""Preserve adjacent raw names without treating opaque UTF16 as an open name.

The old archive-v2 component classifier remains unchanged.  A structurally
bound chain containing embedded FFFF is separate evidence: its original code
units are retained, but only the independently bound ASCII SFN may be opened.
"""

from __future__ import annotations

import struct
from typing import Any

from finalizer.raw_directory import RawSlot, require
from migration.msc_v2_records import (
    LFN_OFFSETS,
    SFN_ONLY,
    VALID_LFN,
    derive_lfn,
    lfn_checksum,
    short_alias,
)


def classify_name(sfn: bytes, preceding: tuple[bytes, ...]) -> dict[str, Any]:
    """Take preceding slots in physical enumeration order, without normalization."""
    alias = short_alias(sfn)
    classification, name, reason = derive_lfn(sfn, tuple(reversed(preceding)))
    kind = {SFN_ONLY: "sfn-only", VALID_LFN: "valid-lfn"}.get(classification, "unresolved-raw-lfn")
    if kind == "sfn-only":
        name = alias
    elif kind == "unresolved-raw-lfn":
        units: list[int] = []
        checksum = lfn_checksum(sfn)
        valid = 0 < len(preceding) <= 20
        for index, raw in enumerate(reversed(preceding)):
            ordinal = index + 1 + (0x40 if index + 1 == len(preceding) else 0)
            valid = valid and (
                len(raw) == 32
                and raw[0] == ordinal
                and raw[11:14] == bytes((15, 0, checksum))
                and raw[26:28] == b"\0\0"
            )
            if len(raw) == 32:
                units.extend(struct.unpack_from("<H", raw, at)[0] for at in LFN_OFFSETS)
        if 0 in units:
            end = units.index(0)
            valid = valid and all(unit == 0xFFFF for unit in units[end + 1 :])
            units = units[:end]
        valid = valid and 1 <= len(units) <= 255 and (len(units) + 12) // 13 == len(preceding)
        # This exception preserves opaque bytes; it does not make them a legal
        # archive-v2 component or claim the original long-name API resolves it.
        if valid and 0xFFFF in units and reason == "lfn-length-or-embedded-padding":
            kind = "opaque-utf16-sfn-open-only"
            name = struct.pack("<" + "H" * len(units), *units)
    return {
        "kind": kind,
        "name_utf16_hex": name.hex() if name else None,
        "alias_utf16_hex": alias.hex(),
        "archive_v2_classification": classification,
        "archive_v2_reason": reason,
        "long_name_api_proven": False,
        "normalization_performed": False,
    }


class NameEvidence:
    def __init__(self) -> None:
        self.preceding: list[RawSlot] = []
        self.chain: tuple[RawSlot, ...] = ()
        self.last: RawSlot | None = None

    def add(self, slot: RawSlot) -> None:
        self.last = slot
        if slot.raw[11] == 15 and slot.raw[0] not in (0, 0xE5):
            require(len(self.preceding) < 20, "Adjacent LFN chain exceeds fixed capture bound")
            self.preceding.append(slot)
        else:
            self.chain = tuple(self.preceding)
            self.preceding.clear()

    def selected(self, slot: RawSlot) -> dict[str, Any]:
        require(slot is self.last and slot.raw[11] != 15, "Name selection is not the last SFN")
        for index, preceding in enumerate(self.chain):
            require(
                preceding.directory == slot.directory
                and preceding.index == slot.index - len(self.chain) + index
                and not preceding.token[1] & 0x80000000,
                "Name chain is not contiguous in the owned raw directory",
            )
        return {
            **classify_name(slot.raw, tuple(row.raw for row in self.chain)),
            "lfn_slots": [
                {"index": row.index, "token": list(row.token), "raw_hex": row.raw.hex()}
                for row in self.chain
            ],
        }
