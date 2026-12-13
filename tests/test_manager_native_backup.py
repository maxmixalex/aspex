"""Real census/export pipeline using sparse sectors and borrowed transport owners."""

from __future__ import annotations

import hashlib
import json
import struct
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aspex_manager.native_backup import capture, prepare
from finalizer import backup_inventory
from finalizer.backup_inventory import VerifiedBackup
from migration.msc_format import hash_file
from migration.msc_tree_records import decode_tree_scope
from migration.msc_v2_records import decode_identity
from tests.test_container_backup import fixture as container_fixture
from tests.test_msc_v4 import ending, raw, scope
from tests.test_native_volume import CLUSTER_BYTES, PARTITION, ROOT, SECTOR, SparseVolume
from tests.test_windows_data_volume import DataStorage, LogicalDevice
from tests.test_windows_updater import ENDPOINT
from tools.json_data import list_value, object_value, str_value
from tools.usb_journal import EventJournal
from tools.usb_updater import Host, ScsiEvent
from tools.windows_updater import WindowsReadOnly


def fixture(base: Path) -> tuple[VerifiedBackup, SparseVolume]:
    """Already verified archive boundary, exact real FAT container and native slots."""
    backup, census, _ = container_fixture(base)
    member = census.roots[0]
    source = SparseVolume()
    identity = bytearray(backup.members[0].identity.raw)
    struct.pack_into("<I", identity, 64, ROOT)
    struct.pack_into("<I", identity, 104, ROOT)
    slots = [raw(0, ROOT, member.slots[0].raw), raw(1, ROOT, bytes(32))]
    root = scope(17818, 2, 0)
    backup = replace(
        backup,
        members=(replace(backup.members[0], identity=decode_identity(bytes(identity))),),
        scopes={0: decode_tree_scope(root, revision=17818)},
        ends={0: ending(root, slots, 1, 0, 17818)},
    )
    source.sectors[PARTITION + ROOT] = b"".join(slot[12:] for slot in slots).ljust(SECTOR, b"\0")
    content = census.active_container.read_bytes()
    for index, (cluster, following) in enumerate(member.links):
        source.link(cluster, 0xFFFF if following == 0xF0305008 else following)
        chunk = content[index * CLUSTER_BYTES : (index + 1) * CLUSTER_BYTES]
        for at in range(0, len(chunk), SECTOR):
            source.sectors[source.cluster_start(cluster) + at // SECTOR] = chunk[
                at : at + SECTOR
            ].ljust(SECTOR, b"S")
    source.secondary[:] = source.fat
    return backup, source


class Device(LogicalDevice):
    def __init__(self, source: SparseVolume) -> None:
        super().__init__()
        self.source = source
        self.change_at_finish = False

    def read(self, cdb: bytes, length: int) -> bytes:
        if cdb[1] == 0x13:
            self.calls.append((cdb, length))
            start, count = struct.unpack(">QI", cdb[3:15])
            return self.source.read(start, count)
        if self.change_at_finish and self.tables == 2 and cdb[1] == 5 and cdb[2] != 0:
            row = self.rows[0]
            self.rows[0] = (*row[:3], row[3] - 2048)
        return super().read(cdb, length)


class Model(Host):
    def __init__(self, source: SparseVolume) -> None:
        self.device = Device(source)
        self.tag = 0
        self.last_response = b""
        self.bad_csw = False

    def scsi(
        self,
        cdb: bytes,
        length: int = 0,
        data: bytes | None = None,
        timeout: float = 3,
        allow_failure: bool = False,
    ) -> ScsiEvent:
        if data is not None or allow_failure:
            raise AssertionError("The backup path must never issue device writes")
        self.tag += 1
        self.last_response = self.device.read(cdb, length)
        return {
            "kind": "BOT/SCSI",
            "cdb_hex": cdb.hex(),
            "cbw_hex": "",
            "requested_bytes": length,
            "direction": "IN",
            "before": {},
            "response_bytes": len(self.last_response),
            "csw": {
                "signature": "0x53425355",
                "tag": self.tag,
                "residue": 1 if self.bad_csw else 0,
                "status": 0,
            },
        }


class NativeBackupTests(unittest.TestCase):
    def test_model_complete_result_binds_all_files_and_keeps_backup_for_admission(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            backup, source = fixture(base)
            source.secondary[1000] = 7
            host = Model(source)
            result = capture(host, backup, base / "result")
            self.assertIs(result.backup, backup)
            self.assertEqual(
                result.census.active_container.read_bytes(),
                (base / "active-container.dat").read_bytes(),
            )
            self.assertTrue(result.container["complete_logical_tree_matches_container"])
            record = json.loads((base / "result" / "result.json").read_bytes())
            self.assertEqual(record, result.summary)
            for item in list_value(result.summary["files"]):
                row = object_value(item)
                self.assertEqual(
                    hash_file(base / "result" / str_value(row["path"])),
                    (row["bytes"], row["sha256"]),
                )
            transport = object_value(result.summary["transport"])
            self.assertEqual(transport["kind"], "original-updater-model")
            self.assertFalse(transport["session_closed"])
            self.assertFalse(transport["updater_exit_verified"])
            self.assertFalse(result.summary["deployment_authorized"])
            self.assertFalse(result.summary["removal_authorized"])
            volume = object_value(result.census.summary["logical_volume"])
            self.assertEqual(volume["fat_copy_difference_bytes"], 1)
            self.assertEqual(source.secondary[1000], 7)
            self.assertTrue(all(count <= 4 for _, count in source.calls))
            self.assertEqual({cdb[1] for cdb, _ in host.device.calls}, {5, 0x12, 0x13})
            self.assertEqual(host.device.tables, 3)

    def test_windows_same_handle_checks_and_journal_are_borrowed_not_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            backup, source = fixture(base)
            api = DataStorage()
            api.device = Device(source)
            journal = EventJournal(base)
            session = WindowsReadOnly(ENDPOINT, journal, api)
            result = capture(session, backup, base / "result")
            self.assertFalse(api.closed)
            transport = object_value(result.summary["transport"])
            self.assertEqual(
                transport["endpoint"],
                {
                    "path": ENDPOINT.path,
                    "instance_sha256": ENDPOINT.instance_sha256,
                    "port_sha256": ENDPOINT.port_sha256,
                },
            )
            self.assertEqual(
                transport["storage_identity_sha256"], hashlib.sha256(session._identity).hexdigest()
            )
            self.assertGreater(journal.sequence, 100)
            session.close()  # Only the lifecycle owner closes the borrowed session.
            self.assertTrue(api.closed)

    def test_metadata_finish_failure_keeps_census_but_publishes_no_recovery_result(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            backup, source = fixture(base)
            host = Model(source)
            host.device.change_at_finish = True
            with self.assertRaisesRegex(OSError, "metadata changed"):
                capture(host, backup, base / "result")
            self.assertTrue((base / "result" / "census" / "active-container.dat").is_file())
            self.assertFalse((base / "result" / "container-recovery.zip").exists())
            self.assertFalse((base / "result" / "result.json").exists())

    def test_windows_owner_failure_keeps_faulted_session_for_outer_exit_handling(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            backup, source = fixture(base)
            api = DataStorage()
            api.device = Device(source)
            api.close_fail = True

            def check_owner() -> None:
                if len(api.reads) > 20:
                    raise OSError("held backup owner changed")

            session = WindowsReadOnly(ENDPOINT, EventJournal(base), api, owner_check=check_owner)
            with self.assertRaisesRegex(OSError, "held backup owner changed"):
                capture(session, backup, base / "result")
            self.assertTrue(session._failed)
            self.assertFalse(api.closed)
            self.assertFalse(session._close_failed)
            self.assertEqual(session._handle, 17)
            self.assertFalse((base / "result" / "result.json").exists())
            api.close_fail = False
            session.close()

    def test_short_read_or_failed_csw_never_creates_a_success_manifest(self) -> None:
        for fault in ("short", "csw"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as temp:
                base = Path(temp)
                backup, source = fixture(base)
                host = Model(source)
                if fault == "short":
                    source.short_at = source.cluster_start(10)
                else:
                    host.bad_csw = True
                with self.assertRaises((ValueError, OSError)):
                    capture(host, backup, base / "result")
                self.assertFalse((base / "result" / "result.json").exists())
                self.assertFalse((base / "result" / "container-recovery.zip").exists())

    def test_new_output_required_before_transport_io(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            backup, source = fixture(base)
            host = Model(source)
            for path in (backup.root, backup.root / "result", base):
                with self.subTest(path=path), self.assertRaises((ValueError, FileExistsError)):
                    capture(host, backup, path)
            self.assertEqual(host.device.calls, [])

    def test_prepare_verifies_real_v4_once_before_reading_and_rejects_invalid_container(
        self,
    ) -> None:
        from tests.test_backup_inventory import fixture as archived_fixture

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source, path, receipt = archived_fixture(base)
            host = Model(source)
            with patch(
                "finalizer.backup_inventory.load_backup", wraps=backup_inventory.load_backup
            ) as load:
                with self.assertRaisesRegex(ValueError, "header|capacity"):
                    prepare(host, path, receipt, base / "result")
            load.assert_called_once_with(path, receipt)
            self.assertTrue((base / "result" / "census" / "inventory.bin").is_file())
            self.assertFalse((base / "result" / "result.json").exists())


if __name__ == "__main__":
    unittest.main()
