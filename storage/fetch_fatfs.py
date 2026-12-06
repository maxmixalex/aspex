"""Fetch the pinned, independently licensed FatFs dependency into a build cache."""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.json_data import int_value, list_value, load_object, object_value, str_value


def fetch(destination: Path) -> None:
    lock = load_object(ROOT / "storage/fatfs.lock.json")
    destination.mkdir(parents=True, exist_ok=True)
    for raw in list_value(lock["files"]):
        record = object_value(raw)
        name = str_value(record["name"])
        if Path(name).name != name:
            raise ValueError("dependency lock contains a non-local filename")
        path = destination / name
        expected = str_value(record["sha256"])
        size = int_value(record["bytes"])
        if path.exists():
            data = path.read_bytes()
        else:
            with urllib.request.urlopen(str_value(record["url"]), timeout=60) as response:
                data = response.read(size + 1)
        if len(data) != size or hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"FatFs integrity check failed: {name}")
        if not path.exists():
            temporary = path.with_suffix(path.suffix + ".download")
            temporary.write_bytes(data)
            temporary.replace(path)
    if (destination / "ffconf.h").exists():
        raise ValueError("Remove cached ffconf.h: Aspex uses storage/ffconf.h explicitly")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "external/fatfs")
    fetch(parser.parse_args().out.resolve())


if __name__ == "__main__":
    main()
