"""Bound the existing read-only SPT adapter with a gated Windows job worker.

The default worker accepts only reads. A dedicated inspection-return subclass
adds one fixed terminal C031 request, with no caller-selected CDB or retry.
Native buffers and the storage handle belong to the child until it exits.
JobObject ownership is shared with the finalizer read-only host.
"""

from __future__ import annotations

import json
import multiprocessing
import re
import struct
import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict
from multiprocessing.process import BaseProcess

from finalizer.windows_output import UnconfirmedWorkerExitError as UnconfirmedWorkerExitError  # noqa: PLC0414
from finalizer.windows_output import _Job, _Pipe
from tools.usb_journal import EventJournal
from tools.windows_updater import MAX_TRANSFER, Endpoint, StorageApi, read_command, sha

MAX_IDENTITY = 2 * 65536 + 12 + 8 + 16
DEADLINE_MS = 15000  # SPT requests themselves retain their existing 10-second timeout.
HANDLE_TOKEN = 1  # Not a native handle; the parent cannot name a different device.


def _worker(
    pipe: _Pipe,
    endpoint: Endpoint | None,
    discover_port: str | None = None,
    return_to_stock: bool = False,
    diagnostic_reads: bool = False,
    completed_return: object = None,
) -> None:
    api: StorageApi | None = None
    handle: int | None = None
    identity: bytes | None = None
    diagnostic_index = 0
    diagnostic_failed = False
    try:
        # No DLL load, enumeration or open until the parent has assigned and
        # confirmed membership in its non-inheritable kill-on-close job.
        if pipe.recv_bytes(1) != b"G":
            raise OSError("Updater worker was not released by its owner")
        if diagnostic_reads and return_to_stock:
            raise ValueError("Diagnostic reads cannot authorize a return")
        if completed_return is not None:
            from tools.windows_system_return import Admission

            if (
                not isinstance(completed_return, Admission)
                or not return_to_stock
                or diagnostic_reads
            ):
                raise ValueError("Only a completed V2 return admission is accepted")
            completed_return.validate_bound()
        api = StorageApi()
        if endpoint is None:
            if discover_port is None or not re.fullmatch(r"[0-9a-f]{64}", discover_port):
                raise ValueError("An independently pinned physical port is required")
            devices = api.endpoints()
            if len(devices) != 1 or devices[0].port_sha256 != discover_port:
                raise OSError("Exactly one original updater at the reviewed port is required")
            endpoint = devices[0]
            endpoint.validate()
            pipe.send_bytes(b"0" + json.dumps(asdict(endpoint)).encode("utf-8"))
        else:
            pipe.send_bytes(b"0")
        while True:
            message = pipe.recv_bytes(21)
            if message == b"C":
                if handle is None:
                    raise OSError("Updater storage handle is not open")
                owned, handle = handle, None
                api.close(owned)  # An uncertain native close is never repeated.
                pipe.send_bytes(b"0")
                return
            if api.endpoints() != (endpoint,):
                raise OSError("Updater endpoint/port changed or is ambiguous")
            if handle is not None and api.identity(handle) != identity:
                raise OSError("Updater same-handle storage identity changed")
            if message == b"E":
                pipe.send_bytes(b"0")
            elif message == b"O" and handle is None:
                handle = api.open(endpoint)
                identity = api.identity(handle)
                if not 1 <= len(identity) <= MAX_IDENTITY or api.endpoints() != (endpoint,):
                    raise OSError("Updater identity changed during open or exceeds its bound")
                pipe.send_bytes(b"0")
            elif message == b"I" and handle is not None and identity is not None:
                pipe.send_bytes(b"0" + identity)
            elif (
                not diagnostic_reads
                and len(message) == 21
                and message[:1] == b"R"
                and handle is not None
            ):
                cdb, length = message[1:17], struct.unpack_from("<I", message, 17)[0]
                read_command(cdb, length)
                data = api.read(handle, cdb, length)
                if len(data) != length:
                    raise OSError("Updater native read returned a short or excess response")
                pipe.send_bytes(b"0" + data)
            elif message == b"D" and diagnostic_reads and handle is not None:
                from tools.windows_updater_diagnostic import DRIVES, native_report

                if diagnostic_failed or diagnostic_index >= len(DRIVES):
                    raise OSError("The fixed diagnostic read attempts are consumed")
                drive = DRIVES[diagnostic_index]
                diagnostic_index += 1  # Consume before issuing; never retry.
                report = native_report(api, handle, drive)
                diagnostic_failed = report["fatal"] is True
                pipe.send_bytes(b"0" + json.dumps(report).encode("utf-8"))
            elif message == b"X" and return_to_stock and handle is not None:
                from tools.windows_updater_return import request_return

                if completed_return is not None:
                    assert isinstance(completed_return, Admission)
                    completed_return.check_device(api, handle)
                owned, handle = handle, None
                try:
                    request_return(api, owned)
                finally:
                    api.close(owned)  # Never repeat an uncertain close.
                pipe.send_bytes(b"0")
                return
            else:
                raise OSError("Invalid read-only updater worker operation or order")
    except BaseException as error:
        with suppress(OSError, EOFError):
            pipe.send_bytes(b"1" + (type(error).__name__ + ": " + str(error))[:1500].encode())
        raise SystemExit(1) from error
    finally:
        if api is not None and handle is not None:
            api.close(handle)
        pipe.close()


class WindowsReadWorker:
    """ReadApi implementation for one separately admitted running updater.

    A timeout permanently faults this owner, terminates and joins the process,
    and preserves its trace. No successful close or read receipt follows it.
    """

    def __init__(
        self, endpoint: Endpoint | None, journal: EventJournal, *, discover_port: str | None = None
    ) -> None:
        if endpoint is not None:
            endpoint.validate()
            if discover_port is not None:
                raise ValueError("Select an exact endpoint or a reviewed discovery port")
        elif discover_port is None or not re.fullmatch(r"[0-9a-f]{64}", discover_port):
            raise ValueError("An independently pinned physical port is required")
        self._endpoint = endpoint
        self._discover_port = discover_port
        self._journal = journal
        self._owner = threading.get_ident()
        self._failed = False
        self._closed = False
        self._opened = False
        self._exit_confirmed = True
        self._shutdown_started = False
        self._process: BaseProcess | None = None
        self._pipe: _Pipe | None = None
        self._job = _Job()
        child: _Pipe | None = None
        try:
            context = multiprocessing.get_context("spawn")
            parent, child = context.Pipe(duplex=True)
            self._pipe = parent
            target, arguments = self._process_spec(child)
            process = context.Process(target=target, args=arguments, daemon=True)
            self._process = process
            self._exit_confirmed = False
            process.start()
            child.close()
            if process.pid is None:
                raise OSError("Updater worker has no process identity")
            self._job.assign(process.pid)
            self._journal.append(
                "transactions",
                [
                    {
                        "kind": "updater-worker-assigned",
                        "endpoint": asdict(endpoint) if endpoint else None,
                        "discovery_port_sha256": discover_port,
                    }
                ],
            )
            response = self._exchange(b"G", 0 if endpoint else None)
            if endpoint is None:
                value = json.loads(response)
                if (
                    not isinstance(value, dict)
                    or set(value) != {"path", "instance_sha256", "port_sha256"}
                    or not all(isinstance(v, str) for v in value.values())
                ):
                    raise ValueError("Malformed discovered updater endpoint")
                self._endpoint = Endpoint(**value)
                self._endpoint.validate()
                if self._endpoint.port_sha256 != discover_port:
                    raise ValueError("Discovered updater differs from the reviewed port")
                self._journal.append(
                    "transactions",
                    [{"kind": "updater-endpoint-discovered", "endpoint": asdict(self._endpoint)}],
                )
        except BaseException as error:
            self._failed = True
            try:
                if child is not None:
                    child.close()
            finally:
                if not isinstance(error, UnconfirmedWorkerExitError):
                    self._shutdown(False)
            raise

    def _process_spec(self, child: _Pipe) -> tuple[Callable[..., None], tuple[object, ...]]:
        return _worker, (
            (child, self._endpoint) if self._endpoint else (child, None, self._discover_port)
        )

    def abort(self) -> None:
        if threading.get_ident() != self._owner:
            raise OSError("Only the worker owner may abort")
        self._failed = True
        self._shutdown(False)

    def confirm_exit(self) -> bool:
        """Observe a faulted child without issuing another command or cancellation.

        A delayed native teardown may finish after the original bounded abort.
        Only the original owner may observe it and release the retained handles.
        Elapsed time and a closed JobObject are never treated as proof of exit.
        """
        if threading.get_ident() != self._owner or not self._failed:
            raise OSError("Only the faulted worker owner may confirm exit")
        if self._closed:
            return True
        process = self._process
        if not self._exit_confirmed:
            if process is None or process.pid is None:
                raise OSError("Spawned worker has no observable process identity")
            if process.is_alive() or process.exitcode is None:
                return False
            self._exit_confirmed = True
        # The child is now known to have exited. _shutdown cannot send device
        # commands or terminate a live process on this path.
        self._shutdown(False)
        return True

    def _require(self, handle: int | None = None) -> None:
        if self._closed or self._failed or threading.get_ident() != self._owner:
            raise OSError("Updater worker is closed, faulted or has another owner")
        if handle is not None and (handle != HANDLE_TOKEN or not self._opened):
            raise OSError("Updater worker handle is not the owned open token")

    def _exchange(self, message: bytes, expected: int | None) -> bytes:
        self._require()
        assert self._pipe is not None
        try:
            self._journal.append(
                "transactions",
                [
                    {
                        "kind": "updater-worker-request",
                        "operation": message[:1].decode("ascii"),
                        "bytes": len(message),
                        "sha256": sha(message),
                    }
                ],
            )
            self._pipe.send_bytes(message)
            if not self._pipe.poll(DEADLINE_MS / 1000):
                raise TimeoutError("Updater worker deadline exceeded; no retry")
            result = self._pipe.recv_bytes(MAX_IDENTITY + 1)
            if result[:1] != b"0":
                raise OSError(
                    result[1:].decode("utf-8", errors="replace")
                    if result[:1] == b"1"
                    else "Malformed updater worker response"
                )
            data = result[1:]
            if (expected is not None and len(data) != expected) or (
                expected is None and not 1 <= len(data) <= MAX_IDENTITY
            ):
                raise OSError("Short or excess updater worker response")
            self._journal.append(
                "transactions",
                [
                    {
                        "kind": "updater-worker-response",
                        "operation": message[:1].decode("ascii"),
                        "bytes": len(data),
                        "sha256": sha(data),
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
                                "kind": "updater-worker-fault",
                                "success": False,
                                "operation": message[:1].decode("ascii"),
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
                    self._job.close()
                    process.join(1)
                if process.is_alive() or process.exitcode is None:
                    raise OSError("Updater worker has not exited; retain owner and partial trace")
                self._exit_confirmed = True
                if graceful and process.exitcode != 0:
                    raise OSError(f"Updater worker exit {process.exitcode}; no success receipt")
                process.close()
                self._process = None
            if not self._exit_confirmed:
                raise OSError("Spawned worker has no confirmed termination")
            if self._pipe is not None:
                self._pipe.close()
                self._pipe = None
            self._job.close()
            self._closed = True
            if graceful:
                self._journal.append(
                    "transactions", [{"kind": "updater-worker-closed", "exit_code": 0}]
                )
        except BaseException as error:
            self._failed = True
            if not self._exit_confirmed:
                raise UnconfirmedWorkerExitError(self) from error
            raise

    def endpoints(self) -> tuple[Endpoint, ...]:
        self._exchange(b"E", 0)
        assert self._endpoint is not None
        return (self._endpoint,)

    def open(self, endpoint: Endpoint) -> int:
        self._require()
        if self._opened or endpoint != self._endpoint:
            raise ValueError("Updater worker permits one exact endpoint open")
        self._exchange(b"O", 0)
        self._opened = True
        return HANDLE_TOKEN

    def identity(self, handle: int) -> bytes:
        self._require(handle)
        return self._exchange(b"I", None)

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        self._require(handle)
        read_command(cdb, length)
        if length > MAX_TRANSFER:
            raise ValueError("Updater read exceeds bounded transfer")
        return self._exchange(b"R" + cdb + struct.pack("<I", length), length)

    def close(self, handle: int) -> None:
        if threading.get_ident() != self._owner:
            raise OSError("Only the updater worker owner may close it")
        if self._closed:
            return
        if self._failed:
            self._shutdown(False)
            return
        self._require(handle)
        self._opened = False
        self._exchange(b"C", 0)
        self._shutdown(True)
