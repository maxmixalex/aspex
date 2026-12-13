"""Fixed terminal return requires complete media proof and an immutable one-attempt marker."""

from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, redirect_stderr
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from aspex_manager import __main__ as entry
from aspex_manager import deployment, inspection
from aspex_manager.web import Desktop
from finalizer.windows_output import UnconfirmedWorkerExitError, _Pipe
from firmware.compatibility import profile_path
from tests import test_windows_physical_transaction as physical
from tests.test_finalizer_windows_output import WorkerPipe
from tests.test_model_deploy_journal import Media, fixture_bytes
from tests.test_updater_loader_receipt import encoded, evidence
from tests.test_windows_updater_worker import Context
from tools import model_deploy_journal as journal_api
from tools import windows_deploy, windows_deploy_admission, windows_updater_transaction
from tools.model_deploy_journal import Journal, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_deploy_admission import Admission
from tools.windows_updater_transaction import RETURN_MARKER, WindowsTransactionWorker, return_record

ENDPOINT = physical.ENDPOINT


def bindings(*, returning: bool = True) -> dict[str, str]:
    base, target, _table, _before = fixture_bytes()
    result = {
        **physical.BINDINGS,
        "native_admission_sha256": "1" * 64,
        "acquisition_evidence_sha256": "2" * 64,
        "stock_recovery_evidence_sha256": "3" * 64,
        "base_sha256": sha(base),
        "target_sha256": sha(target),
        "physical_profile_sha256": sha(profile_path(17818).read_bytes()),
        "transport_source_sha256": windows_deploy_admission.source_identity(),
    }
    if returning:
        result.update(
            fixed_updater_loader_sha256="d" * 64,
            fixed_updater_sb_sha256=inspection.FIXED_UPDATER_SHA256,
        )
    return result


def admission(record: Journal, *, returning: bool = True) -> Admission:
    value = {
        "schema": "aspex.windows.physical-updater-admission.v1",
        "operation": "install-or-update",
        "bindings": json.loads(record.job.data)["bindings"],
        "user_data_drive_writes": False,
        "revision": 17818,
        "nand_id": "adf1001dadf1001d",
        "reader_build_id": "a" * 32,
        "job_sha256": record.job.digest,
    }
    if returning:
        value["return_command"] = "c031"
    raw = canonical(value)
    return Admission(raw, sha(raw))


@contextmanager
def fixture(
    *, returning: bool = True, no_writes: bool = False
) -> Iterator[tuple[Journal, Media, bytes, bytes, Path, Admission]]:
    selected = bindings(returning=returning)
    base, target, table, before = fixture_bytes()
    if no_writes:
        target = base
        before = {tag: base.ljust(len(data), b"\xff") for tag, data in before.items()}
        selected["target_sha256"] = sha(target)
    with (
        patch.object(physical, "BINDINGS", selected),
        patch.object(physical, "fixture_bytes", return_value=(base, target, table, before)),
        physical.fixture() as values,
    ):
        record, media, base, target, path = values
        yield record, media, base, target, path, admission(record, returning=returning)


def loader() -> tuple[bytes, bytes]:
    _selected, receipt, events = evidence()
    return encoded(receipt, events)


def complete(record: Journal, media: Media, path: Path) -> None:
    native = physical.NativeBoundary(record, media)
    (path / "precomplete").mkdir()
    host = windows_deploy.Host(
        ENDPOINT,
        native,
        json.loads(record.job.data)["bindings"],
        lambda: None,
        EventJournal(path / "precomplete"),
        record,
        native,
    )
    try:
        journal_api.execute(host, record)
        host.finish()
    finally:
        host.close()


class DeploymentReturnTests(unittest.TestCase):
    def test_admission_and_actual_loader_remain_independent_and_fixed(self) -> None:
        with fixture() as (record, _media, _base, _target, _path, permitted):
            selected = json.loads(record.job.data)["bindings"]
            raw, log = loader()
            self.assertIsNotNone(permitted.loader_evidence(ENDPOINT, selected, raw, log))
            for receipt, events in ((None, None), (raw, None), (raw, log + b"\n")):
                with self.subTest(receipt=receipt is None), self.assertRaises(ValueError):
                    permitted.loader_evidence(ENDPOINT, selected, receipt, events)
            with patch.object(windows_deploy, "WindowsTransactionWorker") as native:
                with self.assertRaises(ValueError):
                    windows_deploy.deploy(ENDPOINT, permitted, record, Mock(), Mock())
                native.assert_not_called()
            for kind in ("command", "revision", "image", "missing-loader", "legacy", "extra"):
                value = json.loads(permitted.raw)
                if kind == "command":
                    value["return_command"] = "c042"
                elif kind == "revision":
                    value["revision"] = 19148
                    value["bindings"]["physical_profile_sha256"] = sha(
                        profile_path(19148).read_bytes()
                    )
                elif kind == "image":
                    value["bindings"]["fixed_updater_sb_sha256"] = "1" * 64
                elif kind == "missing-loader":
                    del value["bindings"]["fixed_updater_loader_sha256"]
                elif kind == "legacy":
                    del value["return_command"]
                else:
                    value["bindings"]["fixed_updater_extra_sha256"] = "1" * 64
                wire = canonical(value)
                with self.subTest(kind=kind), self.assertRaises(ValueError):
                    Admission(wire, sha(wire)).inspect(ENDPOINT, value["bindings"])
            self.assertLessEqual(
                set(inspection.SOURCE_FILES), set(windows_deploy_admission.SOURCE_FILES)
            )
        with fixture(returning=False) as (record, _media, _base, _target, _path, legacy):
            self.assertIsNone(
                legacy.loader_evidence(
                    ENDPOINT, json.loads(record.job.data)["bindings"], None, None
                )
            )

    def test_complete_three_replica_engine_precedes_one_return_and_blocks_reopen(self) -> None:
        self.exercise("")

    def test_readback_sync_owner_marker_return_close_and_log_faults_do_not_succeed(self) -> None:
        for fault in (
            "readback",
            "sync",
            "owner",
            "marker",
            "marker-after",
            "return",
            "close",
            "owner-after",
            "accepted-log",
        ):
            with self.subTest(fault=fault):
                self.exercise(fault)

    def exercise(self, fault: str) -> None:
        with fixture() as (record, media, base, target, path, permitted):
            checked = self
            sent: list[int] = []
            real_publish = record.directory.publish

            class Boundary(physical.NativeBoundary):
                def read(self, handle: int, cdb: bytes, length: int) -> bytes:
                    data = super().read(handle, cdb, length)
                    if (
                        fault == "readback"
                        and cdb[1] == 0x13
                        and len(media.writes) == len(record.job.batches)
                    ):
                        return bytes([data[0] ^ 1]) + data[1:]
                    return data

                def synchronize(self, handle: int) -> None:
                    if fault == "sync" and record.state.complete:
                        raise OSError("child complete synchronization failed")
                    super().synchronize(handle)

                def return_to_stock(self, handle: int) -> None:
                    checked.assertFalse(self.closed)
                    checked.assertTrue(record.state.complete)
                    checked.assertTrue(self.guard.journal.state.complete)
                    checked.assertEqual(self.generation, record.state.generation)
                    checked.assertEqual(
                        record.directory.read(RETURN_MARKER),
                        return_record(permitted, record, ENDPOINT),
                    )
                    checked.assertEqual(media.writes, list(record.job.batches))
                    for tag in journal_api.TAGS:
                        checked.assertEqual(bytes(media.media[tag]), record.job.desired)
                    sent.append(handle)
                    if fault in ("return", "close"):
                        raise OSError("terminal response or close is uncertain")
                    self.close(handle)

            native = Boundary(record, media)
            backup = Mock()
            backup.verify_admitted.return_value = dict(physical.BACKUP)

            def owner_check() -> None:
                if fault == "owner" and record.state.complete:
                    raise OSError("retained owner changed")
                if fault == "owner-after" and sent:
                    raise OSError("retained owner changed after return")

            backup.check.side_effect = owner_check

            def publish(name: str, data: bytes) -> None:
                if name == RETURN_MARKER and fault == "marker":
                    raise OSError("marker publication failed before commit")
                real_publish(name, data)
                if name == RETURN_MARKER and fault == "marker-after":
                    raise OSError("marker publication outcome uncertain")

            (path / "trace").mkdir()
            trace = EventJournal(path / "trace")
            append = trace.append

            def event(kind: str, rows: list[Mapping[str, object]]) -> None:
                if fault == "accepted-log" and any(row.get("phase") == "accepted" for row in rows):
                    raise OSError("accepted-event publication failed")
                append(kind, rows)

            raw, log = loader()
            with (
                patch.object(
                    windows_deploy, "WindowsTransactionWorker", return_value=native
                ) as opening,
                patch.object(record.directory, "publish", side_effect=publish),
                patch.object(trace, "append", side_effect=event),
            ):
                args = (ENDPOINT, permitted, record, backup, trace)
                if fault:
                    with self.assertRaises((OSError, ValueError, RuntimeError)):
                        windows_deploy.deploy(*args, loader_receipt=raw, loader_log=log)
                else:
                    result = windows_deploy.deploy(*args, loader_receipt=raw, loader_log=log)
                    self.assertTrue(result["worker_closed_successfully"])
                    self.assertTrue(result["updater_exit_command_accepted"])
                    for key in (
                        "original_system_restart_observed",
                        "updater_exit_verified",
                        "normal_stock_restart_verified",
                        "safe_to_disconnect_established",
                    ):
                        self.assertFalse(result[key], key)
                self.assertEqual(
                    len(sent), int(fault in ("", "return", "close", "owner-after", "accepted-log"))
                )
                self.assertTrue(native.closed)
                if RETURN_MARKER in record.directory.names():
                    before = opening.call_count
                    with self.assertRaisesRegex(ValueError, "already reserved"):
                        windows_deploy.deploy(*args, loader_receipt=raw, loader_log=log)
                    self.assertEqual(opening.call_count, before)
                    with self.assertRaises(ValueError):
                        Journal.load(
                            record.directory,
                            base,
                            target,
                            json.loads(record.job.data)["bindings"],
                            record.job.digest,
                            context="windows",
                        )

    def test_child_checks_actual_complete_state_and_closes_only_once(self) -> None:
        for state in (
            "complete",
            "initial",
            "pending",
            "legacy",
            "return-failure",
            "close-failure",
        ):
            returning = state != "legacy"
            with fixture(returning=returning) as (record, media, _base, _target, path, permitted):
                if state in ("complete", "legacy", "return-failure", "close-failure"):
                    complete(record, media, path)
                elif state == "pending":
                    record.append("intent")
                native = physical.NativeBoundary(record, media)
                closes: list[int] = []

                def close(
                    handle: int,
                    closes: list[int] = closes,
                    state: str = state,
                    native: physical.NativeBoundary = native,
                ) -> None:
                    closes.append(handle)
                    if state == "close-failure":
                        raise OSError("native close uncertain")
                    native.closed = True

                pipe = WorkerPipe([b"G", b"O", b"X", b"X"])
                with (
                    patch.object(
                        windows_updater_transaction, "TransactionStorageApi", return_value=native
                    ),
                    patch.object(native, "close", side_effect=close),
                    patch(
                        "tools.windows_updater_return.request_return",
                        side_effect=OSError("native return failed")
                        if state == "return-failure"
                        else None,
                    ) as send,
                ):
                    args = (
                        cast(_Pipe, pipe),
                        ENDPOINT,
                        permitted,
                        record.job,
                        record.state,
                        record.directory.read(f"state-{record.state.generation:08d}.json"),
                    )
                    if state == "complete":
                        windows_updater_transaction._transaction_worker(*args)
                        self.assertEqual(pipe.responses, [b"0", b"0", b"0"])
                    else:
                        with self.assertRaises(SystemExit):
                            windows_updater_transaction._transaction_worker(*args)
                        self.assertTrue(pipe.responses[-1].startswith(b"1"))
                    self.assertEqual(
                        send.call_count,
                        int(state in ("complete", "return-failure", "close-failure")),
                    )
                    self.assertEqual(closes, [1])

    def test_supervised_unknown_exit_keeps_marker_and_never_sends_a_second_x(self) -> None:
        for fault in ("", "timeout", "unconfirmed", "exit"):
            with fixture(no_writes=True) as (record, media, _base, _target, path, permitted):
                self.assertEqual(record.job.batches, ())
                complete(record, media, path)
                self.assertTrue(record.state.complete)
                self.assertEqual(media.writes, [])
                marker = return_record(permitted, record, ENDPOINT)
                record.directory.publish(RETURN_MARKER, marker)
                context = Context()
                original_send = context.parent.send_bytes

                def send(
                    data: bytes,
                    original_send: Callable[[bytes], None] = original_send,
                    context: Context = context,
                    fault: str = fault,
                ) -> None:
                    if data == b"X" and fault == "unconfirmed":
                        context.parent.sent.append(data)
                        return
                    original_send(b"C" if data == b"X" else data)
                    if data == b"X":
                        context.parent.sent[-1] = b"X"

                (path / "worker").mkdir()
                with (
                    patch("tools.windows_updater_worker._Job", return_value=context.job),
                    patch(
                        "tools.windows_updater_worker.multiprocessing.get_context",
                        return_value=context,
                    ),
                    patch.object(context.parent, "send_bytes", side_effect=send),
                    patch.object(context, "Process", return_value=context.process) as process,
                ):
                    worker = WindowsTransactionWorker(
                        ENDPOINT, EventJournal(path / "worker"), permitted, record
                    )
                    self.assertIs(
                        process.call_args.kwargs["target"],
                        windows_updater_transaction._transaction_worker,
                    )
                    self.assertEqual(process.call_args.kwargs["args"][1], ENDPOINT)
                    handle = worker.open(ENDPOINT)
                    if fault in ("timeout", "unconfirmed"):
                        context.parent.timeout = b"X"
                        context.process.stubborn = fault == "unconfirmed"
                    elif fault == "exit":
                        context.parent.exit_failure = True
                    if fault:
                        expected = UnconfirmedWorkerExitError if fault == "unconfirmed" else OSError
                        with self.assertRaises(expected):
                            worker.return_to_stock(handle)
                    else:
                        worker.return_to_stock(handle)
                    before = list(context.parent.sent)
                    with self.assertRaises(OSError):
                        worker.return_to_stock(handle)
                    self.assertEqual(before.count(b"X"), 1)
                    if fault == "unconfirmed":
                        self.assertFalse(worker.confirm_exit())
                        self.assertFalse(context.process.closed)
                        context.process.alive, context.process.exitcode = False, -9
                        self.assertTrue(worker.confirm_exit())
                    worker.close(handle)
                    self.assertEqual(context.parent.sent, before)
                    self.assertEqual(record.directory.read(RETURN_MARKER), marker)

    def test_loader_directory_cli_and_desktop_forward_exact_selected_bytes(self) -> None:
        raw, log = loader()
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / "load-receipt.json").write_bytes(raw)
            (folder / "run.jsonl").write_bytes(log)
            argv = [
                "updater-deploy",
                "--config",
                "config",
                "--admission",
                "admission",
                "--admission-sha256",
                "a" * 64,
                "--backup",
                "backup",
                "--journal",
                "journal",
                "--trace",
                "trace",
                "--job-sha256",
                "b" * 64,
                "--loader-results",
                str(folder),
            ]
            with patch.object(deployment, "run", return_value={}) as running:
                self.assertEqual(entry.main(argv), 0)
                self.assertEqual(running.call_args.kwargs["loader_receipt"], raw)
                self.assertEqual(running.call_args.kwargs["loader_log"], log)
            failure = UnconfirmedWorkerExitError(Mock())
            with (
                patch.object(deployment, "run", side_effect=failure),
                patch("aspex_manager.original_data_backup.wait_for_retained_exit") as waiting,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(entry.main(argv), 1)
                waiting.assert_called_once_with(failure)
            (folder / "run.jsonl").unlink()
            with patch.object(deployment, "run") as running, redirect_stderr(io.StringIO()):
                self.assertEqual(entry.main(argv), 1)
                running.assert_not_called()
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "deployment.json"
            config.write_text(json.dumps({"schema": "aspex.windows.deployment-input.v1"}))
            desktop = Desktop(None)
            request: dict[str, object] = {
                "action": "updater-deploy",
                "config": str(config),
                "admission": "admission",
                "admission_sha256": "a" * 64,
                "backup": "backup",
                "journal": "journal",
                "trace": "trace",
                "job_sha256": "b" * 64,
                "loader_receipt": base64.b64encode(raw).decode(),
                "loader_log": base64.b64encode(log).decode(),
            }
            with patch(
                "aspex_manager.web.run_deployment",
                return_value={
                    "job_sha256": "b" * 64,
                    "updater_exit_command_accepted": True,
                    "next_step": "Keep this connection until Home",
                },
            ) as running:
                result = cast(dict[str, object], desktop.perform(request))
                self.assertEqual(running.call_args.kwargs["loader_receipt"], raw)
                self.assertEqual(running.call_args.kwargs["loader_log"], log)
                self.assertEqual(result["next_step"], "Keep this connection until Home")

    def test_manager_rejects_wrong_loader_before_any_native_owner_or_worker(self) -> None:
        with fixture() as (record, _media, _base, _target, path, permitted):
            selected_bindings = json.loads(record.job.data)["bindings"]
            selected = permitted.inspect(ENDPOINT, selected_bindings)
            raw, log = loader()
            arguments = (
                path / "config",
                path / "admission",
                permitted.expected_sha256,
                path / "backup",
                path / "journal",
                path / "trace",
            )
            with (
                patch.object(
                    deployment,
                    "reviewed_selection",
                    return_value=({}, ENDPOINT, selected_bindings, permitted, selected),
                ),
                patch.object(deployment, "require_windows") as windows,
                patch.object(deployment, "BackupOwner") as backup,
                patch.object(deployment, "deploy") as execute,
                self.assertRaises(ValueError),
            ):
                deployment.run(
                    *arguments,
                    job_sha256=record.job.digest,
                    loader_receipt=raw,
                    loader_log=log + b"\n",
                )
            windows.assert_not_called()
            backup.assert_not_called()
            execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
