"""Portable stock-object backups, independent of NAND and firmware images.

The F9 directory is not a complete calculator image. It exposes the original
USB object categories; it does not include arbitrary files, Aspex private
files, all App workspaces, global preferences, or undo/history state.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from aspex_manager.protocol import (
    AppSections,
    ProtocolError,
    StockClient,
    StockObject,
    program_message,
)
from tools.json_data import int_value, object_value, str_value


@dataclass(frozen=True)
class BackupSummary:
    path: Path
    objects: int
    programs: int
    app_workspaces: int
    bytes: int
    sha256: str


def write_backup(path: Path, identity: bytes, objects: Sequence[StockObject]) -> BackupSummary:
    if path.exists():
        raise FileExistsError("The backup already exists; choose a new filename")
    if len({item.key for item in objects}) != len(objects):
        raise ValueError("Duplicate object identity in backup")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".aspex-backup-", suffix=".tmp", dir=path.parent
    )
    os.close(descriptor)
    staging = Path(temporary)
    manifest = {
        "schema": "aspex.stock-object-backup.v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "device_identity_hex": identity.hex(),
        "scope": "listed F9 objects and explicitly supplied original App objects",
        "complete_calculator_backup": False,
        "includes_aspex_private_files": False,
        "includes_all_app_workspaces": False,
        "app_workspace_count": sum(item.kind == 2 for item in objects),
        "objects": [
            {
                "key": item.key,
                "kind": item.kind,
                "index": item.index,
                "name": item.name,
                "bytes": len(item.message),
                "sha256": item.sha256,
                "file": f"objects/{i:06d}.bin",
            }
            for i, item in enumerate(objects)
        ],
    }
    try:
        with zipfile.ZipFile(staging, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
            for index, item in enumerate(objects):
                archive.writestr(f"objects/{index:06d}.bin", item.message)
        # Validate every object, identity and checksum before publishing the archive.
        read_backup(staging)
        with staging.open("r+b") as stream:
            os.fsync(stream.fileno())
        # A same-directory hard link publishes a complete verified file and
        # atomically refuses an occupied name, unlike exists()+replace().
        # On filesystems without hard links, leave the destination untouched
        # and ask the user to choose a supported local backup directory.
        os.link(staging, path)
    finally:
        staging.unlink(missing_ok=True)
    return BackupSummary(
        path,
        len(objects),
        sum(item.kind == 6 for item in objects),
        sum(item.kind == 2 for item in objects),
        path.stat().st_size,
        hashlib.sha256(path.read_bytes()).hexdigest(),
    )


def read_backup(path: Path) -> tuple[bytes, list[StockObject]]:
    with zipfile.ZipFile(path) as archive:
        manifest = object_value(json.loads(archive.read("manifest.json")), "backup manifest")
        if manifest.get("schema") != "aspex.stock-object-backup.v1":
            raise ValueError("Unsupported backup format")
        rows = manifest.get("objects")
        if not isinstance(rows, list):
            raise TypeError("Missing backup object list")
        objects = []
        expected_names = {"manifest.json"}
        for index, untyped in enumerate(rows):
            row = object_value(untyped, "backup object")
            name = str_value(row["file"], "object file")
            if name != f"objects/{index:06d}.bin":
                raise ValueError("Invalid backup member name")
            expected_names.add(name)
            info = archive.getinfo(name)
            if (
                info.file_size != int_value(row["bytes"], "object bytes")
                or info.file_size > 0x7FFFFFFF
            ):
                raise ValueError("Backup object extent mismatch")
            obj = StockObject.parse(archive.read(name))
            if obj.kind == 2:
                AppSections.parse(obj.message)
            if obj.kind == 6:
                _ = obj.source
            if (
                obj.key != row["key"]
                or obj.kind != row["kind"]
                or obj.index != row["index"]
                or obj.name != row["name"]
                or obj.sha256 != row["sha256"]
            ):
                raise ValueError("Backup object identity or checksum mismatch")
            objects.append(obj)
        if (
            len(archive.namelist()) != len(expected_names)
            or set(archive.namelist()) != expected_names
        ):
            raise ValueError("Unexpected or duplicate backup members")
        if len({obj.key for obj in objects}) != len(objects):
            raise ValueError("Duplicate object identity in backup")
        identity = bytes.fromhex(str_value(manifest["device_identity_hex"], "device identity"))
        return identity, objects


def backup_device(
    client: StockClient, path: Path, progress: Callable[[str], None] | None = None
) -> BackupSummary:
    identity = client.identity()
    directory = client.list_objects()
    objects = []
    for item in directory:
        if progress:
            progress(f"Reading {item.name or item.key}")
        objects.append(client.get_object(item))
    return write_backup(path, identity, objects)


def restore_programs(client: StockClient, path: Path, names: set[str]) -> list[str]:
    """Restore explicitly selected Program sources, each with exact F8 readback.

    Other opaque objects can be backed up, but are not replayed until the
    corresponding write semantics have been validated in the original OS.
    """
    _, objects = read_backup(path)
    selected = [item for item in objects if item.kind == 6 and item.name in names]
    if {item.name for item in selected} != names:
        raise ValueError("A selected Program is absent from this backup")
    if len(selected) != len(names):
        raise ValueError("Selected Program names are ambiguous in this backup")
    sources = [(item, item.source) for item in selected]
    # Validate *all* selected source/name encodings before overwriting the
    # first Program. Backup integrity alone is not a transport preflight.
    for item, source in sources:
        program_message(item.name, source)
    completed = []
    for item, source in sources:
        client.put_program(item.name, source)
        received = StockObject.parse(client.get_program(item.name))
        if received.payload != item.payload:
            raise ProtocolError("Restored Program failed exact source readback")
        completed.append(item.name)
    return completed
