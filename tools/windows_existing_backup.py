"""User-confirmed existing raw backup, independently bound to a valid stock SB.

This preserves provenance gaps. It does not turn a saved file or a model run
into a physical acquisition or a physical whole-NAND restoration claim.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import ClassVar

from firmware.compatibility import check, profile_path
from firmware.delta_image import SECTOR_BYTES
from tools.json_data import decode_object, int_value, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, geometry
from tools.windows_backup import RAW_BYTES, BackupOwner, digest_string

PROVENANCE_SCHEMA = "aspex.windows.existing-user-backup.v1"
RESTORE_SCHEMA = "aspex.windows.original-sb-restore-proof.v1"
HASH_KEYS = ("device_instance_sha256", "physical_port_sha256", "physical_profile_sha256")
RAW_FORMAT = "ecc8-serial-4x512-data-9-parity-19-aux-9-parity"


def nonzero_sha(value: object) -> str:
    result = digest_string(value)
    if result == "0" * 64:
        raise ValueError("Missing evidence identity")
    return result


def original_extent(value: object) -> dict[str, object]:
    record = object_value(value)
    if set(record) != {"sha256", "bytes"}:
        raise ValueError("Original SB extent fields differ")
    nonzero_sha(record["sha256"])
    size = int_value(record["bytes"])
    if not 0 < size <= 8 * 1024 * 1024:
        raise ValueError("Original SB extent unsupported")
    return record


def restore_proof(
    raw: bytes, expected_sha256: str, provenance: dict[str, object]
) -> dict[str, object]:
    if hashlib.sha256(raw).hexdigest() != nonzero_sha(expected_sha256):
        raise ValueError("Retained restore proof differs")
    proof = decode_object(raw)
    if set(proof) != {
        "schema",
        "status",
        "revision",
        *HASH_KEYS,
        "valid_original_sb",
        "physical_restore_material",
        "normalized_nand_is_physical_restore",
        "physical_original_updater_contract_sha256",
        "system_replicas",
        "model_restore",
        "sector_bytes",
        "logical_table_hex",
        "maximum_modified_span_bytes",
        "restore_span_bytes",
    }:
        raise ValueError("Restore proof fields differ")
    if (
        proof["schema"] != RESTORE_SCHEMA
        or proof["revision"] != provenance["revision"]
        or any(proof[key] != provenance[key] for key in HASH_KEYS)
        or proof["valid_original_sb"] != provenance["valid_original_sb"]
        or proof["physical_restore_material"] != "original.sb"
        or proof["normalized_nand_is_physical_restore"] is not False
        or type(proof["sector_bytes"]) is not int
        or proof["sector_bytes"] != SECTOR_BYTES
    ):
        raise ValueError("Restore material, firmware, or device binding differs")
    if proof["status"] == "pending":
        if (
            proof["physical_original_updater_contract_sha256"] is not None
            or proof["system_replicas"] != []
            or proof["model_restore"] is not None
            or proof["logical_table_hex"] is not None
            or proof["maximum_modified_span_bytes"] is not None
            or proof["restore_span_bytes"] is not None
        ):
            raise ValueError("Pending restoration must not claim completed evidence")
        return proof
    if proof["status"] != "verified":
        raise ValueError("Unknown restoration state")
    nonzero_sha(proof["physical_original_updater_contract_sha256"])
    model = object_value(proof["model_restore"])
    if set(model) != {
        "revision",
        "run_receipt_sha256",
        "closed_nand_sha256",
        "normal_off_completed",
        "closed",
        "exit_code",
        "complete_system_readback",
        "restored_sb_sha256",
    } or (
        type(model["revision"]) is not int
        or model["revision"] != provenance["revision"]
        or model["normal_off_completed"] is not True
        or model["closed"] is not True
        or type(model["exit_code"]) is not int
        or model["exit_code"] != 0
        or model["complete_system_readback"] is not True
        or model["restored_sb_sha256"] != object_value(provenance["valid_original_sb"])["sha256"]
    ):
        raise ValueError("Incomplete or different-revision model restoration")
    for key in ("run_receipt_sha256", "closed_nand_sha256", "restored_sb_sha256"):
        nonzero_sha(model[key])
    replicas = proof["system_replicas"]
    if not isinstance(replicas, list) or len(replicas) != 3:
        raise ValueError("Three exact logical system ranges required")
    extent = original_extent(provenance["valid_original_sb"])
    maximum = int_value(proof["maximum_modified_span_bytes"])
    if not 0 < maximum <= MAX_SPAN:
        raise ValueError("Invalid maximum historically modified span")
    span = (
        (max(maximum, int_value(extent["bytes"])) + SECTOR_BYTES - 1) // SECTOR_BYTES
    ) * SECTOR_BYTES
    if type(proof["restore_span_bytes"]) is not int or proof["restore_span_bytes"] != span:
        raise ValueError("Restoration must cover the complete maximum modified span")
    table_hex = str_value(proof["logical_table_hex"])
    table = bytes.fromhex(table_hex)
    if table.hex() != table_hex:
        raise ValueError("Noncanonical logical-drive table")
    actual_drives = geometry(table, span)
    sectors = span // SECTOR_BYTES
    drives: set[int] = set()
    for tag, value in zip((0x70, 0x60, 0x50), replicas, strict=True):
        item = object_value(value)
        if set(item) != {"tag", "drive", "start_sector", "sector_count", "full_readback_sha256"}:
            raise ValueError("Logical range fields differ")
        if (
            type(item["tag"]) is not int
            or item["tag"] != tag
            or type(item["drive"]) is not int
            or not 0 <= int_value(item["drive"]) <= 255
            or type(item["start_sector"]) is not int
            or item["start_sector"] != 0
            or type(item["sector_count"]) is not int
            or item["sector_count"] != sectors
        ):
            raise ValueError("Not an exact original-SB logical replica range")
        drive = int_value(item["drive"])
        if actual_drives[tag] != drive:
            raise ValueError("Restore range drive differs from exact logical table")
        if drive in drives:
            raise ValueError("Duplicate system drive")
        drives.add(drive)
        nonzero_sha(item["full_readback_sha256"])
    return proof


def verify_existing_content(
    provenance_raw: bytes,
    expected_sha256: str,
    admission: dict[str, object],
    bindings: dict[str, str],
    restore_raw: bytes,
    original: bytes,
    read: Callable[[int], bytes],
) -> dict[str, object]:
    if hashlib.sha256(provenance_raw).hexdigest() != nonzero_sha(expected_sha256):
        raise ValueError("Existing-backup provenance differs")
    provenance = decode_object(provenance_raw)
    if set(provenance) != {
        "schema",
        "file",
        "raw_bytes",
        "raw_sha256",
        "raw_format",
        "revision",
        "nand_id",
        "chipid",
        *HASH_KEYS,
        "user_confirmation_sha256",
        "acquisition_log_available",
        "two_independent_reads_proven",
        "valid_original_sb",
        "restore_proof_sha256",
    }:
        raise ValueError("Existing-backup provenance fields differ")
    if (
        provenance["schema"] != PROVENANCE_SCHEMA
        or provenance["file"] != "Rev17818.bin"
        or type(provenance["raw_bytes"]) is not int
        or provenance["raw_bytes"] != RAW_BYTES
        or provenance["raw_format"] != RAW_FORMAT
        or provenance["revision"] != admission["revision"]
        or type(provenance["revision"]) is not int
        or provenance["revision"] != 17818
        or provenance["nand_id"] != admission["nand_id"]
        or provenance["nand_id"] != "adf1001dadf1001d"
        or type(provenance["chipid"]) is not int
        or provenance["chipid"] != admission["chipid"]
        or provenance["chipid"] != 0x37B00002
        or provenance["acquisition_log_available"] is not False
        or provenance["two_independent_reads_proven"] is not False
    ):
        raise ValueError("Existing backup identity or provenance claim differs")
    # Admission.inspect validates the explicit current-Loader mode before this
    # retained-content check. Historical origin is not a permanent USB socket.
    mode = admission.get("connection_binding", "fixed")
    if mode not in ("fixed", "current-loader-connection"):
        raise ValueError("Unknown backup connection binding")
    origin = {key: nonzero_sha(provenance[key]) for key in HASH_KEYS}
    current = {key: nonzero_sha(bindings[key]) for key in HASH_KEYS}
    if origin["physical_profile_sha256"] != current["physical_profile_sha256"] or (
        mode == "fixed" and origin != current
    ):
        raise ValueError("Backup device, port, or profile differs")
    for key, binding in (
        ("raw_sha256", "backup_raw_sha256"),
        ("user_confirmation_sha256", "acquisition_evidence_sha256"),
        ("restore_proof_sha256", "stock_recovery_evidence_sha256"),
    ):
        if nonzero_sha(provenance[key]) != bindings[binding]:
            raise ValueError("Backup provenance evidence differs")
    revision = int_value(provenance["revision"])
    if (
        hashlib.sha256(profile_path(revision).read_bytes()).hexdigest()
        != bindings["physical_profile_sha256"]
    ):
        raise ValueError("Installed firmware profile differs")
    extent = original_extent(provenance["valid_original_sb"])
    if len(original) != extent["bytes"] or hashlib.sha256(original).hexdigest() != extent["sha256"]:
        raise ValueError("Original SB bytes differ")
    identity = check(original, revision=revision)
    if (
        identity["exact_original_image"] is not True
        or identity["sb_integrity_checks_valid"] is not True
    ):
        raise ValueError("Original SB gate did not validate exact stock image")
    proof = restore_proof(restore_raw, str_value(provenance["restore_proof_sha256"]), provenance)
    if (
        admission["operation"] in ("install-or-update", "restore-stock")
        and proof["status"] != "verified"
    ):
        raise ValueError("Original-SB restoration evidence is still pending")
    if proof["status"] == "verified":
        padded = hashlib.sha256(original)
        padding = int_value(proof["restore_span_bytes"]) - len(original)
        while padding:
            count = min(padding, 1024 * 1024)
            padded.update(b"\xff" * count)
            padding -= count
        replicas = proof["system_replicas"]
        assert isinstance(replicas, list)
        if any(
            object_value(item)["full_readback_sha256"] != padded.hexdigest() for item in replicas
        ):
            raise ValueError("Complete restore readback must equal original SB plus FF tail")
    raw = hashlib.sha256()
    remaining = RAW_BYTES
    while remaining:
        size = min(1024 * 1024, remaining)
        chunk = read(size)
        if len(chunk) != size:
            raise ValueError("Incomplete retained raw backup")
        raw.update(chunk)
        remaining -= size
    if raw.hexdigest() != provenance["raw_sha256"]:
        raise ValueError("Full retained raw backup differs")
    return {
        "schema": "aspex.windows.existing-backup-content.v1",
        "provenance_sha256": expected_sha256,
        "raw_sha256": raw.hexdigest(),
        "raw_bytes": RAW_BYTES,
        "valid_original_sb": extent,
        "restore_proof_sha256": provenance["restore_proof_sha256"],
        "restore_status": proof["status"],
        "system_replicas": proof["system_replicas"],
        "logical_table_hex": proof["logical_table_hex"],
        "maximum_modified_span_bytes": proof["maximum_modified_span_bytes"],
        "restore_span_bytes": proof["restore_span_bytes"],
        "acquisition_origin": origin,
        "current_connection": {"binding": mode, **current},
        "user_confirmed_existing_backup": True,
        "two_independent_reads_proven": False,
        "physical_acquisition_independently_proven": False,
        "normalized_nand_is_physical_restore": False,
    }


def bind_restore_to_job(saved: dict[str, object], table: bytes, span: int) -> None:
    if saved.get("schema") != "aspex.windows.existing-backup-content.v1":
        return
    if saved["restore_status"] != "verified":
        raise ValueError("Pending restoration cannot bind a physical write job")
    if saved["logical_table_hex"] != table.hex():
        raise ValueError("Actual logical table differs from restoration proof")
    if span > int_value(saved["maximum_modified_span_bytes"]) or span > int_value(
        saved["restore_span_bytes"]
    ):
        raise ValueError("Candidate exceeds the fully verified restoration span")
    geometry(table, int_value(saved["restore_span_bytes"]))


class ExistingBackupOwner(BackupOwner):
    MEMBERS: ClassVar[tuple[tuple[str, int, int], ...]] = (
        ("provenance.json", 1, 65536),
        ("Rev17818.bin", RAW_BYTES, RAW_BYTES),
        ("original.sb", 1, 8 * 1024 * 1024),
        ("restore-proof.json", 1, 65536),
    )
    EXACT_MEMBERS: ClassVar[bool] = True

    def verify_admitted(
        self, admission: dict[str, object], bindings: dict[str, str]
    ) -> dict[str, object]:
        if self.verified:
            raise OSError("Already streamed; no implicit retry")
        try:
            self.check()

            def whole(name: str) -> bytes:
                handle = self.files[name]
                return self.api.read(handle, self.api.identity(handle).size)

            result = verify_existing_content(
                whole("provenance.json"),
                bindings["backup_receipt_sha256"],
                admission,
                bindings,
                whole("restore-proof.json"),
                whole("original.sb"),
                lambda size: self.api.read_chunk(self.files["Rev17818.bin"], size),
            )
            self.check()
            self.verified = True
            return result
        except BaseException:
            self.failed = True
            raise
