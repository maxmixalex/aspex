"""Exact files read through the original filesystem for a migration inventory.

This is a recovery archive input, not an application or USB distribution format.
The model observer emits it only after a successful directory scan and exact
file reads. A caller must also retain the observer's success receipt: the byte
stream alone cannot prove that the calculator was quiescent or that a directory
was completely enumerated.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

MAGIC = b"AXMFILE1"
HEADER = struct.Struct("<8sII")
RECORD = struct.Struct("<IIII")


def file_name(name: str) -> str:
    """Accept an exact FAT filename without converting it into a host path."""
    if (
        not name
        or name in (".", "..")
        or name.endswith((" ", "."))
        or any(ord(c) < 32 or c in '/\\:*?"<>|' for c in name)
        or len(name.encode("utf-16le", "surrogatepass")) > 510
    ):
        raise ValueError("Invalid original filesystem filename")
    return name


@dataclass(frozen=True)
class FileRecord:
    name: str
    data: bytes
    attributes: int = 0x20

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    @property
    def name_utf16(self) -> bytes:
        """Retain every original code unit, including malformed legacy names."""
        return self.name.encode("utf-16le", "surrogatepass")


def validate_inventory(files: tuple[FileRecord, ...]) -> None:
    keys: set[str] = set()
    for item in files:
        file_name(item.name)
        key = item.name.casefold()
        if key in keys:
            raise ValueError("Duplicate or case-ambiguous original filename")
        keys.add(key)
        if not 0 <= item.attributes <= 0xFF or item.attributes & 0x18:
            raise ValueError("The inventory contains a directory or volume label")


def decode_snapshot(data: bytes) -> tuple[FileRecord, ...]:
    if len(data) < HEADER.size:
        raise ValueError("Truncated file inventory header")
    magic, count, total = HEADER.unpack_from(data)
    if magic != MAGIC or total != len(data) or count > (len(data) - HEADER.size) // RECORD.size:
        raise ValueError("File inventory identity or extent mismatch")
    files: list[FileRecord] = []
    at = HEADER.size
    for _ in range(count):
        if len(data) - at < RECORD.size:
            raise ValueError("Truncated file inventory record")
        name_bytes, size, attributes, reserved = RECORD.unpack_from(data, at)
        at += RECORD.size
        if (
            reserved
            or not name_bytes
            or name_bytes % 2
            or name_bytes > len(data) - at
            or size > len(data) - at - name_bytes
        ):
            raise ValueError("Invalid file inventory record extent")
        name = data[at : at + name_bytes].decode("utf-16le", "surrogatepass")
        at += name_bytes
        files.append(FileRecord(name, data[at : at + size], attributes))
        at += size
    if at != len(data):
        raise ValueError("Unexpected bytes after the file inventory")
    result = tuple(files)
    validate_inventory(result)
    return result


def encode_snapshot(files: tuple[FileRecord, ...]) -> bytes:
    validate_inventory(files)
    body = bytearray()
    for item in files:
        name = item.name_utf16
        body.extend(RECORD.pack(len(name), len(item.data), item.attributes, 0))
        body.extend(name)
        body.extend(item.data)
    return HEADER.pack(MAGIC, len(files), HEADER.size + len(body)) + body
