"""A reviewed package is portable; each prepared device transaction is not."""

from __future__ import annotations

import json
import sys
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from finalizer.windows_output import UnconfirmedWorkerExitError, _Pipe
from tests import test_deployment_return as returning
from tests import test_windows_physical_transaction as physical
from tests.test_finalizer_windows_output import WorkerPipe
from tests.test_model_deploy_journal import PROOF, Media, synthetic_plan
from tests.test_updater_loader_receipt import encoded, evidence
from tools import model_deploy_journal as journal_api
from tools import windows_deploy, windows_updater_transaction
from tools.model_deploy_journal import Journal, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_deploy_admission import (
    CONNECTION_BINDINGS,
    CURRENT_CONNECTION,
    Admission,
    RecoveryConnection,
)
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater import Endpoint
from tools.windows_updater_transaction import WindowsTransactionWorker

ENDPOINT = physical.ENDPOINT


def portable_admission(record: Journal, *, preparing: bool = False) -> Admission:
    document = json.loads(returning.admission(record).raw)
    document["connection_binding"] = CURRENT_CONNECTION
    document["bindings"] = {
        key: value for key, value in document["bindings"].items() if key not in CONNECTION_BINDINGS
    }
    if preparing:
        document["operation"] = "inspect-system-replicas"
        del document["job_sha256"]
    raw = canonical(document)
    return Admission(raw, sha(raw))


@contextmanager
def fixture() -> Iterator[tuple[Journal, Media, bytes, bytes, Path, Admission]]:
    raw, log = returning.loader()
    selected = {
        **returning.bindings(),
        "loader_receipt_sha256": sha(raw),
        "loader_log_sha256": sha(log),
    }
    with patch.object(physical, "BINDINGS", selected), physical.fixture() as values:
        record, media, base, target, path = values
        yield record, media, base, target, path, portable_admission(record)


class CurrentDeploymentTests(unittest.TestCase):
    def test_package_has_no_session_pins_and_job_requires_exact_loader_and_endpoint(self) -> None:
        with fixture() as (record, _media, _base, _target, _path, admission):
            current = json.loads(record.job.data)["bindings"]
            immutable = json.loads(admission.raw)["bindings"]
            raw, log = returning.loader()
            self.assertIsNotNone(admission.loader_evidence(None, immutable, raw, log))
            admission.deployment(ENDPOINT, record.job)
            self.assertIsNotNone(admission.loader_evidence(ENDPOINT, current, raw, log))
            for field in CONNECTION_BINDINGS:
                partial = {**immutable, field: current[field]}
                with self.subTest(field=field), self.assertRaises(ValueError):
                    admission.inspect(None, partial)
                bad = json.loads(admission.raw)
                bad["bindings"][field] = current[field]
                wire = canonical(bad)
                with self.assertRaises(ValueError):
                    Admission(wire, sha(wire)).inspect(None, current)
            with self.assertRaises(ValueError):
                admission.deployment(replace(ENDPOINT, instance_sha256="f" * 64), record.job)
            _, receipt, events = evidence()
            # A different valid supervised result is a new loading operation.
            events[2]["tag"] = 20
            events[3]["tag"] = 20
            newer, new_log = encoded(receipt, events)
            with self.assertRaisesRegex(ValueError, "same Loader"):
                admission.loader_evidence(ENDPOINT, current, newer, new_log)
            with patch.object(windows_deploy, "WindowsTransactionWorker") as worker:
                with self.assertRaises(ValueError):
                    windows_deploy.deploy(
                        None,
                        admission,
                        record,
                        Mock(),
                        Mock(),
                        loader_receipt=newer,
                        loader_log=new_log,
                    )
                worker.assert_not_called()

    def test_prepare_binds_one_actual_handle_and_checks_backup_before_first_cdb(self) -> None:
        for fault in ("", "backup", "identity"):
            with self.subTest(fault=fault):
                self.prepare_case(fault)

    def prepare_case(self, fault: str) -> None:
        with fixture() as (record, media, base, target, path, _admission):
            admission = portable_admission(record, preparing=True)
            immutable = json.loads(admission.raw)["bindings"]
            native = physical.NativeBoundary(record, media)
            opened: list[int] = []
            verified: list[bool] = []
            reads: list[int] = []
            real_read, real_open = native.read, native.open

            def open_one(endpoint: object) -> int:
                self.assertEqual(endpoint, ENDPOINT)
                opened.append(1)
                return real_open(ENDPOINT)

            def read(handle: int, cdb: bytes, count: int) -> bytes:
                self.assertEqual(verified, [True])
                reads.append(cdb[1])
                return real_read(handle, cdb, count)

            backup = Mock()

            def verify(_document: object, bindings: dict[str, str]) -> dict[str, str]:
                self.assertEqual(bindings["physical_port_sha256"], ENDPOINT.port_sha256)
                self.assertEqual(bindings["device_instance_sha256"], ENDPOINT.instance_sha256)
                if fault == "backup":
                    raise ValueError("retained raw backup differs")
                verified.append(True)
                return dict(physical.BACKUP)

            backup.verify_admitted.side_effect = verify
            raw, log = returning.loader()
            directory_type = WindowsDirectory if sys.platform == "win32" else journal_api.Directory
            (path / "trace").mkdir()
            proposed = synthetic_plan(base, target)
            proposed["target"]["revision"] = 17818
            with (
                directory_type(path / "prepared", create=True) as output,
                patch.object(windows_deploy, "plan", return_value=proposed),
                patch.object(windows_deploy, "validate_target_proof", return_value=None),
                patch.object(
                    windows_deploy, "check_image", return_value={"exact_original_image": False}
                ) as image_check,
                patch.object(windows_deploy, "WindowsReadWorker", return_value=native) as factory,
                patch.object(native, "open", side_effect=open_one),
                patch.object(native, "read", side_effect=read),
                patch.object(
                    native,
                    "identity",
                    side_effect=OSError("identity failed") if fault == "identity" else None,
                    return_value=b"storage",
                ),
            ):
                arguments = (
                    None,
                    admission,
                    immutable,
                    base,
                    target,
                    PROOF,
                    backup,
                    output,
                    EventJournal(path / "trace"),
                )
                if fault:
                    with self.assertRaises((ValueError, OSError)):
                        windows_deploy.prepare(*arguments, loader_receipt=raw, loader_log=log)
                    self.assertEqual(reads, [])
                else:
                    result = windows_deploy.prepare(*arguments, loader_receipt=raw, loader_log=log)
                    self.assertFalse(result["cancellation_available"])
                    image_check.assert_called_once_with(base, revision=17818)
                    job = json.loads(output.read("job.json"))
                    self.assertEqual(result["job_sha256"], sha(output.read("job.json")))
                    self.assertEqual(job["bindings"]["loader_receipt_sha256"], sha(raw))
                    self.assertEqual(job["bindings"]["loader_log_sha256"], sha(log))
                    self.assertEqual(job["bindings"]["storage_identity_sha256"], sha(b"storage"))
                    self.assertEqual(set(job["bindings"]) - set(immutable), CONNECTION_BINDINGS)
                    self.assertEqual(set(reads), {5, 18, 19})
                self.assertEqual(opened, [1])
                self.assertTrue(native.closed)
                self.assertEqual(factory.call_args.kwargs["discover_port"], ENDPOINT.port_sha256)
            self.assertEqual(immutable, json.loads(admission.raw)["bindings"])

    def test_discovery_child_requires_the_prepared_endpoint_before_open(self) -> None:
        for fault in ("", "ambiguous", "different-instance", "partial"):
            with fixture() as (record, media, _base, _target, _path, admission):
                native = physical.NativeBoundary(record, media)
                endpoint = ENDPOINT
                if fault == "different-instance":
                    endpoint = replace(ENDPOINT, instance_sha256="f" * 64)
                if fault == "partial":
                    record.append("intent")
                pipe = WorkerPipe([b"G", b"O", b"C"])
                with (
                    patch.object(
                        windows_updater_transaction, "TransactionStorageApi", return_value=native
                    ),
                    patch.object(
                        native,
                        "endpoints",
                        return_value=(endpoint, endpoint) if fault == "ambiguous" else (endpoint,),
                    ),
                    patch.object(native, "open", wraps=native.open) as opening,
                ):
                    args = (
                        cast(_Pipe, pipe),
                        None,
                        admission,
                        record.job,
                        record.state,
                        record.directory.read(f"state-{record.state.generation:08d}.json"),
                    )
                    if fault:
                        with self.assertRaises(SystemExit):
                            windows_updater_transaction._transaction_worker(*args)
                        opening.assert_not_called()
                    else:
                        windows_updater_transaction._transaction_worker(*args)
                        self.assertEqual(
                            json.loads(pipe.responses[0][1:])["port_sha256"], ENDPOINT.port_sha256
                        )
                        self.assertEqual(pipe.responses[1:], [b"0", b"0"])
                        opening.assert_called_once_with(ENDPOINT)
                        self.assertTrue(native.closed)

    def test_partial_current_connection_job_requires_separate_recovery_before_worker(self) -> None:
        with fixture() as (record, _media, _base, _target, _path, admission):
            record.append("intent")
            with (
                patch("tools.windows_updater_worker._Job") as owner,
                self.assertRaisesRegex(ValueError, "separately reviewed recovery"),
            ):
                WindowsTransactionWorker(None, Mock(), admission, record)
            owner.assert_not_called()


class RecoveryTests(unittest.TestCase):
    def exercise_recovery(self, fault: str) -> None:
        with fixture() as (record, media, _base, _target, path, admission):
            record.append("intent")
            initial = record.state
            original_job = record.directory.read("job.json")
            original_state = record.directory.read(f"state-{initial.generation:08d}.json")
            pending = record.job.batches[0]
            first = pending.start * 2048
            media.media[pending.tag][first : first + 7] = b"torn!!!"
            if fault == "outside":
                media.media[pending.tag][0] ^= 1
            if fault == "marker":
                record.directory.publish(windows_updater_transaction.RETURN_MARKER, b"reserved")
            endpoint = replace(ENDPOINT, instance_sha256="e" * 64, port_sha256="f" * 64)
            if fault == "port":
                endpoint = replace(endpoint, port_sha256="e" * 64)
            _, receipt, events = evidence()
            receipt["usb_port_sha256"] = "f" * 64
            for event in events:
                if event.get("event") == "result":
                    event["usb_port_sha256"] = "f" * 64
            raw, log = encoded(receipt, events)
            if fault == "log":
                log += b"\n"
            returned: list[int] = []
            checked = self
            close_error = UnconfirmedWorkerExitError(Mock())

            class Boundary(physical.NativeBoundary):
                def endpoints(self) -> tuple[Endpoint, ...]:
                    return (endpoint,)

                def open(self, actual: Endpoint) -> int:
                    checked.assertEqual(actual, endpoint)
                    return 1

                def abort(self) -> None:
                    self.closed = True

                def return_to_stock(self, handle: int) -> None:
                    checked.assertTrue(record.state.complete)
                    checked.assertTrue(self.guard.journal.state.complete)
                    checked.assertEqual(self.generation, record.state.generation)
                    returned.append(handle)
                    self.close(handle)

            discovery = Boundary(record, media)
            discovery.actual_identity = b"new storage identity"
            native = Boundary(record, media)
            native.actual_identity = discovery.actual_identity
            backup = Mock()
            backup.verify_admitted.return_value = dict(physical.BACKUP)
            directory_type = WindowsDirectory if sys.platform == "win32" else journal_api.Directory
            with (
                directory_type(path / "recovery", create=True) as output,
                patch.object(
                    windows_deploy, "WindowsReadWorker", return_value=discovery
                ) as opening,
                patch.object(
                    windows_deploy, "WindowsTransactionWorker", return_value=native
                ) as writing,
                patch.object(
                    discovery,
                    "close",
                    side_effect=close_error if fault == "close" else discovery.close,
                ),
            ):
                args = (admission, record, backup, EventJournal(path / "recovery"), output)
                if fault:
                    with self.assertRaises((ValueError, OSError)):
                        windows_deploy.recover(*args, loader_receipt=raw, loader_log=log)
                else:
                    result = windows_deploy.recover(*args, loader_receipt=raw, loader_log=log)
                    self.assertTrue(result["worker_closed_successfully"])
                    self.assertTrue(result["updater_exit_command_accepted"])
                    self.assertFalse(result["safe_to_disconnect_established"])
                    session = output.read("recovery-session.json")
                    self.assertEqual(result["recovery_session_sha256"], sha(session))
                    saved = json.loads(session)
                    self.assertEqual(saved["initial_state_sha256"], initial.digest)
                    self.assertEqual(saved["endpoint"]["port_sha256"], endpoint.port_sha256)
                    self.assertEqual(saved["loader_receipt_sha256"], sha(raw))
                    self.assertFalse(saved["ram_session_nonce_proven"])
                    self.assertNotIn("preflight_complete_before_writes", saved)
                    self.assertTrue(record.state.complete)
                    self.assertEqual(returned, [1])
                    self.assertEqual(set(media.media), {0x50, 0x60, 0x70})
                    for content in media.media.values():
                        self.assertEqual(bytes(content), record.job.desired)
                    connection = writing.call_args.kwargs["recovery"]
                    self.assertIsInstance(connection, RecoveryConnection)
                    self.assertEqual(connection.initial_state, initial)
                    self.assertEqual(connection.initial_record, original_state)
                self.assertEqual(record.directory.read("job.json"), original_job)
                self.assertEqual(
                    record.directory.read(f"state-{initial.generation:08d}.json"), original_state
                )
                if fault in ("marker", "log"):
                    opening.assert_not_called()
                if fault in ("marker", "log", "port", "close"):
                    writing.assert_not_called()
                if fault:
                    self.assertEqual(media.writes, [])
                    self.assertEqual(returned, [])

    def test_pending_torn_recovers_using_the_same_plan_and_three_complete_readbacks(self) -> None:
        self.exercise_recovery("")

    def test_recovery_faults_do_not_write_or_repeat_a_reserved_return(self) -> None:
        for fault in ("outside", "marker", "log", "port", "close"):
            with self.subTest(fault=fault):
                self.exercise_recovery(fault)

    def test_child_recovery_rechecks_starting_state_and_actual_new_identity(self) -> None:
        for fault in ("", "state", "identity", "endpoint"):
            with fixture() as (record, media, _base, _target, _path, admission):
                record.append("intent")
                endpoint = replace(ENDPOINT, instance_sha256="e" * 64, port_sha256="f" * 64)
                _, receipt, events = evidence()
                receipt["usb_port_sha256"] = endpoint.port_sha256
                for event in events:
                    if event.get("event") == "result":
                        event["usb_port_sha256"] = endpoint.port_sha256
                raw, log = encoded(receipt, events)
                connection = RecoveryConnection.create(
                    admission, record, endpoint, b"new identity", raw, log
                )
                if fault == "state":
                    record.append("verified")
                pipe = WorkerPipe([b"G", b"O", b"C"])
                native = physical.NativeBoundary(record, media)
                native.actual_identity = b"old identity" if fault == "identity" else b"new identity"
                with (
                    patch.object(
                        windows_updater_transaction, "TransactionStorageApi", return_value=native
                    ),
                    patch.object(native, "endpoints", return_value=(endpoint,)),
                    patch.object(native, "open", return_value=1) as opening,
                ):
                    selected = ENDPOINT if fault == "endpoint" else endpoint
                    args = (
                        cast(_Pipe, pipe),
                        selected,
                        admission,
                        record.job,
                        record.state,
                        record.directory.read(f"state-{record.state.generation:08d}.json"),
                        connection,
                    )
                    if fault:
                        with self.assertRaises(SystemExit):
                            windows_updater_transaction._transaction_worker(*args)
                        if fault != "identity":
                            opening.assert_not_called()
                    else:
                        windows_updater_transaction._transaction_worker(*args)
                        self.assertEqual(pipe.responses, [b"0", b"0", b"0"])
                    self.assertEqual(media.writes, [])


if __name__ == "__main__":
    unittest.main()
