"""Zero-write cancellation consumes its original job before one fixed C031."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from aspex_manager import deployment, ownership
from tests import test_deployment_return as returning
from tests import test_windows_physical_transaction as physical
from tests.test_manager_deployment_ownership import Owner
from tests.test_model_deploy_journal import PROOF, Media
from tests.test_windows_updater_worker import Context
from tools import windows_deploy
from tools.model_deploy_journal import Directory, Journal, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_deploy_admission import Admission
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater_return import WindowsReturnWorker
from tools.windows_updater_transaction import RETURN_MARKER, WindowsTransactionWorker, WriteIntent
from tools.windows_updater_worker import UnconfirmedWorkerExitError

ENDPOINT = physical.ENDPOINT


@contextmanager
def fixture(
    *, current: bool = False
) -> Iterator[tuple[Journal, Media, bytes, bytes, Path, Admission]]:
    raw, log = returning.loader()
    selected = {
        **returning.bindings(),
        "loader_receipt_sha256": sha(raw),
        "loader_log_sha256": sha(log),
    }
    with patch.object(physical, "BINDINGS", selected), physical.fixture() as values:
        record, media, base, target, path = values
        value = json.loads(returning.admission(record).raw)
        value["operation"] = "inspect-system-replicas"
        del value["job_sha256"]
        if current:
            value["connection_binding"] = "current-loader-connection"
            for key in (
                "physical_port_sha256",
                "device_instance_sha256",
                "storage_identity_sha256",
                "loader_receipt_sha256",
                "loader_log_sha256",
            ):
                value["bindings"].pop(key)
        data = canonical(value)
        yield record, media, base, target, path, Admission(data, sha(data))


class CancellationTests(unittest.TestCase):
    def exercise(self, fault: str = "", *, current: bool = False) -> None:
        with fixture(current=current) as (record, media, base, target, path, admitted):
            checked = self
            sent: list[int] = []
            reads: list[bytes] = []

            class Boundary(physical.NativeBoundary, WindowsReturnWorker):
                def __init__(self) -> None:
                    physical.NativeBoundary.__init__(self, record, media)
                    self._closed = False

                def read(self, handle: int, cdb: bytes, length: int) -> bytes:
                    checked.assertIn(cdb[:2], (b"\xc0\x05", b"\xc0\x12"))
                    reads.append(cdb)
                    data = physical.NativeBoundary.read(self, handle, cdb, length)
                    if (
                        (fault == "metadata" or (fault == "metadata-second" and len(reads) > 5))
                        and cdb[:2] == b"\xc0\x05"
                        and cdb[2] != 0
                    ):
                        return data[:-1] + bytes([data[-1] ^ 1])
                    return data

                def return_to_stock(self, handle: int) -> None:
                    marker = json.loads(record.directory.read(RETURN_MARKER))
                    checked.assertEqual(
                        marker["schema"], "aspex.windows.preparation-cancel-return.v1"
                    )
                    checked.assertEqual(marker["job_sha256"], record.job.digest)
                    checked.assertEqual(marker["state_sha256"], record.state.digest)
                    checked.assertEqual(record.state.generation, 0)
                    checked.assertEqual(len(reads), 10)
                    checked.assertEqual(reads[:5], reads[5:])
                    checked.assertFalse(media.events)
                    sent.append(handle)
                    if fault == "unknown":
                        raise UnconfirmedWorkerExitError(self)
                    if fault == "return":
                        raise OSError("C031 response uncertain")
                    self.close(handle)

            native = Boundary()
            if fault == "identity":
                native.actual_identity = b"changed"
            backup = Mock()
            backup.verify_admitted.return_value = dict(physical.BACKUP)
            if fault == "backup":
                backup.verify_admitted.side_effect = ValueError("Backup differs")
            publish = record.directory.publish

            def publishing(name: str, data: bytes) -> None:
                if name == RETURN_MARKER and fault == "marker":
                    raise OSError("Marker not durable")
                publish(name, data)
                if name == RETURN_MARKER and fault == "marker-after":
                    raise OSError("Marker outcome uncertain")

            def check_owner() -> None:
                if fault == "owner-after-marker" and RETURN_MARKER in record.directory.names():
                    raise OSError("Owner identity changed")

            backup.check.side_effect = check_owner
            (path / "trace").mkdir()
            trace = EventJournal(path / "trace")
            raw, log = returning.loader()
            with (
                patch.object(
                    windows_deploy, "check_image", return_value={"exact_original_image": True}
                ),
                patch.object(windows_deploy, "WindowsReturnWorker", return_value=native) as opening,
                patch.object(record.directory, "publish", side_effect=publishing),
            ):
                args = (None if current else ENDPOINT, admitted, record, backup, trace)
                if fault:
                    with self.assertRaises((OSError, ValueError)):
                        windows_deploy.cancel_preparation(*args, loader_receipt=raw, loader_log=log)
                else:
                    result = windows_deploy.cancel_preparation(
                        *args, loader_receipt=raw, loader_log=log
                    )
                    self.assertTrue(result["cancelled"])
                    self.assertTrue(result["updater_exit_command_accepted"])
                    for key in (
                        "actual_device_writes",
                        "system_images_read_this_run",
                        "updater_exit_verified",
                        "normal_stock_restart_verified",
                        "safe_to_disconnect_established",
                    ):
                        self.assertFalse(result[key], key)
                    self.assertTrue(native.closed)
                self.assertEqual(len(sent), int(fault in ("", "return", "unknown")))
                self.assertFalse(media.writes)
                self.assertFalse(media.events)
                if RETURN_MARKER in record.directory.names():
                    count = opening.call_count
                    with self.assertRaises(ValueError):
                        windows_deploy.cancel_preparation(*args, loader_receipt=raw, loader_log=log)
                    self.assertEqual(opening.call_count, count)
                    with self.assertRaises(ValueError):
                        windows_deploy.deploy(*args, loader_receipt=raw, loader_log=log)
                    with self.assertRaises(ValueError):
                        windows_deploy.recover(
                            admitted,
                            record,
                            backup,
                            trace,
                            record.directory,
                            loader_receipt=raw,
                            loader_log=log,
                        )
                    with self.assertRaises(ValueError):
                        Journal.load(
                            record.directory,
                            base,
                            target,
                            json.loads(record.job.data)["bindings"],
                            record.job.digest,
                            context="windows",
                        )
                    with self.assertRaises(ValueError):
                        WindowsTransactionWorker(
                            ENDPOINT, trace, returning.admission(record), record
                        )
                    with self.assertRaises(ValueError):
                        WriteIntent.current(record)

    def test_prepare_exposes_cancellation_only_for_the_original_initial_install(self) -> None:
        for kind in ("original", "modified-base", "finalizer", "restoration", "archive"):
            with (
                self.subTest(kind=kind),
                fixture() as (record, media, base, target, path, admitted),
            ):
                native = physical.NativeBoundary(record, media)
                backup = Mock()
                backup.verify_admitted.return_value = {
                    **physical.BACKUP,
                    "restore_span_bytes": len(record.job.desired),
                }
                directory_type = WindowsDirectory if sys.platform == "win32" else Directory
                (path / "prepare-trace").mkdir()
                raw, log = returning.loader()
                with (
                    directory_type(path / "new-job", create=True) as directory,
                    patch.object(
                        windows_deploy, "plan", return_value={"target": {"revision": 17818}}
                    ),
                    patch.object(
                        windows_deploy,
                        "validate_target_proof",
                        return_value=len(record.job.desired) if kind == "restoration" else None,
                    ),
                    patch.object(
                        windows_deploy,
                        "finalizer_installation",
                        return_value={"finalizer_admission_sha256": "1" * 64}
                        if kind == "finalizer"
                        else None,
                    ),
                    patch.object(windows_deploy, "restoration_guard", return_value=backup.check),
                    patch.object(
                        windows_deploy,
                        "check_image",
                        return_value={"exact_original_image": kind != "modified-base"},
                    ),
                    patch.object(windows_deploy, "WindowsReadWorker", return_value=native),
                ):
                    result = windows_deploy.prepare(
                        ENDPOINT,
                        admitted,
                        json.loads(record.job.data)["bindings"],
                        base,
                        target,
                        PROOF,
                        backup,
                        directory,
                        EventJournal(path / "prepare-trace"),
                        restore_archive=Mock() if kind == "archive" else None,
                        loader_receipt=raw,
                        loader_log=log,
                    )
                    self.assertIs(result["cancellation_available"], kind == "original")
                    self.assertTrue(native.closed)
                    self.assertFalse(media.writes)

    def test_initial_preparation_metadata_twice_marker_before_one_return(self) -> None:
        self.exercise()

    def test_current_connection_uses_only_the_original_loader_bound_endpoint(self) -> None:
        self.exercise(current=True)

    def test_identity_metadata_backup_owner_and_marker_faults_never_send_return(self) -> None:
        for fault in (
            "identity",
            "metadata",
            "metadata-second",
            "backup",
            "marker",
            "marker-after",
            "owner-after-marker",
        ):
            with self.subTest(fault=fault):
                self.exercise(fault)

    def test_return_failure_or_unknown_exit_keeps_marker_and_blocks_all_reuse(self) -> None:
        for fault in ("return", "unknown"):
            with self.subTest(fault=fault):
                self.exercise(fault)

    def test_noninitial_pending_verified_and_complete_states_rejected_before_worker(self) -> None:
        for state in ("pending", "verified", "complete"):
            with (
                self.subTest(state=state),
                fixture() as (record, media, _base, _target, _path, admitted),
            ):
                record.append("intent")
                if state != "pending":
                    record.append("verified")
                if state == "complete":
                    while record.state.cursor < len(record.job.batches):
                        record.append("intent")
                        record.append("verified")
                    record.append("complete")
                with patch.object(windows_deploy, "WindowsReturnWorker") as worker:
                    raw, log = returning.loader()
                    with self.assertRaises(ValueError):
                        windows_deploy.cancel_preparation(
                            ENDPOINT,
                            admitted,
                            record,
                            Mock(),
                            Mock(),
                            loader_receipt=raw,
                            loader_log=log,
                        )
                    worker.assert_not_called()
                self.assertFalse(media.events)

    def test_modified_preimage_state_job_loader_or_permission_is_rejected(self) -> None:
        for fault in (
            "preimage",
            "state",
            "job",
            "loader",
            "operation",
            "return-scope",
            "binding",
            "original",
        ):
            with (
                self.subTest(fault=fault),
                fixture() as (record, _media, _base, _target, _path, admitted),
            ):
                raw, log = returning.loader()
                changed: Callable[[str], bytes] = record.directory.read
                if fault in ("preimage", "state", "job"):
                    name = {
                        "preimage": "before-70.bin",
                        "state": "state-00000000.json",
                        "job": "job.json",
                    }[fault]
                    original_read = record.directory.read

                    def changed_read(
                        name_to_read: str,
                        original_read: Callable[[str], bytes] = original_read,
                        name: str = name,
                    ) -> bytes:
                        data = original_read(name_to_read)
                        return data[:-1] + bytes([data[-1] ^ 1]) if name_to_read == name else data

                    changed = changed_read
                value = json.loads(admitted.raw)
                if fault == "operation":
                    value["operation"] = "install-or-update"
                elif fault == "return-scope":
                    value.pop("return_command")
                    for key in ("fixed_updater_loader_sha256", "fixed_updater_sb_sha256"):
                        value["bindings"].pop(key)
                elif fault == "binding":
                    value["bindings"]["backup_raw_sha256"] = "1" * 64
                if fault == "loader":
                    log += b"\n"
                data = canonical(value)
                with (
                    patch.object(record.directory, "read", side_effect=changed),
                    patch.object(
                        windows_deploy,
                        "check_image",
                        return_value={"exact_original_image": fault != "original"},
                    ),
                    patch.object(windows_deploy, "WindowsReturnWorker") as worker,
                    self.assertRaises((ValueError, UnicodeError)),
                ):
                    windows_deploy.cancel_preparation(
                        ENDPOINT,
                        Admission(data, sha(data)),
                        record,
                        Mock(),
                        Mock(),
                        loader_receipt=raw,
                        loader_log=log,
                    )
                worker.assert_not_called()

    def test_manager_retains_all_owners_until_unknown_return_worker_actually_exits(self) -> None:
        closed: list[str] = []
        retained: list[ownership.RetainedDeployment] = []
        context = Context()
        directory = Mock()
        directory.__enter__ = Mock(return_value=directory)
        directory.__exit__ = Mock(side_effect=lambda *_: closed.append("journal"))
        directory.names.return_value = []
        trace_owner = Mock()
        trace_owner.__enter__ = Mock(return_value=trace_owner)
        trace_owner.__exit__ = Mock(side_effect=lambda *_: closed.append("trace"))
        admission, trace = Mock(), Mock()
        selected = {"operation": "inspect-system-replicas", "return_command": "c031"}
        original_send = context.parent.send_bytes

        def send(data: bytes) -> None:
            if data == b"X":
                context.parent.sent.append(data)
                return
            original_send(data)

        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("tools.windows_updater_worker._Job", return_value=context.job),
            patch("tools.windows_updater_worker.multiprocessing.get_context", return_value=context),
            patch.object(context.parent, "send_bytes", side_effect=send),
            patch.object(context, "Process", return_value=context.process),
        ):
            worker = WindowsReturnWorker(ENDPOINT, EventJournal(Path(temporary)))
            handle = worker.open(ENDPOINT)
            context.process.stubborn = True
            context.parent.timeout = b"X"

            def cancelling(*_: object, **__: object) -> dict[str, object]:
                worker.return_to_stock(handle)
                raise AssertionError("Unknown worker must not succeed")

            with (
                patch.object(
                    deployment,
                    "reviewed_selection",
                    return_value=(
                        {"base_image": "base", "target_image": "target"},
                        ENDPOINT,
                        {},
                        admission,
                        selected,
                    ),
                ),
                patch.object(deployment, "bounded_file", return_value=b"fixture"),
                patch.object(deployment, "require_windows"),
                patch.object(deployment, "BackupOwner", return_value=Owner("backup", closed)),
                patch.object(deployment, "WindowsDirectory", side_effect=[directory, trace_owner]),
                patch.object(deployment, "EventJournal", return_value=trace),
                patch.object(Journal, "load", return_value=Mock()),
                patch.object(deployment, "cancel_prepared_job", side_effect=cancelling),
                patch.object(ownership, "_RETAINED_DEPLOYMENTS", retained),
            ):
                with self.assertRaises(UnconfirmedWorkerExitError) as caught:
                    deployment.cancel_preparation(
                        Path("config"),
                        Path("admission"),
                        "a" * 64,
                        Path("backup"),
                        Path("journal"),
                        Path("trace"),
                        job_sha256="b" * 64,
                        loader_receipt=b"receipt",
                        loader_log=b"log",
                    )
                self.assertEqual(closed, [])
                trace.seal.assert_not_called()
                self.assertEqual(context.parent.sent.count(b"X"), 1)
                self.assertFalse(deployment.confirm_retained_exit(caught.exception))
                with self.assertRaises(OSError):
                    deployment.cancel_preparation(
                        Path("config"),
                        Path("admission"),
                        "a" * 64,
                        Path("backup"),
                        Path("journal"),
                        Path("trace"),
                        job_sha256="b" * 64,
                        loader_receipt=b"receipt",
                        loader_log=b"log",
                    )
                self.assertEqual(context.parent.sent.count(b"X"), 1)
                context.process.alive, context.process.exitcode = False, -9
                self.assertTrue(deployment.confirm_retained_exit(caught.exception))
                self.assertEqual(closed, ["trace", "journal", "backup"])


if __name__ == "__main__":
    unittest.main()
