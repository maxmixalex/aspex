"""Bind Rev19148's truncated long names to exact captured FAT LFN/SFN records."""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

from migration.snapshot import decode_snapshot
from migration.uninstall import write_json_new
from tools.json_data import int_value, list_value, load_object, object_value, str_value


def lfn_name(directory: bytes, offset: int) -> bytes:
    """Decode the adjacent, checksum-bound FAT LFN chain, retaining embedded FFFF."""
    if offset < 32 or offset % 32 or offset + 32 > len(directory):
        raise ValueError("Missing or unaligned original short directory entry")
    short = directory[offset : offset + 32]
    checksum = 0
    for value in short[:11]:
        checksum = (((checksum & 1) << 7) + (checksum >> 1) + value) & 255
    units = bytearray()
    for ordinal in range(1, 21):
        at = offset - ordinal * 32
        if at < 0:
            raise ValueError("Capture the preceding original directory sector for this long name")
        entry = directory[at : at + 32]
        if (
            entry[0] & 0x1F != ordinal
            or entry[0] & 0xA0
            or entry[11:13] != b"\x0f\0"
            or entry[13] != checksum
            or entry[26:28] != b"\0\0"
        ):
            raise ValueError("Original LFN ordinal, attributes or short-name checksum differs")
        units.extend(entry[1:11] + entry[14:26] + entry[28:32])
        if entry[0] & 0x40:
            values = struct.unpack("<" + "H" * (len(units) // 2), units)
            end = values.index(0) if 0 in values else len(values)
            if not end or end > 255 or any(value != 0xFFFF for value in values[end + 1 :]):
                raise ValueError("Invalid original LFN termination or padding")
            return bytes(units[: end * 2])
    raise ValueError("Unterminated original LFN chain")


def directory_bytes(row: dict[str, object]) -> bytes:
    if "directory_sectors" not in row:
        data = Path(str_value(row["directory_sector"])).read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sector_sha256"]:
            raise ValueError("Original directory sector hash differs")
        return data
    result = bytearray()
    previous: int | None = None
    for value in list_value(row["directory_sectors"]):
        sector = object_value(value)
        lba = int_value(sector["lba"])
        data = Path(str_value(sector["path"])).read_bytes()
        if (
            len(data) != 512
            or hashlib.sha256(data).hexdigest() != sector["sha256"]
            or (previous is not None and lba != previous + 1)
        ):
            raise ValueError("Original directory sectors are incomplete or not consecutive")
        result.extend(data)
        previous = lba
    return bytes(result)


def prepare_bindings(inventory: Path, output: Path) -> dict[str, object]:
    snapshot = inventory / "snapshot.bin"
    files = {row.name_utf16.hex(): row for row in decode_snapshot(snapshot.read_bytes())}
    readback = load_object(inventory / "readback.json")
    if (
        readback.get("result") != "COMPLETE_LOGICAL_FILES_AND_FAT_CAPTURED"
        or readback.get("seed_unchanged") is not True
    ):
        raise ValueError("A complete immutable original logical/FAT capture is required")
    rows = [
        object_value(row)
        for row in list_value(json.loads((inventory / "name-bindings.json").read_text()))
    ]
    result: list[dict[str, object]] = []
    prefixes: set[bytes] = set()
    for row in rows:
        raw = bytes.fromhex(str_value(row["name_utf16_hex"]))
        units = struct.unpack("<" + "H" * (len(raw) // 2), raw)
        if 0xFFFF not in units:
            continue
        reported = raw[: 2 * units.index(0xFFFF)]
        if not reported or reported in prefixes:
            raise ValueError("Empty or ambiguous reported names cannot be bound by content")
        prefixes.add(reported)
        original = files[raw.hex()]
        lba = int_value(row["directory_lba"])
        sectors: list[dict[str, object]] = []
        for sector_lba in range(max(0, lba - 2), lba + 1):
            path = inventory / "sectors" / f"{sector_lba:08x}.bin"
            if not path.exists():
                sectors.clear()
                continue
            sectors.append(
                {
                    "path": str(path.resolve()),
                    "lba": sector_lba,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
        bound: dict[str, object] = {
            "directory_sectors": sectors,
            "entry_offset": (len(sectors) - 1) * 512 + int_value(row["directory_offset"]),
        }
        directory = directory_bytes(bound)
        at = int_value(bound["entry_offset"])
        entry = directory[at : at + 32]
        if (
            lfn_name(directory, at) != raw
            or len(entry) != 32
            or entry[11] != original.attributes
            or struct.unpack_from("<I", entry, 28)[0] != len(original.data)
        ):
            raise ValueError("Original LFN/SFN/size/attribute binding differs from its inventory")
        short = entry[:8].rstrip(b" ") + b"." + entry[8:11].rstrip(b" ")
        result.append(
            {
                **bound,
                "reported_name_utf16_hex": reported.hex(),
                "alias_utf16_hex": b"".join(bytes((unit, 0)) for unit in short).hex(),
                "exact_name_utf16_hex": raw.hex(),
                "bytes": len(original.data),
                "sha256": original.sha256,
                "attributes": original.attributes,
                "short_entry_hex": entry.hex(),
            }
        )
    document: dict[str, object] = {
        "schema": "aspex.original-name-binding.v1",
        "source_inventory": str(snapshot.resolve()),
        "source_inventory_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        "source_seed_sha256": readback["seed_sha256"],
        "bindings": result,
    }
    write_json_new(output, document)
    return document
