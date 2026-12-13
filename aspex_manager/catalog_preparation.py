"""Assess saved Catalog dependencies without deleting or changing device data."""

from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path

from finalizer.backup_inventory import ArchivedMember, VerifiedBackup, load_backup
from finalizer.inventory_tree import _opaque
from firmware.layout import LAYOUTS
from migration.msc_format import open_regular
from migration.msc_v2_records import LFN, LFN_OFFSETS, UNRESOLVED_LFN, derive_lfn
from migration.plan import StockProfile, make_plan, stock_revision, verified_stock_profile
from migration.snapshot import FileRecord
from migration.typed import PLATFORM_APP_NAME, is_platform_entry, migrate_settings
from tools.json_data import str_value

MAX_TYPED_BYTES = 64 * 1024 * 1024
TYPED_SUFFIXES = (".hpapp", ".hpappprgm", ".hpprgm", ".hplist", ".hpmat", ".hpgraph")
COMPANIONS = ("Aspex.hpappnote", "Aspex.hpappprgm")


def _payload(backup: VerifiedBackup, member: ArchivedMember, remaining: int) -> bytes:
    leaf = str_value(member.row.get("payload"))
    if leaf != f"{member.identity.ordinal:08x}.dat" or member.identity.size > remaining:
        raise ValueError("Catalog payload exceeds its indexed file or bounded assessment")
    with open_regular(backup.root / "native" / leaf) as stream:
        data = stream.read(member.identity.size + 1)
    if (
        len(data) != member.identity.size
        or hashlib.sha256(data).hexdigest() != member.row["sha256"]
    ):
        raise ValueError("Catalog payload changed after complete backup verification")
    return data


def _classification_name(member: ArchivedMember) -> str:
    if member.identity.chain_status != UNRESOLVED_LFN:
        return member.name.decode("utf-16le", "surrogatepass")
    slots = tuple(slot.raw for slot in member.identity.slots if slot.role == LFN)
    status, _, reason = derive_lfn(member.identity.slots[0].raw, slots)
    if status != UNRESOLVED_LFN or not _opaque(slots, reason):
        raise ValueError("unresolved original name has no supported raw LFN classification")
    units = [struct.unpack_from("<H", slot, at)[0] for slot in slots for at in LFN_OFFSETS]
    if 0 in units:
        units = units[: units.index(0)]
    name = struct.pack("<" + "H" * len(units), *units).decode("utf-16le", "surrogatepass")
    stem, separator, suffix = name.rpartition(".")
    if not stem or not separator or re.fullmatch(r"[A-Za-z0-9]+", suffix) is None:
        raise ValueError("unresolved original name has no unambiguous raw LFN suffix")
    # These code units select a typed parser only. The verified archive still
    # identifies and opens this file by its SFN; no long-name resolution occurs.
    return name


def assess_saved(backup: VerifiedBackup, profile: StockProfile) -> dict[str, object]:
    """Classify an already verified backup; no repeated archive scan or device I/O."""
    verified_stock_profile(profile)
    if stock_revision(profile.image_sha256) != backup.revision:
        raise ValueError("Catalog profile differs from the verified archive revision")
    files: list[FileRecord] = []
    rows: dict[str, ArchivedMember] = {}
    blockers: list[str] = []
    opaque: list[dict[str, object]] = []
    remaining = MAX_TYPED_BYTES
    for member in backup.members:
        # Child files with the same name are user data, not root Catalog objects.
        if member.scope_id or member.directory or member.row["kind"] != "file":
            continue
        try:
            name = _classification_name(member)
        except ValueError as error:
            blockers.append(f"Root slot {member.identity.sfn_slot}: {error}")
            continue
        lowered = name.casefold()
        if any(existing.casefold() == lowered for existing in rows):
            blockers.append(
                f"Root slot {member.identity.sfn_slot} has an ambiguous classification name"
            )
            continue
        if member.identity.chain_status == UNRESOLVED_LFN:
            opaque.append(
                {
                    "raw_identity_sha256": member.identity.sha256.hex(),
                    "lookup_name_utf16_hex": member.name.hex(),
                    "classification_name_utf16_hex": name.encode("utf-16le", "surrogatepass").hex(),
                    "suffix": name.rpartition(".")[2].casefold(),
                    "long_name_resolved": False,
                    "rename_authorized": False,
                    "deletion_authorized": False,
                }
            )
        rows[name] = member
        if lowered != "calc.settings" and not lowered.endswith(TYPED_SUFFIXES):
            continue
        data = _payload(backup, member, remaining)
        remaining -= len(data)
        files.append(FileRecord(name, data, member.identity.attributes))
    platform = next((item for item in files if is_platform_entry(item.name, item.data)), None)
    plan = make_plan(tuple(files), profile, remove_platform=platform is not None)
    blockers.extend(plan.blockers)
    companions = [name for name in rows if name.casefold() in {x.casefold() for x in COMPANIONS}]
    if platform is not None and companions:
        blockers.append("Aspex companion Notes or Programs are user data; do not delete the App")
    if any(name.casefold() == PLATFORM_APP_NAME.casefold() for name in rows) and platform is None:
        blockers.append("The Aspex App is not the exact canonical platform entry")
    transformations: list[dict[str, object]] = []
    dependencies: list[dict[str, object]] = []
    for item in plan.files:
        if item.native_app_id is not None or item.references:
            dependencies.append(
                {
                    "name": item.original.name,
                    "native_app_id": item.native_app_id,
                    "command_bindings": list(item.references),
                }
            )
        if item.changed or item.classification == "platform-entry-removal":
            transformations.append(
                {
                    "name": item.original.name,
                    "classification": item.classification,
                    "before_sha256": item.original.sha256,
                    "command_bindings": list(item.references),
                }
            )
    other_changes = [
        item.original.name
        for item in plan.files
        if item.references
        or (item.native_app_id is not None and item.classification != "platform-entry-removal")
        or (item.changed and item.classification != "stock-settings")
    ]
    if other_changes:
        blockers.append(
            "Catalog deletion alone cannot remove native dependencies in: "
            + ", ".join(other_changes)
        )
    selected: dict[str, object] | None = None
    if platform is not None:
        member = rows[platform.name]
        if platform.attributes != 0x20:
            blockers.append("The canonical platform App has unexpected original attributes")
        settings = next(
            (item for item in plan.files if item.classification == "stock-settings"), None
        )
        if settings is not None:
            names = migrate_settings(
                settings.original.data, profile.configuration_tag
            ).workspace_names
            if len(names) < 2 or names.count("Aspex") != 1:
                blockers.append("The saved Catalog must contain exact Aspex and another App")
        selected = {
            "catalog_name": "Aspex",
            "file_name": platform.name,
            "name_utf16_hex": platform.name_utf16.hex(),
            "bytes": len(platform.data),
            "sha256": platform.sha256,
            "raw_identity_sha256": member.identity.sha256.hex(),
            "sfn_slot": member.identity.sfn_slot,
            "sfn_token": list(member.identity.slots[0].token),
        }
    typed_zero = not blockers and not dependencies and not transformations
    catalog_only = platform is not None and not blockers
    return {
        "schema": "aspex.manager.catalog-preparation.v1",
        "backup_directory": str(backup.root),
        "backup_receipt_sha256": backup.receipt_sha256,
        "firmware_revision": backup.revision,
        "canonical_platform_entry": selected,
        "native_dependencies": dependencies,
        "required_typed_changes": transformations,
        "opaque_name_classifications": opaque,
        "blockers": blockers,
        "catalog_only_candidate": catalog_only,
        "saved_typed_dependencies_zero": typed_zero,
        "normal_save_verified": False,
        "ordinary_catalog_path_model_verified": False,
        "device_writes_performed": False,
        "conversion_authorized": False,
        "removal_authorized": False,
        "physical_device_acceptance": False,
        "preparation_steps": [
            "Keep this complete external backup and its receipt hash.",
            "Before deleting anything, stage the matching archive helper in Shell and confirm its next-startup request.",
            "After the separately accepted preparation is selected, use the original Apps screen to delete only the exact Aspex entry identified above.",
            "Return directly to original Home and perform normal OFF/save. Reopening Apps or Shell can recreate Aspex.",
            "At cold startup, enter the already staged maintenance helper directly, export, and copy and verify the new complete archive.",
            "Check that new archive again. Any recreated Aspex, native App, compiled command binding or unknown typed layout prevents a typed-zero result.",
        ]
        if catalog_only
        else [],
        "next_step": (
            "Saved typed files have no classified native dependency. This does not prove current device state, normal SAVE or permission to remove files."
            if typed_zero
            else "Review the exact dependencies and preparation blockers. Manager has not deleted or transformed any file."
        ),
    }


def prepare_catalog(backup: Path, receipt_sha256: str) -> dict[str, object]:
    """Verify a complete v4 backup and classify its actual saved root objects."""
    if re.fullmatch(r"[0-9a-f]{64}", receipt_sha256) is None:
        raise ValueError("Enter the exact lowercase archive receipt SHA-256")
    saved = load_backup(backup, receipt_sha256)
    with open_regular(saved.root / "native" / "template.dat") as stream:
        template = stream.read(401)
    profile = StockProfile(LAYOUTS[saved.revision].original_sha256, template, b"\x3c\0\0\0")
    return assess_saved(saved, profile)
