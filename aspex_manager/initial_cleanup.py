"""Prepare a typed-zero first-stage package from two complete independent reads.

This module only creates host files. The existing program qualification, fresh
resident inventory, device admission and updater gates still precede execution.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from aspex_manager.catalog_preparation import assess_saved
from finalizer.admission import original_layout, pack, parse, resident_layout
from finalizer.backup_inventory import CapturedInventory, VerifiedBackup
from finalizer.inventory_plan import actions, capsule
from finalizer.inventory_plan import encode as encode_inventory
from finalizer.loader_template import _component
from migration.maintenance import INTENT_NAMES, intent_record
from migration.maintenance_history import MaintenanceHistory
from migration.msc_format import (
    canonical_json,
    context_record,
    hash_file,
    open_regular,
    sync_directory,
)
from migration.plan import StockProfile
from migration.removal_protocol import ZERO, Binding, EvidenceKind, Phase, Record, chain, encode
from migration.resource_ownership import (
    RESOURCE_NAMES,
    initial_runtime_publication,
    inspect_resources,
)
from migration.snapshot import FileRecord
from tools.json_data import int_value, list_value, object_value, str_value

MAX_RESOURCE_BYTES = 256 * 1024 * 1024
MAX_IMAGE_BYTES = 16 * 1024 * 1024
NAND_BYTES = 138412032


def _read(path: Path, size: int, digest: str) -> bytes:
    with open_regular(path) as stream:
        data = stream.read(size + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Selected input changed after independent verification")
    return data


def _resource_files(backup: VerifiedBackup, census: CapturedInventory) -> tuple[FileRecord, ...]:
    """Read resource bytes only; Catalog separately inspects every typed root."""
    archived = {m.name: m for m in backup.members if not m.scope_id and not m.directory}
    forbidden = {"ASPEXALT.DAT", "AX3RET0.DAT", "AX3RET1.DAT"}
    reserved = {name.casefold(): name for name in (*RESOURCE_NAMES, *forbidden)}
    result: list[FileRecord] = []
    remaining = MAX_RESOURCE_BYTES
    for member in census.roots:
        name = member.name.decode("utf-16le", "surrogatepass")
        exact = reserved.get(name.casefold())
        if exact is None:
            continue
        if exact != name or name in forbidden:
            raise ValueError("Alternate or ambiguously named resources need their own cleanup")
        source = archived.get(member.name)
        if source is None or member.size > remaining:
            raise ValueError("Resource lacks its bounded exact archived identity")
        if name == "ASPEXUSB.DAT":
            path = census.active_container
        else:
            leaf = str_value(source.row.get("payload"))
            if leaf != f"{source.identity.ordinal:08x}.dat":
                raise ValueError("Resource payload is not the exact archive ordinal")
            path = backup.root / "native" / leaf
        data = _read(path, member.size, member.sha256.hex())
        remaining -= len(data)
        result.append(FileRecord(name, data, source.identity.attributes))
    return tuple(result)


def _maintenance_completion(
    backup: VerifiedBackup, files: tuple[FileRecord, ...]
) -> dict[str, object]:
    native = object_value(backup.receipt["native"])
    captured_context = object_value(native["context"])
    context = context_record(bytes.fromhex(str_value(captured_context["raw_context_hex"])))
    if context != captured_context:
        raise ValueError("Archive startup context changed after complete verification")
    records = [
        intent_record(item.data, revision=backup.revision)
        for item in files
        if item.name in INTENT_NAMES
    ]
    if len(records) != 2:
        raise ValueError("Complete independently captured maintenance pair required")
    latest = max(records, key=lambda r: int_value(r["sequence"]))
    for key in ("nonce_hex", "helper_bank", "helper_bytes", "helper_version", "helper_sha256"):
        if latest[key] != context[key]:
            raise ValueError("Maintenance record belongs to a different completed archive")
    phase, sequence = int_value(latest["phase"]), int_value(latest["sequence"])
    archive_sequence = int_value(context["sequence"])
    # The archive seals the ENTERED snapshot. A later COMPLETE publication may
    # be accepted only if its sequence and every immutable helper field match.
    # ENTERED is never relabeled terminal: complete.axc proves this archive's
    # completed read, while native writer exclusion is established next boot.
    if (phase, sequence) not in ((3, archive_sequence), (4, archive_sequence + 1)):
        raise ValueError("Maintenance is not this archive's exact entered/completed request")
    return {
        "archive_context": context,
        "complete_sha256": native["complete_sha256"],
        "stream_sha256": native["stream_sha256"],
        "actual_intent_phase": phase,
        "actual_intent_sequence": sequence,
        "native_terminal_record": phase == 4,
        "complete_archive_verified": True,
        "normal_save_verified": False,
        "resident_writer_exclusion_verified": False,
    }


def _ready(
    segments: dict[Binding, bytes],
    action_wires: Sequence[bytes],
    *,
    original_sha256: str,
    transaction: bytes,
    capture_sequence: int,
    boot_sequence: int,
) -> tuple[Record, tuple[bytes, ...]]:
    """Derive each actual host preparation transition without a fictitious link."""
    values = [ZERO] * 13
    for binding in (
        Binding.ACTIVE_IDENTITY,
        Binding.FINALIZER_IMAGE,
        Binding.STARTUP_WITNESS,
    ):
        values[binding] = hashlib.sha256(segments[binding]).digest()
    values[Binding.ORIGINAL_IMAGE] = bytes.fromhex(original_sha256)
    current = Record(1, Phase.PREPARING, transaction, 0, boot_sequence, 0, 0, tuple(values))
    prefix = [encode(current)]
    # The native journal durably creates both PREPARING slots before capture.
    # Match that second checkpoint without publishing capture fields early.
    values[Binding.PREVIOUS_RECORD] = hashlib.sha256(prefix[-1]).digest()
    following = replace(current, generation=2, hashes=tuple(values))
    if chain(current, following) != EvidenceKind.NONE:
        raise ValueError("Initial checkpoint cannot supply native mutation evidence")
    prefix.append(encode(following))
    current = following
    stages = (
        (Phase.CAPTURED, (Binding.PLAN, Binding.NATIVE_CAPTURE, Binding.SEMANTIC_HEADER)),
        (Phase.BACKUP_VERIFIED, (Binding.BACKUP_RECEIPT,)),
        (Phase.AUTHORIZED, (Binding.INITIAL_AUTHORIZATION,)),
        (Phase.DATA_VERIFIED, ()),
        (Phase.FINAL_PURGE_READY, (Binding.EXPECTED_CAPSULE,)),
    )
    for phase, added in stages:
        values = list(current.hashes)
        values[Binding.PREVIOUS_RECORD] = hashlib.sha256(prefix[-1]).digest()
        if phase == Phase.DATA_VERIFIED:
            if not action_wires or any(len(wire) != 320 for wire in action_wires):
                raise ValueError("Exact resource action sequence required")
            values[Binding.TERMINAL_INVENTORY] = action_wires[-1][160:192]
        if phase == Phase.FINAL_PURGE_READY:
            segments[Binding.EXPECTED_CAPSULE] = capsule(current, action_wires)
        for binding in added:
            values[binding] = hashlib.sha256(segments[binding]).digest()
        following = replace(
            current,
            generation=current.generation + 1,
            phase=phase,
            capture_sequence=capture_sequence,
            total=len(action_wires),
            hashes=tuple(values),
        )
        if chain(current, following) != EvidenceKind.NONE:
            raise ValueError("Preparation cannot supply native mutation evidence")
        prefix.append(encode(following))
        current = following
    return current, tuple(prefix)


def _publish(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        if stream.write(data) != len(data):
            raise OSError("Short cleanup preparation write")
        stream.flush()
        os.fsync(stream.fileno())
    if hash_file(path) != (len(data), hashlib.sha256(data).hexdigest()):
        raise ValueError("Reopened cleanup preparation differs")


def prepare(
    backup: VerifiedBackup,
    census: CapturedInventory,
    container_export: dict[str, object],
    *,
    original_image: Path,
    installed_image: Path,
    component: Path,
    recovery_nand: Path,
    selected_resources: Sequence[str],
    transaction: bytes,
    boot_sequence: int,
    output: Path,
    maintenance_history: MaintenanceHistory | None = None,
) -> dict[str, object]:
    """Create immutable input for separately admitted first-stage execution."""
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new initial-cleanup directory")
    if output.resolve().is_relative_to(backup.root) or backup.root.is_relative_to(output.resolve()):
        raise ValueError("Keep cleanup output separate from the immutable backup")
    original_size, original_sha = hash_file(original_image)
    installed_size, installed_sha = hash_file(installed_image)
    if not 0 < original_size <= installed_size <= MAX_IMAGE_BYTES:
        raise ValueError("Original or selected installed image exceeds the supported extent")
    profile = StockProfile.from_image(_read(original_image, original_size, original_sha))
    catalog = assess_saved(backup, profile)
    if catalog["saved_typed_dependencies_zero"] is not True:
        raise ValueError(
            "Original saved files still require typed cleanup: " + str(catalog["blockers"])
        )
    inventory = encode_inventory(census.roots, tree=census.tree)
    inventory_sha = hashlib.sha256(inventory).hexdigest()
    summary = census.summary
    if (
        inventory != census.inventory
        or summary.get("schema") != "aspex.original-logical-census.v1"
        or summary.get("revision") != backup.revision
        or summary.get("backup_receipt_sha256") != backup.receipt_sha256
        or summary.get("inventory_sha256") != inventory_sha
        or summary.get("all_native_directory_censuses_matched") is not True
        or summary.get("active_container_independently_reopened") is not True
        or summary.get("device_writes_performed") is not False
        or summary.get("removal_authorized") is not False
    ):
        raise ValueError("Complete actual logical inventory must match the selected backup")
    files = _resource_files(backup, census)
    if maintenance_history is not None:
        maintenance_history.check_capture(backup.revision, summary)
    ownership = inspect_resources(
        files,
        revision=backup.revision,
        maintenance_history=maintenance_history,
        initial_runtime=initial_runtime_publication(files, revision=backup.revision),
    )
    resources = [object_value(item) for item in list_value(ownership["resources"])]
    selected = {str_value(item["name"]) for item in resources}
    if set(selected_resources) != selected or len(selected_resources) != len(selected):
        raise ValueError("Explicit selection must exactly match the proved platform resources")
    completion = _maintenance_completion(backup, files)
    exported = object_value(container_export.get("container"))
    export_path = Path(str_value(container_export.get("archive")))
    if (
        container_export.get("schema") != "aspex.container-export-verification.v1"
        or container_export.get("verified") is not True
        or container_export.get("raw_container_and_every_file_reopened") is not True
        or container_export.get("unreferenced_allocated_clusters") != []
        or container_export.get("backup_receipt_sha256") != backup.receipt_sha256
        or container_export.get("native_inventory_sha256") != inventory_sha
        or container_export.get("complete_logical_tree_matches_container") is not True
        or container_export.get("device_writes_performed") is not False
        or container_export.get("removal_authorized") is not False
        or exported.get("sha256") != ownership["container_requires_export_sha256"]
        or hash_file(export_path)
        != (container_export.get("archive_bytes"), container_export.get("archive_sha256"))
    ):
        raise ValueError("Exact independent complete container export required")
    component_receipt, component_raw, code = _component(component, backup.revision)
    if len(census.roots) > int_value(component_receipt["native_member_capacity"]) or len(
        census.tree
    ) > int_value(component_receipt["native_tree_capacity"]):
        raise ValueError("Current inventory exceeds the frozen native component capacity")
    native = object_value(backup.receipt["native"])
    context = object_value(completion["archive_context"])
    recovery_size, recovery_sha = hash_file(recovery_nand)
    if recovery_size != NAND_BYTES:
        raise ValueError("A complete separately retained raw recovery NAND is required")
    receipt_path = backup.root / "receipt.json"
    receipt_size, receipt_sha = hash_file(receipt_path)
    if receipt_sha != backup.receipt_sha256 or not 0 < receipt_size <= 1024 * 1024:
        raise ValueError("Selected complete backup receipt changed")
    recovery = {
        "schema": container_export["schema"],
        "archive_bytes": container_export["archive_bytes"],
        "archive_sha256": container_export["archive_sha256"],
        "container": exported,
        "logical_fat_manifest_sha256": container_export["logical_fat_manifest_sha256"],
        "native_inventory_sha256": inventory_sha,
        "raw_container_and_every_file_reopened": True,
        "complete_logical_tree_matches_container": True,
    }
    authorization = {
        "schema": "aspex.initial-cleanup-selection.v1",
        "selected_resources": list(selected_resources),
        "backup_receipt_sha256": receipt_sha,
        "inventory_sha256": inventory_sha,
        "container_export_sha256": container_export["archive_sha256"],
        "component_receipt_sha256": hashlib.sha256(component_raw).hexdigest(),
        "installed_image_sha256": installed_sha,
        "recovery_nand_sha256": recovery_sha,
        "saved_typed_dependencies_zero": True,
        "separate_deployment_admission_required": True,
        "physical_device_acceptance": False,
    }
    segments = {
        Binding.PLAN: inventory,
        Binding.NATIVE_CAPTURE: canonical_json(
            {
                "schema": "aspex.initial-cleanup-native-binding.v1",
                "census": summary,
                "native_stream_sha256": native["stream_sha256"],
                "backup_receipt_sha256": receipt_sha,
            }
        ),
        Binding.SEMANTIC_HEADER: canonical_json(recovery),
        Binding.BACKUP_RECEIPT: _read(receipt_path, receipt_size, receipt_sha),
        Binding.ACTIVE_IDENTITY: canonical_json(ownership),
        Binding.FINALIZER_IMAGE: code,
        Binding.STARTUP_WITNESS: canonical_json(completion),
        Binding.INITIAL_AUTHORIZATION: canonical_json(authorization),
    }
    wires = actions(census.roots, tree=census.tree)
    if len(wires) != len(selected):
        raise ValueError("Native purge actions differ from the explicit owned selection")
    ready, prefix = _ready(
        segments,
        wires,
        original_sha256=original_sha,
        transaction=transaction,
        capture_sequence=int_value(context["sequence"]),
        boot_sequence=boot_sequence,
    )
    package = pack(
        ready,
        segments,
        original_bytes=original_size,
        installed_bytes=installed_size,
        installed_sha256=installed_sha,
        source_nand_sha256=recovery_sha,
    )
    admission = parse(package)
    original_layout(admission)
    layout = resident_layout(admission, len(package))
    output.mkdir(parents=True, exist_ok=False)
    _publish(output / "admission.bin", package)
    _publish(output / "preparation-records.bin", b"".join(prefix))
    result: dict[str, object] = {
        "schema": "aspex.manager.initial-cleanup-preparation.v1",
        "firmware_revision": backup.revision,
        "admission_sha256": admission.sha256,
        "admission_bytes": len(package),
        "component_sha256": admission.code["sha256"],
        "inventory_sha256": inventory_sha,
        "backup_receipt_sha256": receipt_sha,
        "container_export_sha256": container_export["archive_sha256"],
        "recovery_nand_sha256": recovery_sha,
        "preparation_records_sha256": hashlib.sha256(b"".join(prefix)).hexdigest(),
        "root_files": len(census.roots),
        "tree_members": len(census.tree),
        "typed_actions": 0,
        "resource_actions": len(wires),
        "resident_bytes": layout.resident_bytes,
        "immutable_image_bytes_reused": layout.image_bytes,
        "actual_maintenance_phase": completion["actual_intent_phase"],
        "normal_save_verified": False,
        "device_writes_performed": False,
        "removal_authorized": False,
        "physical_device_acceptance": False,
        "next_step": "Qualify the exact immutable program and obtain separate deployment admission.",
    }
    _publish(output / "preparation.json", canonical_json(result) + b"\n")
    sync_directory(output)
    return result
