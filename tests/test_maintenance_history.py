"""Historical intent provenance never replaces current cross-file identity."""

from __future__ import annotations

import copy
import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import patch

from aspex_manager import maintenance_history as capture_history
from finalizer.native_volume import Fat16Volume
from migration.maintenance import inspect_maintenance_files
from migration.maintenance_history import MaintenanceHistory, capture_binding, load_history
from migration.msc_format import canonical_json
from migration.resource_ownership import inspect_resources
from migration.snapshot import FileRecord
from tests.test_maintenance_inventory import helper, intent
from tests.test_native_volume import CAPACITY, PARTITION, ROOT, SECTOR, SparseVolume
from tests.test_resource_ownership import replace, resources
from tools.windows_data_volume import DataVolume
from tools.windows_updater import WindowsReadOnly


def fixture(revision: int = 19148) -> tuple[dict[str, Any], dict[str, Any], SparseVolume]:
    source = SparseVolume()
    contents = (
        ("AXMI0.dat", intent(helper(), sequence=3, phase=3, revision=revision)),
        ("AXMI1.dat", intent(helper(), sequence=4, phase=4, revision=revision)),
        ("AXMH0.axf", helper()),
    )
    directory = bytearray(SECTOR)
    for index, (name, data) in enumerate(contents):
        base, suffix = name.upper().split(".")
        raw = bytearray(32)
        raw[:11] = base.encode().ljust(8, b" ") + suffix.encode()
        raw[11] = 32
        struct.pack_into("<H", raw, 26, index + 2)
        struct.pack_into("<I", raw, 28, len(data))
        directory[index * 32 : (index + 1) * 32] = raw
        source.link(index + 2, 0xFFFF)
        source.sectors[source.cluster_start(index + 2)] = data.ljust(SECTOR, b"\0")
    source.sectors[PARTITION + ROOT] = bytes(directory)
    volume = Fat16Volume(source.read, sector_bytes=SECTOR, capacity_bytes=CAPACITY)
    files = capture_history._read_files(volume, revision)
    metadata = volume.finish()
    row = {
        "schema": "aspex.maintenance-history.v1",
        "revision": revision,
        "source": {
            "kind": "windows-original-updater",
            "port_sha256": "1" * 64,
            "storage_identity_sha256": "2" * 64,
        },
        "producer_sources": {"reader.py": "3" * 64},
        "metadata": metadata,
        "files": files,
        "data_metadata_recheck_equal": True,
        "device_writes_performed": False,
        "removal_authorized": False,
    }
    summary = {
        "maintenance_source": row["source"],
        "logical_volume": metadata,
        "inventory_sha256": "4" * 64,
        "backup_receipt_sha256": "5" * 64,
    }
    return row, summary, source


def bound(row: dict[str, Any], summary: dict[str, Any]) -> MaintenanceHistory:
    raw = canonical_json(row) + b"\n"
    history = MaintenanceHistory(
        raw, hashlib.sha256(raw).hexdigest(), capture_binding(row["revision"], summary)
    )
    history.check_capture(row["revision"], summary)
    return history


def updated(revision: int) -> tuple[FileRecord, ...]:
    data = resources(revision=revision)
    new = helper(code=0xE1A00000)
    data = replace(data, "AXMI0.dat", intent(new, sequence=6, bank=1, revision=revision))
    data = replace(data, "AXMI1.dat", intent(new, sequence=7, bank=1, phase=3, revision=revision))
    return (*data, FileRecord("AXMH1.axf", new))


class MaintenanceHistoryTests(unittest.TestCase):
    def test_exact_history_closes_only_unreferenced_bank_and_binds_active_identity(self) -> None:
        for revision in (17818, 19148):
            row, summary, _ = fixture(revision)
            files = updated(revision)
            with self.assertRaisesRegex(ValueError, "lacks an exact captured"):
                inspect_resources(files, revision=revision)
            history = bound(row, summary)
            report = inspect_resources(files, revision=revision, maintenance_history=history)
            old = next(v for v in report["resources"] if v["name"] == "AXMH0.axf")
            proof = old["proof"]["ownership"]["historical_intent"]
            self.assertEqual(proof["intent_raw_hex"], row["files"][1]["data_hex"])
            self.assertEqual(proof["source"], row["source"])
            self.assertEqual(proof["history_sha256"], history.sha256)
            self.assertFalse(report["deletion_authorized"])
            self.assertGreater(row["metadata"]["fat_copy_difference_bytes"], 0)

    def test_current_contradiction_cannot_be_overridden(self) -> None:
        row, summary, _ = fixture()
        history = bound(row, summary)
        data = updated(19148)
        contradict = replace(data, "AXMI1.dat", intent(helper(code=0xE1A00000), sequence=7, bank=0))
        with self.assertRaisesRegex(ValueError, "not recognized"):
            inspect_resources(contradict, revision=19148, maintenance_history=history)
        for bad in (b"broken", intent(helper(), sequence=6, bank=0, revision=17818)):
            observed = inspect_maintenance_files(
                replace(data, "AXMI1.dat", bad), revision=19148, maintenance_history=history
            )
            self.assertFalse(observed["AXMH0.axf"]["recognized"])

    def test_foreign_source_backup_inventory_or_volume_is_rejected(self) -> None:
        row, summary, _ = fixture()
        history = bound(row, summary)
        changes = (
            ("maintenance_source", {**row["source"], "port_sha256": "f" * 64}),
            ("maintenance_source", {**row["source"], "storage_identity_sha256": "f" * 64}),
            ("inventory_sha256", "f" * 64),
            ("backup_receipt_sha256", "f" * 64),
            ("logical_volume", {**row["metadata"], "boot_sha256": "f" * 64}),
        )
        for key, value in changes:
            with self.subTest(key=key), self.assertRaises(ValueError):
                history.check_capture(19148, {**summary, key: value})
        with self.assertRaises(ValueError):
            history.check_capture(17818, summary)

    def test_crc_revision_size_hash_chain_and_sequence_are_not_names_only(self) -> None:
        row, summary, _ = fixture()
        for index in range(10):
            bad = copy.deepcopy(row)
            entry = bad["files"][0]
            if index == 0:
                entry["data_hex"] = "00" + entry["data_hex"][2:]
                entry["sha256"] = hashlib.sha256(bytes.fromhex(entry["data_hex"])).hexdigest()
            elif index == 1:
                bad["revision"] = 17818
            elif index == 2:
                entry["bytes"] = True
            elif index == 3:
                entry["sha256"] = "0" * 64
            elif index == 4:
                entry["links"][0][1] = 2
            elif index == 5:
                bad["files"][2]["data_hex"] = helper(code=0xE1A00000).hex()
                bad["files"][2]["sha256"] = hashlib.sha256(helper(code=0xE1A00000)).hexdigest()
            elif index == 6:
                bad["files"][2]["name"] = "AXMH1.axf"
            elif index == 7:
                bad["metadata"]["metadata_recheck_equal"] = False
            elif index == 8:
                bad["files"][1]["links"] = copy.deepcopy(entry["links"])
            else:
                bad["files"][0]["data_hex"] = intent(helper(), sequence=4).hex()
                bad["files"][0]["sha256"] = hashlib.sha256(
                    bytes.fromhex(bad["files"][0]["data_hex"])
                ).hexdigest()
            with self.subTest(index=index), self.assertRaises(ValueError):
                bound(bad, summary)
        history = bound(row, summary)
        data = replace(
            updated(19148), "AXMI0.dat", intent(helper(code=0xE1A00000), sequence=2, bank=1)
        )
        observed = inspect_maintenance_files(data, revision=19148, maintenance_history=history)
        self.assertFalse(observed["AXMH0.axf"]["recognized"])

    def test_bounded_reopen_rejects_wrong_hash_or_symlink(self) -> None:
        row, summary, _ = fixture()
        history = bound(row, summary)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "history.json"
            path.write_bytes(history.wire)
            self.assertEqual(
                load_history(path, history.sha256, revision=19148, census_summary=summary), history
            )
            with self.assertRaises(ValueError):
                load_history(path, "f" * 64, revision=19148, census_summary=summary)
            link = Path(temp) / "link.json"
            link.symlink_to(path)
            with self.assertRaises((ValueError, OSError)):
                load_history(link, history.sha256, revision=19148, census_summary=summary)

    def test_actual_volume_reader_detects_reread_and_raw_failures(self) -> None:
        _row, _summary, source = fixture()
        first = source.cluster_start(2)
        original = source.read
        calls = 0

        def read(start: int, count: int) -> bytes:
            nonlocal calls
            data = original(start, count)
            if start == first:
                calls += 1
                if calls == 2:
                    return bytes([data[0] ^ 1]) + data[1:]
            return data

        volume = Fat16Volume(read, sector_bytes=SECTOR, capacity_bytes=CAPACITY)
        with self.assertRaisesRegex(ValueError, "reads differ"):
            capture_history._read_files(volume, 19148)

    def test_windows_capture_uses_same_session_and_finishes_metadata(self) -> None:
        _row, _summary, source = fixture()
        session = object.__new__(WindowsReadOnly)
        session._identity = b"storage"
        session._endpoint = cast(Any, SimpleNamespace(port_sha256="1" * 64))
        finished = []
        data = SimpleNamespace(
            read_sectors=source.read,
            sector_bytes=SECTOR,
            capacity_bytes=CAPACITY,
            finish=lambda: finished.append(True),
        )
        with (
            patch.object(WindowsReadOnly, "_check"),
            patch.object(DataVolume, "from_windows", return_value=data) as opening,
        ):
            wire = capture_history.capture(session, 19148)
        opening.assert_called_once_with(session)
        self.assertEqual(finished, [True])
        actual = json.loads(wire)
        self.assertEqual(
            actual["source"]["storage_identity_sha256"], hashlib.sha256(b"storage").hexdigest()
        )
        self.assertFalse(actual["device_writes_performed"])
        with self.assertRaises(TypeError):
            capture_history.capture(cast(WindowsReadOnly, object()), 19148)
