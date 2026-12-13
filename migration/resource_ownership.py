"""Bind exact platform resource bytes to their formats and cross-file owners.

Recognition never performs deletion. Native Catalog removal and a fresh full
capture precede typed-zero purge planning; external backup, original allocation
chains, resident writer exclusion and durable journal state remain separate.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from migration.maintenance_history import MaintenanceHistory

from migration.container_inventory import Inventory, require
from migration.maintenance import (
    HELPER_NAMES,
    INTENT_NAMES,
    inspect_maintenance_files,
    intent_record,
)
from migration.msc_tree import path_bytes
from migration.plan import StockProfile, make_plan, stock_revision
from migration.snapshot import FileRecord, validate_inventory
from migration.typed import migrate_settings
from tools.axrt import parse as parse_runtime

RESOURCE_NAMES = (
    "AXRTSTG.bin",
    "AXRT0.bin",
    "AXRT1.bin",
    "AXRJ0.dat",
    "AXRJ1.dat",
    "AX3MIG0.DAT",
    "AX3MIG1.DAT",
    "AXMI0.dat",
    "AXMI1.dat",
    "AXMH0.axf",
    "AXMH1.axf",
    "ASPEXUSB.DAT",
)


def runtime_journal(data: bytes) -> dict[str, int]:
    require(len(data) == 32, "Runtime journal extent differs")
    magic, version, sequence, bank, module, crc, size, checksum = struct.unpack("<8I", data)
    require(
        magic == 0x4A525841
        and version == 1
        and sequence != 0
        and checksum == zlib.crc32(data[:28])
        and bank < 2
        and module >= 0x30000
        and size >= 64,
        "Runtime journal is not an enabled exact bank identity",
    )
    return {
        "sequence": sequence,
        "bank": bank,
        "module_version": module,
        "crc32": crc,
        "file_bytes": size,
    }


@dataclass(frozen=True)
class InitialRuntimePublication:
    """Exact first seal source, rechecked against the complete captured files."""

    journal: bytes
    runtime_sha256: str
    revision: int

    def check(self, files: tuple[FileRecord, ...], revision: int | None) -> dict[str, Any]:
        validate_inventory(files)
        named = {item.name: item for item in files}
        names = {"AXRTSTG.bin", "AXRT0.bin", "AXRT1.bin", "AXRJ0.dat", "AXRJ1.dat"}
        require(
            names.intersection(named) == {"AXRTSTG.bin", "AXRT0.bin", "AXRJ0.dat"},
            "Initial Runtime publication requires only bank zero and journal slot zero",
        )
        bank, staged, journal = (named[name] for name in ("AXRT0.bin", "AXRTSTG.bin", "AXRJ0.dat"))
        metadata = parse_runtime(bank.data)
        record = runtime_journal(journal.data)
        require(
            metadata["format"] == 2
            and metadata["module_version"] >= 0x30000
            and metadata["firmware_revision"] == self.revision
            and (revision is None or revision == self.revision)
            and bank.data == staged.data
            and bank.sha256 == self.runtime_sha256
            and journal.data == self.journal
            and record["sequence"] == 1
            and record["bank"] == 0
            and all(
                record[key] == metadata[key] for key in ("module_version", "crc32", "file_bytes")
            ),
            "Initial Runtime publication is not bound to its first committed bank",
        )
        return {
            "schema": "aspex.initial-runtime-publication.v1",
            "journal_name": "AXRJ0.dat",
            "journal_hex": self.journal.hex(),
            "journal_sha256": journal.sha256,
            "runtime_sha256": self.runtime_sha256,
            "revision": self.revision,
            "record": record,
            "absent": ["AXRT1.bin", "AXRJ1.dat"],
        }


def initial_runtime_publication(
    files: tuple[FileRecord, ...], *, revision: int
) -> InitialRuntimePublication | None:
    """Recognize only the exact first seal; never infer ownership from absence."""
    validate_inventory(files)
    named = {item.name: item for item in files}
    names = {"AXRTSTG.bin", "AXRT0.bin", "AXRT1.bin", "AXRJ0.dat", "AXRJ1.dat"}
    if names.issubset(named):
        return None
    require(
        names.intersection(named) == {"AXRTSTG.bin", "AXRT0.bin", "AXRJ0.dat"},
        "Incomplete Runtime publication is not the first committed state",
    )
    proof = InitialRuntimePublication(named["AXRJ0.dat"].data, named["AXRT0.bin"].sha256, revision)
    proof.check(files, revision)
    return proof


def migration_journal(data: bytes) -> dict[str, int]:
    require(len(data) == 32, "Migration journal extent differs")
    magic, version, generation, state, receipt, unused0, unused1, checksum = struct.unpack(
        "<8I", data
    )
    require(
        magic == 0x334A4D41
        and version == 1
        and 0 < generation <= 0x7FFFFFFF
        and state in (1, 2)
        and not unused0
        and not unused1
        and checksum == zlib.crc32(data[:28]),
        "Invalid migration journal record",
    )
    return {"generation": generation, "state": state, "receipt_crc32": receipt}


def migration_receipt(container: Inventory) -> dict[str, Any]:
    files = {entry.path: entry.data for entry in container.entries if not entry.directory}
    data = files.get("System/Migration/manifest.bin", b"")
    require(
        len(data) >= 32 and data[:16] == struct.pack("<4I", 0x33474D41, 1, 0, 0),
        "Migration manifest is absent or has an invalid header",
    )
    at, total = 16, 0
    paths: list[str] = []
    while at < len(data) - 16:
        require(at + 20 < len(data) - 16, "Truncated migration record")
        _source, size, length, crc, path_crc = struct.unpack_from("<5I", data, at)
        at += 20
        require(
            0 < length < 1024 and at + length <= len(data) - 16, "Migration path extent differs"
        )
        raw = data[at : at + length]
        path = raw.decode("utf-8")
        require(
            path.startswith("/") and not path.startswith("//") and b"\0" not in raw,
            "Invalid migration path",
        )
        path_bytes(path[1:])
        content = files.get(path[1:])
        require(
            path not in paths
            and zlib.crc32(raw) == path_crc
            and content is not None
            and len(content) == size
            and zlib.crc32(content) == crc,
            "Migration manifest does not match the preserved payload",
        )
        paths.append(path)
        total += size
        at += length
    require(
        at == len(data) - 16
        and struct.unpack_from("<4I", data, at)
        == (0x33454D41, len(paths), total, zlib.crc32(data[16:at])),
        "Migration footer count, size or CRC differs",
    )
    require(paths.count("/System/Migration/retire.bin") == 1, "No unique retirement-plan receipt")
    # This first complete-cleanup profile handles no historical retirements.
    # A nonempty plan needs its corresponding retirement ledgers and receipts.
    require(
        files["System/Migration/retire.bin"] == struct.pack("<4I", 0x33504D41, 1, 0, 0),
        "Nonempty retirement plan requires its own reviewed cleanup profile",
    )
    return {
        "receipt_crc32": zlib.crc32(data[16:at]),
        "matched_paths": paths,
        "matched_bytes": total,
        "retirement_records": 0,
    }


def inspect_resources(
    files: tuple[FileRecord, ...],
    *,
    revision: int | None = None,
    maintenance_history: MaintenanceHistory | None = None,
    initial_runtime: InitialRuntimePublication | None = None,
) -> dict[str, Any]:
    validate_inventory(files)
    named = {item.name: item for item in files}
    selected = {name: named[name] for name in RESOURCE_NAMES if name in named}
    require(bool(selected) and "ASPEXUSB.DAT" in selected, "Primary captured container is required")
    require(
        not any(name in named for name in ("ASPEXALT.DAT", "AX3RET0.DAT", "AX3RET1.DAT")),
        "Alternate volume or retirement ledger needs a separate cleanup profile",
    )
    require(
        all(row.attributes == 0x20 for row in selected.values()),
        "Selected platform resource has protected or unexpected attributes",
    )
    proofs: dict[str, dict[str, Any]] = {}
    initial = initial_runtime.check(files, revision) if initial_runtime is not None else None
    runtime = {}
    runtime_names = (
        ("AXRT0.bin", "AXRTSTG.bin") if initial else ("AXRT0.bin", "AXRT1.bin", "AXRTSTG.bin")
    )
    for name in runtime_names:
        require(name in selected, "Both runtime banks and the exact staged package are required")
        runtime[name] = parse_runtime(selected[name].data)
        require(
            runtime[name]["format"] == 2 and runtime[name]["module_version"] >= 0x30000,
            "Runtime does not match the Core/Shell platform profile",
        )
        proofs[name] = {"kind": "runtime-package", "metadata": runtime[name]}
    revisions = {row["firmware_revision"] for row in runtime.values()}
    require(len(revisions) == 1, "Runtime banks belong to different firmware revisions")
    runtime_revision = next(iter(revisions))
    require(
        revision is None or runtime_revision == revision,
        "Runtime banks differ from the exact original firmware profile",
    )
    require(
        selected["AXRTSTG.bin"].sha256
        in {selected[name].sha256 for name in runtime if name != "AXRTSTG.bin"},
        "Staged runtime is not an exact captured bank",
    )
    runtime_records = []
    for name in ("AXRJ0.dat",) if initial else ("AXRJ0.dat", "AXRJ1.dat"):
        require(name in selected, "Complete runtime journal pair is required")
        record = runtime_journal(selected[name].data)
        bank = f"AXRT{record['bank']}.bin"
        require(
            all(
                record[key] == runtime[bank][key]
                for key in ("module_version", "crc32", "file_bytes")
            ),
            "Runtime journal is not bound to its actual bank bytes",
        )
        proofs[name] = {
            "kind": "runtime-journal",
            "record": record,
            "bank_sha256": selected[bank].sha256,
        }
        runtime_records.append(record)
    if initial is None:
        require(
            abs(runtime_records[0]["sequence"] - runtime_records[1]["sequence"]) == 1,
            "Runtime journal sequences do not identify adjacent publications",
        )
    else:
        proofs["AXRJ0.dat"]["initial_publication"] = initial
    container = Inventory(selected["ASPEXUSB.DAT"].data)
    require(not container.orphans, "Unreferenced FAT allocation requires separate recovery")
    receipt = migration_receipt(container)
    proofs["ASPEXUSB.DAT"] = {
        "kind": "complete-primary-container",
        "header": container.header,
        "files": sum(not row.directory for row in container.entries),
        "directories": sum(row.directory for row in container.entries),
        "all_payloads_require_external_export": True,
        "migration_receipt": receipt,
    }
    migration_records = []
    for name in ("AX3MIG0.DAT", "AX3MIG1.DAT"):
        require(name in selected, "Complete migration journal pair is required")
        record = migration_journal(selected[name].data)
        require(
            record["receipt_crc32"] == receipt["receipt_crc32"], "Migration journal receipt differs"
        )
        proofs[name] = {"kind": "migration-journal", "record": record}
        migration_records.append(record)
    require(
        abs(migration_records[0]["generation"] - migration_records[1]["generation"]) == 1
        and max(migration_records, key=lambda row: row["generation"])["state"] == 2,
        "Migration is not durably complete in the captured pair",
    )
    maintenance = inspect_maintenance_files(
        files, revision=runtime_revision, maintenance_history=maintenance_history
    )
    records = []
    for name in INTENT_NAMES:
        require(
            name in selected and maintenance[name]["eligible_for_explicit_cleanup"] is True,
            "Complete valid maintenance intent pair is required",
        )
        records.append(intent_record(selected[name].data, revision=runtime_revision))
    require(
        abs(int(records[0]["sequence"]) - int(records[1]["sequence"])) == 1,
        "Maintenance intent sequences are not adjacent",
    )
    for name in (*INTENT_NAMES, *HELPER_NAMES):
        if name not in selected:
            continue
        require(
            maintenance[name]["eligible_for_explicit_cleanup"] is True,
            "Maintenance helper or intent bytes are not recognized",
        )
        if name in HELPER_NAMES:
            require(
                maintenance[name].get("historical_journal_ownership_proven") is True,
                "Maintenance bank lacks an exact captured intent binding",
            )
        proofs[name] = {"kind": "maintenance-resource", "ownership": maintenance[name]}
    newest = max(records, key=lambda row: int(row["sequence"]))
    return {
        "schema": "aspex.platform-resource-ownership.v1",
        "resources": [
            {
                "name": name,
                "name_utf16_hex": item.name_utf16.hex(),
                "bytes": len(item.data),
                "sha256": item.sha256,
                "attributes": item.attributes,
                "proof": proofs[name],
            }
            for name, item in selected.items()
        ],
        "maintenance_latest_phase": newest["phase"],
        "maintenance_terminal": newest["phase"] in (2, 4),
        "container_requires_export_sha256": selected["ASPEXUSB.DAT"].sha256,
        "deletion_authorized": False,
    }


def typed_zero_plan(
    files: tuple[FileRecord, ...],
    profile: StockProfile,
    container_receipt: dict[str, Any],
    *,
    initial_runtime: InitialRuntimePublication | None = None,
) -> dict[str, Any]:
    """Reviewable complete resource selection after a separately verified SAVE."""
    plan = make_plan(files, profile)
    require(
        plan.transformable
        and all(
            not item.changed and not item.references and item.native_app_id is None
            for item in plan.files
        ),
        "Persistent roots still require a typed transformation",
    )
    require(
        not any(item.name == "Aspex.hpapp" for item in files),
        "Canonical platform entry still exists",
    )
    settings = next((item for item in files if item.name == "calc.settings"), None)
    require(settings is not None, "Original saved Catalog is absent")
    assert settings is not None
    require(
        "Aspex" not in migrate_settings(settings.data, profile.configuration_tag).workspace_names,
        "Saved Catalog still references the platform entry",
    )
    revision = stock_revision(profile.image_sha256)
    require(revision is not None, "Resource planning requires an exact original firmware profile")
    ownership = inspect_resources(files, revision=revision, initial_runtime=initial_runtime)
    require(ownership["maintenance_terminal"], "Maintenance is still armed, entered or incomplete")
    require(
        container_receipt.get("schema") == "aspex.container-export-verification.v1"
        and container_receipt.get("verified") is True
        and container_receipt.get("raw_container_and_every_file_reopened") is True
        and container_receipt.get("unreferenced_allocated_clusters") == []
        and container_receipt.get("container", {}).get("sha256")
        == ownership["container_requires_export_sha256"],
        "Exact primary container requires its separately reopened complete export",
    )
    selected = {row["name"] for row in ownership["resources"]}
    return {
        "schema": "aspex.typed-zero-resource-plan.v1",
        "typed_actions": 0,
        "resource_actions": ownership["resources"],
        "resource_count": len(selected),
        "retained_files": [
            {
                "name_utf16_hex": item.name_utf16.hex(),
                "attributes": item.attributes,
                "bytes": len(item.data),
                "sha256": item.sha256,
            }
            for item in files
            if item.name not in selected
        ],
        "maintenance_latest_phase": ownership["maintenance_latest_phase"],
        "container_recovery": container_receipt,
        "deletion_authorized": False,
        "remaining_execution_contracts": [
            "fresh complete raw-name/token/content/chain identity",
            "same resident owner excluding original USB/tasks/IRQ/DMA/direct NAND writers",
            "durable bound original-filesystem journal and capsule with external backup ACK",
            "per-action present proof, original unlink, barriers and every captured cluster free",
            "terminal exact retained inventory and original three-drive restore",
            "terminal journal/capsule retirement and pure-original cold SAVE/OFF validation",
        ],
    }
