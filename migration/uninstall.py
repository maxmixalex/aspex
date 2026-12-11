"""Reviewable complete-removal plan and evidence-bound original-image restore CLI.

This module never writes a calculator, deletes a user file, or supplies firmware.
The original updater remains the only system-image writer in the existing model
workflow. Physical-device removal still requires its own acceptance evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from migration.archive import read_archive
from migration.maintenance import MAINTENANCE_NAMES, inspect_maintenance_files
from migration.plan import stock_revision, verified_stock_profile
from migration.receipt import create_model_receipt, digest, validate_model_receipt
from migration.typed import PLATFORM_APP_NAME, is_platform_entry
from tools.json_data import bool_value, int_value, load_object

# Exact storage roles are review hints, never permission to delete by prefix.
STORAGE_ROLES = {
    "ASPEXUSB.DAT": "primary FAT container and capacity selector anchor",
    "ASPEXALT.DAT": "alternate FAT container from a verified legacy expansion",
    "AX3MIG0.DAT": "migration authorization journal slot 0",
    "AX3MIG1.DAT": "migration authorization journal slot 1",
    "AX3RET0.DAT": "retirement backup-identity ledger slot 0",
    "AX3RET1.DAT": "retirement backup-identity ledger slot 1",
}


def removal_plan(archive: Path) -> dict[str, object]:
    plan, capture = read_archive(archive)
    maintenance = inspect_maintenance_files(
        tuple(item.original for item in plan.files),
        revision=stock_revision(plan.profile.image_sha256),
    )
    blockers = list(plan.blockers)
    if plan.mode != "uninstall":
        blockers.append("A legacy upgrade archive cannot authorize full uninstallation")
    if not plan.remove_platform and any(
        is_platform_entry(item.original.name, item.original.data) for item in plan.files
    ):
        blockers.append(f"Explicitly select archived {PLATFORM_APP_NAME} for complete removal")
    original = plan.profile.image_sha256
    try:
        verified_stock_profile(plan.profile)
    except ValueError as error:
        blockers.append(str(error))
    changes = []
    removals = []
    retained = []
    for item in plan.files:
        row = {
            "name": item.original.name,
            "name_utf16_hex": item.original.name_utf16.hex(),
            "attributes": item.original.attributes,
            "bytes": len(item.original.data),
            "before_sha256": item.original.sha256,
        }
        if item.classification == "platform-entry-removal":
            removals.append({**row, "classification": item.classification})
        elif item.changed:
            changes.append(
                {
                    **row,
                    "classification": item.classification,
                    "after_bytes": len(item.replacement),
                    "after_sha256": hashlib.sha256(item.replacement).hexdigest(),
                    "native_app_id": item.native_app_id,
                    "command_bindings": list(item.references),
                }
            )
        else:
            retained.append(row)
    return {
        "schema": "aspex.complete-uninstall-plan.v1",
        "archive_sha256": digest(archive),
        "original_target_sha256": original,
        "files": len(plan.files),
        "typed_transformations": changes,
        "explicit_typed_removals": removals,
        "retained_files": retained,
        "known_storage_roles": [
            {"name": item.original.name, "role": STORAGE_ROLES[item.original.name]}
            for item in plan.files
            if item.original.name in STORAGE_ROLES
        ],
        "maintenance_storage": list(maintenance.values()),
        "blockers": blockers,
        "file_transformations_available": not blockers,
        "device_writes_performed": False,
        "physical_device_acceptance": False,
        "capture_receipt": capture,
        "policy": {
            "preserve_all_original_bytes_in_archive": True,
            "preserve_fat_containers_and_private_data": True,
            "delete_by_filename_prefix": False,
            "replace_native_apps_with_original_function_placeholders": True,
            "remove_exact_archived_platform_entry": plan.remove_platform,
            "unbind_native_calls_in_programs_history_and_ans": True,
            "preserve_program_source_and_symbols": True,
            "normal_save_after_transformation": False,
        },
        "steps": [
            {
                "id": "archive",
                "require": "Reopen and verify this exact recovery archive before mutation",
            },
            {
                "id": "inventory",
                "require": "Current complete original inventory must equal archived originals",
            },
            {
                "id": "transform",
                "require": "Apply only the listed typed replacements through original file APIs",
            },
            {
                "id": "verify",
                "require": "Recapture all files; require exact planned bytes/attributes and zero native dependencies",
            },
            {"id": "flush", "require": "Observe zero original cache and NAND-media flush statuses"},
            {
                "id": "stop",
                "require": "Close the model without any intervening ordinary SAVE of old live state",
            },
            {
                "id": "receipt",
                "require": "Bind archive, before/after captures, closed NAND, base and pinned original target hashes",
            },
            {
                "id": "restore",
                "require": "Run the original system-only updater with the verified removal receipt",
            },
            {
                "id": "cold_boot",
                "require": "Boot pristine stock, validate ordinary user content, save, and cold boot again",
            },
        ],
    }


def cleanup_selection(archive: Path, names: list[str]) -> dict[str, object]:
    """Select backed-up resources or the independently proved canonical entry."""
    plan, _ = read_archive(archive)
    if plan.mode != "uninstall" or not plan.transformable:
        raise ValueError("A fully classified uninstall archive is required")
    if not names or len(names) > 64 or len(names) != len(set(names)):
        raise ValueError("Select between 1 and 64 distinct exact filenames")
    files = {row.original.name: row for row in plan.files}
    revision = stock_revision(plan.profile.image_sha256)
    maintenance = inspect_maintenance_files(
        tuple(row.original for row in plan.files),
        revision=revision,
    )
    selected = []
    for name in names:
        row = files.get(name)
        if (
            row is None
            or row.original.attributes & 0x1D
            or (
                row.classification != "resource-file"
                and not is_platform_entry(row.original.name, row.original.data)
            )
        ):
            raise ValueError(f"Cannot remove an absent, typed or protected file: {name!r}")
        if name in MAINTENANCE_NAMES:
            if revision is None:
                raise ValueError(
                    "Maintenance selection requires an exact original firmware profile"
                )
            if not maintenance[name]["eligible_for_explicit_cleanup"]:
                raise ValueError(f"Cannot identify the exact maintenance file: {name!r}")
        selected.append(
            {
                "name": name,
                "name_utf16_hex": row.original.name_utf16.hex(),
                "bytes": len(row.original.data),
                "sha256": row.original.sha256,
                "attributes": row.original.attributes,
                **({"maintenance_ownership": maintenance[name]} if name in maintenance else {}),
            }
        )
    return {
        "schema": "aspex.uninstall-selection.v1",
        "source_archive_sha256": digest(archive),
        "names_utf16_hex": [row["name_utf16_hex"] for row in selected],
        "files": selected,
        "selection_policy": "Explicit archived resources or proved canonical entry; no inferred prefix ownership",
    }


def write_json_new(path: Path, value: dict[str, object]) -> None:
    """Publish durable JSON without replacing an earlier recovery/evidence file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError("Choose a new output filename; existing evidence is never replaced")
    descriptor, temporary = tempfile.mkstemp(prefix=".aspex-uninstall-", dir=path.parent)
    staging = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.link(staging, path)
        if os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        staging.unlink(missing_ok=True)


def removal_receipt(
    *,
    archive: Path,
    before: Path,
    after: Path,
    nand: Path,
    base_image: Path,
    stock_image: Path,
    observations: Path,
) -> dict[str, object]:
    observed = load_object(observations)
    if observed.get("schema") != "aspex.uninstall-observations.v1":
        raise ValueError("Expected an explicit uninstall observations record")
    # These are observed original-model lifecycle facts, not defaults inferred
    # from the existence of an output file or a matching image checksum.
    return create_model_receipt(
        archive=archive,
        before_capture=before,
        after_capture=after,
        stopped_nand=nand,
        base_image=base_image,
        target_image=stock_image,
        cache_flush_status=int_value(observed["cache_flush_status"], "cache flush status"),
        media_flush_status=int_value(observed["media_flush_status"], "media flush status"),
        model_stopped=bool_value(observed["model_stopped"], "model stopped"),
        normal_save_after_migration=bool_value(
            observed["normal_save_after_migration"], "normal save after migration"
        ),
    )


def check_removal_receipt(
    receipt: Path,
    *,
    archive: Path,
    before: Path,
    after: Path,
    nand: Path,
    base_image: Path,
    stock_image: Path,
) -> dict[str, object]:
    return validate_model_receipt(
        receipt,
        archive=archive,
        before_capture=before,
        after_capture=after,
        stopped_nand=nand,
        base_image=base_image,
        target_image=stock_image,
    )
