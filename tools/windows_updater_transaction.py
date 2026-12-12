"""Journal-derived C123 only, with independent admission and supervised ownership."""

from __future__ import annotations

import ctypes
import struct
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict, dataclass
from functools import partial

from aspex_manager.windows import U32
from finalizer.windows_output import _Pipe
from tools.json_data import decode_object, int_value, object_value, str_value
from tools.model_deploy_journal import Batch, BoundJob, Journal, State, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_backup import digest_string
from tools.windows_deploy_admission import CURRENT_CONNECTION, Admission, RecoveryConnection
from tools.windows_updater import (
    SPT,
    Endpoint,
    PassThrough,
    StorageApi,
    packet,
    read_command,
    response_error,
)
from tools.windows_updater_worker import MAX_IDENTITY, WindowsReadWorker

RETURN_MARKER = "terminal-return-issued.json"

_SYSTEM_WRITE_DISABLED = (
    "Physical V1 system writes are disabled: erase-before-program is required; "
    "a sector journal does not prove an erased-replica full rewrite."
)


@dataclass(frozen=True)
class WriteIntent:
    job_sha256: str
    generation: int
    record: bytes
    batch: Batch
    payload: bytes

    @classmethod
    def current(cls, journal: Journal) -> WriteIntent:
        if RETURN_MARKER in journal.directory.names():
            raise ValueError("A return attempt already consumed this transaction")
        state, job = journal.state, journal.job
        if job.context != "windows" or not state.pending or state.complete:
            raise ValueError("Durable pending Windows intent required")
        if not 0 <= state.cursor < len(job.batches):
            raise ValueError("Cursor outside target")
        record = journal.directory.read(f"state-{state.generation:08d}.json")
        if sha(record) != state.digest:
            raise ValueError("Durable record changed")
        batch = job.batches[state.cursor]
        start, end = batch.start * 2048, (batch.start + batch.count) * 2048
        result = cls(job.digest, state.generation, record, batch, job.desired[start:end])
        result.validate(job)
        return result

    def validate(self, job: BoundJob) -> None:
        if job.context != "windows" or self.job_sha256 != job.digest:
            raise ValueError("Wrong job")
        record = decode_object(self.record)
        cursor = record.get("cursor")
        digest_string(record.get("previous_sha256"))
        if (
            type(cursor) is not int
            or type(self.generation) is not int
            or type(record.get("generation")) is not int
            or self.generation < 1
            or self.record != canonical(record)
            or set(record)
            != {
                "schema",
                "generation",
                "job_sha256",
                "previous_sha256",
                "action",
                "cursor",
                "pending",
                "complete",
                "batch",
            }
            or not 0 <= cursor < len(job.batches)
            or record.get("schema") != "aspex-windows-sector-state-v1"
            or record.get("generation") != self.generation
            or record.get("job_sha256") != job.digest
            or record.get("action") != "intent"
            or record.get("pending") is not True
            or record.get("complete") is not False
            or self.batch != job.batches[cursor]
            or record.get("batch") != self.batch.record()
        ):
            raise ValueError("Malformed or changed pending record")
        b = self.batch
        start, end = b.start * 2048, (b.start + b.count) * 2048
        if (
            not 1 <= b.count <= 4
            or b.tag not in (0x70, 0x60, 0x50)
            or job.drives.get(b.tag) != b.drive
            or not 0 <= start < end <= len(job.desired)
            or self.payload != job.desired[start:end]
        ):
            raise ValueError("Wrong system range/target bytes")

    def cdb(self) -> bytes:
        return (
            bytes((0xC1, 0x23, self.batch.drive))
            + struct.pack(">QI", self.batch.start, self.batch.count)
            + b"\0"
        )


def write_packet(intent: WriteIntent, job: BoundJob, address: bytes) -> ctypes.Array[ctypes.c_char]:
    intent.validate(job)
    result = packet(b"\xc0\x13" + intent.cdb()[2:], len(intent.payload), address, 7)
    h = PassThrough.from_buffer(result)
    h.direction = 0
    h.cdb[:] = intent.cdb()
    ctypes.memmove(ctypes.addressof(result) + h.data_offset, intent.payload, len(intent.payload))
    return result


def write_response(buffer: ctypes.Array[ctypes.c_char], request: bytes, returned: int) -> None:
    if not ctypes.sizeof(PassThrough) <= returned <= len(buffer):
        raise response_error("Incomplete native write header", buffer, request, returned)
    before, after = PassThrough.from_buffer_copy(request), PassThrough.from_buffer(buffer)
    for name in (
        "length",
        "path",
        "target",
        "lun",
        "cdb_length",
        "direction",
        "timeout",
        "data_offset",
        "sense_offset",
    ):
        if getattr(before, name) != getattr(after, name):
            raise response_error("SPT field changed: " + name, buffer, request, returned)
    if (
        before.direction != 0
        or bytes(after.cdb) != bytes(before.cdb)
        or after.status
        or after.sense_length > before.sense_length
        or after.transfer != before.transfer
        or not before.sense_offset + after.sense_length <= returned <= len(buffer)
    ):
        raise response_error("Incomplete/malformed native write", buffer, request, returned)
    if any(buffer.raw[before.sense_offset : before.sense_offset + after.sense_length]):
        raise response_error("Write sense; no retry", buffer, request, returned)


class TransactionStorageApi(StorageApi):
    def write_intent(self, handle: int, intent: WriteIntent, job: BoundJob) -> None:
        intent.validate(job)
        # SystemDrive::writeSector requires an erased, never-programmed sector.
        # V1 has no erase epoch or full-replica rewrite protocol; no physical
        # pending intent may reach SPT, even if the parent worker is bypassed.
        if job.context == "windows":
            raise ValueError(_SYSTEM_WRITE_DISABLED)
        address = self.query(handle, 0x41018, b"", 8)
        buffer = write_packet(intent, job, address)
        request, returned = buffer.raw, U32()
        if not self.control(
            handle, SPT, buffer, len(buffer), buffer, len(buffer), ctypes.byref(returned), None
        ):
            raise self.error("Exact pending write")
        write_response(buffer, request, returned.value)


def return_record(
    admission: Admission,
    journal: Journal,
    endpoint: Endpoint,
    *,
    recovery: RecoveryConnection | None = None,
) -> bytes:
    """Reserve the one terminal attempt outside the reusable journal state chain."""
    if recovery is None:
        admission.deployment(endpoint, journal.job)
    else:
        recovery.bindings(admission, journal.job)
        if endpoint != recovery.endpoint:
            raise ValueError("Terminal return differs from the recovered connection")
    if (
        decode_object(admission.raw).get("return_command") != "c031"
        or not journal.state.complete
        or journal.state.pending
        or journal.state.cursor != len(journal.job.batches)
    ):
        raise ValueError("A completed independently admitted transaction is required for return")
    return canonical(
        {
            "schema": "aspex.windows.deployment-return-attempt.v1",
            "job_sha256": journal.job.digest,
            "admission_sha256": admission.expected_sha256,
            "generation": journal.state.generation,
            "state_sha256": journal.state.digest,
            "cdb_hex": (b"\xc0\x31" + bytes(14)).hex(),
            **({"recovery_session_sha256": sha(recovery.raw)} if recovery is not None else {}),
        }
    )


class _NoDirectory:
    def read(self, name: str) -> bytes:
        raise OSError("No child filesystem authority")

    def publish(self, name: str, data: bytes) -> None:
        raise OSError("No child filesystem authority")

    def names(self) -> tuple[str, ...]:
        return ()

    def close(self) -> None:
        pass


class IntentGuard:
    def __init__(self, job: BoundJob, state: State, record: bytes) -> None:
        if job.context != "windows":
            raise ValueError("Windows context required")
        self.journal = Journal(_NoDirectory(), job)
        self.journal.state = state
        if sha(record) != state.digest:
            raise ValueError("Initial durable record differs")
        self.record = record
        self.written: int | None = None

    def advance(self, raw: bytes, read: Callable[[bytes, int], bytes]) -> None:
        if not 0 < len(raw) <= 4096:
            raise ValueError("Oversized transition")
        action = str_value(decode_object(raw).get("action"))
        wanted, state = self.journal.transition(action)
        if raw != wanted:
            raise ValueError("Child journal chain differs")
        if action == "verified":
            b = self.journal.job.batches[self.journal.state.cursor]
            start, end = b.start * 2048, (b.start + b.count) * 2048
            cdb = b"\xc0\x13" + bytes((b.drive,)) + struct.pack(">QI", b.start, b.count) + b"\0"
            if read(cdb, end - start) != self.journal.job.desired[start:end]:
                raise OSError("Child extent readback differs")
        self.journal.state = state
        self.record = raw

    def request(self, digest: bytes) -> WriteIntent:
        state, job = self.journal.state, self.journal.job
        if not state.pending or state.complete or digest != bytes.fromhex(state.digest):
            raise ValueError("No exact pending intent")
        if self.written == state.generation:
            raise ValueError("One native attempt; no retry")
        b = job.batches[state.cursor]
        result = WriteIntent(
            job.digest,
            state.generation,
            self.record,
            b,
            job.desired[b.start * 2048 : (b.start + b.count) * 2048],
        )
        result.validate(job)
        self.written = state.generation
        return result


def _transaction_worker(
    pipe: _Pipe,
    endpoint: Endpoint | None,
    admission: Admission,
    job: BoundJob,
    state: State,
    initial_record: bytes,
    recovery: RecoveryConnection | None = None,
) -> None:
    api: TransactionStorageApi | None = None
    handle: int | None = None
    identity: bytes | None = None
    try:
        if pipe.recv_bytes(1) != b"G":
            raise OSError("Worker not released by Job owner")
        if recovery is None:
            admission.deployment(endpoint, job)
            if decode_object(admission.raw).get("connection_binding") == CURRENT_CONNECTION and (
                state.generation != 0 or state.cursor or state.pending or state.complete
            ):
                raise ValueError("A previous write attempt requires explicit connection recovery")
            expected = str_value(
                object_value(decode_object(job.data)["bindings"])["storage_identity_sha256"]
            )
        else:
            current = recovery.check_start(admission, job, state, initial_record)
            if endpoint != recovery.endpoint:
                raise ValueError("Recovery child endpoint differs from its explicit request")
            expected = current["storage_identity_sha256"]
        guard = IntentGuard(job, state, initial_record)
        api = TransactionStorageApi()
        if endpoint is None:
            if decode_object(admission.raw).get("connection_binding") != CURRENT_CONNECTION:
                raise ValueError("Discovery requires explicit current-connection permission")
            devices = api.endpoints()
            if len(devices) != 1:
                raise OSError("Exactly one admitted updater is required")
            endpoint = devices[0]
            admission.deployment(endpoint, job)
            pipe.send_bytes(b"0" + canonical(asdict(endpoint)))
        else:
            pipe.send_bytes(b"0")
        while True:
            message = pipe.recv_bytes(4097)
            if message == b"C":
                if handle is None:
                    raise OSError("No open handle")
                owned, handle = handle, None
                api.close(owned)
                pipe.send_bytes(b"0")
                return
            if api.endpoints() != (endpoint,):
                raise OSError("Changed/ambiguous endpoint")
            if handle is not None and api.identity(handle) != identity:
                raise OSError("Same-handle identity changed")
            if message == b"E":
                pipe.send_bytes(b"0")
            elif message == b"O" and handle is None:
                handle = api.open(endpoint)
                identity = api.identity(handle)
                if not 1 <= len(identity) <= MAX_IDENTITY or sha(identity) != expected:
                    raise OSError("Storage identity not admitted")
                if api.endpoints() != (endpoint,):
                    raise OSError("Endpoint changed during open")
                pipe.send_bytes(b"0")
            elif message == b"I" and handle is not None and identity is not None:
                pipe.send_bytes(b"0" + identity)
            elif message[:1] == b"S" and handle is not None:
                guard.advance(message[1:], partial(api.read, handle))
                pipe.send_bytes(b"0")
            elif len(message) == 33 and message[:1] == b"W" and handle is not None:
                api.write_intent(handle, guard.request(message[1:]), job)
                pipe.send_bytes(b"0")
            elif message == b"X" and handle is not None:
                if (
                    decode_object(admission.raw).get("return_command") != "c031"
                    or not guard.journal.state.complete
                    or guard.journal.state.pending
                    or guard.journal.state.cursor != len(job.batches)
                ):
                    raise OSError("Return requires the complete synchronized admitted transaction")
                from tools.windows_updater_return import request_return

                owned, handle = handle, None
                try:
                    request_return(api, owned)
                finally:
                    api.close(owned)  # An uncertain native close is never attempted twice.
                pipe.send_bytes(b"0")
                return
            elif len(message) == 21 and message[:1] == b"R" and handle is not None:
                cdb, count = message[1:17], struct.unpack_from("<I", message, 17)[0]
                read_command(cdb, count)
                data = api.read(handle, cdb, count)
                if len(data) != count:
                    raise OSError("Incomplete read")
                pipe.send_bytes(b"0" + data)
            else:
                raise OSError("Invalid transaction operation/order")
    except BaseException as error:
        with suppress(OSError, EOFError):
            pipe.send_bytes(b"1" + (type(error).__name__ + ": " + str(error))[:1500].encode())
        raise SystemExit(1) from error
    finally:
        if api is not None and handle is not None:
            api.close(handle)
        pipe.close()


class WindowsTransactionWorker(WindowsReadWorker):
    def __init__(
        self,
        endpoint: Endpoint | None,
        trace: EventJournal,
        admission: Admission,
        journal: Journal,
        *,
        recovery: RecoveryConnection | None = None,
    ) -> None:
        if (
            RETURN_MARKER in journal.directory.names()
            and decode_object(journal.directory.read(RETURN_MARKER)).get("schema")
            == "aspex.windows.preparation-cancel-return.v1"
        ):
            raise ValueError("This prepared transaction was cancelled")
        if recovery is None:
            admission.deployment(endpoint, journal.job)
            if decode_object(admission.raw).get("connection_binding") == CURRENT_CONNECTION and (
                journal.state.generation != 0
                or journal.state.cursor
                or journal.state.pending
                or journal.state.complete
            ):
                raise ValueError(
                    "A previous write attempt requires a separately reviewed recovery transaction"
                )
        else:
            recovery.check_start(
                admission,
                journal.job,
                journal.state,
                journal.directory.read(f"state-{journal.state.generation:08d}.json"),
            )
            if endpoint != recovery.endpoint:
                raise ValueError("Recovery parent endpoint differs from its explicit request")
        # Preserve all old journal bytes for read-only diagnosis. Refuse before
        # spawning a native owner or publishing another journal generation.
        if journal.job.batches:
            raise ValueError(_SYSTEM_WRITE_DISABLED)
        self._recovery = recovery
        self._admission, self._transaction = admission, journal
        self._generation = journal.state.generation
        if endpoint is None:
            if decode_object(admission.raw).get("connection_binding") != CURRENT_CONNECTION:
                raise ValueError("Discovery requires explicit current-connection permission")
            bindings = object_value(decode_object(journal.job.data)["bindings"])
            super().__init__(None, trace, discover_port=str_value(bindings["physical_port_sha256"]))
        else:
            super().__init__(endpoint, trace)

    def _process_spec(self, child: _Pipe) -> tuple[Callable[..., None], tuple[object, ...]]:
        args: tuple[object, ...] = (
            child,
            self._endpoint,
            self._admission,
            self._transaction.job,
            self._transaction.state,
            self._transaction.directory.read(f"state-{self._generation:08d}.json"),
        )
        if self._recovery is not None:
            args += (self._recovery,)
        return _transaction_worker, args

    def synchronize(self, handle: int) -> None:
        self._require(handle)
        journal = self._transaction
        for generation in range(self._generation + 1, journal.state.generation + 1):
            raw = journal.directory.read(f"state-{generation:08d}.json")
            if int_value(decode_object(raw).get("generation")) != generation:
                raise ValueError("Durable generation changed")
            self._exchange(b"S" + raw, 0)
            self._generation = generation

    def write_current(self, handle: int) -> None:
        self._require(handle)
        intent = WriteIntent.current(self._transaction)
        self.synchronize(handle)
        self._exchange(b"W" + bytes.fromhex(sha(intent.record)), 0)

    def return_to_stock(self, handle: int) -> None:
        self._require(handle)
        if self._endpoint is None or self._generation != self._transaction.state.generation:
            raise ValueError("Return requires the same synchronized deployment worker")
        expected = return_record(
            self._admission, self._transaction, self._endpoint, recovery=self._recovery
        )
        if self._transaction.directory.read(RETURN_MARKER) != expected:
            raise ValueError("The durable one-attempt return marker differs")
        self._opened = False
        self._exchange(b"X", 0)
        self._shutdown(True)
