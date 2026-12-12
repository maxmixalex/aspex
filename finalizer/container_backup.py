"""Bind an independent container read to the complete saved logical FAT tree."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from finalizer.backup_inventory import ACTIVE_NAME, CapturedInventory, VerifiedBackup
from finalizer.inventory_plan import encode
from migration.container_inventory import Inventory, verify_export, write_export
from migration.msc_archive import MAX_JSON_LINE, MAX_TREE_ENTRIES, indexed_leaf, path_units
from migration.msc_format import canonical_json, hash_file, open_regular
from migration.msc_v2_records import OUTER
from tools.json_data import int_value, object_value, str_value


def _match_tree(backup: VerifiedBackup, inventory: Inventory) -> str:
    expected = object_value(backup.receipt["fat"])
    entries = {item.path: item for item in inventory.entries}
    seen: set[str] = set()
    folded: set[str] = set()
    digest = hashlib.sha256()
    files = directories = total = count = 0
    with open_regular(backup.root / "fat-manifest.jsonl") as manifest:
        while line := manifest.readline(MAX_JSON_LINE + 1):
            if len(line) > MAX_JSON_LINE or not line.endswith(b"\n") or count >= MAX_TREE_ENTRIES:
                raise ValueError("Logical FAT manifest exceeds its bounded records")
            row = object_value(json.loads(line))
            if canonical_json(row) + b"\n" != line or int_value(row["index"]) != count:
                raise ValueError("Logical FAT manifest is noncanonical or discontinuous")
            digest.update(line)
            path = str_value(row["path"])
            if path_units(path).hex() != row["path_utf16_hex"] or path.casefold() in folded:
                raise ValueError("Logical FAT path identity or alias differs")
            folded.add(path.casefold())
            item = entries.get(path)
            if item is None or path in seen:
                raise ValueError("Container has missing or differently named logical paths")
            seen.add(path)
            if row["kind"] != ("directory" if item.directory else "file"):
                raise ValueError("Container file/directory identity differs from the saved tree")
            if item.directory:
                directories += 1
            else:
                leaf = indexed_leaf(row["payload"], count)
                identity = len(item.data), hashlib.sha256(item.data).hexdigest()
                if (
                    identity != (int_value(row["bytes"]), str_value(row["sha256"]))
                    or hash_file(backup.root / "fat" / leaf) != identity
                ):
                    raise ValueError("Container file bytes differ from the complete logical backup")
                files += 1
                total += len(item.data)
            count += 1
    if seen != set(entries):
        raise ValueError("Container has extra files or directories outside the logical backup")
    if digest.hexdigest() != expected["manifest_sha256"] or (
        count,
        files,
        directories,
        total,
    ) != tuple(
        int_value(expected[key]) for key in ("entries", "files", "directories", "file_bytes")
    ):
        raise ValueError("Logical FAT manifest changed after complete backup verification")
    return digest.hexdigest()


def _inspect(backup: VerifiedBackup, census: CapturedInventory) -> tuple[Inventory, str]:
    summary = census.summary
    encoded = encode(census.roots, tree=census.tree)
    if (
        summary.get("schema") != "aspex.original-logical-census.v1"
        or summary.get("revision") != backup.revision
        or summary.get("backup_receipt_sha256") != backup.receipt_sha256
        or summary.get("all_native_directory_censuses_matched") is not True
        or summary.get("active_container_independently_reopened") is not True
        or summary.get("device_writes_performed") is not False
        or summary.get("removal_authorized") is not False
        or encoded != census.inventory
        or summary.get("inventory_bytes") != len(encoded)
        or summary.get("inventory_sha256") != hashlib.sha256(encoded).hexdigest()
    ):
        raise ValueError("Complete independently read census must bind this exact backup")
    active = [member for member in census.roots if member.name == ACTIVE_NAME]
    if len(active) != 1:
        raise ValueError("Census must contain the unique original active backing file")
    member = active[0]
    excluded = [item for item in backup.members if item.row["kind"] == "active-container-excluded"]
    if (
        len(excluded) != 1
        or excluded[0].scope_id
        or excluded[0].name != ACTIVE_NAME
        or member.size != excluded[0].identity.size
        or member.slots != tuple(slot for slot in excluded[0].identity.slots if slot.role != OUTER)
    ):
        raise ValueError("Independent census backing identity differs from the archive exclusion")
    with open_regular(census.active_container) as stream:
        raw = stream.read(member.size + 1)
    identity = len(raw), hashlib.sha256(raw).hexdigest()
    if identity != (member.size, member.sha256.hex()) or identity != (
        summary.get("active_container_bytes"),
        summary.get("active_container_sha256"),
    ):
        raise ValueError("Independent original container bytes differ from their census")
    inventory = Inventory(raw)
    if inventory.orphans:
        raise ValueError("Container has unreferenced allocated clusters; recovery is incomplete")
    native = object_value(backup.receipt["native"])
    if inventory.header["sectors"] != int_value(native["active_sectors"]):
        raise ValueError("Container geometry differs from the archived shared volume")
    manifest_hash = _match_tree(backup, inventory)
    return inventory, manifest_hash


def prepare(backup: VerifiedBackup, census: CapturedInventory, output: Path) -> dict[str, object]:
    """Export only a fully matched independent C013 container; grant no mutation."""
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new container recovery ZIP")
    if output.resolve().is_relative_to(backup.root.resolve()):
        raise ValueError("Keep container recovery outside the immutable logical backup")
    inventory, manifest_hash = _inspect(backup, census)
    exported = write_export(output, inventory)
    reopened = verify_export(output)
    size, digest = hash_file(output)
    if reopened != {
        key: value
        for key, value in exported.items()
        if key not in ("archive_bytes", "archive_sha256")
    } or (size, digest) != (exported["archive_bytes"], exported["archive_sha256"]):
        raise ValueError("Published container recovery failed independent reopening")
    return _result(backup, census, output, reopened, manifest_hash, size, digest)


def verify_existing(
    backup: VerifiedBackup, census: CapturedInventory, archive: Path
) -> dict[str, object]:
    """Reopen an existing full export without replacing its exact ZIP identity."""
    inventory, manifest_hash = _inspect(backup, census)
    before = hash_file(archive)
    reopened = verify_export(archive)
    manifest = inventory.manifest()
    expected = {
        "schema": "aspex.container-export-verification.v1",
        "verified": True,
        "container": inventory.header,
        "inventory_sha256": hashlib.sha256(
            (json.dumps(manifest, indent=2) + "\n").encode()
        ).hexdigest(),
        "files": manifest["files"],
        "directories": manifest["directories"],
        "unreferenced_allocated_clusters": list(inventory.orphans),
        "raw_container_and_every_file_reopened": True,
        "deletion_authorized": False,
    }
    if reopened != expected or hash_file(archive) != before:
        raise ValueError("Existing export differs from the independently read full container")
    return _result(backup, census, archive, reopened, manifest_hash, *before)


def _result(
    backup: VerifiedBackup,
    census: CapturedInventory,
    archive: Path,
    reopened: dict[str, object],
    manifest_hash: str,
    size: int,
    digest: str,
) -> dict[str, object]:
    return {
        **reopened,
        "archive": str(archive.resolve(strict=True)),
        "archive_bytes": size,
        "archive_sha256": digest,
        "backup_receipt_sha256": backup.receipt_sha256,
        "logical_fat_manifest_sha256": manifest_hash,
        "native_inventory_sha256": census.summary["inventory_sha256"],
        "container_source": "independent-original-updater-logical-read",
        "active_self_exclusion_used_as_raw_backup": False,
        "complete_logical_tree_matches_container": True,
        "physical_device_acceptance": False,
        "device_writes_performed": False,
        "removal_authorized": False,
    }
