"""Offline once-only return after a real three-replica bitwise-NAND transaction."""

from __future__ import annotations

import io
import json
import struct
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stdout
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, patch

from aspex_manager import __main__ as entry
from aspex_manager import ownership, system_replicas
from aspex_manager import system_replicas_return as manager
from aspex_manager.inspection import FIXED_UPDATER_SHA256
from finalizer.windows_output import _Pipe
from tests.test_deployment_return import loader
from tests.test_finalizer_windows_output import WorkerPipe
from tests.test_windows_replica_rewrite import directory
from tests.test_windows_system_replicas import Media, identity, inputs, make_plan
from tests.test_windows_updater_worker import ENDPOINT, Context
from tools import windows_system_return as returning
from tools import windows_updater_worker
from tools.model_deploy_journal import Directory, canonical, sha
from tools.windows_system_replicas import SystemPlan, Transaction
from tools.windows_system_replicas_admission import source_identity as writer_identity
from tools.windows_updater import Endpoint
from tools.windows_updater_worker import UnconfirmedWorkerExitError

IDENTITY = b"identity"
WRITER_PERMISSION = "8" * 64


@dataclass
class Case:
    path: Path
    plan: SystemPlan
    media: Media
    history: tuple[bytes, ...]
    completed: bytes
    contract: bytes
    receipt: bytes
    log: bytes
    permission: bytes

    def inspect(self) -> returning.Admission:
        return returning.inspect(
            self.permission,
            sha(self.permission),
            self.plan,
            self.history,
            self.completed,
            self.contract,
            self.receipt,
            self.log,
        )

    def arguments(self) -> tuple[Path, str, Path, str, Path, Path, Path, Path, Path]:
        return (
            self.path / "permission.json",
            sha(self.permission),
            self.path / "job",
            self.plan.digest,
            self.path / "completed/result.json",
            self.path / "returned",
            self.path / "backup",
            self.path / "contract.json",
            self.path / "loader",
        )


@contextmanager
def completed_case() -> Iterator[Case]:
    with (
        inputs() as (table, originals),
        patch.object(returning, "firmware_check", side_effect=identity),
        tempfile.TemporaryDirectory() as temporary,
    ):
        path = Path(temporary)
        plan = make_plan(table, originals)
        media = Media(plan)
        with directory(path / "job", create=True) as saved:
            transaction = Transaction.create(saved, plan)
            for number in range(1, 4):
                with directory(path / f"phase-{number}", create=True) as attempt:
                    from tools.windows_system_replicas import execute_replica

                    execute_replica(
                        transaction,
                        attempt,
                        media.new_owner(cast(Directory, attempt)),
                        attempt=f"{number:032x}",
                    )
                assert media.closed and transaction.state.cursor == number
            assert {tag: bytes(data) for tag, data in media.data.items()} == dict(plan.after)
            assert [tag for kind, tag, _ in media.mutations if kind == "erase"] == [
                0x70,
                0x60,
                0x50,
            ]
            history = tuple(
                saved.read(f"state-{n:08d}.json") for n in range(transaction.state.generation + 1)
            )
            value = system_replicas.completion(transaction)
            value.update(
                permit_sha256=WRITER_PERMISSION,
                source_sha256=writer_identity(),
                worker_closed_successfully=media.closed,
            )
            completed = canonical(value)
            state_sha = transaction.state.digest
        receipt, log = loader()
        contract = canonical({"backup_kind": "existing-user-backup"})
        bindings = {
            "backup_raw_sha256": "1" * 64,
            "backup_receipt_sha256": "7" * 64,
            "device_instance_sha256": ENDPOINT.instance_sha256,
            "physical_port_sha256": ENDPOINT.port_sha256,
            "storage_identity_sha256": sha(IDENTITY),
            "base_sha256": sha(plan.base),
            "target_sha256": sha(plan.target),
        }
        permission = canonical(
            {
                "schema": returning.SCHEMA,
                "operation": "return-completed-system",
                "return_authorized": True,
                "system_write_authorized": False,
                "return_command": "c031",
                "retry_permitted": False,
                "connection_binding": "current-loader-connection",
                "revision": 17818,
                "source_sha256": returning.source_identity(),
                "writer_source_sha256": writer_identity(),
                "transaction_sha256": plan.digest,
                "completed_state_sha256": state_sha,
                "target_sb_sha256": sha(plan.target),
                "target_full_sha256": {f"{tag:02x}": sha(data) for tag, data in plan.after},
                "logical_table_sha256": sha(plan.table),
                "fixed_updater_sb_sha256": FIXED_UPDATER_SHA256,
                "writer_permission_sha256": WRITER_PERMISSION,
                "backup_contract_sha256": sha(contract),
                "endpoint": asdict(ENDPOINT),
                "storage_identity_sha256": sha(IDENTITY),
                "backup_bindings": bindings,
                "loader_receipt_sha256": sha(receipt),
                "loader_log_sha256": sha(log),
                "fixed_updater_loader_sha256": "d" * 64,
                "output_directory": str(path / "returned"),
            }
        )
        (path / "loader").mkdir()
        (path / "loader/load-receipt.json").write_bytes(receipt)
        (path / "loader/run.jsonl").write_bytes(log)
        with directory(path / "completed", create=True) as completed_directory:
            completed_directory.publish("result.json", completed)
        (path / "permission.json").write_bytes(permission)
        (path / "contract.json").write_bytes(contract)
        yield Case(path, plan, media, history, completed, contract, receipt, log, permission)


class Native:
    def __init__(self, case: Case, fault: str = "") -> None:
        self.case, self.fault = case, fault
        self.closes: list[int] = []
        self.reads: list[bytes] = []

    def endpoints(self) -> tuple[Endpoint, ...]:
        if self.fault == "endpoint":
            return (Endpoint(ENDPOINT.path, ENDPOINT.instance_sha256, "f" * 64),)
        return (ENDPOINT,)

    def open(self, endpoint: Endpoint) -> int:
        assert endpoint == ENDPOINT
        return 1

    def identity(self, handle: int) -> bytes:
        assert handle == 1
        return b"other" if self.fault == "identity" else IDENTITY

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        assert handle == 1 and cdb[:2] in (b"\xc0\x05", b"\xc0\x12")
        self.reads.append(cdb)
        data = self.case.media.read(cdb, length)
        if self.fault == "metadata":
            return bytes([data[0] ^ 1]) + data[1:]
        return data

    def close(self, handle: int) -> None:
        self.closes.append(handle)
        if self.fault == "close":
            raise OSError("native close uncertain")


@contextmanager
def supervisor(case: Case, context: Context, *, unknown: bool = False) -> Iterator[None]:
    original = context.parent.send_bytes

    def send(data: bytes) -> None:
        if data == b"X":
            assert (
                case.path / "job" / returning.RETURN_MARKER
            ).read_bytes() == case.inspect().marker()
            if unknown:
                context.parent.sent.append(data)
                return
            original(b"C")
            context.parent.sent[-1] = b"X"
        else:
            original(data)
            if data[:1] == b"R":
                cdb, count = data[1:17], struct.unpack_from("<I", data, 17)[0]
                context.parent.response = b"0" + case.media.read(cdb, count)

    if unknown:
        context.parent.timeout = b"X"
        context.process.stubborn = True
    with (
        patch.object(windows_updater_worker, "_Job", return_value=context.job),
        patch("tools.windows_updater_worker.multiprocessing.get_context", return_value=context),
        patch.object(context, "Process", return_value=context.process) as process,
        patch.object(context.parent, "send_bytes", side_effect=send),
    ):
        yield
        if process.called:
            assert process.call_args.kwargs["target"] is windows_updater_worker._worker
            arguments = process.call_args.kwargs["args"]
            assert arguments[1:5] == (ENDPOINT, None, True, False)
            assert isinstance(arguments[5], returning.Admission)


class CompletedSystemReturnTests(unittest.TestCase):
    def test_real_three_replica_completion_required(self) -> None:
        with completed_case() as case:
            admitted = case.inspect()
            admitted.validate_bound()
            self.assertEqual(admitted.state.cursor, 3)
            self.assertFalse(admitted.state.pending)
            for history in (case.history[:1], case.history[:-1]):
                with self.subTest(generations=len(history)), self.assertRaises(ValueError):
                    returning.inspect(
                        case.permission,
                        sha(case.permission),
                        case.plan,
                        history,
                        case.completed,
                        case.contract,
                        case.receipt,
                        case.log,
                    )
            broken = list(case.history)
            item = json.loads(broken[-1])
            item["previous_sha256"] = "0" * 64
            broken[-1] = canonical(item)
            with self.assertRaises(ValueError):
                returning.completed_history(case.plan, tuple(broken))

    def test_permission_completion_loader_source_and_endpoint_tamper_rejected(self) -> None:
        with completed_case() as case:
            for key, value in (
                ("source_sha256", "f" * 64),
                ("writer_source_sha256", "f" * 64),
                ("system_write_authorized", True),
                ("retry_permitted", True),
                ("transaction_sha256", "f" * 64),
                ("endpoint", {**asdict(ENDPOINT), "port_sha256": "f" * 64}),
            ):
                fields = json.loads(case.permission)
                fields[key] = value
                raw = canonical(fields)
                with self.subTest(field=key), self.assertRaises(ValueError):
                    returning.inspect(
                        raw,
                        sha(raw),
                        case.plan,
                        case.history,
                        case.completed,
                        case.contract,
                        case.receipt,
                        case.log,
                    )
            for completed, receipt, log in (
                (
                    canonical({**json.loads(case.completed), "worker_closed_successfully": False}),
                    case.receipt,
                    case.log,
                ),
                (case.completed, case.receipt + b" ", case.log),
                (case.completed, case.receipt, case.log + b" "),
            ):
                with self.assertRaises(ValueError):
                    returning.inspect(
                        case.permission,
                        sha(case.permission),
                        case.plan,
                        case.history,
                        completed,
                        case.contract,
                        receipt,
                        log,
                    )
            with self.assertRaises(ValueError):
                returning.inspect(
                    case.permission,
                    "f" * 64,
                    case.plan,
                    case.history,
                    case.completed,
                    case.contract,
                    case.receipt,
                    case.log,
                )

    def test_native_gate_checks_metadata_and_connection_before_one_x(self) -> None:
        with completed_case() as case:
            admitted = case.inspect()
            for fault in ("", "metadata", "identity", "endpoint"):
                native = Native(case, fault)
                pipe = WorkerPipe([b"G", b"O", b"X", b"X"])
                with (
                    self.subTest(fault=fault),
                    patch.object(windows_updater_worker, "StorageApi", return_value=native),
                    patch("tools.windows_updater_return.request_return") as request,
                ):
                    if fault:
                        with self.assertRaises(SystemExit):
                            windows_updater_worker._worker(
                                cast(_Pipe, pipe), ENDPOINT, None, True, False, admitted
                            )
                    else:
                        windows_updater_worker._worker(
                            cast(_Pipe, pipe), ENDPOINT, None, True, False, admitted
                        )
                        self.assertEqual(pipe.responses, [b"0", b"0", b"0"])
                        self.assertEqual(len(native.reads), 5)
                    self.assertEqual(request.call_count, int(not fault))
                    self.assertEqual(native.closes, [] if fault == "endpoint" else [1])

    def test_completed_guard_rejects_wrong_type_or_mode_before_native_open(self) -> None:
        with completed_case() as case:
            for admitted, return_flag, diagnostic_flag in (
                (object(), True, False),
                (case.inspect(), False, False),
                (case.inspect(), True, True),
            ):
                pipe = WorkerPipe([b"G"])
                with (
                    self.subTest(return_flag=return_flag, diagnostic_flag=diagnostic_flag),
                    patch.object(windows_updater_worker, "StorageApi") as native,
                    self.assertRaises(SystemExit),
                ):
                    windows_updater_worker._worker(
                        cast(_Pipe, pipe), ENDPOINT, None, return_flag, diagnostic_flag, admitted
                    )
                native.assert_not_called()

    def test_native_return_or_close_failure_never_repeats_close_or_x(self) -> None:
        with completed_case() as case:
            for fault in ("return", "close"):
                native = Native(case, fault)
                pipe = WorkerPipe([b"G", b"O", b"X", b"X"])
                with (
                    self.subTest(fault=fault),
                    patch.object(windows_updater_worker, "StorageApi", return_value=native),
                    patch(
                        "tools.windows_updater_return.request_return",
                        side_effect=OSError("return failed") if fault == "return" else None,
                    ) as request,
                    self.assertRaises(SystemExit),
                ):
                    windows_updater_worker._worker(
                        cast(_Pipe, pipe), ENDPOINT, None, True, False, case.inspect()
                    )
                self.assertEqual(request.call_count, 1)
                self.assertEqual(native.closes, [1])

    def test_manager_publishes_marker_before_worker_and_blocks_second_attempt(self) -> None:
        with completed_case() as case:
            context = Context()
            backup = MagicMock()
            backup.__enter__.return_value = backup
            backup.verify_admitted.return_value = {"raw_sha256": "1" * 64}
            with (
                patch.object(manager, "require_windows"),
                patch.object(manager, "WindowsDirectory", side_effect=directory),
                patch.object(manager, "ExistingBackupOwner", return_value=backup),
                patch.object(
                    manager,
                    "WindowsCompletedReturnWorker",
                    wraps=returning.WindowsCompletedReturnWorker,
                ) as opening,
                supervisor(case, context),
            ):
                result = manager.run(*case.arguments())
                self.assertTrue(result["updater_exit_command_accepted"])
                for field in (
                    "updater_exit_verified",
                    "normal_stock_restart_verified",
                    "safe_to_disconnect_established",
                    "physical_acceptance_proven",
                ):
                    self.assertFalse(result[field])
                self.assertEqual(context.parent.sent.count(b"X"), 1)
                self.assertTrue(context.process.closed)
                self.assertEqual(opening.call_count, 1)
                with self.assertRaises(ValueError):
                    manager.run(*case.arguments())
                self.assertEqual(opening.call_count, 1)
            backup.__exit__.assert_called_once()
            self.assertTrue((case.path / "returned/result.json").is_file())
            self.assertEqual(
                (case.path / "job" / returning.RETURN_MARKER).read_bytes(), case.inspect().marker()
            )

    def test_manager_rejects_changed_receipt_before_worker_or_reservation(self) -> None:
        with completed_case() as case:
            (case.path / "completed/result.json").write_bytes(
                canonical(
                    {
                        **json.loads(case.completed),
                        "all_three_replicas_verified": False,
                    }
                )
            )
            with (
                patch.object(manager, "require_windows"),
                patch.object(manager, "WindowsDirectory", side_effect=directory),
                patch.object(manager, "WindowsCompletedReturnWorker") as opening,
                self.assertRaisesRegex(ValueError, "Actual completed writer receipt"),
            ):
                manager.run(*case.arguments())
            opening.assert_not_called()
            self.assertFalse((case.path / "job" / returning.RETURN_MARKER).exists())
            paths = (
                ("--permit", case.path / "permission.json"),
                ("--journal", case.path / "job"),
                ("--completion", case.path / "completed/result.json"),
                ("--out", case.path / "returned"),
                ("--backup", case.path / "backup"),
                ("--backup-contract", case.path / "contract.json"),
                ("--loader-results", case.path / "loader"),
            )
            argv = [
                "updater-return-system",
                "--permit-sha256",
                sha(case.permission),
                "--transaction-sha256",
                case.plan.digest,
            ]
            for name, value in paths:
                argv.extend((name, str(value)))
            with patch.object(manager, "run", return_value={}) as running:
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(entry.main(argv), 0)
            running.assert_called_once_with(*case.arguments())

    def test_manager_unknown_exit_retains_owners_without_second_return(self) -> None:
        with completed_case() as case:
            context = Context()
            backup = MagicMock()
            backup.__enter__.return_value = backup
            backup.verify_admitted.return_value = {"raw_sha256": "1" * 64}
            self.assertEqual(ownership._RETAINED_DEPLOYMENTS, [])
            try:
                with (
                    patch.object(manager, "require_windows"),
                    patch.object(manager, "WindowsDirectory", side_effect=directory),
                    patch.object(manager, "ExistingBackupOwner", return_value=backup),
                    supervisor(case, context, unknown=True),
                    self.assertRaises(UnconfirmedWorkerExitError) as caught,
                ):
                    manager.run(*case.arguments())
                error = caught.exception
                self.assertEqual(len(ownership._RETAINED_DEPLOYMENTS), 1)
                backup.__exit__.assert_not_called()
                self.assertFalse(ownership.confirm_retained_exit(error))
                self.assertEqual(context.parent.sent.count(b"X"), 1)
                with self.assertRaisesRegex(OSError, "retains"):
                    manager.run(*case.arguments())
                self.assertFalse((case.path / "returned/result.json").exists())
                context.process.alive, context.process.exitcode = False, -9
                self.assertTrue(ownership.confirm_retained_exit(error))
                backup.__exit__.assert_called_once()
                self.assertEqual(context.parent.sent.count(b"X"), 1)
                self.assertTrue((case.path / "job" / returning.RETURN_MARKER).is_file())
            finally:
                for retained in list(ownership._RETAINED_DEPLOYMENTS):
                    retained.stack.close()
                ownership._RETAINED_DEPLOYMENTS.clear()


if __name__ == "__main__":
    unittest.main()
