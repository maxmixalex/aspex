"""Healthy first preparation uses the existing read-only owner, never rescue writes."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aspex_manager import deployment, ownership
from aspex_manager import system_replicas as manager
from firmware.compatibility import profile_path
from tests import test_deployment_return as returning
from tests import test_windows_system_replicas as fixture
from tests.test_preparation_cancel import ENDPOINT
from tests.test_windows_replica_rewrite import directory
from tests.test_windows_system_replicas_admission import FakeBackup, target_proof
from tools import model_deploy_journal as journal
from tools import windows_system_replicas as v2
from tools import windows_system_replicas_admission as admitted
from tools.model_deploy_journal import canonical, sha
from tools.windows_deploy_admission import CONNECTION_BINDINGS, source_identity
from tools.windows_updater import Endpoint
from tools.windows_updater_worker import UnconfirmedWorkerExitError

IDENTITY = b"read only current original"


class ReadBoundary:
    def __init__(self, table: bytes, originals: dict[int, bytes], backup: FakeBackup) -> None:
        self.table, self.originals, self.backup = table, originals, backup
        self.reads: list[bytes] = []
        self.closed = False
        self.bad_metadata = False
        self.close_error: UnconfirmedWorkerExitError | None = None

    def endpoints(self) -> tuple[Endpoint, ...]:
        return (ENDPOINT,)

    def open(self, endpoint: Endpoint) -> int:
        assert endpoint == ENDPOINT
        return 1

    def identity(self, _handle: int) -> bytes:
        return IDENTITY

    def read(self, _handle: int, cdb: bytes, length: int) -> bytes:
        self.backup.check()
        self.reads.append(cdb)
        assert cdb[:2] in (b"\xc0\x05", b"\xc0\x12", b"\xc0\x13")
        if cdb[:2] == b"\xc0\x05":
            if cdb[2] == 0:
                return self.table[:2]
            if self.bad_metadata and any(x[:2] == b"\xc0\x13" for x in self.reads):
                return self.table[:-1] + bytes([self.table[-1] ^ 1])
            return self.table
        if cdb[:2] == b"\xc0\x12":
            return fixture.SECTOR.to_bytes(4, "big")
        start = int.from_bytes(cdb[3:11], "big") * fixture.SECTOR
        data = self.originals[cdb[2]][start : start + length]
        assert len(data) == length
        return data

    def close(self, _handle: int) -> None:
        if self.close_error is not None:
            raise self.close_error
        self.closed = True

    def abort(self) -> None:
        self.closed = True


class HealthyPrepareTests(unittest.TestCase):
    def exercise(self, fault: str = "") -> None:
        with fixture.inputs() as (table, originals), tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            inputs = path / "inputs"
            inputs.mkdir()
            base, target = inputs / "base.sb", inputs / "target.sb"
            base.write_bytes(fixture.ORIGINAL)
            target.write_bytes(fixture.TARGET)
            image, boot = inputs / "image.json", inputs / "boot.json"
            image.write_bytes(b'{"test_image":true}\n')
            boot.write_bytes(b'{"test_boot":true}\n')
            loader_receipt, loader_log = returning.loader()
            bindings = {
                key: value
                for key, value in returning.bindings().items()
                if key not in CONNECTION_BINDINGS
            }
            bindings.update(
                base_sha256=sha(fixture.ORIGINAL),
                target_sha256=sha(fixture.TARGET),
                physical_profile_sha256=sha(profile_path(17818).read_bytes()),
                transport_source_sha256=source_identity(),
                backup_raw_sha256=fixture.BINDINGS["backup_raw_sha256"],
                predeployment_review_sha256="8" * 64,
            )
            selection: dict[str, object] = {
                "schema": "aspex.windows.physical-updater-admission.v1",
                "operation": "inspect-system-replicas",
                "connection_binding": "current-loader-connection",
                "bindings": bindings,
                "revision": 17818,
                "nand_id": "adf1001dadf1001d",
                "chipid": 0x37B00002,
                "backup_kind": "existing-user-backup",
                "user_data_drive_writes": False,
                "complete_system_capacity_capture_authorized": True,
                "system_replicas_source_sha256": admitted.source_identity(),
                "system_capacity_bytes": fixture.CAPACITY,
            }
            if fault == "old-permission":
                del selection["complete_system_capacity_capture_authorized"]
            if fault == "changed-source":
                selection["system_replicas_source_sha256"] = "f" * 64
            permit = inputs / "read-permit.json"
            permit.write_bytes(canonical(selection))
            config = inputs / "config.json"
            config.write_bytes(
                canonical(
                    {
                        "schema": "aspex.windows.system-replicas-config.v2",
                        "operation": "install",
                        "base_image": str(base),
                        "target_image": str(target),
                        "bindings": bindings,
                        "image_receipt": str(image),
                        "bootstrap_receipt": str(boot),
                    }
                )
            )
            backup = FakeBackup(path / "backup")
            native = ReadBoundary(table, originals, backup)
            native.bad_metadata = fault == "metadata"
            supervisor = Mock()
            supervisor.confirm_exit.return_value = True
            if fault == "unknown":
                native.close_error = UnconfirmedWorkerExitError(supervisor)
            try:
                with (
                    patch.object(manager, "require_windows"),
                    patch.object(manager, "WindowsDirectory", side_effect=directory),
                    patch("tools.windows_existing_backup.ExistingBackupOwner", return_value=backup),
                    patch(
                        "tools.windows_updater_worker.WindowsReadWorker", return_value=native
                    ) as opening,
                    patch("firmware.compatibility.check", side_effect=fixture.identity),
                    patch.object(journal, "validate_target_proof", side_effect=target_proof),
                    patch.object(admitted, "CAPACITY", fixture.CAPACITY),
                    patch.object(
                        backup,
                        "verify_admitted",
                        side_effect=ValueError("Full raw differs")
                        if fault == "backup"
                        else backup.verify_admitted,
                    ),
                ):
                    args = (
                        config,
                        permit,
                        sha(permit.read_bytes()),
                        path / "backup",
                        path / "job",
                        path / "trace",
                    )
                    if fault:
                        with self.assertRaises((ValueError, OSError)):
                            manager.prepare_current(
                                *args, loader_receipt=loader_receipt, loader_log=loader_log
                            )
                    else:
                        result = deployment.run(
                            *args, loader_receipt=loader_receipt, loader_log=loader_log
                        )
                        self.assertTrue(result["complete_original_capacities_preserved"])
                        self.assertFalse(result["actual_device_writes"])
                        self.assertFalse(result["cancellation_available"])
                        self.assertTrue(native.closed)
                        with directory(path / "job", create=False) as saved:
                            transaction = v2.Transaction.open(saved, str(result["job_sha256"]))
                            self.assertEqual(dict(transaction.plan.originals), originals)
                            self.assertEqual(dict(transaction.plan.before), originals)
                            self.assertEqual(transaction.state.generation, 0)
                            capture = (path / "trace/capture-result.json").read_bytes()
                            original_receipt = (path / "trace/original-replicas.json").read_bytes()
                            evidence = admitted.Evidence(
                                b"{}",
                                capture,
                                original_receipt,
                                image.read_bytes(),
                                boot.read_bytes(),
                                loader_receipt,
                                loader_log,
                                permit.read_bytes(),
                            )
                            admitted._images(evidence, transaction.plan)
                            for tag in v2.ORDER:
                                self.assertEqual(
                                    (path / f"trace/system-{tag:02x}-capacity.bin").read_bytes(),
                                    originals[tag],
                                )
                    if fault in ("old-permission", "changed-source"):
                        opening.assert_not_called()
                    if fault in ("old-permission", "changed-source", "backup"):
                        self.assertFalse(native.reads)
                    if fault:
                        self.assertFalse((path / "trace/result.json").exists())
                        self.assertFalse((path / "job/state-00000000.json").exists())
                    else:
                        self.assertEqual(
                            {x[2] for x in native.reads if x[:2] == b"\xc0\x13"}, set(v2.ORDER)
                        )
                    if fault == "unknown":
                        self.assertEqual(len(ownership._RETAINED_DEPLOYMENTS), 1)
                        assert native.close_error is not None
                        self.assertTrue(ownership.confirm_retained_exit(native.close_error))
            finally:
                for retained in list(ownership._RETAINED_DEPLOYMENTS):
                    retained.stack.close()
                    ownership._RETAINED_DEPLOYMENTS.remove(retained)

    def test_complete_first_install_capture_creates_originals_and_v2_without_rescue(self) -> None:
        self.exercise()

    def test_old_read_permission_does_not_gain_full_capacity_scope(self) -> None:
        self.exercise("old-permission")

    def test_changed_capture_source_rejected_before_owner(self) -> None:
        self.exercise("changed-source")

    def test_backup_must_verify_before_any_device_read(self) -> None:
        self.exercise("backup")

    def test_changed_final_metadata_does_not_publish_success_or_job(self) -> None:
        self.exercise("metadata")

    def test_unknown_close_retains_owners_without_success(self) -> None:
        self.exercise("unknown")
