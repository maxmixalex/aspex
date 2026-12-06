#!/usr/bin/env python3
"""Read-only extraction of this project's InstallShield ISSetupStream v2 samples.

No installer execution; no firmware decryption; no key search.
The reversible package encoding is defined by lifenjoiner/ISx (MIT),
ISx.c blob cf88145c09e2fa07fd8261d25334480b4f577ad2:
https://github.com/lifenjoiner/ISx/blob/master/ISx.c
See licenses/ISx-MIT.txt. This intentionally supports only observed
ISSetupStream version 2, encoding flag 6, compressed entries.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import zlib
from pathlib import Path

MAX_SIZE = 256 * 1024 * 1024


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract(source: Path, destination: Path) -> dict[str, object]:
    if source.stat().st_size > MAX_SIZE:
        raise ValueError("Installer exceeds input limit")
    with source.open("rb") as stream:
        data = stream.read(MAX_SIZE + 1)
    if not 0x40 <= len(data) <= MAX_SIZE or data[:2] != b"MZ":
        raise ValueError("Not a bounded PE sample")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if pe + 24 > len(data) or data[pe : pe + 4] != b"PE\0\0":
        raise ValueError("Invalid PE signature")
    nsect = struct.unpack_from("<H", data, pe + 6)[0]
    opts = struct.unpack_from("<H", data, pe + 20)[0]
    sec = pe + 24 + opts
    if not 0 < nsect <= 96 or sec + nsect * 40 > len(data):
        raise ValueError("Invalid PE section table")
    end = 0
    for n in range(nsect):
        size, off = struct.unpack_from("<II", data, sec + n * 40 + 16)
        if off + size > len(data):
            raise ValueError("PE section outside file")
        end = max(end, off + size)
    if end + 46 > len(data) or data[end : end + 14] != b"ISSetupStream\0":
        raise ValueError("Unsupported overlay")
    count, version = struct.unpack_from("<HI", data, end + 14)
    if version != 2 or count > 1024:
        raise ValueError("Unsupported ISSetupStream version/count")
    destination.mkdir(parents=True, exist_ok=False)
    pos = end + 46
    records = []
    total_output = 0
    for _ in range(count):
        if pos + 24 > len(data):
            raise ValueError("Truncated entry header")
        name_len, flags, _, length, _, _, compressed = struct.unpack_from("<IIHIIIH", data, pos)
        if not 0 < name_len <= 1024 or name_len % 2 or flags != 6 or compressed != 1:
            raise ValueError("Unsupported entry flags/name")
        hdr = pos
        pos += 24
        if pos + name_len + length > len(data):
            raise ValueError("Entry outside file")
        name = data[pos : pos + name_len].decode("utf-16le").rstrip("\0")
        if not name or name in (".", "..") or any(c in name for c in "/\\:\0"):
            raise ValueError("Unsafe filename")
        pos += name_len
        encoded = data[pos : pos + length]
        seed = name.encode("utf-8")
        magic = bytes([0x13, 0x35, 0x86, 0x07])
        key = bytes(c ^ magic[i % 4] for i, c in enumerate(seed))
        decoded = bytes(
            (~(key[(i % 1024) % len(key)] ^ ((c << 4) | (c >> 4)))) & 255
            for i, c in enumerate(encoded)
        )
        z = zlib.decompressobj()
        plain = z.decompress(decoded, MAX_SIZE + 1)
        if len(plain) > MAX_SIZE or not z.eof or z.unused_data or z.unconsumed_tail:
            raise ValueError("Unexpected zlib size, framing, or trailing data")
        plain += z.flush()
        total_output += len(plain)
        if len(plain) > MAX_SIZE or total_output > MAX_SIZE:
            raise ValueError("Installer exceeds aggregate output limit")
        target = destination / name
        target.write_bytes(plain)
        target.chmod(0o444)
        records.append(
            {
                "name": name,
                "header_offset": hdr,
                "data_offset": pos,
                "packed_size": length,
                "size": len(plain),
                "sha256": sha(plain),
                "encoding_flags": flags,
                "zlib_checksum_checked": True,
            }
        )
        pos += length
    return {
        "source": str(source),
        "source_sha256": sha(data),
        "format": "ISSetupStream",
        "format_version": version,
        "overlay_offset": end,
        "archive_end": pos,
        "files": records,
        "scope": "Static package extraction; vendor code was not executed",
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("installer", type=Path)
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    print(json.dumps(extract(args.installer, args.output), indent=2))
