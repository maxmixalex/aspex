"""Exact finalizer HID features, bounded by a gated Windows job worker.

Only a caller that has separately admitted the already-running finalizer may
construct WindowsFeatures. There is no ROM launch, live CLI or write command.
The old NAND Reader's files, executable and 0x0200 profile are not changed.
"""

from __future__ import annotations

import ctypes
import json
import multiprocessing
import re
import struct
import threading
import uuid
import zlib
from contextlib import suppress
from dataclasses import asdict, dataclass
from multiprocessing.process import BaseProcess
from typing import Protocol

from aspex_manager.windows import (
    HANDLE,
    INVALID_HANDLE,
    U16,
    U32,
    Api,
    Attributes,
    Capabilities,
    Guid,
    integer,
    native_loader,
)
from finalizer.output_host import FEATURE_BYTES, MAGIC
from tools.json_data import decode_object, str_value
from tools.usb_journal import EventJournal
from tools.windows_updater import Endpoint, StorageApi, port_key, sha


class WorkerOwner(Protocol):
    _exit_confirmed: bool

    def confirm_exit(self) -> bool: ...


class UnconfirmedWorkerExitError(OSError):
    """Retain the original operation thread and all owners until actual exit."""

    def __init__(self, owner: WorkerOwner) -> None:
        self.owner = owner
        super().__init__("Worker has not exited; all operation owners are retained")


class _Pipe(Protocol):
    def send_bytes(self, data: bytes) -> None: ...
    def recv_bytes(self, maxlength: int) -> bytes: ...
    def poll(self, timeout: float) -> bool: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class Field:
    kind: int
    usage_page: int
    report_id: int
    alias: int
    ranged: int
    bits: int
    count: int
    usage: int


@dataclass(frozen=True)
class Profile:
    attributes: tuple[int, int, int]
    usage: tuple[int, int]
    lengths: tuple[int, int, int]
    values: tuple[int, int, int]
    buttons: tuple[int, int, int]
    fields: tuple[Field, ...]

    def require(self) -> None:
        expected = {
            Field(0, 0xFF00, 3, 0, 0, 8, 1, 3),
            Field(2, 0xFF00, 1, 0, 0, 8, 1056, 1),
            Field(2, 0xFF00, 2, 0, 0, 8, 1056, 2),
        }
        if (
            self.attributes != (0x1209, 1, 0x0300)
            or self.usage != (0xFF00, 1)
            or self.lengths != (2, 0, FEATURE_BYTES)
            or self.values != (1, 0, 2)
            or self.buttons != (0, 0, 0)
            or len(self.fields) != 3
            or set(self.fields) != expected
        ):
            raise OSError("Not the exact 0x0300 finalizer output HID profile")


def command(data: bytes) -> int:
    if len(data) != FEATURE_BYTES or data[0] != 1 or any(data[33:]):
        raise ValueError("Only a fixed finalizer feature command is permitted")
    magic, op, seq, selector, offset, length, reserved, crc = struct.unpack_from("<8I", data, 1)
    operation = op & 0xFFFF
    if (
        magic != MAGIC
        or op != 0x10000 | operation
        or operation not in (1, 2, 3)
        or seq == 0
        or selector not in ((0, 1) if operation == 2 else (0,))
        or offset
        or reserved
        or length != (1024 if operation == 2 else 0)
        or crc != zlib.crc32(data[1:29])
    ):
        raise ValueError("Only exact INFO, fixed proof reads and STOP are permitted")
    return int(operation)


class _FeatureApi(StorageApi):
    """Reuse bounded SetupAPI/CM plumbing; never call its SCSI read methods."""

    def __init__(self) -> None:
        if (
            ctypes.sizeof(Attributes),
            ctypes.sizeof(Capabilities),
            ctypes.sizeof(Guid),
            ctypes.sizeof(U32),
            ctypes.sizeof(U16),
        ) != (12, 64, 16, 4, 2):
            raise OSError("Unexpected Windows HID metadata layout")
        super().__init__()
        hid = native_loader()("hid.dll", winmode=0x800)
        self.get_guid = Api.function(hid, "HidD_GetHidGuid", None, [HANDLE])
        self.attributes = Api.function(hid, "HidD_GetAttributes", ctypes.c_ubyte, [HANDLE, HANDLE])
        self.preparsed = Api.function(
            hid, "HidD_GetPreparsedData", ctypes.c_ubyte, [HANDLE, HANDLE]
        )
        self.free_preparsed = Api.function(hid, "HidD_FreePreparsedData", ctypes.c_ubyte, [HANDLE])
        self.caps = Api.function(hid, "HidP_GetCaps", ctypes.c_int32, [HANDLE, HANDLE])
        self.values = Api.function(
            hid, "HidP_GetValueCaps", ctypes.c_int32, [ctypes.c_int32, HANDLE, HANDLE, HANDLE]
        )
        self.set_feature = Api.function(
            hid, "HidD_SetFeature", ctypes.c_ubyte, [HANDLE, HANDLE, U32]
        )
        self.get_feature = Api.function(
            hid, "HidD_GetFeature", ctypes.c_ubyte, [HANDLE, HANDLE, U32]
        )
        guid = Guid()
        self.get_guid(ctypes.byref(guid))
        self.interface_guid = str(uuid.UUID(bytes_le=ctypes.string_at(ctypes.byref(guid), 16)))

    def endpoint(self, path: str, node: int) -> Endpoint | None:
        if not re.match(r"\\\\\?\\hid#vid_1209&pid_0001[&#]", path, re.IGNORECASE):
            return None
        visited: set[int] = set()
        for _ in range(8):
            if node in visited:
                raise OSError("Cyclic finalizer USB parent chain")
            visited.add(node)
            value = ctypes.create_unicode_buffer(512)
            if self.device_id(node, value, 512, 0):
                raise OSError("Cannot read finalizer USB parent identity")
            identity = value.value.upper()
            if re.fullmatch(r"USB\\VID_1209&PID_0001(?:&REV_0300)?\\[^\\\x00-\x1F]+", identity):
                return Endpoint(
                    path, sha(identity.encode("utf-8")), port_key(self.property_strings(node, 37))
                )
            if identity.startswith("USB\\VID_"):
                raise OSError("Finalizer interface has an unexpected physical USB parent")
            parent = U32()
            if self.parent(ctypes.byref(parent), node, 0):
                raise OSError("Cannot resolve finalizer physical USB port")
            node = parent.value
        raise OSError("Finalizer USB parent chain exceeds its bound")

    def open(self, endpoint: Endpoint) -> int:
        handle = self.create_file(endpoint.path, 0, 3, None, 3, 0, None)
        if handle is None or handle == INVALID_HANDLE:
            raise self.error("Open exact finalizer HID collection")
        return integer(handle)

    def profile(self, handle: int) -> Profile:
        attributes = Attributes()
        attributes.size = ctypes.sizeof(attributes)
        if not self.attributes(handle, ctypes.byref(attributes)):
            raise self.error("Read same-handle finalizer HID identity")
        pointer = HANDLE()
        if not self.preparsed(handle, ctypes.byref(pointer)) or not pointer.value:
            raise self.error("Read finalizer preparsed data")
        try:
            caps = Capabilities()
            if integer(self.caps(pointer, ctypes.byref(caps))) != 0x110000:
                raise OSError("Cannot parse finalizer HID capabilities")
            counts = (caps.input_values, caps.output_values, caps.feature_values)
            if counts != (1, 0, 2):
                raise OSError("Unexpected finalizer HID value counts")
            fields: list[Field] = []
            for kind, count in enumerate(counts):
                if not count:
                    continue
                # HIDP_VALUE_CAPS has SDK-fixed width72; keep a checked guard
                # beyond the advertised count, matching ReaderV2's parser.
                size = count * 72
                buffer = ctypes.create_string_buffer(bytes(size) + b"\xa5" * 16, size + 16)
                returned = U16(count)
                status = integer(self.values(kind, buffer, ctypes.byref(returned), pointer))
                if (
                    status != 0x110000
                    or returned.value != count
                    or buffer.raw[size:] != b"\xa5" * 16
                ):
                    raise OSError("Incomplete or overrun finalizer HID value capabilities")
                for index in range(count):
                    raw = buffer.raw[72 * index : 72 * (index + 1)]
                    fields.append(
                        Field(
                            kind,
                            int.from_bytes(raw[:2], "little"),
                            raw[2],
                            raw[3],
                            raw[12],
                            int.from_bytes(raw[18:20], "little"),
                            int.from_bytes(raw[20:22], "little"),
                            int.from_bytes(raw[56:58], "little"),
                        )
                    )
            result = Profile(
                (attributes.vendor, attributes.product, attributes.release),
                (caps.usage_page, caps.usage),
                (caps.input_bytes, caps.output_bytes, caps.feature_bytes),
                counts,
                (caps.input_buttons, caps.output_buttons, caps.feature_buttons),
                tuple(fields),
            )
            result.require()
            return result
        finally:
            if not self.free_preparsed(pointer):
                raise self.error("Free finalizer HID preparsed data")

    def set(self, handle: int, data: bytes) -> None:
        command(data)
        buffer = ctypes.create_string_buffer(data, FEATURE_BYTES)
        if not self.set_feature(handle, buffer, FEATURE_BYTES):
            raise self.error("Set finalizer feature")

    def get(self, handle: int) -> bytes:
        buffer = ctypes.create_string_buffer(b"\x02" + bytes(FEATURE_BYTES - 1), FEATURE_BYTES)
        if not self.get_feature(handle, buffer, FEATURE_BYTES):
            raise self.error("Get finalizer feature")
        return buffer.raw


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", U32),
        ("minimum", ctypes.c_size_t),
        ("maximum", ctypes.c_size_t),
        ("active", U32),
        ("affinity", ctypes.c_size_t),
        ("priority", U32),
        ("scheduling", U32),
    ]


class _JobLimits(ctypes.Structure):
    _fields_ = [
        ("basic", _BasicLimits),
        ("io", ctypes.c_uint64 * 6),
        ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t),
        ("peak_process", ctypes.c_size_t),
        ("peak_job", ctypes.c_size_t),
    ]


class _Job:
    def __init__(self) -> None:
        kernel = native_loader()("kernel32.dll", winmode=0x800)
        self.create = Api.function(kernel, "CreateJobObjectW", HANDLE, [HANDLE, ctypes.c_wchar_p])
        self.limit = Api.function(
            kernel, "SetInformationJobObject", U32, [HANDLE, ctypes.c_int32, HANDLE, U32]
        )
        self.open_process = Api.function(kernel, "OpenProcess", HANDLE, [U32, U32, U32])
        self.assign_process = Api.function(
            kernel, "AssignProcessToJobObject", U32, [HANDLE, HANDLE]
        )
        self.is_in_job = Api.function(kernel, "IsProcessInJob", U32, [HANDLE, HANDLE, HANDLE])
        self.close_handle = Api.function(kernel, "CloseHandle", U32, [HANDLE])
        self.error_code = Api.function(kernel, "GetLastError", U32, [])
        self.handle: int | None = None
        if (
            ctypes.sizeof(_JobLimits) != (144 if ctypes.sizeof(HANDLE) == 8 else 112)
            or _BasicLimits.flags.offset != 16
        ):
            raise OSError("Unexpected Windows JobObject layout")
        handle = self.create(None, None)  # Non-inheritable parent owner.
        if handle is None or handle == INVALID_HANDLE:
            raise OSError(integer(self.error_code()), "Create kill-on-close finalizer job failed")
        self.handle = integer(handle)
        limits = _JobLimits()
        limits.basic.flags = 0x2000
        if not self.limit(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.close()
            raise OSError("Set finalizer job kill-on-close limit failed")

    def assign(self, pid: int) -> None:
        # Assignment requires SET_QUOTA | TERMINATE; membership confirmation also
        # requires QUERY_LIMITED_INFORMATION on this same retained handle.
        process = self.open_process(0x1101, 0, pid)
        if process is None or process == INVALID_HANDLE:
            raise OSError(integer(self.error_code()), "Open gated finalizer worker failed")
        try:
            if not self.assign_process(self.handle, process):
                raise OSError(integer(self.error_code()), "Assign finalizer worker to job failed")
            inside = U32()
            if not self.is_in_job(process, self.handle, ctypes.byref(inside)):
                raise OSError(integer(self.error_code()), "Query finalizer worker job failed")
            if inside.value != 1:
                raise OSError("Finalizer worker job membership was not confirmed")
        finally:
            if not self.close_handle(process):
                raise OSError("Release finalizer worker process handle failed")

    def close(self) -> None:
        if self.handle is not None:
            handle, self.handle = self.handle, None
            if not self.close_handle(handle):
                raise OSError("Close finalizer job failed; no further native use")


def _worker(pipe: _Pipe, endpoint: Endpoint | None) -> None:
    api: _FeatureApi | None = None
    handle: int | None = None
    pending = False
    try:
        # No Windows DLL, enumeration, handle open or device operation precedes
        # this parent message; parent sends it only after JobObject assignment.
        if pipe.recv_bytes(1) != b"O":
            raise OSError("Finalizer worker was not released by its owner")
        api = _FeatureApi()
        discovered = endpoint is None
        endpoints = api.endpoints()
        if len(endpoints) != 1 or (endpoint is not None and endpoints != (endpoint,)):
            raise OSError("Finalizer endpoint/port changed or is ambiguous")
        endpoint = endpoints[0]
        endpoint.validate()
        handle = api.open(endpoint)
        profile = api.profile(handle)
        profile.require()
        if api.endpoints() != (endpoint,):
            raise OSError("Finalizer USB identity changed during open")
        pipe.send_bytes(b"0" + (_encode_endpoint(endpoint) if discovered else b""))
        while True:
            message = pipe.recv_bytes(FEATURE_BYTES + 1)
            if message == b"C":
                # Clear the local owner before CloseHandle so an interrupted
                # close cannot be repeated against a recycled handle value.
                owned, handle = handle, None
                api.close(owned)
                pipe.send_bytes(b"0")
                return
            if api.endpoints() != (endpoint,) or api.profile(handle) != profile:
                raise OSError("Finalizer port or same-handle profile changed")
            if message[:1] == b"S" and not pending:
                api.set(handle, message[1:])
                pending = True
                pipe.send_bytes(b"0")
            elif message == b"G" and pending:
                response = api.get(handle)
                pending = False
                pipe.send_bytes(b"0" + response)
            else:
                raise OSError("Invalid finalizer feature transaction order")
    except BaseException as error:
        with suppress(OSError, EOFError):
            pipe.send_bytes(
                b"1" + (type(error).__name__ + ": " + str(error))[:1500].encode("utf-8")
            )
        raise SystemExit(1) from error
    finally:
        if api is not None and handle is not None:
            api.close(handle)
        pipe.close()


def _encode_endpoint(endpoint: Endpoint) -> bytes:
    endpoint.validate()
    if not re.match(
        r"\\\\\?\\hid#vid_1209&pid_0001[&#]", endpoint.path, re.IGNORECASE
    ) or "0" * 64 in (endpoint.instance_sha256, endpoint.port_sha256):
        raise ValueError("Exact current finalizer endpoint identity required")
    raw = json.dumps(asdict(endpoint), sort_keys=True, separators=(",", ":")).encode("ascii")
    if not 0 < len(raw) <= 4095:
        raise ValueError("Bounded finalizer endpoint response required")
    return raw


def _decode_endpoint(raw: bytes) -> Endpoint:
    if not 0 < len(raw) <= 4095:
        raise ValueError("Bounded finalizer endpoint response required")
    record = decode_object(raw)
    if set(record) != {"path", "instance_sha256", "port_sha256"}:
        raise ValueError("Finalizer endpoint response fields differ")
    endpoint = Endpoint(
        *(str_value(record[key]) for key in ("path", "instance_sha256", "port_sha256"))
    )
    if raw != _encode_endpoint(endpoint):
        raise ValueError("Noncanonical finalizer endpoint response")
    return endpoint


class WindowsFeatures:
    """Parent-side Features interface; synchronous native buffers stay in child.

    The caller supplies a fixed endpoint, or None only after admitting a current
    connection read kit. Discovery stays in the gated worker. Neither form grants
    permission to load/run a finalizer. No operation retries.
    """

    def __init__(self, endpoint: Endpoint | None, journal: EventJournal) -> None:
        if endpoint is not None:
            endpoint.validate()
        self._owner = threading.get_ident()
        self._journal = journal
        self._pending: bytes | None = None
        self._sequence = 0
        self._failed = False
        self._closed = False
        self._exit_confirmed = True
        self._shutdown_started = False
        self._job = _Job()
        self._process: BaseProcess | None = None
        self._pipe: _Pipe | None = None
        child: _Pipe | None = None
        try:
            context = multiprocessing.get_context("spawn")
            parent, child = context.Pipe(duplex=True)
            self._pipe = parent
            process = context.Process(target=_worker, args=(child, endpoint), daemon=True)
            self._process, self._pipe = process, parent
            self._exit_confirmed = False
            process.start()
            child.close()
            if process.pid is None:
                raise OSError("Finalizer worker has no process identity")
            self._job.assign(process.pid)
            self._journal.append(
                "transactions",
                [
                    {
                        "kind": "finalizer-worker-assigned",
                        "endpoint": asdict(endpoint) if endpoint is not None else None,
                    }
                ],
            )
            opened = self._exchange(b"O", 0 if endpoint is not None else None, 10000)
            self.endpoint = endpoint if endpoint is not None else _decode_endpoint(opened)
            if endpoint is None:
                self._journal.append(
                    "transactions",
                    [{"kind": "finalizer-current-connection", "endpoint": asdict(self.endpoint)}],
                )
        except BaseException as error:
            if child is not None:
                child.close()
            self._failed = True
            if not isinstance(error, UnconfirmedWorkerExitError):
                self._shutdown(False)
            raise

    def confirm_exit(self) -> bool:
        """Observe actual child exit on its owner thread, without another USB command."""
        if threading.get_ident() != self._owner or not self._failed:
            raise OSError("Only the faulted finalizer owner may confirm exit")
        if self._closed:
            return True
        process = self._process
        if not self._exit_confirmed:
            if process is None or process.pid is None:
                raise OSError("Spawned finalizer has no observable process identity")
            if process.is_alive() or process.exitcode is None:
                return False
            self._exit_confirmed = True
        self._shutdown(False)
        return True

    def _require(self) -> None:
        if self._closed or self._failed or threading.get_ident() != self._owner:
            raise OSError("Finalizer worker is closed, failed or has another owner")

    def _exchange(self, message: bytes, expected: int | None, timeout_ms: int) -> bytes:
        self._require()
        if not 1 <= timeout_ms <= 10000 or (expected is None and message != b"O"):
            raise ValueError("A bounded finalizer operation deadline is required")
        assert self._pipe is not None
        try:
            self._journal.append(
                "transactions",
                [
                    {
                        "kind": "finalizer-worker-request",
                        "operation": message[:1].decode("ascii"),
                        "bytes": len(message),
                        "sha256": sha(message),
                    }
                ],
            )
            self._pipe.send_bytes(message)
            if not self._pipe.poll(timeout_ms / 1000):
                raise TimeoutError("Finalizer feature worker exceeded its deadline; no retry")
            result = self._pipe.recv_bytes(4096)
            if result[:1] != b"0":
                raise OSError(
                    result[1:].decode("utf-8", errors="replace")
                    if result[:1] == b"1"
                    else "Malformed finalizer worker response"
                )
            data = result[1:]
            if (expected is not None and len(data) != expected) or (
                expected is None and not 0 < len(data) <= 4095
            ):
                raise OSError("Short or excess finalizer worker response")
            self._journal.append(
                "transactions",
                [
                    {
                        "kind": "finalizer-worker-response",
                        "operation": message[:1].decode("ascii"),
                        "bytes": len(data),
                        "sha256": sha(data),
                        # Retain the entire bounded feature reply before the
                        # higher-level identity/CRC parser can reject it.
                        "response_hex": data.hex() if message == b"G" else None,
                    }
                ],
            )
            return data
        except BaseException as error:
            self._failed = True
            try:
                if not self._journal.failed and not self._journal.sealed:
                    self._journal.append(
                        "transactions",
                        [
                            {
                                "kind": "finalizer-worker-fault",
                                "operation": message[:1].decode("ascii"),
                                "success": False,
                                "error": (type(error).__name__ + ": " + str(error))[:2048],
                            }
                        ],
                    )
            finally:
                self._shutdown(False)
            raise

    def _shutdown(self, graceful: bool) -> None:
        if self._closed:
            return
        process = self._process
        try:
            if self._shutdown_started and not self._exit_confirmed:
                raise UnconfirmedWorkerExitError(self)
            self._shutdown_started = True
            if process is not None and process.pid is not None:
                if not graceful and process.is_alive():
                    process.terminate()
                process.join(1)
                if process.is_alive():
                    self._job.close()  # Kernel owns cancellation and buffer teardown.
                    process.join(1)
                if process.is_alive() or process.exitcode is None:
                    raise OSError(
                        "Finalizer worker has not exited; retain owner and partial evidence"
                    )
                self._exit_confirmed = True
                if graceful and process.exitcode != 0:
                    raise OSError(f"Finalizer worker exit {process.exitcode}; no success receipt")
                if graceful:
                    self._journal.append(
                        "transactions", [{"kind": "finalizer-worker-closed", "exit_code": 0}]
                    )
                process.close()
                self._process = None
            if not self._exit_confirmed:
                raise OSError("Spawned finalizer has no confirmed termination")
            if self._pipe is not None:
                self._pipe.close()
                self._pipe = None
            self._job.close()
            self._closed = True
        except BaseException as error:
            self._failed = True
            if not self._exit_confirmed:
                raise UnconfirmedWorkerExitError(self) from error
            raise

    def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int:
        self._require()
        if (kind, ident) != (3, 1) or self._pending is not None or not 1 <= timeout_ms <= 2000:
            raise ValueError("Only one exact finalizer feature command may be pending")
        command(data)
        sequence = struct.unpack_from("<I", data, 9)[0]
        if sequence != self._sequence + 1:
            raise ValueError("Finalizer feature sequence is not the next sequence")
        self._exchange(b"S" + data, 0, timeout_ms)
        self._pending = bytes(data)
        self._sequence = sequence
        return FEATURE_BYTES

    def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes:
        self._require()
        if (
            (kind, ident, length) != (3, 2, FEATURE_BYTES)
            or self._pending is None
            or not 1 <= timeout_ms <= 2000
        ):
            raise ValueError("One pending finalizer response is required")
        pending = self._pending
        data = self._exchange(b"G", FEATURE_BYTES, timeout_ms)
        self._pending = None
        if command(pending) == 3:
            # Do not return STOP to output_host until the native handle closed
            # and the actual worker exited0. Its receipt is written afterward.
            self.close()
        return data

    def close(self) -> None:
        if self._closed:
            return
        if threading.get_ident() != self._owner:
            raise OSError("Only the finalizer worker owner may close it")
        if self._failed:
            self._shutdown(False)
            return
        self._exchange(b"C", 0, 2000)
        self._shutdown(True)
