#!/usr/bin/env python3
"""Statically extract verified HP firmware inputs from a separately acquired Kit.

This reuses the existing InstallShield decoder and 7-Zip's MSI/CAB readers.
No installer, custom action or original updater executable is run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.installshield import extract
from tools.json_data import load_object, object_value, str_value

ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sevenzip", default=shutil.which("7zz") or shutil.which("7z"))
    args = parser.parse_args()
    if not args.sevenzip:
        parser.error("install 7-Zip or supply --sevenzip")
    lock = load_object(ROOT / "firmware/inputs.lock.json")
    kit = object_value(lock["connectivity_kit"], "connectivity_kit")
    if digest(args.installer) != kit["installer_sha256"]:
        parser.error("installer differs from the pinned HP Connectivity Kit")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    extract(args.installer, out / "installer")
    msi = out / "installer" / str_value(kit["msi"], "msi")
    if digest(msi) != kit["msi_sha256"]:
        raise ValueError("decoded MSI checksum mismatch")
    with (out / "extraction.log").open("w") as log:
        for source, target in ((msi, out / "msi"), (out / "msi/Data1.cab", out / "payload")):
            subprocess.run(
                [str(args.sevenzip), "x", "-y", "-mmt1", "-o" + str(target), str(source)],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
    files = object_value(lock["files"], "firmware files")
    for name, value in files.items():
        expected = object_value(value, "firmware identity")
        file = out / "payload" / name
        if file.stat().st_size != expected["bytes"] or digest(file) != expected["sha256"]:
            raise ValueError("original firmware checksum mismatch: " + name)
        shutil.copy2(file, out / name)
    (out / "inputs.json").write_text(json.dumps(lock, indent=2) + "\n")
    print(json.dumps({"verified_inputs": list(files), "directory": str(out)}, indent=2))


if __name__ == "__main__":
    main()
