"""Bounded AXMSTRE2 logical trees. Parsing/building/verifying never authorizes mutation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import struct
import zlib
from collections.abc import Callable, Generator, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from migration.msc_format import open_regular, sync_directory
from tools.json_data import int_value, object_value, str_value

MAGIC = b"AXMSTRE2"
VERSION = 2
HEADER_BYTES = 192
RECORD = struct.Struct("<IIHHHHII32sQ")
SLOT = struct.Struct("<HHIHHI")
MAX_RECORDS = 262144
MAX_DEPTH = 128
MAX_SIBLINGS = 1024
MAX_SCAN_STEPS = 16777216
MAX_PATH_UNITS = 4096
MAX_COMPONENT_UNITS = 255
MAX_TOTAL_BYTES = 0x7FFFFFFF
MAX_FILE_BYTES = 0xFFFFFFFF
MAX_SECTORS = (0x7FFFFFFF - 4096) // 512
MAX_CONTROL_BYTES = 65536
CHUNK_BYTES = 65536
ROOT_PARENT = 0xFFFFFFFF
DIRECTORY, FILE, CONTROL = 1, 2, 3
ROLES = {1: "request", 2: "authorization", 3: "result"}
ZERO_SHA = bytes(32)
FATFS_SOURCE_SHA256 = "86cd4710c0968f0335e631ad440f90f5d3e92aa10d9bac6981533a32fd8e87c2"

# The two compressed tables and fatfs_upper are a Python port of ff_wtoupper
# from the pinned FatFs R0.16 patch2 source above. License retained verbatim:
# Copyright (C) 2025, ChaN, all right reserved.
#
# FatFs module is an open source software. Redistribution and use of FatFs in
# source and binary forms, with or without modification, are permitted provided
# that the following condition is met:
#
# 1. Redistributions of source code must retain the above copyright notice,
#    this condition and the following disclaimer.
#
# This software is provided by the copyright holder and contributors "AS IS"
# and any warranties related to this software are DISCLAIMED.
# The copyright owner or contributors be NOT LIABLE for any damages caused
# by use of this software.
_UPPER_TABLES: tuple[tuple[int, ...], ...] = (
    (
        0x0061,
        0x031A,
        0x00E0,
        0x0317,
        0x00F8,
        0x0307,
        0x00FF,
        0x0001,
        0x0178,
        0x0100,
        0x0130,
        0x0132,
        0x0106,
        0x0139,
        0x0110,
        0x014A,
        0x012E,
        0x0179,
        0x0106,
        0x0180,
        0x004D,
        0x0243,
        0x0181,
        0x0182,
        0x0182,
        0x0184,
        0x0184,
        0x0186,
        0x0187,
        0x0187,
        0x0189,
        0x018A,
        0x018B,
        0x018B,
        0x018D,
        0x018E,
        0x018F,
        0x0190,
        0x0191,
        0x0191,
        0x0193,
        0x0194,
        0x01F6,
        0x0196,
        0x0197,
        0x0198,
        0x0198,
        0x023D,
        0x019B,
        0x019C,
        0x019D,
        0x0220,
        0x019F,
        0x01A0,
        0x01A0,
        0x01A2,
        0x01A2,
        0x01A4,
        0x01A4,
        0x01A6,
        0x01A7,
        0x01A7,
        0x01A9,
        0x01AA,
        0x01AB,
        0x01AC,
        0x01AC,
        0x01AE,
        0x01AF,
        0x01AF,
        0x01B1,
        0x01B2,
        0x01B3,
        0x01B3,
        0x01B5,
        0x01B5,
        0x01B7,
        0x01B8,
        0x01B8,
        0x01BA,
        0x01BB,
        0x01BC,
        0x01BC,
        0x01BE,
        0x01F7,
        0x01C0,
        0x01C1,
        0x01C2,
        0x01C3,
        0x01C4,
        0x01C5,
        0x01C4,
        0x01C7,
        0x01C8,
        0x01C7,
        0x01CA,
        0x01CB,
        0x01CA,
        0x01CD,
        0x0110,
        0x01DD,
        0x0001,
        0x018E,
        0x01DE,
        0x0112,
        0x01F3,
        0x0003,
        0x01F1,
        0x01F4,
        0x01F4,
        0x01F8,
        0x0128,
        0x0222,
        0x0112,
        0x023A,
        0x0009,
        0x2C65,
        0x023B,
        0x023B,
        0x023D,
        0x2C66,
        0x023F,
        0x0240,
        0x0241,
        0x0241,
        0x0246,
        0x010A,
        0x0253,
        0x0040,
        0x0181,
        0x0186,
        0x0255,
        0x0189,
        0x018A,
        0x0258,
        0x018F,
        0x025A,
        0x0190,
        0x025C,
        0x025D,
        0x025E,
        0x025F,
        0x0193,
        0x0261,
        0x0262,
        0x0194,
        0x0264,
        0x0265,
        0x0266,
        0x0267,
        0x0197,
        0x0196,
        0x026A,
        0x2C62,
        0x026C,
        0x026D,
        0x026E,
        0x019C,
        0x0270,
        0x0271,
        0x019D,
        0x0273,
        0x0274,
        0x019F,
        0x0276,
        0x0277,
        0x0278,
        0x0279,
        0x027A,
        0x027B,
        0x027C,
        0x2C64,
        0x027E,
        0x027F,
        0x01A6,
        0x0281,
        0x0282,
        0x01A9,
        0x0284,
        0x0285,
        0x0286,
        0x0287,
        0x01AE,
        0x0244,
        0x01B1,
        0x01B2,
        0x0245,
        0x028D,
        0x028E,
        0x028F,
        0x0290,
        0x0291,
        0x01B7,
        0x037B,
        0x0003,
        0x03FD,
        0x03FE,
        0x03FF,
        0x03AC,
        0x0004,
        0x0386,
        0x0388,
        0x0389,
        0x038A,
        0x03B1,
        0x0311,
        0x03C2,
        0x0002,
        0x03A3,
        0x03A3,
        0x03C4,
        0x0308,
        0x03CC,
        0x0003,
        0x038C,
        0x038E,
        0x038F,
        0x03D8,
        0x0118,
        0x03F2,
        0x000A,
        0x03F9,
        0x03F3,
        0x03F4,
        0x03F5,
        0x03F6,
        0x03F7,
        0x03F7,
        0x03F9,
        0x03FA,
        0x03FA,
        0x0430,
        0x0320,
        0x0450,
        0x0710,
        0x0460,
        0x0122,
        0x048A,
        0x0136,
        0x04C1,
        0x010E,
        0x04CF,
        0x0001,
        0x04C0,
        0x04D0,
        0x0144,
        0x0561,
        0x0426,
        0x0000,
    ),
    (
        0x1D7D,
        0x0001,
        0x2C63,
        0x1E00,
        0x0196,
        0x1EA0,
        0x015A,
        0x1F00,
        0x0608,
        0x1F10,
        0x0606,
        0x1F20,
        0x0608,
        0x1F30,
        0x0608,
        0x1F40,
        0x0606,
        0x1F51,
        0x0007,
        0x1F59,
        0x1F52,
        0x1F5B,
        0x1F54,
        0x1F5D,
        0x1F56,
        0x1F5F,
        0x1F60,
        0x0608,
        0x1F70,
        0x000E,
        0x1FBA,
        0x1FBB,
        0x1FC8,
        0x1FC9,
        0x1FCA,
        0x1FCB,
        0x1FDA,
        0x1FDB,
        0x1FF8,
        0x1FF9,
        0x1FEA,
        0x1FEB,
        0x1FFA,
        0x1FFB,
        0x1F80,
        0x0608,
        0x1F90,
        0x0608,
        0x1FA0,
        0x0608,
        0x1FB0,
        0x0004,
        0x1FB8,
        0x1FB9,
        0x1FB2,
        0x1FBC,
        0x1FCC,
        0x0001,
        0x1FC3,
        0x1FD0,
        0x0602,
        0x1FE0,
        0x0602,
        0x1FE5,
        0x0001,
        0x1FEC,
        0x1FF3,
        0x0001,
        0x1FFC,
        0x214E,
        0x0001,
        0x2132,
        0x2170,
        0x0210,
        0x2184,
        0x0001,
        0x2183,
        0x24D0,
        0x051A,
        0x2C30,
        0x042F,
        0x2C60,
        0x0102,
        0x2C67,
        0x0106,
        0x2C75,
        0x0102,
        0x2C80,
        0x0164,
        0x2D00,
        0x0826,
        0xFF41,
        0x031A,
        0x0000,
    ),
)


def fatfs_upper(unit: int) -> int:
    """The frozen FatFs BMP conversion, not Python's evolving Unicode casing."""
    if not 0 <= unit <= 0xFFFF:
        raise ValueError("Expected one unsigned UTF-16 code unit")
    table = _UPPER_TABLES[int(unit >= 0x1000)]
    cursor = 0
    while True:
        base = table[cursor]
        cursor += 1
        if not base or unit < base:
            return unit
        code = table[cursor]
        cursor += 1
        count, command = code & 255, code >> 8
        if unit < base + count:
            if command == 0:
                return table[cursor + unit - base]
            if command == 1:
                return unit - ((unit - base) & 1)
            return unit + {2: -16, 3: -32, 4: -48, 5: -26, 6: 8, 7: -80, 8: -0x1C60}[command]
        if command == 0:
            cursor += count


def path_bytes(path: str, *, root: bool = False) -> bytes:
    if path == "" and root:
        return b""
    parts = path.split("/")
    if not parts or len(parts) > MAX_DEPTH:
        raise ValueError("Tree path exceeds the depth limit")
    for part in parts:
        if (
            not part
            or part in (".", "..")
            or part.endswith((" ", "."))
            or any(ord(c) < 32 or c in '\\:*?"<>|\ufffe\uffff' for c in part)
        ):
            raise ValueError("Unsafe or noncanonical FAT name")
        if len(part.encode("utf-16le")) > 2 * MAX_COMPONENT_UNITS:
            raise ValueError("FAT component exceeds 255 UTF-16 units")
    encoded = path.encode("utf-16le")
    if len(encoded) > 2 * MAX_PATH_UNITS:
        raise ValueError("Tree path exceeds the UTF-16 limit")
    return encoded


def units(encoded: bytes) -> tuple[int, ...]:
    return struct.unpack(f"<{len(encoded) // 2}H", encoded)


def name_key(name: str) -> tuple[int, ...]:
    return units(path_bytes(name))


def folded_name(name: str) -> bytes:
    converted = tuple(fatfs_upper(unit) for unit in name_key(name))
    return struct.pack(f"<{len(converted)}H", *converted)


@dataclass(frozen=True)
class Context:
    sequence: int
    nonce: bytes
    sectors: int
    native_sha256: bytes

    def validate(self) -> None:
        if (
            type(self.sequence) is not int
            or not 1 <= self.sequence <= 0xFFFFFFFF
            or type(self.sectors) is not int
            or not 1 <= self.sectors <= MAX_SECTORS
            or len(self.nonce) != 16
            or not any(self.nonce)
            or len(self.native_sha256) != 32
            or not any(self.native_sha256)
        ):
            raise ValueError("Invalid tree context; it is provenance, not device authentication")

    @property
    def control_directory(self) -> str:
        self.validate()
        return f"System/Maintenance/{self.sequence:08x}-{self.nonce.hex()}/control"


@dataclass(frozen=True)
class ControlSlot:
    role: int
    bank: int
    size: int

    def validate(self) -> None:
        if (
            type(self.role) is not int
            or self.role not in ROLES
            or type(self.bank) is not int
            or self.bank not in (0, 1)
            or type(self.size) is not int
            or not 512 <= self.size <= MAX_CONTROL_BYTES
            or self.size % 512
        ):
            raise ValueError("Invalid predeclared fixed control slot")

    def path(self, context: Context) -> str:
        self.validate()
        return f"{context.control_directory}/{ROLES[self.role]}{self.bank}.axc"


def canonical_slots(slots: Sequence[ControlSlot]) -> tuple[ControlSlot, ...]:
    if len(slots) > 6:
        raise ValueError("At most six exact control slots are supported")
    result = tuple(sorted(slots, key=lambda item: (item.role, item.bank)))
    keys = set()
    for slot in result:
        slot.validate()
        key = slot.role, slot.bank
        if key in keys:
            raise ValueError("Duplicate control role/bank")
        keys.add(key)
    return result


def slot_bytes(context: Context, slots: Sequence[ControlSlot]) -> bytes:
    result = bytearray()
    for slot in canonical_slots(slots):
        encoded = path_bytes(slot.path(context))
        result += SLOT.pack(slot.role, slot.bank, slot.size, len(encoded), 0, 0) + encoded
    return bytes(result)


@dataclass(frozen=True)
class Entry:
    ordinal: int
    parent: int
    kind: int
    depth: int
    path: str
    size: int
    children: int
    sha256: bytes
    subtree_end: int = 0

    def semantic(self) -> tuple[object, ...]:
        return (
            self.ordinal,
            self.parent,
            self.kind,
            self.depth,
            self.path,
            self.size,
            self.children,
            self.sha256,
        )

    def encode(self) -> bytes:
        encoded = path_bytes(self.path, root=self.ordinal == 0)
        return (
            RECORD.pack(
                self.ordinal,
                self.parent,
                self.kind,
                self.depth,
                len(encoded),
                0,
                self.size,
                self.children,
                self.sha256,
                self.subtree_end,
            )
            + encoded
        )


@dataclass(frozen=True)
class Summary:
    context: Context
    slots: tuple[ControlSlot, ...]
    records: int
    directories: int
    files: int
    controls: int
    file_bytes: int
    total_bytes: int
    body_sha256: bytes
    slot_sha256: bytes
    scan_steps: int

    def report(self) -> dict[str, object]:
        return {
            "schema": "aspex.semantic-tree.v2",
            "conversion_authorized": False,
            "device_identity_authenticated": False,
            "guarantee_level": "logical-tree",
            "sequence": self.context.sequence,
            "nonce_hex": self.context.nonce.hex(),
            "sectors": self.context.sectors,
            "native_sha256": self.context.native_sha256.hex(),
            "records": self.records,
            "directories": self.directories,
            "files": self.files,
            "controls": self.controls,
            "file_bytes": self.file_bytes,
            "total_bytes": self.total_bytes,
            "body_sha256": self.body_sha256.hex(),
            "semantic_sha256": hashlib.sha256(_header(self)).hexdigest(),
            "slot_sha256": self.slot_sha256.hex(),
            "scan_steps": self.scan_steps,
        }


@dataclass
class _Budget:
    steps: int = 0

    def directory(self, count: int) -> None:
        if not 0 <= count <= MAX_SIBLINGS:
            raise ValueError("Directory exceeds the maintenance sibling limit")
        self.steps += 2 * count * (count + 1)
        if self.steps > MAX_SCAN_STEPS:
            raise ValueError("Tree exceeds the bounded sibling scan budget")


@dataclass
class _Parent:
    entry: Entry
    observed: int = 0
    previous: tuple[int, ...] | None = None
    folded: set[bytes] = field(default_factory=set)


def _read(stream: BinaryIO, count: int) -> bytes:
    data = bytearray()
    while len(data) < count:
        chunk = stream.read(count - len(data))
        if not chunk or len(chunk) > count - len(data):
            raise ValueError("Truncated semantic tree or invalid stream read")
        data += chunk
    return bytes(data)


def _header(summary: Summary) -> bytes:
    result = bytearray(HEADER_BYTES)
    result[:8] = MAGIC
    struct.pack_into(
        "<12I2Q",
        result,
        8,
        VERSION,
        HEADER_BYTES,
        RECORD.size,
        SLOT.size,
        0,
        summary.context.sequence,
        summary.context.sectors,
        summary.records,
        summary.directories,
        summary.files,
        summary.controls,
        0,
        summary.file_bytes,
        summary.total_bytes,
    )
    result[72:88] = summary.context.nonce
    result[88:120] = summary.context.native_sha256
    result[120:152] = summary.slot_sha256
    result[152:184] = summary.body_sha256
    struct.pack_into("<I", result, 188, zlib.crc32(result[:188]))
    return bytes(result)


def scan_manifest(
    stream: BinaryIO,
    *,
    expected_context: Context | None = None,
    expected_slots: Sequence[ControlSlot] | None = None,
    visit: Callable[[Entry], None] | None = None,
) -> Summary:
    """Strict streaming parser. A visitor must be read-only; no prefix is approval."""
    header = _read(stream, HEADER_BYTES)
    words = struct.unpack_from("<12I2Q", header, 8)
    if (
        header[:8] != MAGIC
        or words[:5] != (VERSION, HEADER_BYTES, RECORD.size, SLOT.size, 0)
        or words[11]
        or any(header[184:188])
        or zlib.crc32(header[:188]) != struct.unpack_from("<I", header, 188)[0]
    ):
        raise ValueError("Invalid semantic tree header")
    sequence, sectors, count, directories, files, controls = words[5:11]
    file_bytes, total_bytes = words[12:]
    context = Context(sequence, header[72:88], sectors, header[88:120])
    context.validate()
    if (
        not 1 <= count <= MAX_RECORDS
        or directories < 1
        or files > count
        or directories + files + controls != count
        or not 0 <= controls <= 6
        or file_bytes > sectors * 512
        or not HEADER_BYTES + RECORD.size <= total_bytes <= MAX_TOTAL_BYTES
    ):
        raise ValueError("Semantic tree counts or byte limits are invalid")
    if expected_context is not None and context != expected_context:
        raise ValueError("Tree context differs from the independently supplied context")
    body_hash = hashlib.sha256()
    table = bytearray()
    slots = []
    for _ in range(controls):
        prefix = _read(stream, SLOT.size)
        role, bank, size, name_bytes, flags, reserved = SLOT.unpack(prefix)
        if not 2 <= name_bytes <= MAX_PATH_UNITS * 2 or name_bytes % 2 or flags or reserved:
            raise ValueError("Invalid control descriptor")
        encoded = _read(stream, name_bytes)
        slot = ControlSlot(role, bank, size)
        if encoded != path_bytes(slot.path(context)):
            raise ValueError("Control path differs from its sequence/nonce/role/bank")
        slots.append(slot)
        table += prefix + encoded
    declared = canonical_slots(slots)
    if tuple(slots) != declared or bytes(table) != slot_bytes(context, declared):
        raise ValueError("Control table is not canonical")
    if expected_slots is not None and declared != canonical_slots(expected_slots):
        raise ValueError("Control table differs from the independently predeclared slots")
    if hashlib.sha256(table).digest() != header[120:152]:
        raise ValueError("Control table SHA-256 mismatch")
    body_hash.update(table)
    offset = HEADER_BYTES + len(table)
    parents: list[_Parent] = []
    slots_by_path = {slot.path(context): slot for slot in slots}
    observed_slots: set[str] = set()
    kinds = {DIRECTORY: 0, FILE: 0, CONTROL: 0}
    observed_bytes = 0
    budget = _Budget()
    for ordinal in range(count):
        while parents and offset == parents[-1].entry.subtree_end:
            completed = parents.pop()
            if completed.observed != completed.entry.children:
                raise ValueError("Directory child count does not close")
        if offset + RECORD.size > total_bytes:
            raise ValueError("Record extends beyond the declared stream")
        prefix = _read(stream, RECORD.size)
        index, parent, kind, depth, name_bytes, flags, size, children, sha, end = RECORD.unpack(
            prefix
        )
        if name_bytes % 2 or name_bytes > MAX_PATH_UNITS * 2 or flags:
            raise ValueError("Invalid tree record path/flags")
        encoded = _read(stream, name_bytes)
        path = encoded.decode("utf-16le")
        if path_bytes(path, root=ordinal == 0) != encoded:
            raise ValueError("Noncanonical tree path")
        record_end = offset + RECORD.size + name_bytes
        if index != ordinal or kind not in kinds or record_end > end or end > total_bytes:
            raise ValueError("Invalid record ordinal, kind or subtree boundary")
        if ordinal == 0:
            if (parent, kind, depth, path, end) != (ROOT_PARENT, DIRECTORY, 0, "", total_bytes):
                raise ValueError("Invalid explicit root record")
        else:
            if not parents:
                raise ValueError("Record is outside the root DFS subtree")
            current = parents[-1]
            base = current.entry
            leaf = path.rsplit("/", 1)[-1]
            expected_path = f"{base.path}/{leaf}" if base.path else leaf
            if (
                parent != base.ordinal
                or depth != base.depth + 1
                or path != expected_path
                or end > base.subtree_end
                or current.observed >= base.children
            ):
                raise ValueError("Invalid DFS parent, depth, path or child count")
            key = name_key(leaf)
            if current.previous is not None and key <= current.previous:
                raise ValueError("Siblings are not in strict unsigned UTF-16 order")
            folded = hashlib.sha256(folded_name(leaf)).digest()
            if folded in current.folded:
                raise ValueError("FatFs case-ambiguous sibling names")
            current.folded.add(folded)
            current.previous = key
            current.observed += 1
        if depth > MAX_DEPTH:
            raise ValueError("Tree exceeds the maximum depth")
        entry = Entry(index, parent, kind, depth, path, size, children, sha, end)
        if kind == DIRECTORY:
            if size or sha != ZERO_SHA:
                raise ValueError("A directory has file data")
            budget.directory(children)
            parents.append(_Parent(entry))
        elif children or end != record_end:
            raise ValueError("A leaf claims descendants")
        if kind == CONTROL:
            control_slot = slots_by_path.get(path)
            if (
                control_slot is None
                or path in observed_slots
                or size != control_slot.size
                or sha != ZERO_SHA
            ):
                raise ValueError("A control record does not match one exact predeclared leaf")
            observed_slots.add(path)
        elif path in slots_by_path:
            raise ValueError("A predeclared control slot is not a control leaf")
        if kind != DIRECTORY:
            observed_bytes += size
            if observed_bytes > sectors * 512:
                raise ValueError("Tree logical payload exceeds the volume capacity")
        kinds[kind] += 1
        body_hash.update(prefix + encoded)
        offset = record_end
        if visit is not None:
            visit(entry)
    while parents:
        completed = parents.pop()
        if completed.entry.subtree_end != offset or completed.observed != completed.entry.children:
            raise ValueError("Unclosed DFS subtree")
    if (
        offset != total_bytes
        or stream.read(1)
        or observed_bytes != file_bytes
        or (kinds[DIRECTORY], kinds[FILE], kinds[CONTROL]) != (directories, files, controls)
        or set(slots_by_path) != observed_slots
        or body_hash.digest() != header[152:184]
    ):
        raise ValueError("Semantic tree footer counts, length or SHA-256 differ")
    return Summary(
        context,
        declared,
        count,
        directories,
        files,
        controls,
        file_bytes,
        total_bytes,
        body_hash.digest(),
        header[120:152],
        budget.steps,
    )


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _info(path: Path, *, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Reparse points are not semantic tree objects")
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        raise ValueError("Tree contains a symlink, special file or wrong object type")
    if not directory and info.st_nlink != 1:
        raise ValueError("Hard-linked files are not FAT logical files")
    return info


@dataclass(frozen=True)
class _Child:
    name: str
    info: os.stat_result


def _scan_directory(path: Path) -> tuple[list[_Child], bytes]:
    before = _info(path, directory=True)
    children: list[_Child] = []
    folded = set()
    with os.scandir(path) as scan:
        for item in scan:
            if len(children) == MAX_SIBLINGS:
                raise ValueError("Directory exceeds the maintenance sibling limit")
            name_key(item.name)
            key = folded_name(item.name)
            if key in folded:
                raise ValueError("FatFs case-ambiguous sibling names")
            folded.add(key)
            info = item.stat(follow_symlinks=False)
            _info(path / item.name, directory=stat.S_ISDIR(info.st_mode))
            children.append(_Child(item.name, info))
    children.sort(key=lambda child: name_key(child.name))
    digest = hashlib.sha256(repr(_identity(before)).encode("ascii"))
    for child in children:
        encoded = path_bytes(child.name)
        digest.update(struct.pack("<I", len(encoded)) + encoded)
        digest.update(repr(_identity(child.info)).encode("ascii"))
    if _identity(_info(path, directory=True)) != _identity(before):
        raise ValueError("Directory changed while it was enumerated")
    return children, digest.digest()


def _hash_file(path: Path, expected: os.stat_result) -> bytes:
    digest = hashlib.sha256()
    size = 0
    if expected.st_size > MAX_FILE_BYTES:
        raise ValueError("File exceeds the FAT size limit")
    with open_regular(path) as stream:
        if _identity(os.fstat(stream.fileno())) != _identity(expected):
            raise ValueError("File changed after enumeration")
        while chunk := stream.read(CHUNK_BYTES):
            size += len(chunk)
            if size > expected.st_size:
                raise ValueError("File grew during verification")
            digest.update(chunk)
        if _identity(os.fstat(stream.fileno())) != _identity(expected):
            raise ValueError("File changed while it was hashed")
    if size != expected.st_size or _identity(_info(path)) != _identity(expected):
        raise ValueError("File identity or length changed during verification")
    return digest.digest()


@dataclass
class _Walk:
    entry: Entry
    fingerprint: bytes
    previous: tuple[int, ...] | None = None


def walk_tree(
    root: Path, context: Context, slots: Sequence[ControlSlot]
) -> Generator[Entry, None, None]:
    """Keep only a bounded directory scan and depth stack, never the entire tree."""
    context.validate()
    declared = {slot.path(context): slot for slot in canonical_slots(slots)}
    seen_slots = set()
    children, fingerprint = _scan_directory(root)
    budget = _Budget()
    budget.directory(len(children))
    first = Entry(0, ROOT_PARENT, DIRECTORY, 0, "", 0, len(children), ZERO_SHA)
    del children
    yield first
    stack = [_Walk(first, fingerprint)]
    count = 1
    file_bytes = 0
    while stack:
        frame = stack[-1]
        directory = root / frame.entry.path
        children, fingerprint = _scan_directory(directory)
        if fingerprint != frame.fingerprint:
            raise ValueError("Directory changed during its DFS traversal")
        child = next(
            (c for c in children if frame.previous is None or name_key(c.name) > frame.previous),
            None,
        )
        del children
        if child is None:
            stack.pop()
            continue
        frame.previous = name_key(child.name)
        relative = f"{frame.entry.path}/{child.name}" if frame.entry.path else child.name
        path_bytes(relative)
        if count >= MAX_RECORDS:
            raise ValueError("Tree exceeds its record limit")
        depth = frame.entry.depth + 1
        path = root / relative
        if stat.S_ISDIR(child.info.st_mode):
            children, fingerprint = _scan_directory(path)
            if _identity(_info(path, directory=True)) != _identity(child.info):
                raise ValueError("Child directory changed before descent")
            budget.directory(len(children))
            entry = Entry(
                count, frame.entry.ordinal, DIRECTORY, depth, relative, 0, len(children), ZERO_SHA
            )
            del children
            if relative in declared:
                raise ValueError("A predeclared control slot is a directory")
            stack.append(_Walk(entry, fingerprint))
        else:
            if child.info.st_size > context.sectors * 512 - file_bytes:
                raise ValueError("Tree logical payload exceeds its volume capacity")
            slot = declared.get(relative)
            if slot is not None:
                if child.info.st_size != slot.size:
                    raise ValueError("A control slot is missing its fixed allocation")
                # Contents are intentionally outside this hash, never outside a future
                # role-specific control parser. Open/fstat still checks leaf identity.
                with open_regular(path) as stream:
                    if _identity(os.fstat(stream.fileno())) != _identity(child.info):
                        raise ValueError("Control slot identity changed")
                digest, kind = ZERO_SHA, CONTROL
                seen_slots.add(relative)
            else:
                digest, kind = _hash_file(path, child.info), FILE
            file_bytes += child.info.st_size
            if file_bytes > context.sectors * 512:
                raise ValueError("Tree logical payload exceeds its volume capacity")
            entry = Entry(
                count, frame.entry.ordinal, kind, depth, relative, child.info.st_size, 0, digest
            )
        count += 1
        yield entry
    if seen_slots != set(declared):
        raise ValueError("A predeclared control slot does not exist")


def _write(stream: BinaryIO, data: bytes) -> None:
    if stream.write(data) != len(data):
        raise OSError("Short semantic tree write")


def _write_tree(
    root: Path, stream: BinaryIO, context: Context, slots: Sequence[ControlSlot]
) -> Summary:
    context.validate()
    declared = canonical_slots(slots)
    table = slot_bytes(context, declared)
    _write(stream, bytes(HEADER_BYTES) + table)
    opened: list[tuple[int, int]] = []
    counts = {DIRECTORY: 0, FILE: 0, CONTROL: 0}
    budget = _Budget()
    count = file_bytes = 0
    for entry in walk_tree(root, context, declared):
        current = stream.tell()
        while opened and opened[-1][0] >= entry.depth:
            _, record_at = opened.pop()
            stream.seek(record_at + 56)
            _write(stream, struct.pack("<Q", current))
        stream.seek(current)
        encoded = entry.encode()
        if current + len(encoded) > MAX_TOTAL_BYTES:
            raise ValueError("Semantic tree exceeds its stream limit")
        _write(stream, encoded)
        if entry.kind == DIRECTORY:
            opened.append((entry.depth, current))
            budget.directory(entry.children)
        else:
            end = stream.tell()
            stream.seek(current + 56)
            _write(stream, struct.pack("<Q", end))
            stream.seek(end)
            file_bytes += entry.size
        counts[entry.kind] += 1
        count += 1
    total = stream.tell()
    for _, record_at in opened:
        stream.seek(record_at + 56)
        _write(stream, struct.pack("<Q", total))
    stream.seek(HEADER_BYTES)
    digest = hashlib.sha256()
    while chunk := stream.read(CHUNK_BYTES):
        digest.update(chunk)
    summary = Summary(
        context,
        declared,
        count,
        counts[DIRECTORY],
        counts[FILE],
        counts[CONTROL],
        file_bytes,
        total,
        digest.digest(),
        hashlib.sha256(table).digest(),
        budget.steps,
    )
    stream.seek(0)
    _write(stream, _header(summary))
    return summary


def _separate(root: Path, output: Path) -> Path:
    # Resolve once only after rejecting a symlink/reparse root itself. Traversal
    # validates every child. The source must be quiescent; this is not a hostile-OS
    # sandbox or a substitute for the device's post-eject independent rehash.
    _info(root, directory=True)
    source = root.resolve(strict=True)
    destination = output.parent.resolve(strict=True) / output.name
    if destination.is_relative_to(source):
        raise ValueError("The tree manifest cannot be written inside its source tree")
    return source


def verify_tree(
    root: Path, manifest: Path, context: Context, slots: Sequence[ControlSlot]
) -> Summary:
    """Validate the wire fully, then compare two complete independent live scans."""
    source = _separate(root, manifest)
    before = _info(manifest)
    with open_regular(manifest) as stream:
        expected = scan_manifest(stream, expected_context=context, expected_slots=slots)
    for _ in range(2):
        actual = walk_tree(source, context, slots)

        def compare(entry: Entry, traversal: Iterator[Entry] = actual) -> None:
            observed = next(traversal, None)
            if observed is None or observed.semantic() != entry.semantic():
                raise ValueError(f"Live FAT tree differs at ordinal {entry.ordinal}")

        try:
            with open_regular(manifest) as stream:
                checked = scan_manifest(
                    stream, expected_context=context, expected_slots=slots, visit=compare
                )
            if next(actual, None) is not None or checked != expected:
                raise ValueError("Live FAT tree or manifest changed between passes")
        finally:
            actual.close()
        if _identity(_info(manifest)) != _identity(before):
            raise ValueError("Manifest changed during verification")
    return expected


def build_tree(
    root: Path, output: Path, context: Context, slots: Sequence[ControlSlot] = ()
) -> Summary:
    """Create an external manifest exclusively; retain a partial file on any failure."""
    source = _separate(root, output)
    with output.open("x+b") as stream:
        expected = _write_tree(source, stream, context, slots)
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(output.parent)
    actual = verify_tree(source, output, context, slots)
    if actual != expected:
        raise ValueError("Written tree failed its independent reopened verification")
    return actual


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate declaration field")
        result[key] = value
    return result


def load_declaration(path: Path) -> tuple[Context, tuple[ControlSlot, ...]]:
    with open_regular(path) as stream:
        data = stream.read(8193)
    if len(data) > 8192:
        raise ValueError("Declaration exceeds its bounded size")
    value = object_value(json.loads(data, object_pairs_hook=_unique_object))
    if set(value) != {"sequence", "nonce_hex", "sectors", "native_sha256", "slots"}:
        raise ValueError("Unknown or missing declaration field")
    context = Context(
        int_value(value["sequence"]),
        bytes.fromhex(str_value(value["nonce_hex"])),
        int_value(value["sectors"]),
        bytes.fromhex(str_value(value["native_sha256"])),
    )
    context.validate()
    rows = value["slots"]
    if not isinstance(rows, list) or len(rows) > 6:
        raise ValueError("Invalid declaration slots")
    slots = []
    for item in rows:
        row = object_value(item)
        if set(row) != {"role", "bank", "size"}:
            raise ValueError("Control paths cannot be supplied or extended by the host")
        slots.append(
            ControlSlot(int_value(row["role"]), int_value(row["bank"]), int_value(row["size"]))
        )
    return context, canonical_slots(slots)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "verify", "inspect"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--mount", type=Path)
    parser.add_argument("--declaration", type=Path)
    args = parser.parse_args()
    if args.command == "inspect":
        with open_regular(args.manifest) as stream:
            result = scan_manifest(stream)
    else:
        if args.mount is None or args.declaration is None:
            parser.error("build/verify require --mount and the independently predeclared context")
        context, slots = load_declaration(args.declaration)
        if args.command == "build":
            source = _separate(args.mount, args.manifest)
            if source.stat().st_dev == args.manifest.parent.resolve(strict=True).stat().st_dev:
                raise ValueError("Choose a manifest output filesystem distinct from the MSC mount")
        function = build_tree if args.command == "build" else verify_tree
        result = function(args.mount, args.manifest, context, slots)
    print(json.dumps(result.report(), ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
