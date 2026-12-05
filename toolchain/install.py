#!/usr/bin/env python3
"""Verify and extract the pinned cross compiler into a private directory."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import urllib.request

HERE = Path(__file__).resolve().parent


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=Path, default=HERE / "packages")
    parser.add_argument("--destination", type=Path, default=HERE / "sysroot")
    parser.add_argument("--download", action="store_true", help="Download missing pinned packages")
    args = parser.parse_args()
    manifest = json.loads((HERE / "packages.json").read_text())
    files = []
    args.packages.mkdir(parents=True, exist_ok=True)
    for item in manifest["packages"]:
        path = args.packages / Path(item["url"]).name
        if not path.exists() and args.download:
            temporary = path.with_suffix(".partial")
            urllib.request.urlretrieve(item["url"], temporary)
            if sha(temporary) != item["sha256"]:
                raise ValueError("Downloaded package checksum mismatch: " + path.name)
            temporary.replace(path)
        if not path.is_file() or sha(path) != item["sha256"]:
            raise ValueError("Missing or changed pinned package: " + str(path))
        files.append(path)
    args.destination.mkdir(parents=True, exist_ok=True)
    for path in files:
        subprocess.run(
            [
                "dpkg-deb",
                "--threads-max=1",
                "--extract",
                str(path.resolve()),
                str(args.destination.resolve()),
            ],
            check=True,
        )
    compiler = args.destination.resolve() / "usr/bin/arm-none-eabi-gcc"
    version = subprocess.check_output([str(compiler), "--version"], text=True)
    receipt = {
        "schema": "aspex.toolchain.v1",
        "compiler_version": version,
        "packages": manifest["packages"],
    }
    (args.destination / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(version.splitlines()[0])
    print("Cross compiler extracted to " + str(args.destination.resolve()))


if __name__ == "__main__":
    main()
