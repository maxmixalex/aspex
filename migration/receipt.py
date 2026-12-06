"""Bind a verified migration to one closed model NAND before Bootstrap removal.

These receipts are reproducibility evidence, not signatures or permission to
flash a physical calculator. Model runner observations supply the flush and
shutdown facts; file content is independently checked here against the exact
recovery archive and original typed-file classifiers.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from firmware.compatibility import load_profile
from migration.archive import read_archive
from migration.plan import MigrationPlan, make_plan
from migration.snapshot import FileRecord, decode_snapshot
from migration.typed import PLATFORM_APP_NAME, is_platform_entry
from tools.json_data import load_object
from tools.model_checkpoint import NAND_BYTES

SCHEMA = "aspex.bootstrap-removal-model.v1"
TEMPLATE_SHA256 = "4557328b24474fd0de975665c052545f62912f8d7213bd78760cb9bcdbc0a195"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_transformed_inventory(
    plan: MigrationPlan, after: tuple[FileRecord, ...], purged: tuple[bytes, ...] = ()
) -> list[dict[str, str | int]]:
    if not plan.transformable:
        raise ValueError("The migration contains unclassified persistent roots")
    if (
        plan.mode == "uninstall"
        and not plan.remove_platform
        and any(is_platform_entry(item.original.name, item.original.data) for item in plan.files)
    ):
        raise ValueError("Full removal must explicitly remove the archived canonical Aspex entry")
    expected = {item.original.name_utf16: item for item in plan.files}
    if purged and plan.mode != "uninstall":
        raise ValueError("Upgrade preparation cannot delete original files")
    if len(set(purged)) != len(purged):
        raise ValueError("Duplicate cleanup selection")
    if (PLATFORM_APP_NAME.encode("utf-16le") in purged) != plan.remove_platform:
        raise ValueError(
            "Canonical platform removal requires its explicit matching plan and selection"
        )
    for name in purged:
        item = expected.get(name)
        if (
            item is None
            or item.changed
            or item.original.attributes & 0x1D
            or not (
                item.classification == "resource-file"
                or (
                    plan.remove_platform
                    and item.classification == "platform-entry-removal"
                    and is_platform_entry(item.original.name, item.original.data)
                )
            )
        ):
            raise ValueError(
                "Only explicitly selected archived resources or the canonical entry can be removed"
            )
        del expected[name]
    actual = {item.name_utf16: item for item in after}
    if len(actual) != len(after) or set(actual) != set(expected):
        raise ValueError("The migrated inventory has missing, additional or duplicate files")
    changed: list[dict[str, str | int]] = []
    for name, item in expected.items():
        observed = actual[name]
        if observed.data != item.replacement or observed.attributes != item.original.attributes:
            raise ValueError(
                f"Migrated file differs from its verified plan: {item.original.name!r}"
            )
        if item.changed:
            changed.append(
                {
                    "name_utf16_hex": name.hex(),
                    "before_bytes": len(item.original.data),
                    "before_sha256": item.original.sha256,
                    "after_bytes": len(observed.data),
                    "after_sha256": observed.sha256,
                }
            )
    verified = make_plan(after, plan.profile, plan.mode)
    if (
        not verified.transformable
        or any(item.changed for item in verified.files)
        or any(
            item.references or (plan.mode == "uninstall" and item.native_app_id is not None)
            for item in verified.files
        )
    ):
        raise ValueError("A native dispatch dependency remains in the migrated inventory")
    return changed


def create_model_receipt(
    *,
    archive: Path,
    before_capture: Path,
    after_capture: Path,
    stopped_nand: Path,
    base_image: Path,
    target_image: Path,
    cache_flush_status: int,
    media_flush_status: int,
    model_stopped: bool,
    normal_save_after_migration: bool,
) -> dict[str, object]:
    if cache_flush_status or media_flush_status or not model_stopped or normal_save_after_migration:
        raise ValueError(
            "Successful original flushes and a closed model without a later save are required"
        )
    if stopped_nand.stat().st_size != NAND_BYTES:
        raise ValueError("A closed raw NAND with the exact supported model geometry is required")
    plan, capture = read_archive(archive)
    if plan.mode != "uninstall":
        raise ValueError("Legacy upgrade preparation cannot authorize stock firmware restoration")
    profile = load_profile()
    if (
        plan.profile.image_sha256 != profile["original_sb_sha256"]
        or hashlib.sha256(plan.profile.function_template).hexdigest() != TEMPLATE_SHA256
        or plan.profile.configuration_tag != b"\x3c\0\0\0"
        or digest(target_image) != profile["original_sb_sha256"]
    ):
        raise ValueError("Only the pinned original Rev 19148 removal target is supported")
    before = decode_snapshot(before_capture.read_bytes())
    if before != tuple(item.original for item in plan.files):
        raise ValueError("The recovery archive does not contain the exact pre-migration inventory")
    after = decode_snapshot(after_capture.read_bytes())
    selected = capture.get("purge_names_utf16_hex", [])
    if not isinstance(selected, list) or any(not isinstance(name, str) for name in selected):
        raise TypeError("Invalid archived cleanup selection")
    purged = tuple(bytes.fromhex(name) for name in selected)
    changed = verify_transformed_inventory(plan, after, purged)
    result: dict[str, object] = {
        "schema": SCHEMA,
        "physical_device_test": False,
        "archive_sha256": digest(archive),
        "before_capture_sha256": digest(before_capture),
        "after_capture_sha256": digest(after_capture),
        "stopped_nand_sha256": digest(stopped_nand),
        "stopped_nand_bytes": stopped_nand.stat().st_size,
        "base_image_sha256": digest(base_image),
        "target_image_sha256": digest(target_image),
        "files": len(plan.files),
        "complete_typed_root_classification": True,
        "remaining_class15_apps": 0,
        "remaining_native_command_bindings": 0,
        "changed_files": changed,
        "cache_flush_status": cache_flush_status,
        "media_flush_status": media_flush_status,
        "model_stopped": True,
        "normal_save_after_migration": False,
        "inactive_native_files_retained": True,
        "retention_policy": "Exact AXRT/AXF banks, journals and private data remain as inert recovery data",
    }
    if purged:
        result["inactive_native_files_retained"] = False
        result["retention_policy"] = (
            "Only explicit archived cleanup selections were removed; all other files retained"
        )
        result["purged_files"] = [
            {
                "name_utf16_hex": row.original.name_utf16.hex(),
                "sha256": row.original.sha256,
                "bytes": len(row.original.data),
                "attributes": row.original.attributes,
            }
            for row in plan.files
            if row.original.name_utf16 in purged
        ]
    if plan.remove_platform:
        result["canonical_platform_entry_removed"] = True
    return result


def validate_model_receipt(
    receipt: Path,
    *,
    archive: Path,
    before_capture: Path,
    after_capture: Path,
    stopped_nand: Path,
    base_image: Path,
    target_image: Path,
) -> dict[str, object]:
    """Recompute every file gate and bind it to the update's actual input paths."""
    supplied = load_object(receipt)
    expected = create_model_receipt(
        archive=archive,
        before_capture=before_capture,
        after_capture=after_capture,
        stopped_nand=stopped_nand,
        base_image=base_image,
        target_image=target_image,
        cache_flush_status=0,
        media_flush_status=0,
        model_stopped=True,
        normal_save_after_migration=False,
    )
    if supplied != expected:
        raise ValueError(
            "The removal receipt does not match the closed NAND, inventories and archive"
        )
    return expected
