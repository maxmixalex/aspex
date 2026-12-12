"""Reopen bounded, source-bound historical maintenance evidence.

This evidence identifies exact previously captured helper bytes. It never selects
a resource, grants a device write, repairs a journal or authorizes execution.
"""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from migration.msc_format import canonical_json, open_regular
from migration.msc_v2_records import VALID_LFN, derive_lfn, short_alias
from migration.snapshot import FileRecord

SCHEMA = "aspex.maintenance-history.v1"
MAX_ARTIFACT = 8 * 1024 * 1024
MAX_HELPER = 1024 * 1024
NAMES = ("AXMI0.dat", "AXMI1.dat", "AXMH0.axf", "AXMH1.axf")
EOF = 0xF0305008


def _require(value: bool, message: str) -> None:
    if not value:
        raise ValueError(message)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest(value: object) -> str:
    _require(isinstance(value, str) and len(value) == 64, "Expected SHA256 identity")
    assert isinstance(value, str)
    _require(value == value.lower() and len(bytes.fromhex(value)) == 32, "Invalid SHA256")
    return value


def source_identity(value: object) -> dict[str, object]:
    _require(type(value) is dict, "Actual historical source identity is required")
    assert isinstance(value, dict)
    kind = value.get("kind")
    if kind == "windows-original-updater":
        keys = {"kind", "port_sha256", "storage_identity_sha256"}
    elif kind == "model-ancestor-chain":
        keys = {"kind", "model_sha256", "ancestor_nand_sha256", "lineage_sha256"}
    else:
        raise ValueError("Unknown historical source kind")
    _require(set(value) == keys, "Historical source identity fields differ")
    for key in keys - {"kind"}:
        _digest(value[key])
    return value


def _decode(wire: bytes) -> tuple[dict[str, Any], tuple[FileRecord, ...]]:
    from migration.maintenance import inspect_maintenance_files, intent_record

    _require(0 < len(wire) <= MAX_ARTIFACT, "History artifact exceeds its bound")
    row = json.loads(wire)
    _require(
        type(row) is dict and canonical_json(row) + b"\n" == wire,
        "History artifact must retain its canonical bytes",
    )
    _require(
        row.get("schema") == SCHEMA
        and type(row.get("revision")) is int
        and row["revision"] in (17818, 19148),
        "Unsupported history identity",
    )
    source_identity(row.get("source"))
    _require(
        row.get("data_metadata_recheck_equal") is True
        and row.get("device_writes_performed") is False
        and row.get("removal_authorized") is False,
        "Historical read did not finish without device writes",
    )
    producers = row.get("producer_sources")
    _require(
        type(producers) is dict and 1 <= len(producers) <= 64,
        "Actual producer source hashes are required",
    )
    for name, digest in producers.items():
        _require(
            isinstance(name, str)
            and bool(name)
            and not Path(name).is_absolute()
            and ".." not in Path(name).parts
            and "\\" not in name,
            "Producer source name differs",
        )
        _digest(digest)
    metadata = row.get("metadata")
    _require(
        type(metadata) is dict
        and metadata.get("metadata_recheck_equal") is True
        and metadata.get("writes_performed") is False,
        "Historical metadata did not close",
    )
    for key in ("mbr_sha256", "boot_sha256", "primary_fat_sha256", "secondary_fat_sha256"):
        _digest(metadata.get(key))
    difference = metadata.get("fat_copy_difference_bytes")
    _require(
        type(difference) is int and 0 <= difference <= 131072,
        "Invalid observed FAT mirror difference",
    )
    # The two FATs are independently rechecked; they need not equal each other.
    entries = row.get("files")
    _require(type(entries) is list and 3 <= len(entries) <= 4, "Historical pair/helper incomplete")
    files: list[FileRecord] = []
    clusters: set[int] = set()
    indices: set[int] = set()
    for entry in entries:
        _require(type(entry) is dict, "Malformed historical file")
        name = entry.get("name")
        _require(
            name in NAMES and name not in {f.name for f in files},
            "Duplicate or unknown historical resource",
        )
        data = bytes.fromhex(entry["data_hex"])
        _require(
            len(data) <= MAX_HELPER
            and len(data) == entry.get("bytes")
            and type(entry.get("bytes")) is int
            and _sha(data) == entry.get("sha256"),
            "Historical file content changed",
        )
        raw = bytes.fromhex(entry["sfn_hex"])
        index = entry.get("sfn_index")
        _require(
            type(index) is int and 0 <= index < 65536 and index not in indices,
            "Historical SFN index is invalid or shared",
        )
        indices.add(index)
        _require(
            len(raw) == 32
            and raw[11] == 0x20
            and raw[20:22] == bytes(2)
            and struct.unpack_from("<I", raw, 28)[0] == len(data),
            "Historical file raw identity differs",
        )
        alias = short_alias(raw).decode("utf-16le")
        _require(alias.casefold() == name.casefold(), "Historical alias differs")
        lfns = tuple(bytes.fromhex(value) for value in entry["lfn_hex"])
        _require(
            len(lfns) <= 20 and all(len(value) == 32 for value in lfns),
            "Historical LFN bound differs",
        )
        if lfns:
            status, long_name, _reason = derive_lfn(raw, lfns)
            _require(
                status == VALID_LFN and long_name == name.encode("utf-16le"),
                "Historical LFN does not identify the exact resource",
            )
        first = struct.unpack_from("<H", raw, 26)[0]
        links = entry.get("links")
        _require(
            type(links) is list and 1 <= len(links) <= 65524 and links[0][0] == first,
            "Historical chain is absent",
        )
        for at, pair in enumerate(links):
            _require(
                type(pair) is list and len(pair) == 2 and all(type(v) is int for v in pair),
                "Malformed historical FAT link",
            )
            cluster, following = pair
            _require(
                2 <= cluster < 65526 and cluster not in clusters,
                "Historical chains repeat or overlap",
            )
            clusters.add(cluster)
            _require(
                following == (links[at + 1][0] if at + 1 < len(links) else EOF),
                "Historical chain is incomplete",
            )
        _require(entry.get("two_reads_equal") is True, "Independent historical reread absent")
        files.append(FileRecord(name, data, 0x20))
    named = {f.name: f for f in files}
    _require(all(name in named for name in NAMES[:2]), "Complete historical intent pair required")
    intents = [intent_record(named[name].data, revision=row["revision"]) for name in NAMES[:2]]
    _require(
        abs(int(intents[0]["sequence"]) - int(intents[1]["sequence"])) == 1,
        "Historical intent publications are not adjacent",
    )
    inspected = inspect_maintenance_files(tuple(files), revision=row["revision"])
    _require(
        any(
            inspected[name].get("historical_journal_ownership_proven") is True
            for name in NAMES[2:]
            if name in inspected
        ),
        "History has no exact intent-bound helper",
    )
    return row, tuple(files)


@dataclass(frozen=True)
class MaintenanceHistory:
    wire: bytes
    sha256: str
    capture_binding: bytes

    def decoded(self) -> tuple[dict[str, Any], tuple[FileRecord, ...]]:
        _require(_sha(self.wire) == self.sha256, "Historical evidence bytes changed")
        return _decode(self.wire)

    def check_capture(self, revision: int, summary: dict[str, object]) -> None:
        _require(
            self.capture_binding == capture_binding(revision, summary),
            "Historical evidence is bound to another current census/backup",
        )
        row, _ = self.decoded()
        _require(row["revision"] == revision, "History belongs to another firmware revision")
        _require(
            source_identity(summary.get("maintenance_source")) == row["source"],
            "History and current census do not have the same verified source",
        )
        current = summary.get("logical_volume")
        _require(type(current) is dict, "Current independently read volume identity absent")
        assert isinstance(current, dict)
        _require(
            all(current.get(key) == row["metadata"][key] for key in ("mbr_sha256", "boot_sha256")),
            "History and current volume identities differ",
        )

    def match(
        self, item: FileRecord, revision: int, current_records: tuple[dict[str, int | str], ...]
    ) -> dict[str, object]:
        from migration.maintenance import intent_record

        binding = json.loads(self.capture_binding)
        _require(binding["revision"] == revision, "Unbound historical evidence")
        row, files = self.decoded()
        _require(binding["source"] == row["source"], "Historical source binding changed")
        _require(
            row["revision"] == revision and item.name in NAMES[2:],
            "Historical helper profile or bank differs",
        )
        old = next((f for f in files if f.name == item.name), None)
        _require(
            old is not None and old.data == item.data and old.attributes == item.attributes,
            "Current helper differs from the independently preserved historical helper",
        )
        _require(
            len(current_records) == 2
            and abs(int(current_records[0]["sequence"]) - int(current_records[1]["sequence"])) == 1,
            "Current maintenance intent publications are not adjacent",
        )
        bank = NAMES[2:].index(item.name)
        candidates = []
        for file in files:
            if file.name in NAMES[:2]:
                record = intent_record(file.data, revision=revision)
                if record["helper_bank"] == bank:
                    candidates.append((file, record))
        _require(bool(candidates) and bool(current_records), "No earlier exact intent binding")
        file, intent = max(candidates, key=lambda pair: int(pair[1]["sequence"]))
        _require(
            int(intent["sequence"]) < min(int(v["sequence"]) for v in current_records),
            "Historical intent is not earlier than the current pair",
        )
        from migration.maintenance import MAINTENANCE_CAPABILITIES
        from runtime.tools.axf import parse

        version = parse(item.data, supported_caps=MAINTENANCE_CAPABILITIES).metadata["app_version"]
        _require(
            intent["helper_bytes"] == len(item.data)
            and intent["helper_sha256"] == item.sha256
            and intent["helper_version"] == version,
            "Historical intent differs from actual helper bytes/version",
        )
        return {
            "history_sha256": self.sha256,
            "source": row["source"],
            "producer_sources": row["producer_sources"],
            "intent_name": file.name,
            "intent_raw_hex": file.data.hex(),
            "intent_sha256": file.sha256,
            "intent": intent,
            "helper_sha256": item.sha256,
            "helper_bytes": len(item.data),
            "metadata": row["metadata"],
        }


def capture_binding(revision: int, summary: dict[str, object]) -> bytes:
    _require(type(revision) is int and revision in (17818, 19148), "Unsupported current revision")
    return canonical_json(
        {
            "revision": revision,
            "source": source_identity(summary.get("maintenance_source")),
            "inventory_sha256": _digest(summary.get("inventory_sha256")),
            "backup_receipt_sha256": _digest(summary.get("backup_receipt_sha256")),
        }
    )


def load_history(
    path: Path, expected_sha256: str, *, revision: int, census_summary: dict[str, object]
) -> MaintenanceHistory:
    expected = _digest(expected_sha256)
    with open_regular(path) as stream:
        wire = stream.read(MAX_ARTIFACT + 1)
    _require(_sha(wire) == expected, "Historical artifact differs from its independent identity")
    result = MaintenanceHistory(wire, expected, capture_binding(revision, census_summary))
    result.check_capture(revision, census_summary)
    return result
