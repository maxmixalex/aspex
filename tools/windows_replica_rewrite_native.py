"""Admitted native sink for one full system-replica recovery.

Every constructor and the sole child entry independently validate the same
new admission. The V1 transaction writer and its prohibition are unchanged.
"""

from __future__ import annotations

import ctypes
import struct
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from aspex_manager.windows import U32
from finalizer.windows_output import _Pipe
from tools.model_deploy_journal import JournalDirectory, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_backup import digest_string
from tools.windows_updater import SPT, Endpoint, PassThrough, StorageApi, packet, response_error
from tools.windows_updater_transaction import write_response
from tools.windows_updater_worker import (
    MAX_IDENTITY,
    UnconfirmedWorkerExitError,
    WindowsReadWorker,
)

if TYPE_CHECKING:
    from tools.windows_replica_rewrite import IntentChain, Mutation, RecoveryPlan
    from tools.windows_replica_rewrite_admission import Admission as RecoveryAdmission
    from tools.windows_system_replicas_admission import Admission as SystemAdmission

    type Admission = RecoveryAdmission | SystemAdmission

SECTOR = 2048


def _require_admission(
    admission: Admission | None,
    plan: RecoveryPlan,
    endpoint: Endpoint,
    expected_identity: str,
    attempt: str,
) -> Admission:
    from tools.windows_replica_rewrite_admission import Admission as RecoveryAdmission
    from tools.windows_system_replicas_admission import Admission as SystemAdmission

    if isinstance(admission, RecoveryAdmission):
        if plan.selected_tag != 0x70 or plan.initial is not None:
            raise ValueError("Single-replica admission cannot authorize a V2 phase")
    elif not isinstance(admission, SystemAdmission):
        raise TypeError("Independent validated replica admission required")
    admission.validate_bound(plan, endpoint, expected_identity, attempt)
    return admission


@dataclass(frozen=True)
class _Step:
    cdb: bytes
    expected: bytes | None = None
    mutation: Mutation | None = None


class NativeSequence:
    """The child checks actual reads and every mutation in one exact sequence."""

    def __init__(self, plan: RecoveryPlan, attempt: str) -> None:
        from tools.windows_replica_rewrite import IntentChain

        self.plan = plan
        self.chain = IntentChain(plan, attempt)
        self.poisoned = False
        self._iterator = self._steps()
        self.current: _Step | None = next(self._iterator)

    def _metadata(self) -> Iterator[_Step]:
        count = int.from_bytes(self.plan.table[:2], "big")
        yield _Step(bytes.fromhex("c00500").ljust(16, b"\0"), self.plan.table[:2])
        yield _Step(bytes([0xC0, 5, count]).ljust(16, b"\0"), self.plan.table)
        for drive in self.plan.drives:
            yield _Step(
                bytes([0xC0, 0x12, drive.number]).ljust(16, b"\0"),
                SECTOR.to_bytes(4, "big"),
            )

    def _replica(self, tag: int, data: bytes) -> Iterator[_Step]:
        drive = self.plan.drive(tag)
        for start in range(0, drive.capacity // SECTOR, 4):
            count = min(4, drive.capacity // SECTOR - start)
            cdb = bytes([0xC0, 0x13, drive.number]) + struct.pack(">QI", start, count) + b"\0"
            yield _Step(cdb, data[start * SECTOR : (start + count) * SECTOR])

    def _steps(self) -> Iterator[_Step]:
        yield from self._metadata()
        if self.plan.initial is not None:
            yield from self._replica(self.plan.selected_tag, self.plan.initial)
        for tag, data in self.plan.peers:
            yield from self._replica(tag, data)
        yield from self._metadata()
        mutation = self.chain.next()
        yield _Step(mutation.cdb, mutation=mutation)
        # An erase CSW is not proof of erasure. Do not accept any programming
        # intent until every capacity sector has actually read back as FF.
        yield from self._replica(self.plan.selected_tag, b"\xff" * len(self.plan.target))
        for _ in range((len(self.plan.target) // SECTOR + 3) // 4):
            mutation = self.chain.next()
            yield _Step(mutation.cdb, mutation=mutation)
        yield from self._replica(self.plan.selected_tag, self.plan.target)
        for tag, data in self.plan.peers:
            yield from self._replica(tag, data)
        yield from self._metadata()

    def _advance(self) -> None:
        self.current = next(self._iterator, None)
        self.poisoned = False

    def read(self, cdb: bytes, length: int, reader: Callable[[bytes, int], bytes]) -> bytes:
        step = self.current
        if (
            self.poisoned
            or step is None
            or step.expected is None
            or cdb != step.cdb
            or length != len(step.expected)
        ):
            self.poisoned = True
            raise ValueError("Read is outside the exact recovery sequence")
        self.poisoned = True  # A failed native call consumes this worker.
        data = reader(cdb, length)
        if data != step.expected:
            raise OSError("Actual complete-range bytes differ from the recovery plan")
        self._advance()
        return data

    def take_mutation(self, raw: bytes) -> Mutation:
        step = self.current
        if self.poisoned or step is None or step.mutation is None or raw != step.mutation.raw:
            self.poisoned = True
            raise ValueError("Mutation is outside the exact durable-intent sequence")
        self.poisoned = True
        self.chain.consume(step.mutation)
        return step.mutation

    def mutation_completed(self) -> None:
        if not self.poisoned or self.current is None or self.current.mutation is None:
            raise ValueError("No consumed mutation awaiting completion")
        self._advance()

    def finish(self) -> None:
        if self.poisoned or self.current is not None:
            raise ValueError("Full target/peer/metadata verification is incomplete")


def _mutation_packet(mutation: Mutation, address: bytes) -> ctypes.Array[ctypes.c_char]:
    if (
        mutation.cdb[:2] == b"\xc1\x2f"
        and mutation.cdb[2] in (0x70, 0x60, 0x50)
        and mutation.cdb[3:] == bytes(13)
    ):
        if mutation.payload:
            raise ValueError("Erase must have zero OUT payload")
        # Reuse the validated SPT/address layout, then remove the unused data
        # range entirely. The actual request is C12F/selected-tag, OUT, transfer zero.
        seed = packet(bytes.fromhex("c00500").ljust(16, b"\0"), 2, address, 7)
        size = PassThrough.from_buffer(seed).data_offset
        result = ctypes.create_string_buffer(seed.raw[:size], size)
        header = PassThrough.from_buffer(result)
        header.transfer = 0
    elif mutation.cdb[:2] == b"\xc1\x23":
        result = packet(b"\xc0\x13" + mutation.cdb[2:], len(mutation.payload), address, 7)
        header = PassThrough.from_buffer(result)
        ctypes.memmove(
            ctypes.addressof(result) + header.data_offset, mutation.payload, len(mutation.payload)
        )
    else:
        raise ValueError("Only the selected erase or derived full-program intent is supported")
    header.direction = 0
    header.cdb[:] = mutation.cdb
    return result


class ReplicaStorageApi(StorageApi):
    def __init__(self, admission: Admission | None = None) -> None:
        from tools.windows_replica_rewrite_admission import Admission as RecoveryAdmission
        from tools.windows_system_replicas_admission import Admission as SystemAdmission

        if not isinstance(admission, (RecoveryAdmission, SystemAdmission)):
            raise TypeError("Independent validated replica admission required")
        self._admission = _require_admission(
            admission,
            admission.plan,
            admission.endpoint,
            admission.storage_identity_sha256,
            admission.attempt,
        )
        self.guard = NativeSequence(admission.plan, admission.attempt)
        super().__init__()

    def mutate_next(self, handle: int, raw: bytes) -> None:
        guard, admitted = self.guard, self._admission
        if (
            guard.plan != admitted.plan
            or guard.chain.plan != admitted.plan
            or guard.chain.attempt != admitted.attempt
        ):
            raise ValueError("Mutation guard differs from the admitted plan and attempt")
        # CDB and payload are derived only from this API owner's next plan step.
        mutation = guard.take_mutation(raw)
        address = self.query(handle, 0x41018, b"", 8)
        buffer = _mutation_packet(mutation, address)
        request, returned = buffer.raw, U32()
        if not self.control(
            handle, SPT, buffer, len(buffer), buffer, len(buffer), ctypes.byref(returned), None
        ):
            raise response_error(
                str(self.error("Replica recovery native command")), buffer, request, returned.value
            )
        write_response(buffer, request, returned.value)
        guard.mutation_completed()


def _replica_worker(
    pipe: _Pipe,
    endpoint: Endpoint,
    expected_identity: str,
    plan: RecoveryPlan,
    attempt: str,
    admission: Admission | None = None,
) -> None:
    api: ReplicaStorageApi | None = None
    handle: int | None = None
    identity: bytes | None = None
    try:
        if pipe.recv_bytes(1) != b"G":
            raise OSError("Recovery worker was not released by its Job owner")
        admitted = _require_admission(admission, plan, endpoint, expected_identity, attempt)
        endpoint.validate()
        digest_string(expected_identity)
        api = ReplicaStorageApi(admitted)
        guard = api.guard
        pipe.send_bytes(b"0")
        while True:
            message = pipe.recv_bytes(4097)
            if message == b"C":
                if handle is None:
                    raise OSError("No open recovery handle")
                owned, handle = handle, None
                api.close(owned)
                pipe.send_bytes(b"0")
                return
            if api.endpoints() != (endpoint,):
                raise OSError("Changed or ambiguous recovery endpoint")
            if handle is not None and api.identity(handle) != identity:
                raise OSError("Recovery same-handle identity changed")
            if message == b"E":
                pipe.send_bytes(b"0")
            elif message == b"O" and handle is None:
                handle = api.open(endpoint)
                identity = api.identity(handle)
                if (
                    not 1 <= len(identity) <= MAX_IDENTITY
                    or sha(identity) != expected_identity
                    or api.endpoints() != (endpoint,)
                ):
                    raise OSError("Storage identity is not the admitted recovery identity")
                pipe.send_bytes(b"0")
            elif message == b"I" and handle is not None and identity is not None:
                pipe.send_bytes(b"0" + identity)
            elif message[:1] == b"R" and len(message) == 21 and handle is not None:
                cdb, length = message[1:17], struct.unpack_from("<I", message, 17)[0]
                data = guard.read(cdb, length, partial(api.read, handle))
                pipe.send_bytes(b"0" + data)
            elif message[:1] == b"W" and 1 < len(message) <= 4097 and handle is not None:
                api.mutate_next(handle, message[1:])
                pipe.send_bytes(b"0")
            elif message == b"F" and handle is not None:
                guard.finish()
                pipe.send_bytes(b"0")
            else:
                raise OSError("Invalid recovery operation or order")
    except BaseException as error:
        with suppress(OSError, EOFError):
            pipe.send_bytes(b"1" + (type(error).__name__ + ": " + str(error))[:1500].encode())
        raise SystemExit(1) from error
    finally:
        if api is not None and handle is not None:
            api.close(handle)
        pipe.close()


@dataclass(frozen=True)
class _WorkerInputs:
    endpoint: Endpoint
    expected_identity: str
    plan: RecoveryPlan
    attempt: str
    admission: Admission | None = None


class WindowsReplicaRewriteWorker(WindowsReadWorker):
    """Use the existing JobObject, timeout, same-thread and unknown-exit owner.

    The Manager retains its old journal/capture/output ExitStack on an
    UnconfirmedWorkerExitError, exactly as existing deployment does.
    """

    _recovery_inputs: _WorkerInputs
    _attempt_directory: JournalDirectory
    _source_check: Callable[[], None]
    _parent_chain: IntentChain
    _pending_check: Callable[[], None] | None

    def __init__(
        self,
        plan: RecoveryPlan,
        *,
        admission: Admission | None = None,
        directory: JournalDirectory | None = None,
        source_check: Callable[[], None] | None = None,
        trace: EventJournal | None = None,
        pending_check: Callable[[], None] | None = None,
        model_qualification: bytes | None = None,
        recovery_admission: bytes | None = None,
    ) -> None:
        if admission is None or directory is None or source_check is None or trace is None:
            raise ValueError("Validated admission and retained owners are required")
        if model_qualification is not None or recovery_admission is not None:
            raise ValueError("Unvalidated legacy proof arguments are not recovery admission")
        admission = _require_admission(
            admission,
            plan,
            admission.endpoint,
            admission.storage_identity_sha256,
            admission.attempt,
        )
        from tools.windows_system_replicas_admission import Admission as SystemAdmission

        if isinstance(admission, SystemAdmission) and pending_check is None:
            raise ValueError("V2 requires its durable pending-state checker")
        self._pending_check = pending_check
        source_check()
        if set(directory.names()) - {".lock"}:
            raise ValueError("A fresh independent recovery attempt directory is required")
        from tools.windows_replica_rewrite import IntentChain

        self._recovery_inputs = _WorkerInputs(
            admission.endpoint,
            admission.storage_identity_sha256,
            plan,
            admission.attempt,
            admission,
        )
        self._attempt_directory = directory
        self._source_check = source_check
        self._parent_chain = IntentChain(plan, admission.attempt)
        super().__init__(admission.endpoint, trace)

    def _process_spec(self, child: _Pipe) -> tuple[Callable[..., None], tuple[object, ...]]:
        value = self._recovery_inputs
        return _replica_worker, (
            child,
            value.endpoint,
            value.expected_identity,
            value.plan,
            value.attempt,
            value.admission,
        )

    def _check_attempt(self) -> None:
        self._source_check()
        value = self._recovery_inputs
        expected = canonical({"attempt": value.attempt, "plan_sha256": value.plan.digest})
        if (
            self._attempt_directory.read("plan.json") != value.plan.raw
            or self._attempt_directory.read("attempt.json") != expected
        ):
            raise OSError("The retained recovery attempt changed")

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        self._require(handle)
        try:
            self._check_attempt()
            return super().read(handle, cdb, length)
        except BaseException as error:
            self._failed = True
            if not isinstance(error, UnconfirmedWorkerExitError):
                self._shutdown(False)
            raise

    def mutate(self, handle: int, mutation: Mutation) -> None:
        self._require(handle)
        try:
            self._check_attempt()
            if self._pending_check is not None:
                self._pending_check()
            name = f"intent-{self._parent_chain.step:08d}.json"
            if (
                not 0 < len(mutation.raw) <= 4096
                or self._attempt_directory.read(name) != mutation.raw
            ):
                raise ValueError("Exact durable recovery intent required before IPC")
            self._parent_chain.consume(mutation)
            self._exchange(b"W" + mutation.raw, 0)
        except BaseException as error:
            self._failed = True
            if not isinstance(error, UnconfirmedWorkerExitError):
                self._shutdown(False)
            raise

    def finish(self, handle: int) -> None:
        self._require(handle)
        try:
            self._check_attempt()
            self._exchange(b"F", 0)
        except BaseException as error:
            self._failed = True
            if not isinstance(error, UnconfirmedWorkerExitError):
                self._shutdown(False)
            raise
