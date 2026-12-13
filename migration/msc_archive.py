"""Copy and verify a mounted Aspex MSC archive without debugger access or device writes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from collections.abc import Iterator
from pathlib import Path

from migration.msc_format import (
    BEGIN_BYTES,
    COMPLETE_BYTES,
    canonical_json,
    decode_begin,
    decode_complete,
    hash_file,
    open_regular,
    scan_native,
    sync_directory,
)
from tools.json_data import int_value, object_value, str_value

CHUNK_BYTES = 65536
MAX_TREE_ENTRIES = 262144
MAX_DEPTH = 128
MAX_PATH_BYTES = 8192
MAX_JSON_LINE = 65536
SCHEMA = "aspex.msc-backup.v1"


def read_small(path: Path, size: int) -> bytes:
    with open_regular(path) as stream:
        data = stream.read(size + 1)
    if len(data) != size:
        raise ValueError(f"Unexpected fixed record size: {path.name}")
    return data


def path_units(path: str) -> bytes:
    parts = path.split("/")
    if not parts or any(
        not part
        or part in (".", "..")
        or part.endswith((" ", "."))
        or any(ord(c) < 32 or c in '\\:*?"<>|' for c in part)
        for part in parts
    ):
        raise ValueError("Unsupported or unsafe host-visible FAT path")
    encoded = path.encode("utf-16le")
    if len(encoded) > MAX_PATH_BYTES or len(parts) > MAX_DEPTH:
        raise ValueError("FAT tree exceeds the bounded path/depth limit")
    return encoded


def walk_tree(root: Path) -> Iterator[tuple[str, Path, os.stat_result]]:
    """Include hidden and empty directories; refuse links and special files."""
    stack = [(root, "", 0)]
    count = 0
    seen: set[str] = set()
    while stack:
        directory, parent, depth = stack.pop()
        if depth >= MAX_DEPTH:
            raise ValueError("FAT tree exceeds the bounded depth limit")
        entries: list[os.DirEntry[str]] = []
        with os.scandir(directory) as scan:
            for entry in scan:
                if len(entries) + count >= MAX_TREE_ENTRIES:
                    raise ValueError("FAT tree exceeds the bounded entry limit")
                entries.append(entry)
        entries.sort(key=lambda entry: entry.name.encode("utf-16le"))
        children = []
        for entry in entries:
            relative = f"{parent}/{entry.name}" if parent else entry.name
            path_units(relative)
            folded = relative.casefold()
            if folded in seen:
                raise ValueError("Case-ambiguous FAT tree paths")
            seen.add(folded)
            path = directory / entry.name
            # Windows DirEntry.stat() caches FindFirstFile metadata with zero
            # st_dev/st_ino/st_nlink. A fresh lstat supplies the real identity
            # needed for both open-handle comparisons in copy_file().
            info = path.lstat()
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                raise ValueError("A mounted FAT backup cannot follow symlinks or special files")
            count += 1
            yield relative, path, info
            if stat.S_ISDIR(info.st_mode):
                children.append((path, relative, depth + 1))
        stack.extend(reversed(children))


def file_identity(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def copy_file(source: Path, destination: Path | None, expected: os.stat_result) -> tuple[int, str]:
    digest = hashlib.sha256()
    count = 0
    target = destination.open("xb") if destination else None
    try:
        with open_regular(source) as stream:
            if file_identity(os.fstat(stream.fileno())) != file_identity(expected):
                raise ValueError("Source file changed after directory enumeration")
            while chunk := stream.read(CHUNK_BYTES):
                if target is not None and target.write(chunk) != len(chunk):
                    raise OSError("Short external backup write")
                digest.update(chunk)
                count += len(chunk)
            if file_identity(os.fstat(stream.fileno())) != file_identity(expected):
                raise ValueError("Source file changed while being copied")
        if count != expected.st_size:
            raise ValueError("Source file ended at a different size")
        if target is not None:
            target.flush()
            os.fsync(target.fileno())
            target.close()
            target = None
        result = count, digest.hexdigest()
        if destination and hash_file(destination) != result:
            raise ValueError("External file failed its reopened SHA-256 check")
        return result
    finally:
        if target is not None:
            target.close()


def scan_tree(root: Path, capture: str, destination: Path | None = None) -> dict[str, object]:
    manifest = (destination / "fat-manifest.jsonl").open("xb") if destination else None
    payloads = destination / "fat" if destination else None
    if payloads:
        payloads.mkdir(exist_ok=False)
    digest = hashlib.sha256()
    files = directories = total = entries = 0
    references: dict[str, str] = {}
    try:
        for index, (relative, path, info) in enumerate(walk_tree(root)):
            is_file = stat.S_ISREG(info.st_mode)
            row: dict[str, object] = {
                "index": index,
                "kind": "file" if is_file else "directory",
                "path": relative,
                "path_utf16_hex": path_units(relative).hex(),
                "mtime_ns": info.st_mtime_ns,
                "host_file_attributes": getattr(info, "st_file_attributes", None),
            }
            if is_file:
                leaf = f"{index:08x}.dat"
                size, sha = copy_file(path, payloads / leaf if payloads else None, info)
                row.update(payload=leaf, bytes=size, sha256=sha)
                if relative in (capture + "/native.axs", capture + "/complete.axc"):
                    references[relative.rsplit("/", 1)[1]] = leaf
                files += 1
                total += size
            else:
                directories += 1
            encoded = canonical_json(row) + b"\n"
            digest.update(encoded)
            if manifest is not None and manifest.write(encoded) != len(encoded):
                raise OSError("Short FAT manifest write")
            entries += 1
        if set(references) != {"native.axs", "complete.axc"}:
            raise ValueError("The complete native archive is absent from the copied FAT tree")
        if manifest is not None:
            manifest.flush()
            os.fsync(manifest.fileno())
            manifest.close()
            manifest = None
            assert destination is not None
            if hash_file(destination / "fat-manifest.jsonl")[1] != digest.hexdigest():
                raise ValueError("FAT manifest failed independent disk readback")
            sync_directory(destination / "fat")
        return {
            "entries": entries,
            "files": files,
            "directories": directories,
            "file_bytes": total,
            "manifest_sha256": digest.hexdigest(),
            "capture_path": capture,
            "capture_payloads": references,
            "path_proof": "host-visible-logical-paths",
            "raw_fat_metadata_preserved": False,
        }
    finally:
        if manifest is not None:
            manifest.close()


def separate_destination(mount: Path, output: Path) -> None:
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new external backup directory")
    parent = output.parent.resolve(strict=True)
    if parent.is_relative_to(mount) or mount.is_relative_to(parent / output.name):
        raise ValueError("The external backup cannot be inside or contain the MSC source")
    if parent.stat().st_dev == mount.stat().st_dev:
        raise ValueError("Choose an output filesystem distinct from the mounted MSC volume")


def indexed_leaf(value: object, index: int) -> str:
    leaf = str_value(value)
    if leaf != f"{index:08x}.dat":
        raise ValueError("An indexed backup payload has an unsafe or unexpected filename")
    return leaf


def verify_fat(root: Path, expected: dict[str, object]) -> dict[str, str]:
    payloads = root / "fat"
    if payloads.is_symlink() or not payloads.is_dir():
        raise ValueError("Invalid indexed FAT payload directory")
    observed: set[str] = set()
    paths: set[str] = set()
    captures: dict[str, str] = {}
    files = directories = total = entries = 0
    digest = hashlib.sha256()
    capture = str_value(expected["capture_path"])
    with open_regular(root / "fat-manifest.jsonl") as stream:
        while line := stream.readline(MAX_JSON_LINE + 1):
            if len(line) > MAX_JSON_LINE or not line.endswith(b"\n") or entries >= MAX_TREE_ENTRIES:
                raise ValueError("FAT manifest exceeds bounded record limits")
            row = object_value(json.loads(line))
            if canonical_json(row) + b"\n" != line or int_value(row["index"]) != entries:
                raise ValueError("Noncanonical or discontinuous FAT manifest")
            relative = str_value(row["path"])
            units = path_units(relative)
            if row["path_utf16_hex"] != units.hex() or relative.casefold() in paths:
                raise ValueError("FAT manifest path identity differs")
            paths.add(relative.casefold())
            if row["kind"] == "file":
                leaf = indexed_leaf(row["payload"], entries)
                size, sha = hash_file(payloads / leaf)
                if size != int_value(row["bytes"]) or sha != row["sha256"]:
                    raise ValueError("Indexed FAT payload differs from its manifest")
                observed.add(leaf)
                files += 1
                total += size
                if relative in (capture + "/native.axs", capture + "/complete.axc"):
                    captures[relative.rsplit("/", 1)[1]] = leaf
            elif row["kind"] == "directory":
                directories += 1
            else:
                raise ValueError("Unknown FAT manifest entry kind")
            digest.update(line)
            entries += 1
    if {path.name for path in payloads.iterdir()} != observed:
        raise ValueError("Unexpected or missing indexed FAT payloads")
    actual = {
        "entries": entries,
        "files": files,
        "directories": directories,
        "file_bytes": total,
        "manifest_sha256": digest.hexdigest(),
        "capture_payloads": captures,
    }
    if any(expected.get(key) != value for key, value in actual.items()):
        raise ValueError("FAT manifest differs from the complete backup receipt")
    if set(captures) != {"native.axs", "complete.axc"}:
        raise ValueError("Native capture is missing from the FAT manifest")
    return captures


def verify_components(root: Path, receipt: dict[str, object]) -> None:
    if (
        receipt.get("schema") != SCHEMA
        or receipt.get("status") != "verified-logical-backup"
        or receipt.get("guarantee_level") != "logical-tree"
        or receipt.get("conversion_authorized") is not False
        or receipt.get("device_writes_performed") is not False
        or receipt.get("source_second_pass_match") is not True
        or receipt.get("physical_device_acceptance") is not False
    ):
        raise ValueError("Unsupported or overstated MSC backup receipt")
    fat = object_value(receipt["fat"])
    if (
        fat.get("path_proof") != "host-visible-logical-paths"
        or fat.get("raw_fat_metadata_preserved") is not False
    ):
        raise ValueError("FAT backup guarantee exceeds the observed logical tree")
    captures = verify_fat(root, fat)
    complete = decode_complete(read_small(root / "fat" / captures["complete.axc"], COMPLETE_BYTES))
    with open_regular(root / "fat" / captures["native.axs"]) as stream:
        native = scan_native(stream, complete, verify_payloads=root / "native")
    if (
        native != receipt["native"]
        or receipt.get("native_name_proof") != native["native_name_proof"]
    ):
        raise ValueError("Native archive differs from the complete backup receipt")
    if str_value(fat["capture_path"]).split("/")[-1] != native["capture_directory"]:
        raise ValueError("Capture directory differs from its sequence/nonce")


def verify_backup(output: Path, expected_receipt_sha256: str | None = None) -> dict[str, object]:
    root = output.resolve(strict=True)
    if {path.name for path in root.iterdir()} != {
        "fat",
        "native",
        "fat-manifest.jsonl",
        "receipt.json",
    }:
        raise ValueError("Unexpected files in the completed backup directory")
    # Revalidation cannot promote cached bytes from an earlier failed fsync.
    # Writable handles permit host flushing without changing file content.
    # These are only external backup files, never the mounted source volume.
    for name in ("fat", "native"):
        directory = root / name
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("Invalid external payload directory")
        for path in directory.iterdir():
            if re.fullmatch(r"[0-9a-f]{8}\.dat", path.name) is None and not (
                name == "native" and path.name in ("template.dat", "manifest.jsonl")
            ):
                raise ValueError("Unexpected indexed payload filename")
            with open_regular(path, writable=True) as synced:
                os.fsync(synced.fileno())
        sync_directory(directory)
    for name in ("fat-manifest.jsonl", "receipt.json"):
        with open_regular(root / name, writable=True) as synced:
            os.fsync(synced.fileno())
    sync_directory(root)
    with open_regular(root / "receipt.json") as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError("Oversized MSC receipt")
    digest = hashlib.sha256(data).hexdigest()
    if expected_receipt_sha256 is not None and digest != expected_receipt_sha256:
        raise ValueError("The externally bound receipt SHA-256 changed")
    receipt = object_value(json.loads(data))
    verify_components(root, receipt)
    if hash_file(root / "receipt.json") != (len(data), digest):
        raise ValueError("Receipt changed during independent verification")
    return {"receipt_sha256": digest, "receipt": receipt}


def copy_backup(mount: Path, capture: Path, output: Path) -> dict[str, object]:
    source = mount.resolve(strict=True)
    archive = (
        (source / capture).resolve(strict=True)
        if not capture.is_absolute()
        else capture.resolve(strict=True)
    )
    if not source.is_dir() or not archive.is_dir() or not archive.is_relative_to(source):
        raise ValueError("Select the archive directory inside the mounted MSC filesystem")
    relative = archive.relative_to(source).as_posix()
    if relative.split("/")[:2] != ["System", "Maintenance"] or len(relative.split("/")) != 3:
        raise ValueError("Expected System/Maintenance/<sequence>-<nonce>")
    initial_complete = read_small(archive / "complete.axc", COMPLETE_BYTES)
    complete = decode_complete(initial_complete)
    with open_regular(archive / "native.axs") as stream:
        begin = decode_begin(stream.read(BEGIN_BYTES))
    if archive.name != begin.directory:
        raise ValueError("Archive path does not match its begin sequence/nonce")
    separate_destination(source, output)
    output.mkdir(exist_ok=False)
    with open_regular(archive / "native.axs") as stream:
        native = scan_native(stream, complete, destination=output / "native")
    fat = scan_tree(source, relative, output)
    second = scan_tree(source, relative)
    if fat != second or read_small(archive / "complete.axc", COMPLETE_BYTES) != initial_complete:
        raise ValueError("MSC tree or completion changed during the two source passes")
    receipt: dict[str, object] = {
        "schema": SCHEMA,
        "status": "verified-logical-backup",
        "guarantee_level": "logical-tree",
        "native_name_proof": native["native_name_proof"],
        "native": native,
        "fat": fat,
        "source_second_pass_match": True,
        "conversion_authorized": False,
        "device_writes_performed": False,
        "physical_device_acceptance": False,
        "host_directory_fsync": os.name == "posix",
    }
    verify_components(output, receipt)
    sync_directory(output)
    # Exclusive creation also works on external filesystems without hard links.
    # A partial JSON file fails verification and the output is never reused.
    with (output / "receipt.json").open("xb") as published:
        data = canonical_json(receipt) + b"\n"
        if published.write(data) != len(data):
            raise OSError("Short backup receipt write")
        published.flush()
        os.fsync(published.fileno())
    sync_directory(output)
    bound = hash_file(output / "receipt.json")[1]
    result = verify_backup(output, bound)
    sync_directory(output.parent)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    copy = commands.add_parser(
        "copy", help="copy an explicit mounted capture to another filesystem"
    )
    copy.add_argument("--mount", type=Path, required=True)
    copy.add_argument("--capture", type=Path, required=True)
    copy.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify", help="verify an existing external indexed backup")
    verify.add_argument("backup", type=Path)
    verify.add_argument("--receipt-sha256")
    args = parser.parse_args()
    result = (
        copy_backup(args.mount, args.capture, args.output)
        if args.command == "copy"
        else verify_backup(args.backup, args.receipt_sha256)
    )
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
