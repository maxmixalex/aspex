#!/usr/bin/env python3
"""Install pinned C++ headers and only the ARM/soft-float default multilib."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.json_data import list_value, load_object, object_value, str_value

HERE = Path(__file__).resolve().parent
HEADER_PREFIX = "usr/include/newlib/c++/14.2.1/"


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def selected_header(name: str) -> bool:
    return name.startswith(HEADER_PREFIX) and not any(
        part in name for part in ("/arm-none-eabi/thumb/", "/arm-none-eabi/arm/")
    )


def extract(package: Path, destination: Path, kind: str, archives: set[str]) -> list[str]:
    selected = []
    remaining = set(archives)
    command = ["dpkg-deb", "--threads-max=1", "--fsys-tarfile", str(package)]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if process.stdout is None:
        raise RuntimeError("Unable to read verified package payload")
    stopped_early = False
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as tar:
            for member in tar:
                name = member.name.removeprefix("./")
                wanted = selected_header(name) if kind == "headers" else name in remaining
                if kind == "headers" and name.startswith(
                    "usr/share/doc/libstdc++-arm-none-eabi-dev/"
                ):
                    wanted = True
                if not wanted:
                    continue
                if member.isdir():
                    continue
                if (
                    not member.isfile()
                    or PurePosixPath(name).is_absolute()
                    or ".." in PurePosixPath(name).parts
                ):
                    raise ValueError("Unsafe selected package member: " + name)
                output = destination / name
                if not output.resolve().is_relative_to(destination):
                    raise ValueError("Destination symlink escapes private C++ directory")
                source = tar.extractfile(member)
                if source is None:
                    raise ValueError("Missing verified archive member")
                output.parent.mkdir(parents=True, exist_ok=True)
                with source, output.open("wb") as stream:
                    shutil.copyfileobj(source, stream)
                selected.append(name)
                remaining.discard(name)
                if kind == "archives" and not remaining:
                    stopped_early = True
                    break  # Do not decode/extract the other 2 GB of multilib variants.
    finally:
        process.stdout.close()
        if process.poll() is None and stopped_early:
            process.terminate()
        status = process.wait()
    if status and not stopped_early:
        raise RuntimeError("Verified package decompression failed")
    if kind == "archives" and remaining:
        raise ValueError("Default multilib archives missing: " + ", ".join(sorted(remaining)))
    return selected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=Path, default=HERE / "packages")
    parser.add_argument("--destination", type=Path, default=HERE.parent / ".cache/cpp-sysroot")
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    manifest_path = HERE / "cpp-packages.json"
    manifest = load_object(manifest_path)
    archives = object_value(manifest["archives"])
    destination = args.destination.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    args.packages.mkdir(parents=True, exist_ok=True)
    selected = []
    for row in list_value(manifest["packages"]):
        item = object_value(row)
        url = str_value(item["url"])
        package = args.packages / Path(url).name
        expected = str_value(item["sha256"])
        if not package.exists() and args.download:
            temporary = package.with_suffix(".partial")
            urllib.request.urlretrieve(url, temporary)
            if sha(temporary) != expected:
                raise ValueError("Downloaded C++ package checksum mismatch")
            temporary.replace(package)
        if not package.is_file() or sha(package) != expected:
            raise ValueError("Missing or changed pinned C++ package: " + str(package))
        selected.extend(
            extract(package.resolve(), destination, str_value(item["kind"]), set(archives))
        )
    required = [
        HEADER_PREFIX + name for name in ("new", "vector", "arm-none-eabi/bits/c++config.h")
    ]
    if not set(required).issubset(selected):
        raise ValueError("Default ARM C++ header set is incomplete")
    for name, expected_archive in archives.items():
        if sha(destination / name) != expected_archive:
            raise ValueError("Selected ARM archive checksum mismatch: " + name)
    receipt = {
        "schema": "aspex.cpp-toolchain.v1",
        "manifest_sha256": sha(manifest_path),
        "compiler_version": manifest["compiler_version"],
        "multilib": ".",
        "packages": manifest["packages"],
        "files": {name: sha(destination / name) for name in sorted(selected)},
        "selected_bytes": sum((destination / name).stat().st_size for name in selected),
    }
    listing_digest = hashlib.sha256(
        json.dumps(receipt["files"], sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if listing_digest != manifest["selected_files_sha256"]:
        raise ValueError("Selected dependency file set differs from pinned package contents")
    (destination / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(
        json.dumps(
            {
                "selected_files": len(selected),
                "selected_bytes": receipt["selected_bytes"],
                "multilib": ".",
                "destination": str(destination),
            }
        )
    )


if __name__ == "__main__":
    main()
