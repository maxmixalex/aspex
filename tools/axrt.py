#!/usr/bin/env python3
"""Pack and verify independently built Aspex Runtime modules (AXRT v1)."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import zlib
from pathlib import Path
from typing import TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.arm_image import read_arm_image

HEADER = struct.Struct("<16I")
MAGIC = 0x54525841


class RuntimeMetadata(TypedDict):
    format: int
    firmware_revision: int
    module_version: int
    image_bytes: int
    bss_bytes: int
    entry_offset: int
    reloc_count: int
    file_bytes: int
    crc32: int
    sha256: str


def parse(data: bytes | bytearray) -> RuntimeMetadata:
    if len(data) < HEADER.size:
        raise ValueError("truncated AXRT header")
    (
        magic,
        fmt,
        header,
        revision,
        version,
        image,
        bss,
        entry,
        count,
        size,
        crc,
        flags,
        *reserved,
    ) = HEADER.unpack_from(data)
    if (magic, fmt, header) != (MAGIC, 1, 64) or flags or any(reserved):
        raise ValueError("unsupported AXRT header")
    if revision != 19148 or not version or size != len(data) or size != 64 + image + 4 * count:
        raise ValueError("AXRT identity or extent")
    if image < 4 or image % 4 or bss % 4 or image + bss > 0xFFFFFFF0:
        raise ValueError("AXRT image extent")
    if entry % 4 or entry + 4 > image:
        raise ValueError("AXRT ARM entry")
    if zlib.crc32(data[:40] + bytes(4) + data[44:]) != crc:
        raise ValueError("AXRT CRC mismatch")
    relocations = struct.unpack_from(f"<{count}I", data, 64 + image)
    previous = -1
    for site in relocations:
        if site <= previous or site % 4 or site + 4 > image:
            raise ValueError("AXRT relocation site")
        target = struct.unpack_from("<I", data, 64 + site)[0]
        if (target & ~1) >= image + bss:
            raise ValueError("AXRT relocation target")
        previous = site
    return {
        "format": fmt,
        "firmware_revision": revision,
        "module_version": version,
        "image_bytes": image,
        "bss_bytes": bss,
        "entry_offset": entry,
        "reloc_count": count,
        "file_bytes": size,
        "crc32": crc,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def pack(elf: Path, output: Path, version: int, *, instruction_set: str = "arm") -> RuntimeMetadata:
    obj = read_arm_image(elf, entry_symbol="ax_runtime_dispatch", instruction_set=instruction_set)
    payload, relocations = obj["payload"], obj["relocations"]
    size = 64 + len(payload) + len(relocations) * 4
    words = [
        MAGIC,
        1,
        64,
        19148,
        version,
        len(payload),
        obj["bss"],
        obj["entry"],
        len(relocations),
        size,
        0,
        0,
        0,
        0,
        0,
        0,
    ]
    data = bytearray(
        HEADER.pack(*words) + payload + struct.pack(f"<{len(relocations)}I", *relocations)
    )
    struct.pack_into("<I", data, 40, zlib.crc32(data))
    report = parse(data)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pack")
    p.add_argument("elf", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--version", type=lambda x: int(x, 0), default=0x20000)
    p = sub.add_parser("inspect")
    p.add_argument("file", type=Path)
    args = parser.parse_args()
    result = (
        pack(args.elf, args.output, args.version)
        if args.command == "pack"
        else parse(args.file.read_bytes())
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
