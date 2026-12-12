"""Recognize exact archived maintenance records without inferring prefix ownership."""

from __future__ import annotations

import struct
import zlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from migration.maintenance_history import MaintenanceHistory

from migration.snapshot import FileRecord, validate_inventory
from runtime.tools.axf import parse

INTENT_NAMES = ("AXMI0.dat", "AXMI1.dat")
HELPER_NAMES = ("AXMH0.axf", "AXMH1.axf")
MAINTENANCE_NAMES = frozenset((*INTENT_NAMES, *HELPER_NAMES))
ARCHIVE_APP_ID = 0x41584447
MAINTENANCE_CAPABILITIES = 1 | 2 | 32 | 256 | 1024 | 4096


def intent_record(data: bytes, *, revision: int | None = None) -> dict[str, int | str]:
    """Validate the same fixed AMI1 identity as Bootstrap, including its CRC."""
    if len(data) != 160:
        raise ValueError("Maintenance intent must contain exactly 160 bytes")
    fields = struct.unpack_from("<12I", data)
    if (
        fields[:3] != (0x31494D41, 1, 160)
        or not fields[3]
        or not 1 <= fields[4] <= 6
        or fields[5] != 1
        or fields[6] not in (19148, 17818)
        or (revision is not None and fields[6] != revision)
        or not 128 <= fields[7] <= 0x7FFFFFFF
        or not 0x30000 <= fields[8] <= 0x7FFFFFFF
        or fields[9] > 1
        or fields[10] != 0x30000
        or fields[11]
        or not any(data[48:64])
        or not any(data[64:96])
        or any(data[96:128])
        or any(data[132:156])
        or struct.unpack_from("<I", data, 156)[0] != zlib.crc32(data[:156])
    ):
        raise ValueError("Maintenance intent identity, reserved fields or CRC differs")
    return {
        **({"firmware_revision": fields[6]} if fields[6] != 19148 else {}),
        "sequence": fields[3],
        "phase": fields[4],
        "helper_bytes": fields[7],
        "helper_version": fields[8],
        "helper_bank": fields[9],
        "nonce_hex": data[48:64].hex(),
        "helper_sha256": data[64:96].hex(),
    }


def inspect_maintenance_files(
    files: tuple[FileRecord, ...],
    *,
    revision: int | None = None,
    maintenance_history: MaintenanceHistory | None = None,
) -> dict[str, dict[str, object]]:
    """Classify exact names and bytes; recognition never selects a file to delete.

    Two current journal slots cannot prove the historical origin of every old
    bank. An unreferenced bank therefore carries only the reserved AXDG package
    identity proof, explicitly weaker than a matching current journal.
    """
    validate_inventory(files)
    by_name = {item.name: item for item in files}
    records: dict[str, dict[str, int | str]] = {}
    result: dict[str, dict[str, object]] = {}
    for name in (*INTENT_NAMES, *HELPER_NAMES):
        if name not in by_name:
            continue
        item = by_name[name]
        result[name] = {
            "name": name,
            "name_utf16_hex": item.name_utf16.hex(),
            "bytes": len(item.data),
            "sha256": item.sha256,
            "attributes": item.attributes,
            "recognized": False,
            "eligible_for_explicit_cleanup": False,
            "selected_for_deletion": False,
        }
        if name in INTENT_NAMES:
            try:
                records[name] = intent_record(item.data)
            except ValueError as error:
                result[name]["reason"] = str(error)
    if len({record.get("firmware_revision", 19148) for record in records.values()}) > 1:
        for name in records:
            result[name]["reason"] = "Maintenance intents belong to different firmware revisions"
        records.clear()
    for name in tuple(records):
        if revision is not None and records[name].get("firmware_revision", 19148) != revision:
            result[name]["reason"] = "Maintenance intent differs from the original firmware profile"
            del records[name]
    if (
        len(records) == 2
        and records[INTENT_NAMES[0]]["sequence"] == records[INTENT_NAMES[1]]["sequence"]
        and by_name[INTENT_NAMES[0]].data != by_name[INTENT_NAMES[1]].data
    ):
        for name in records:
            result[name]["reason"] = "Conflicting maintenance intents have the same sequence"
        records.clear()
    for name, record in records.items():
        result[name].update(
            recognized=True,
            eligible_for_explicit_cleanup=not bool(by_name[name].attributes & 0x1D),
            classification="maintenance-intent",
            ownership_proof="exact-AMI1-structure-and-CRC",
            intent=record,
        )
    for bank, name in enumerate(HELPER_NAMES):
        if name not in by_name:
            continue
        item, row = by_name[name], result[name]
        try:
            metadata = parse(item.data, supported_caps=MAINTENANCE_CAPABILITIES).metadata
            if (
                metadata["format_version"] != 2
                or metadata["app_id"] != ARCHIVE_APP_ID
                or metadata["app_version"] < 0x30000
                or metadata["entry_kind"] != 1
            ):
                raise ValueError(
                    "Maintenance bank does not have the reserved AXDG package identity"
                )
            referenced = [
                (slot, record) for slot, record in records.items() if record["helper_bank"] == bank
            ]
            current = max(referenced, key=lambda pair: int(pair[1]["sequence"]), default=None)
            if current is not None:
                record = current[1]
                if (
                    record["helper_bytes"] != len(item.data)
                    or record["helper_version"] != metadata["app_version"]
                    or record["helper_sha256"] != item.sha256
                ):
                    raise ValueError("Maintenance bank differs from its newest valid intent")
                row["matched_intent"] = current[0]
            historical = None
            if current is None and maintenance_history is not None:
                if revision is None or len(records) != 2:
                    raise ValueError("Historical ownership requires a valid current intent pair")
                historical = maintenance_history.match(item, revision, tuple(records.values()))
                row["historical_intent"] = historical
            row.update(
                recognized=True,
                eligible_for_explicit_cleanup=not bool(item.attributes & 0x1D),
                classification="maintenance-helper",
                ownership_proof="AXDG-package-and-current-intent"
                if current is not None
                else (
                    "AXDG-package-and-preserved-historical-intent"
                    if historical is not None
                    else "reserved-AXDG-package-only"
                ),
                historical_journal_ownership_proven=current is not None or historical is not None,
                app_version=metadata["app_version"],
                requires_complete_external_archive=True,
                requires_explicit_selection=True,
            )
        except ValueError as error:
            row["reason"] = str(error)
    return result
