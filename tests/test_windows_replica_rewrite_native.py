"""Real admission parsing with fake native SPT; no device or process is opened."""

from __future__ import annotations

import ctypes
import json
import struct
import unittest
from dataclasses import replace
from typing import cast
from unittest.mock import patch

from aspex_manager.windows import U32, NativeFunction
from finalizer.windows_output import _Pipe
from tests import test_windows_replica_rewrite_admission as proof
from tests.test_finalizer_windows_output import WorkerPipe
from tests.test_windows_physical_transaction import ENDPOINT
from tests.test_windows_replica_rewrite import directory, fixture
from tools import windows_replica_rewrite as draft
from tools import windows_replica_rewrite_admission as admission_api
from tools import windows_replica_rewrite_native as native
from tools.model_deploy_journal import canonical, sha
from tools.windows_updater import Endpoint, PassThrough, StorageApi
from tools.windows_updater_worker import WindowsReadWorker

ADDRESS = struct.pack("<I4B", 8, 0, 1, 2, 0)
SENSE = bytes.fromhex("f00009000000000a00000000000600220053")


class FakeApi(native.ReplicaStorageApi):
    """Only native DLL/control calls are replaced; real admission/sequence run."""

    def __init__(self, admission: admission_api.Admission) -> None:
        with patch.object(StorageApi, "__init__"):
            super().__init__(admission)
        self.data = {
            0x70: bytearray(b"\0" * len(admission.plan.target)),
            **{tag: bytearray(data) for tag, data in admission.plan.peers},
        }
        self.calls: list[tuple[bytes, int, int]] = []
        self.closed: list[int] = []
        self.changed_identity = False
        self.corrupt_blank = False
        self.status_failure = False
        self.header_failure = False
        self.ioctl_failure = False
        self.control = cast(NativeFunction, self._control)

    def endpoints(self) -> tuple[Endpoint, ...]:
        return (self._admission.endpoint,)

    def open(self, endpoint: Endpoint) -> int:
        assert endpoint == self._admission.endpoint
        return 17

    def close(self, handle: int) -> None:
        self.closed.append(handle)

    def identity(self, handle: int) -> bytes:
        return b"changed" if self.changed_identity else b"storage"

    def query(self, handle: int, code: int, request: bytes, length: int) -> bytes:
        assert code == 0x41018 and length == 8
        return ADDRESS

    def error(self, operation: str) -> OSError:
        return OSError("Win32 error 5")

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        plan = self._admission.plan
        if cdb[:2] == b"\xc0\x05":
            return plan.table if cdb[2] else plan.table[:2]
        if cdb[:2] == b"\xc0\x12":
            return (2048).to_bytes(4, "big")
        drive = next(d for d in plan.drives if d.number == cdb[2])
        start, count = struct.unpack(">QI", cdb[3:15])
        return bytes(self.data[drive.tag][start * 2048 : (start + count) * 2048])

    def _control(
        self,
        handle: int,
        code: int,
        buffer: ctypes.Array[ctypes.c_char],
        insize: int,
        output: ctypes.Array[ctypes.c_char],
        outsize: int,
        returned: ctypes.c_void_p,
        overlapped: object,
    ) -> bool:
        header = PassThrough.from_buffer(buffer)
        self.calls.append((bytes(header.cdb), header.direction, header.transfer))
        step = self.guard.current
        assert step is not None and step.mutation is not None
        mutation = step.mutation
        assert bytes(header.cdb) == mutation.cdb
        assert header.direction == 0 and header.transfer == len(mutation.payload)
        assert (
            buffer.raw[header.data_offset : header.data_offset + header.transfer]
            == mutation.payload
        )
        if not mutation.payload:
            self.data[0x70][:] = b"\xff" * len(self._admission.plan.target)
            if self.corrupt_blank:
                self.data[0x70][-1] = 0
        else:
            start, count = struct.unpack(">QI", mutation.cdb[3:15])
            begin, end = start * 2048, (start + count) * 2048
            self.data[0x70][begin:end] = bytes(
                old & new
                for old, new in zip(self.data[0x70][begin:end], mutation.payload, strict=True)
            )
        ctypes.cast(returned, ctypes.POINTER(U32)).contents.value = len(buffer)
        if mutation.payload and self.status_failure:
            header.status = 2
            header.sense_length = len(SENSE)
            ctypes.memmove(ctypes.addressof(buffer) + header.sense_offset, SENSE, len(SENSE))
        if self.header_failure:
            header.data_offset += 1
        return not self.ioctl_failure


def consume(api: FakeApi, *, forge_tag: bool = False) -> None:
    while api.guard.current is not None:
        step = api.guard.current
        if step.expected is not None:
            api.guard.read(
                step.cdb, len(step.expected), lambda cdb, length: api.read(17, cdb, length)
            )
        else:
            assert step.mutation is not None
            raw = step.mutation.raw
            if forge_tag:
                value = json.loads(raw)
                value["cdb_hex"] = (b"\xc1\x2f\x60" + bytes(13)).hex()
                raw = canonical(value)
            api.mutate_next(17, raw)
    api.guard.finish()


def messages(plan: draft.RecoveryPlan, attempt: str) -> list[bytes]:
    sequence = native.NativeSequence(plan, attempt)
    result = [b"G", b"E", b"O", b"I"]
    while sequence.current is not None:
        step = sequence.current
        if step.expected is not None:
            expected = step.expected
            result.append(b"R" + step.cdb + struct.pack("<I", len(expected)))

            def observed(cdb: bytes, length: int, data: bytes = expected) -> bytes:
                return data

            sequence.read(step.cdb, len(expected), observed)
        else:
            assert step.mutation is not None
            result.append(b"W" + step.mutation.raw)
            sequence.take_mutation(step.mutation.raw)
            sequence.mutation_completed()
    result.extend([b"F", b"C"])
    return result


class NativeRecoveryTests(unittest.TestCase):
    def test_missing_old_or_substituted_admission_rejected_before_native_open(self) -> None:
        with proof.materials() as (raw, evidence, plan):
            selected = admission_api.inspect(raw, sha(raw), evidence, plan)
            with (
                patch.object(StorageApi, "__init__") as storage,
                patch.object(WindowsReadWorker, "__init__") as owner,
            ):
                with self.assertRaises(TypeError):
                    native.ReplicaStorageApi()
                with self.assertRaises(ValueError):
                    draft.WindowsReplicaRewriteWorker(
                        plan, model_qualification=b"{}", recovery_admission=b"{}"
                    )
                forged = replace(selected, raw=b"{}")
                with self.assertRaises(ValueError):
                    native.ReplicaStorageApi(forged)
                pipe = WorkerPipe([b"G"])
                with self.assertRaises(SystemExit):
                    native._replica_worker(
                        cast(_Pipe, pipe), ENDPOINT, sha(b"storage"), plan, "a" * 32
                    )
                self.assertIn(b"admission", pipe.responses[-1])
                storage.assert_not_called()
                owner.assert_not_called()

    def test_actual_admission_native_zero_out_erase_full_program_and_reads(self) -> None:
        with proof.materials() as (raw, evidence, plan):
            selected = admission_api.inspect(raw, sha(raw), evidence, plan)
            api = FakeApi(selected)
            consume(api)
            self.assertEqual(api.calls[0], (b"\xc1\x2f\x70" + bytes(13), 0, 0))
            self.assertEqual(len(api.calls), 1 + 3648 // 4)
            self.assertTrue(
                all(
                    cdb[:3] == b"\xc1\x23\x70" and direction == 0 and n == 8192
                    for cdb, direction, n in api.calls[1:]
                )
            )
            self.assertEqual(bytes(api.data[0x70]), plan.target)
            for tag, data in plan.peers:
                self.assertEqual(bytes(api.data[tag]), data)
            self.assertIs(native.WindowsReplicaRewriteWorker._shutdown, WindowsReadWorker._shutdown)
            self.assertIs(native.WindowsReplicaRewriteWorker._exchange, WindowsReadWorker._exchange)

    def test_valid_admission_cannot_skip_peer_or_blank_checks_or_replace_guard(self) -> None:
        with proof.materials() as (raw, evidence, plan):
            selected = admission_api.inspect(raw, sha(raw), evidence, plan)
            api = FakeApi(selected)
            erase = draft.IntentChain(plan, selected.attempt).next()
            with self.assertRaisesRegex(ValueError, "sequence"):
                api.mutate_next(17, erase.raw)
            self.assertEqual(api.calls, [])
            api = FakeApi(selected)
            api.corrupt_blank = True
            with self.assertRaisesRegex(OSError, "Actual complete"):
                consume(api)
            self.assertEqual(len(api.calls), 1)
            api = FakeApi(selected)
            api.guard = native.NativeSequence(plan, "b" * 32)
            with self.assertRaisesRegex(ValueError, "admitted plan"):
                api.mutate_next(17, erase.raw)
            self.assertEqual(api.calls, [])

    def test_peer_tag_forgery_rejected_before_native_query(self) -> None:
        with proof.materials() as (raw, evidence, plan):
            api = FakeApi(admission_api.inspect(raw, sha(raw), evidence, plan))
            with self.assertRaisesRegex(ValueError, "intent"):
                consume(api, forge_tag=True)
            self.assertEqual(api.calls, [])

    def test_raw_sense_failure_consumes_intent_and_cannot_retry(self) -> None:
        with proof.materials() as (raw, evidence, plan):
            api = FakeApi(admission_api.inspect(raw, sha(raw), evidence, plan))
            api.status_failure = True
            with self.assertRaises(OSError) as error:
                consume(api)
            self.assertIn(SENSE.hex(), str(error.exception))
            self.assertIn('"scsi_status": 2', str(error.exception))
            self.assertIn('"transfer_bytes": 8192', str(error.exception))
            step = api.guard.current
            assert step is not None and step.mutation is not None
            before = len(api.calls)
            with self.assertRaises(ValueError):
                api.mutate_next(17, step.mutation.raw)
            self.assertEqual(len(api.calls), before)

    def test_ioctl_and_header_failure_cannot_program(self) -> None:
        with proof.materials() as (raw, evidence, plan):
            for name in ("header_failure", "ioctl_failure"):
                api = FakeApi(admission_api.inspect(raw, sha(raw), evidence, plan))
                setattr(api, name, True)
                with self.subTest(name=name), self.assertRaises(OSError):
                    consume(api)
                self.assertEqual(len(api.calls), 1)

    def test_only_child_entry_validates_actual_admission_and_completes_full_sequence(self) -> None:
        with proof.materials() as (raw, evidence, plan):
            selected = admission_api.inspect(raw, sha(raw), evidence, plan)
            api = FakeApi(selected)
            pipe = WorkerPipe(messages(plan, selected.attempt))
            with patch.object(native, "ReplicaStorageApi", return_value=api):
                native._replica_worker(
                    cast(_Pipe, pipe),
                    selected.endpoint,
                    selected.storage_identity_sha256,
                    plan,
                    selected.attempt,
                    selected,
                )
            self.assertEqual(api.closed, [17])
            self.assertEqual(len(api.calls), 913)
            self.assertEqual(bytes(api.data[0x70]), plan.target)
            self.assertTrue(all(item[:1] == b"0" for item in pipe.responses))
            for invalid in (None, replace(selected, attempt="b" * 32)):
                pipe = WorkerPipe([b"G"])
                with patch.object(native, "ReplicaStorageApi") as opening:
                    with self.assertRaises(SystemExit):
                        native._replica_worker(
                            cast(_Pipe, pipe),
                            selected.endpoint,
                            selected.storage_identity_sha256,
                            plan,
                            selected.attempt,
                            invalid,
                        )
                    opening.assert_not_called()

    def test_changed_identity_c031_or_premature_finish_never_mutates(self) -> None:
        with proof.materials() as (raw, evidence, plan):
            selected = admission_api.inspect(raw, sha(raw), evidence, plan)
            for message in (b"X", b"F", b"changed-identity"):
                api = FakeApi(selected)
                if message == b"changed-identity":
                    api.changed_identity = True
                    commands = [b"G", b"O"]
                else:
                    commands = [b"G", b"O", message]
                pipe = WorkerPipe(commands)
                with patch.object(native, "ReplicaStorageApi", return_value=api):
                    with self.assertRaises(SystemExit):
                        native._replica_worker(
                            cast(_Pipe, pipe),
                            selected.endpoint,
                            selected.storage_identity_sha256,
                            plan,
                            selected.attempt,
                            selected,
                        )
                self.assertEqual(api.calls, [])
                self.assertEqual(api.closed, [17])

    def test_parent_reads_recheck_retained_attempt_before_ipc(self) -> None:
        with fixture() as (_source, plan, path, _full):
            with directory(path / "read-owner", create=True) as output:
                output.publish("plan.json", b"changed")
                output.publish(
                    "attempt.json", canonical({"attempt": "a" * 32, "plan_sha256": plan.digest})
                )
                worker = object.__new__(native.WindowsReplicaRewriteWorker)
                worker._pending_check = None
                worker._recovery_inputs = native._WorkerInputs(
                    ENDPOINT, sha(b"storage"), plan, "a" * 32
                )
                worker._attempt_directory = output
                worker._source_check = lambda: None
                with (
                    patch.object(worker, "_require"),
                    patch.object(worker, "_exchange") as exchange,
                    patch.object(worker, "_shutdown") as shutdown,
                    self.assertRaisesRegex(OSError, "attempt changed"),
                ):
                    worker.read(1, bytes.fromhex("c00500").ljust(16, b"\0"), 2)
                exchange.assert_not_called()
                shutdown.assert_called_once_with(False)

    def test_parent_requires_retained_files_before_ipc_and_consumes_intent(self) -> None:
        with fixture() as (_source, plan, path, _full):
            for fault in ("missing-intent", "changed-plan", "old-source"):
                with self.subTest(fault=fault), directory(path / fault, create=True) as output:
                    attempt = "b" * 32
                    output.publish("plan.json", plan.raw if fault != "changed-plan" else b"{}")
                    output.publish(
                        "attempt.json", canonical({"attempt": attempt, "plan_sha256": plan.digest})
                    )
                    chain = draft.IntentChain(plan, attempt)
                    mutation = chain.next()
                    if fault != "missing-intent":
                        output.publish("intent-00000000.json", mutation.raw)
                    worker = object.__new__(native.WindowsReplicaRewriteWorker)
                    worker._pending_check = None
                    worker._recovery_inputs = native._WorkerInputs(
                        ENDPOINT, sha(b"storage"), plan, attempt
                    )
                    worker._attempt_directory = output
                    worker._parent_chain = chain
                    worker._source_check = lambda: None
                    if fault == "old-source":

                        def changed() -> None:
                            raise OSError("Old source changed")

                        worker._source_check = changed
                    with (
                        patch.object(worker, "_require"),
                        patch.object(worker, "_exchange") as exchange,
                        patch.object(worker, "_shutdown") as shutdown,
                        self.assertRaises(OSError),
                    ):
                        worker.mutate(1, mutation)
                    exchange.assert_not_called()
                    shutdown.assert_called_once_with(False)
                    self.assertTrue(worker._failed)

            with directory(path / "durable", create=True) as output:
                attempt = "c" * 32
                output.publish("plan.json", plan.raw)
                output.publish(
                    "attempt.json", canonical({"attempt": attempt, "plan_sha256": plan.digest})
                )
                chain = draft.IntentChain(plan, attempt)
                mutation = chain.next()
                output.publish("intent-00000000.json", mutation.raw)
                worker = object.__new__(native.WindowsReplicaRewriteWorker)
                worker._pending_check = None
                worker._recovery_inputs = native._WorkerInputs(
                    ENDPOINT, sha(b"storage"), plan, attempt
                )
                worker._attempt_directory = output
                worker._parent_chain = chain
                worker._source_check = lambda: None
                with (
                    patch.object(worker, "_require"),
                    patch.object(worker, "_exchange", return_value=b"") as exchange,
                    patch.object(worker, "_shutdown"),
                ):
                    worker.mutate(1, mutation)
                    exchange.assert_called_once_with(b"W" + mutation.raw, 0)
                    self.assertEqual(chain.step, 1)
                    with self.assertRaises(OSError):
                        worker.mutate(1, mutation)
                    self.assertEqual(exchange.call_count, 1)


if __name__ == "__main__":
    unittest.main()
