#!/usr/bin/env python3
"""Reproduce Standard C's ordinary 1 MiB + 513 byte external resource."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path

RESOURCE_BYTES = 1024 * 1024 + 513
CHUNK_BYTES = 512


def resource_chunks() -> Iterator[bytes]:
    """Yield fixed-size chunks; the final chunk contains exactly one byte."""
    for start in range(0, RESOURCE_BYTES, CHUNK_BYTES):
        yield bytes(
            ((index * 37) ^ (index >> 8) ^ (index >> 16) ^ 0xA5) & 0xFF
            for index in range(start, min(start + CHUNK_BYTES, RESOURCE_BYTES))
        )


def resource_bytes() -> bytes:
    """Return the same fixture for an in-memory distribution archive."""
    return b"".join(resource_chunks())


def write_resource(path: Path) -> dict[str, object]:
    """Create a new fixture without replacing an existing resource."""
    digest = hashlib.sha256()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        for chunk in resource_chunks():
            stream.write(chunk)
            digest.update(chunk)
        stream.flush()
        os.fsync(stream.fileno())
    return {"path": str(path), "bytes": RESOURCE_BYTES, "sha256": digest.hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new sdk-large.dat path")
    args = parser.parse_args()
    print(json.dumps(write_resource(args.output), indent=2))


if __name__ == "__main__":
    main()
