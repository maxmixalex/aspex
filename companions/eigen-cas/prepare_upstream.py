#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Verify/copy the pinned source snapshot; optionally retrieve its public text files."""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_existing(folder: Path = ROOT / "eigenmath-upstream") -> None:
    index = json.loads((ROOT / "SOURCE.json").read_text())
    for item in index["files"]:
        path = folder / item["path"]
        if not path.is_file() or digest(path.read_bytes()) != item["sha256"]:
            raise ValueError(f"Pinned source missing or changed: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--from", dest="source", type=Path)
    source.add_argument("--download", action="store_true")
    args = parser.parse_args()
    index = json.loads((ROOT / "SOURCE.json").read_text())
    destination = ROOT / "eigenmath-upstream"
    if args.source or args.download:
        for item in index["files"]:
            if args.download:
                url = f"https://raw.githubusercontent.com/{index['repository']}/{index['commit']}/{item['path']}"
                with urllib.request.urlopen(url, timeout=30) as response:
                    data = response.read()
            else:
                data = (args.source / item["path"]).read_bytes()
            if digest(data) != item["sha256"]:
                blob = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
                if blob != item["git_blob_sha1"]:
                    raise ValueError(f"Pinned Git blob mismatch: {item['path']}")
                data = data.replace(b"\r\n", b"\n") + b"\n"
                if digest(data) != item["sha256"]:
                    raise ValueError(f"Source normalization mismatch: {item['path']}")
            path = destination / item["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    verify_existing(destination)
    print(
        json.dumps(
            {"status": "verified", "commit": index["commit"], "source_files": len(index["files"])}
        )
    )


if __name__ == "__main__":
    main()
