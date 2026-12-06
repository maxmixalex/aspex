#!/usr/bin/env python3
"""Back up, verify and restore a stopped EmuGII NAND medium.

Restore always creates a new medium and returns firmware and user data to the
checkpoint timestamp. This is disaster recovery, not Runtime payload uninstall.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.json_data import load_object

SCHEMA = "aspex.model-checkpoint.v1"
NAND_BYTES = 138412032
CHUNK = 1024 * 1024


class BinaryReader(Protocol):
    def read(self, size: int, /) -> bytes: ...


class BinaryWriter(Protocol):
    def write(self, data: bytes, /) -> int: ...


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_stream(path: Path) -> AbstractContextManager[BinaryReader]:
    return gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")


def stream_copy(source: BinaryReader, target: BinaryWriter | None = None) -> tuple[int, str]:
    hash_value = hashlib.sha256()
    size = 0
    while chunk := source.read(CHUNK):
        size += len(chunk)
        if size > NAND_BYTES:
            raise ValueError("Input exceeds the supported 138412032-byte NAND geometry")
        hash_value.update(chunk)
        if target is not None:
            target.write(chunk)
    if size != NAND_BYTES:
        raise ValueError(f"Expected {NAND_BYTES} NAND bytes, received {size}")
    return size, hash_value.hexdigest()


def identity(path: Path) -> tuple[int, int, int, int, int]:
    state = path.stat()
    return state.st_dev, state.st_ino, state.st_size, state.st_mtime_ns, state.st_ctime_ns


def snapshot(
    source: Path, destination: Path, label: str, expected_sha256: str | None = None
) -> dict[str, object]:
    source = source.resolve(strict=True)
    before = identity(source)
    source_sha256 = digest(source)
    destination.mkdir(parents=True, exist_ok=False)
    compressed = destination / "nand.bin.gz"
    with source_stream(source) as reader, compressed.open("xb") as raw_output:
        # Fixed header makes an identical NAND produce identical gzip bytes.
        with gzip.GzipFile(
            filename="", mode="wb", fileobj=raw_output, compresslevel=6, mtime=0
        ) as writer:
            size, raw_sha256 = stream_copy(reader, writer)
    if identity(source) != before or digest(source) != source_sha256:
        raise ValueError("Source changed while snapshotting; stop the emulator before backing up")
    if expected_sha256 and raw_sha256 != expected_sha256.lower():
        raise ValueError("NAND hash does not match the expected stopped-medium hash")
    receipt = {
        "schema": SCHEMA,
        "label": label,
        "created_at": datetime.now(UTC).isoformat(),
        "medium": "EmuGII k9f1g08u0d-cs0 NAND with spare bytes",
        "physical_device_backup": False,
        "contents": "complete firmware, filesystem and user data",
        "restore_semantics": "new medium at this checkpoint's data timestamp",
        "source_file_name": source.name,
        "source_file_sha256": source_sha256,
        "nand_file": compressed.name,
        "nand_bytes": size,
        "nand_sha256": raw_sha256,
        "compressed_bytes": compressed.stat().st_size,
        "compressed_sha256": digest(compressed),
    }
    (destination / "manifest.json").write_text(json.dumps(receipt, indent=2) + "\n")
    verify(destination)
    return receipt


def verify(directory: Path) -> dict[str, object]:
    manifest = load_object(directory / "manifest.json")
    if manifest.get("schema") != SCHEMA:
        raise ValueError("Unsupported checkpoint manifest")
    if manifest.get("nand_file") != "nand.bin.gz" or manifest.get("nand_bytes") != NAND_BYTES:
        raise ValueError("Unexpected checkpoint member or NAND geometry")
    compressed = directory / "nand.bin.gz"
    if compressed.is_symlink() or not compressed.is_file():
        raise ValueError("Checkpoint NAND must be a regular file within the checkpoint")
    if compressed.stat().st_size != manifest.get("compressed_bytes"):
        raise ValueError("Compressed checkpoint size changed")
    if digest(compressed) != manifest.get("compressed_sha256"):
        raise ValueError("Compressed checkpoint hash changed")
    with gzip.open(compressed, "rb") as reader:
        _size, raw_sha256 = stream_copy(reader)
    if raw_sha256 != manifest.get("nand_sha256"):
        raise ValueError("Uncompressed NAND hash changed")
    return manifest


def restore(directory: Path, output: Path) -> dict[str, object]:
    manifest = verify(directory)
    output = output.absolute()
    receipt_path = output.with_name(output.name + ".restore.json")
    if output.exists() or output.is_symlink() or receipt_path.exists():
        raise FileExistsError("Restore requires a new target NAND and receipt path")
    output.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with gzip.open(directory / "nand.bin.gz", "rb") as reader, output.open("xb") as writer:
            created = True
            size, raw_sha256 = stream_copy(reader, writer)
        if raw_sha256 != manifest["nand_sha256"] or digest(output) != raw_sha256:
            raise ValueError("Restored NAND hash does not match the checkpoint")
        receipt = {
            "schema": "aspex.model-restore.v1",
            "checkpoint": str(directory.resolve()),
            "checkpoint_manifest_sha256": digest(directory / "manifest.json"),
            "output": str(output),
            "nand_bytes": size,
            "nand_sha256": raw_sha256,
            "created_at": datetime.now(UTC).isoformat(),
            "data_timestamp": manifest["created_at"],
            "existing_media_overwritten": False,
            "physical_device_write": False,
        }
        with receipt_path.open("x") as writer:
            writer.write(json.dumps(receipt, indent=2) + "\n")
        return receipt
    except Exception:
        if created:
            output.unlink(missing_ok=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("snapshot", help="Back up a stopped raw or gzip NAND")
    create.add_argument("--input", type=Path, required=True)
    create.add_argument("--out", type=Path, required=True)
    create.add_argument("--label", default="Aspex model checkpoint")
    create.add_argument("--expected-sha256", help="Expected uncompressed NAND SHA-256")
    check = commands.add_parser("verify", help="Check compressed and uncompressed bytes")
    check.add_argument("checkpoint", type=Path)
    recover = commands.add_parser("restore", help="Restore firmware and data into a new NAND file")
    recover.add_argument("checkpoint", type=Path)
    recover.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "snapshot":
            receipt = snapshot(args.input, args.out, args.label, args.expected_sha256)
        elif args.command == "verify":
            receipt = verify(args.checkpoint)
        else:
            receipt = restore(args.checkpoint, args.out)
    except (OSError, ValueError, KeyError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
