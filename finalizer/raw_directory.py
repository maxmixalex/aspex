"""Correlate naturally observed raw slots, selected SFNs and true zero EOF.

This pure evidence accumulator has no transport, firmware write, file open or
conversion authority. It preserves LFN slots without interpreting their names.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from typing import Any


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class RawSlot:
    directory: int
    index: int
    raw: bytes
    token: tuple[int, int]
    parent_wire_seq: int
    buffer_read_wire_seq: int


class RawDirectoryEvidence:
    def __init__(self) -> None:
        self.slots = self.entries = self.errors = self.lfn_slots = 0
        self.directory: int | None = None
        self.last: RawSlot | None = None
        self.last_selected_index = -1
        self.zero_parent: int | None = None
        self.zero_step_observed = False
        self.eof: dict[str, Any] | None = None
        self.hash = hashlib.sha256()

    def add(self, slot: RawSlot) -> None:
        require(len(slot.raw) == 32, "Original raw slot must contain 32 bytes")
        require(slot.index == self.slots < 1048576, "Raw slot sequence is not contiguous from zero")
        require(0 <= slot.directory < 4096, "Raw directory handle outside observation bound")
        if self.directory is None:
            self.directory = slot.directory
        require(slot.directory == self.directory, "Raw directory ownership changed")
        self.slots += 1
        self.errors += int(bool(slot.token[1] & 0x80000000) or slot.token == (0, 0))
        self.lfn_slots += int(slot.raw[11] == 0x0F)
        self.hash.update(struct.pack("<III", slot.index, *slot.token) + slot.raw)
        self.last = slot
        self.zero_parent = None
        self.zero_step_observed = False

    def selected(self, entry: bytes, handle: int) -> None:
        require(len(entry) == 40 and self.last is not None, "Selected entry lacks a raw slot")
        slot = self.last
        assert slot is not None
        require(slot.index > self.last_selected_index, "Selected raw slot repeated or reversed")
        require(
            not slot.token[1] & 0x80000000
            and slot.raw[0] not in (0, 0xE5, ord("."))
            and slot.raw[11] != 0x0F,
            "Selected raw slot is invalid, deleted, dot or LFN",
        )
        require(
            handle == slot.directory and struct.unpack_from("<I", entry, 12)[0] == slot.index + 1,
            "Selected entry belongs to a different slot or directory",
        )
        require(struct.unpack_from("<II", entry, 32) == slot.token, "Selected entry token differs")
        require(
            entry[0] == slot.raw[11] and entry[4:8] == slot.raw[28:32],
            "Selected attributes or size differ",
        )
        # This is the pinned original find-next byte-copy rule, not Unicode
        # normalization, case folding, or a content/name ownership heuristic.
        name = bytearray(slot.raw[:11])
        if name[0] == 5:
            name[0] = 0xE5
        base = bytes(name[:8]).split(b" ", 1)[0]
        extension = bytes(name[8:]).split(b" ", 1)[0]
        alias = base + (b"." + extension if extension else b"")
        require(entry[16:32] == alias.ljust(16, b"\0"), "Selected alias differs from raw SFN bytes")
        self.entries += 1
        self.last_selected_index = slot.index

    def zero_branch(self, parent_wire_seq: int, directory: int, first_byte: int) -> None:
        if first_byte:
            return
        slot = self.last
        require(
            slot is not None and slot.raw[0] == 0 and not slot.token[1] & 0x80000000,
            "Zero branch lacks a successful raw zero slot",
        )
        assert slot is not None
        require(
            slot.parent_wire_seq == parent_wire_seq and slot.directory == directory,
            "Zero branch belongs to another original find call",
        )
        self.zero_parent = parent_wire_seq

    def zero_step(self, after_pc: int) -> None:
        require(
            self.zero_parent is not None and after_pc == 0x3B0CFE,
            "Original zero branch did not take its exact EOF successor",
        )
        self.zero_step_observed = True

    def completed_find(self, parent_wire_seq: int, result: int) -> None:
        if result != 0xF030501F:
            return
        slot = self.last
        if (
            slot is not None
            and self.zero_parent == parent_wire_seq == slot.parent_wire_seq
            and self.zero_step_observed
            and not self.errors
            and slot.raw[0] == 0
        ):
            self.eof = {
                "index": slot.index,
                "token": list(slot.token),
                "raw_hex": slot.raw.hex(),
                "parent_entry_wire_seq": parent_wire_seq,
                "slot_buffer_read_wire_seq": slot.buffer_read_wire_seq,
            }

    def summary(self, expected_entries: int) -> dict[str, Any]:
        matched = self.entries == expected_entries and not self.errors
        return {
            "slots": self.slots,
            "selected_entries": self.entries,
            "lfn_slots_preserved": self.lfn_slots,
            "slot_errors": self.errors,
            "directory_handle": self.directory,
            "indexed_slot_stream_sha256": self.hash.hexdigest(),
            "zero_terminator": self.eof,
            "raw_entry_to_slot_proven": matched and self.slots > 0,
            "raw_directory_eof_proven": matched and self.eof is not None,
            "opened_file_handle_to_slot_proven": False,
            "lfn_names_resolved": False,
            "conversion_authorized": False,
        }
