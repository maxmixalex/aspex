"""Canonical SRAM-only SB1.1 image; the zero-key policy is not a signature."""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from firmware.sb_gate import aes, crc_mpeg, inspect
from tools.json_data import int_value, load_object, str_value

START = 0x10000
END = 0x20000
STACK_BYTES = 8192
SECTION = int.from_bytes(b"ANR1", "big")


def command(opcode: int, address: int, length: int, value: int, flags: int = 0) -> bytes:
    result = bytearray(struct.pack("<BBHIII", 0, opcode, flags, address, length, value))
    result[0] = (0x5A + sum(result[1:])) & 255
    return bytes(result)


def encode(binary: bytes) -> bytes:
    """Only one bounded LOAD and one JUMP; no CALL/FILL/MODE commands."""
    if not binary or len(binary) & 3 or len(binary) > END - START - STACK_BYTES:
        raise ValueError("Reader binary is not a bounded, word-aligned SRAM image")
    payload = binary + bytes((-len(binary)) % 16)
    body = command(2, START, len(binary), crc_mpeg(payload)) + payload + command(4, START, 0, 0)
    blocks = len(body) // 16
    header = bytearray(96)
    header[20:26] = b"STMP\x01\x01"
    struct.pack_into("<IIIHHHHH", header, 28, blocks + 12, 9, SECTION, 1, 7, 6, 1, 1)
    header[64:66] = header[76:78] = b"\x00\x01"
    header[:20] = hashlib.sha1(header[20:]).digest()
    sections = struct.pack("<IIII", SECTION, 10, blocks, 1)
    key = hashlib.sha256(b"Aspex SRAM reader image key\0" + binary).digest()[:16]
    prefix = bytes(header) + sections
    dictionary = aes(prefix, bytes(16), bytes(16), True)[-16:] + aes(
        key, bytes(16), header[:16], True
    )
    tag = aes(command(1, SECTION, blocks, 1, 1), key, header[:16], True)
    image = prefix + dictionary + tag + aes(body, key, header[:16], True)
    return image + aes(hashlib.sha1(image).digest() + bytes(12), key, header[:16], True)


def validate(image: bytes, record: dict[str, object]) -> bytes:
    """Bind the exact manifest, canonical commands and payload bytes."""
    if record.get("schema") != "aspex.sram-reader-build.v1":
        raise ValueError("A reader build manifest is required")
    for field, expected in (("load_address", START), ("entry", START), ("sram_end", END)):
        if int_value(record[field], field) != expected:
            raise ValueError("Reader SRAM layout differs from the reviewed profile")
    bss_start = int_value(record["bss_start"])
    bss_end = int_value(record["bss_end"])
    stack_bottom = int_value(record["stack_bottom"])
    if not START < bss_start <= bss_end <= stack_bottom == END - STACK_BYTES:
        raise ValueError("Reader data/stack ranges overlap or escape SRAM")
    if record.get("image_sha256") != hashlib.sha256(image).hexdigest():
        raise ValueError("Reader SB hash differs from its build manifest")
    parsed: dict[str, object] = {}
    sections = inspect(image, parsed)
    if set(sections) != {"ANR1"}:
        raise ValueError("Only the reader boot section is accepted")
    body = sections["ANR1"]
    length = int_value(record["binary_bytes"])
    if length <= 0 or START + length > bss_start:
        raise ValueError("Reader LOAD exceeds its initialized image")
    binary = body[16 : 16 + length]
    if hashlib.sha256(binary).hexdigest() != record.get("binary_sha256"):
        raise ValueError("Reader LOAD payload differs from its build manifest")
    if image != encode(binary):
        raise ValueError("Only canonical reader SRAM LOAD and JUMP commands are permitted")
    return binary


def load_checked(manifest: Path) -> tuple[bytes, dict[str, object]]:
    record = load_object(manifest)
    name = str_value(record["image"])
    if Path(name).name != name or not name.endswith(".sb"):
        raise ValueError("Reader image must be an adjacent SB leaf")
    path = manifest.parent / name
    if path.is_symlink() or not path.is_file():
        raise ValueError("Reader image must be a regular file")
    data = path.read_bytes()
    validate(data, record)
    return data, record
