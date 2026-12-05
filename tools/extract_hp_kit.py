#!/usr/bin/env python3
"""Statically extract verified HP firmware inputs from a separately acquired Kit.

This reuses the existing InstallShield decoder and 7-Zip's MSI/CAB readers.
No installer, custom action or original updater executable is run.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from installshield import extract

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sevenzip", default=shutil.which("7zz") or shutil.which("7z"))
    args = parser.parse_args()
    if not args.sevenzip:
        parser.error("install 7-Zip or supply --sevenzip")
    lock = json.loads((ROOT / "firmware/inputs.lock.json").read_text())
    kit = lock["connectivity_kit"]
    if digest(args.installer) != kit["installer_sha256"]:
        parser.error("installer differs from the pinned HP Connectivity Kit")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    extract(args.installer, out / "installer")
    msi = out / "installer" / kit["msi"]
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
    for name, expected in lock["files"].items():
        file = out / "payload" / name
        if file.stat().st_size != expected["bytes"] or digest(file) != expected["sha256"]:
            raise ValueError("original firmware checksum mismatch: " + name)
        shutil.copy2(file, out / name)
    (out / "inputs.json").write_text(json.dumps(lock, indent=2) + "\n")
    print(json.dumps({"verified_inputs": list(lock["files"]), "directory": str(out)}, indent=2))


if __name__ == "__main__":
    main()
