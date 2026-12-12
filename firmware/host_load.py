"""Resolve a resident byte range through one verified SB host LOAD command.

The caller first validates the complete SB with ``sb_gate.inspect``. This module
does not interpret an address as a raw encrypted-file offset, accept overlapping
LOAD/FILL overlays, or change any boot destination or execution command.
"""

from __future__ import annotations

from dataclasses import dataclass

from firmware.sb_gate import GateReport


@dataclass(frozen=True)
class HostLoad:
    command_index: int
    command_offset: int
    payload_offset: int
    address: int
    bytes: int

    @property
    def padded_bytes(self) -> int:
        return (self.bytes + 15) & ~15

    def offset(self, address: int, size: int) -> int:
        if size <= 0 or not self.address <= address < address + size <= self.address + self.bytes:
            raise ValueError("Resident range is outside its complete host LOAD")
        return self.payload_offset + address - self.address


def find_host_load(gate: GateReport, address: int, size: int) -> HostLoad:
    """Require exactly one complete LOAD, with no overlapping LOAD/FILL range."""
    if size <= 0 or not 0 <= address < address + size <= 0x100000000:
        raise ValueError("Invalid resident virtual range")
    hosts = [section for section in gate["sections"] if section["name"] == "host"]
    if len(hosts) != 1 or not hosts[0]["flags"] & 1:
        raise ValueError("A unique host command section is required")
    host = hosts[0]
    overlaps: list[HostLoad] = []
    for index, command in enumerate(gate["commands"]):
        if command["section"] != "host" or command["opcode"] not in ("LOAD", "FILL"):
            continue
        start, extent = (int(value, 16) for value in command["args"][:2])
        if not extent or not 0 <= start < start + extent <= 0x100000000:
            raise ValueError("Invalid host LOAD/FILL virtual range")
        if address >= start + extent or start >= address + size:
            continue
        if command["opcode"] != "LOAD" or not start <= address < address + size <= start + extent:
            raise ValueError("Resident range has a partial or FILL overlay")
        offset = command["file_offset"] - host["file_offset"]
        record = HostLoad(index, offset, offset + 16, start, extent)
        if offset < 0 or offset % 16 or record.payload_offset + record.padded_bytes > host["bytes"]:
            raise ValueError("Host LOAD payload lies outside its declared section")
        overlaps.append(record)
    if len(overlaps) != 1:
        raise ValueError("Resident range requires one unambiguous host LOAD")
    return overlaps[0]
