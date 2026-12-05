#!/usr/bin/env python3
"""Pack and validate independent Aspex ARM applications (AXF v1 and v2)."""

from __future__ import annotations
import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

MAGIC = b"AXF5APP\0"
FORMAT = 2
HEADER_BYTES = 128
ARCH = 0x00050926
ABI = CORE = 0x00010004
PLATFORM = 0x36435841
CAPS = 8191
# This is the signed byte-count representation exposed by the stock OS and
# command transport, not a RAM/storage quota. The OS allocator decides fit.
MAX_FILE = 0x7FFFFFFF
FIELDS = (
    "architecture",
    "abi",
    "platform",
    "min_core",
    "app_id",
    "app_version",
    "capabilities",
    "image_bytes",
    "text_bytes",
    "rodata_bytes",
    "data_bytes",
    "bss_bytes",
    "entry_offset",
    "reloc_count",
    "stack_bytes",
    "heap_bytes",
    "memory_bytes",
    "lifecycle",
    "crc32",
)
HEADER = struct.Struct("<8sHH19I32s8s")
WORD = struct.Struct("<I")
TLV = struct.Struct("<HHI")
assert HEADER.size == HEADER_BYTES


class FormatError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise FormatError(message)


def align8(n):
    return (n + 7) & ~7


def checksum(blob):
    return zlib.crc32(blob[:84] + b"\0" * 4 + blob[88:]) & 0xFFFFFFFF


def decode_metadata(raw):
    result = {}
    offset = 0
    while offset < len(raw):
        require(offset + TLV.size <= len(raw), "truncated metadata TLV")
        kind, flags, size = TLV.unpack_from(raw, offset)
        offset += TLV.size
        end = offset + size
        padded = (end + 3) & ~3
        require(padded <= len(raw), "metadata TLV length")
        value = raw[offset:end]
        require(not any(raw[end:padded]), "metadata padding")
        require(flags == 0, "unsupported mandatory metadata flags")
        if kind in (1, 2, 3):
            require(kind not in result, "duplicate metadata field")
            if kind in (1, 2):
                text = value.decode("utf-8")
                require("\0" not in text and (kind != 1 or bool(text)), "metadata text")
                result[kind] = text
            else:
                require(size >= 8, "icon header")
                w, h, fmt = struct.unpack_from("<HHI", value)
                require(
                    w > 0 and h > 0 and fmt == 1 and size == 8 + ((w + 7) // 8) * h,
                    "mono1 icon layout",
                )
                result[kind] = dict(width=w, height=h, format=fmt, data_hex=value[8:].hex())
        offset = padded
    return result


def encode_metadata(manifest):
    chunks = []

    def put(kind, value):
        chunks.append(TLV.pack(kind, 0, len(value)) + value + b"\0" * (-len(value) % 4))

    put(1, manifest.get("display_name", manifest["name"]).encode("utf-8"))
    if "description" in manifest:
        put(2, manifest["description"].encode("utf-8"))
    if "icon" in manifest:
        icon = manifest["icon"]
        put(
            3,
            struct.pack("<HHI", icon["width"], icon["height"], icon.get("format", 1))
            + bytes.fromhex(icon["data_hex"]),
        )
    encoded = b"".join(chunks)
    decode_metadata(encoded)
    return encoded


@dataclass(frozen=True)
class Application:
    metadata: dict
    payload: bytes
    relocations: tuple[int, ...]
    sha256: str

    def inspect(self):
        return {**self.metadata, "relocations": self.relocations, "sha256": self.sha256}


def parse(blob: bytes, *, supported_abi=ABI, core_version=CORE, supported_caps=CAPS) -> Application:
    require(isinstance(blob, (bytes, bytearray, memoryview)), "bytes required")
    require(HEADER_BYTES <= len(blob) <= MAX_FILE, "file byte-count representation")
    blob = bytes(blob)
    values = HEADER.unpack_from(blob)
    magic, version, header_bytes = values[:3]
    h = dict(zip(FIELDS, values[3:22]))
    raw_name, extension = values[22:]
    require(
        magic == MAGIC and version in (1, 2) and header_bytes == HEADER_BYTES, "magic/format/header"
    )
    metadata_bytes, entry_kind = struct.unpack("<II", extension)
    require(version != 1 or (metadata_bytes == entry_kind == 0), "v1 reserved")
    require(entry_kind in (0, 1) and metadata_bytes % 4 == 0, "metadata/entry kind")
    require(h["architecture"] == ARCH, "architecture")
    require(
        h["abi"] >> 16 == supported_abi >> 16 and (h["abi"] & 0xFFFF) <= (supported_abi & 0xFFFF),
        "ABI",
    )
    require(h["platform"] == PLATFORM, "platform")
    require(
        h["min_core"] >> 16 == core_version >> 16 and h["min_core"] <= core_version, "minimum Core"
    )
    require(version != 2 or h["min_core"] >= 0x10004, "v2 minimum Core")
    require(
        0 < h["app_id"] <= 0x7FFFFFFF and 0 < h["app_version"] <= 0x7FFFFFFF,
        "application identity/version",
    )
    require(not h["capabilities"] & ~supported_caps, "capabilities")
    require(h["lifecycle"] == 1, "lifecycle")
    require(b"\0" in raw_name, "name termination")
    name, padding = raw_name.split(b"\0", 1)
    require(
        1 <= len(name) <= 31 and all(32 <= b <= 126 for b in name) and not any(padding),
        "internal name",
    )
    require(h["text_bytes"] >= 4, "text size")
    require(
        all(
            h[n] % 4 == 0
            for n in ("image_bytes", "text_bytes", "rodata_bytes", "data_bytes", "bss_bytes")
        ),
        "section alignment",
    )
    require(
        h["image_bytes"] == h["text_bytes"] + h["rodata_bytes"] + h["data_bytes"],
        "section/image sum",
    )
    require(
        h["entry_offset"] % 4 == 0 and h["entry_offset"] + 4 <= h["text_bytes"], "entry code range"
    )
    require(h["stack_bytes"] >= 8 and h["stack_bytes"] % 8 == 0, "AAPCS stack requirement")
    require(h["heap_bytes"] == 0, "workspace field must be zero; use API mem_alloc")
    needed = align8(h["image_bytes"] + h["bss_bytes"]) + h["stack_bytes"]
    require(
        h["memory_bytes"] == needed and needed <= 0xFFFFFFFF - 31,
        "allocation byte-count representation",
    )
    require(h["reloc_count"] <= h["image_bytes"] // 4, "relocation count")
    image_start = HEADER_BYTES + metadata_bytes
    end_image = image_start + h["image_bytes"]
    require(len(blob) == end_image + 4 * h["reloc_count"], "exact file length")
    require(h["crc32"] == checksum(blob), "CRC32")
    meta = decode_metadata(blob[HEADER_BYTES:image_start])
    require(version != 2 or 1 in meta, "v2 display name required")
    relocs = tuple(WORD.unpack_from(blob, end_image + 4 * i)[0] for i in range(h["reloc_count"]))
    require(tuple(sorted(set(relocs))) == relocs, "relocation ordering/duplicates")
    for off in relocs:
        require(off % 4 == 0 and off + 4 <= h["image_bytes"], "relocation site")
        target = WORD.unpack_from(blob, image_start + off)[0]
        require(target < h["image_bytes"] + h["bss_bytes"], "relocation target")
    h.update(
        name=name.decode("ascii"),
        display_name=meta.get(1, name.decode("ascii")),
        description=meta.get(2, ""),
        icon=meta.get(3),
        entry_kind=entry_kind,
        metadata_bytes=metadata_bytes,
        file_bytes=len(blob),
        format_version=version,
        header_bytes=header_bytes,
    )
    return Application(h, blob[image_start:end_image], relocs, hashlib.sha256(blob).hexdigest())


def pack_elf(source: Path, destination: Path, manifest: dict) -> dict:
    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from tools.arm_image import read_arm_image

    image = read_arm_image(source)
    payload, entry, relocs = image["payload"], image["entry"], image["relocations"]
    name = manifest["name"].encode("ascii")
    require(1 <= len(name) <= 31 and all(32 <= c <= 126 for c in name), "manifest name")
    version = manifest.get("format_version", FORMAT)
    metadata = encode_metadata(manifest) if version == 2 else b""
    kind = manifest.get("entry_kind", 0)
    if isinstance(kind, str):
        kind = {"legacy": 0, "gui": 1}[kind]
    require(version != 1 or kind == 0, "v1 entry kind")
    h = dict(
        architecture=ARCH,
        abi=manifest.get("abi", ABI),
        platform=PLATFORM,
        min_core=manifest.get("min_core", CORE if version == 2 else 0x10003),
        app_id=manifest["app_id"],
        app_version=manifest["app_version"],
        capabilities=manifest["capabilities"],
        image_bytes=len(payload),
        text_bytes=image["text"],
        rodata_bytes=image["rodata"],
        data_bytes=image["data"],
        bss_bytes=image["bss"],
        entry_offset=entry,
        reloc_count=len(relocs),
        stack_bytes=manifest["stack_bytes"],
        heap_bytes=manifest.get("heap_bytes", 0),
        memory_bytes=align8(len(payload) + image["bss"])
        + manifest["stack_bytes"]
        + manifest.get("heap_bytes", 0),
        lifecycle=1,
        crc32=0,
    )
    blob = bytearray(
        HEADER.pack(
            MAGIC,
            version,
            HEADER_BYTES,
            *(h[n] for n in FIELDS),
            name.ljust(32, b"\0"),
            struct.pack("<II", len(metadata), kind),
        )
        + metadata
        + payload
        + b"".join(WORD.pack(off) for off in relocs)
    )
    WORD.pack_into(blob, 84, checksum(blob))
    app = parse(blob)
    destination.write_bytes(blob)
    return {
        **app.inspect(),
        "elf_bytes": image["elf_bytes"],
        "elf_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "elf_relocations_by_type": image["relocation_kinds"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    check = subs.add_parser("verify")
    check.add_argument("file", type=Path)
    pack = subs.add_parser("pack")
    pack.add_argument("elf", type=Path)
    pack.add_argument("destination", type=Path)
    pack.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        result = (
            parse(args.file.read_bytes()).inspect()
            if args.command == "verify"
            else pack_elf(args.elf, args.destination, json.loads(args.manifest.read_text()))
        )
    except (ValueError, KeyError, UnicodeError, struct.error) as error:
        parser.exit(2, f"AXF reject: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
