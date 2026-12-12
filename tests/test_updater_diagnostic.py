"""Fixed diagnostic worker preserves CHECK CONDITION without granting write or retry."""

from __future__ import annotations

import ctypes
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast
from unittest.mock import patch

from aspex_manager.windows import U32
from finalizer.windows_output import UnconfirmedWorkerExitError, _Pipe
from tests.test_finalizer_windows_output import FakeProcess, WorkerPipe
from tests.test_windows_updater_worker import ENDPOINT, Context, ParentPipe
from tools.model_deploy_journal import Directory, sha
from tools.usb_journal import EventJournal
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater import SCSI_ADDRESS, SPT, Endpoint, PassThrough, StorageApi
from tools.windows_updater_diagnostic import (
    DRIVES,
    READ_BYTES,
    WindowsDiagnosticWorker,
    capture,
    native_report,
    request_cdb,
)
from tools.windows_updater_worker import _worker


class Native:
    def __init__(self, fault: str = "") -> None:
        self.fault = fault
        self.closed = False
        self.requests: list[bytes] = []

    def endpoints(self) -> tuple[Endpoint, ...]:
        return (ENDPOINT,)

    def open(self, endpoint: Endpoint) -> int:
        assert endpoint == ENDPOINT
        return 1

    def identity(self, handle: int) -> bytes:
        assert handle == 1
        return b"identity"

    def query(self, handle: int, code: int, source: bytes, size: int) -> bytes:
        assert (handle, code, source, size) == (1, SCSI_ADDRESS, b"", 8)
        return struct.pack("<IBBBB", 8, 0, 0, 0, 0)

    def error_code(self) -> int:
        return 1117

    def control(
        self,
        handle: int,
        code: int,
        incoming: ctypes.Array[ctypes.c_char],
        incoming_size: int,
        outgoing: ctypes.Array[ctypes.c_char],
        outgoing_size: int,
        returned: object,
        overlapped: object,
    ) -> int:
        assert handle == 1 and code == SPT and incoming is outgoing
        assert incoming_size == outgoing_size and overlapped is None
        h = PassThrough.from_buffer(outgoing)
        cdb = bytes(h.cdb)
        self.requests.append(cdb)
        assert cdb in tuple(request_cdb(drive) for drive in DRIVES)
        assert h.direction == 1 and h.timeout == 10
        h.sense_length = 0
        h.status = 0
        count = len(outgoing)
        if self.fault == "ioctl":
            count = 0
        elif self.fault == "malformed":
            h.sense_length = 33
        elif self.fault == "short":
            h.transfer = 4096
            count = h.data_offset + h.transfer
        elif cdb[2] == 0x70:
            sense = bytes.fromhex("700003000000000a00000000110000000000")
            h.status = 2
            h.sense_length = len(sense)
            h.transfer = 0
            ctypes.memmove(ctypes.addressof(outgoing) + h.sense_offset, sense, len(sense))
            count = h.sense_offset + len(sense)
        else:
            ctypes.memmove(
                ctypes.addressof(outgoing) + h.data_offset,
                bytes((cdb[2],)) * READ_BYTES,
                READ_BYTES,
            )
        ctypes.cast(cast(ctypes.c_void_p, returned), ctypes.POINTER(U32))[0] = count
        return int(self.fault != "ioctl")

    def close(self, handle: int) -> None:
        assert handle == 1
        self.closed = True


class DiagnosticPipe(ParentPipe):
    def __init__(self, context: Context, native: Native) -> None:
        super().__init__(context.job, context.process)
        self.native = native

    def send_bytes(self, data: bytes) -> None:
        if data != b"D":
            super().send_bytes(data)
            return
        assert self.job.assigned
        self.sent.append(data)
        drive = DRIVES[self.sent.count(b"D") - 1]
        self.response = (
            b"0" + json.dumps(native_report(cast(StorageApi, self.native), 1, drive)).encode()
        )


class DiagnosticContext(Context):
    def __init__(self, native: Native) -> None:
        super().__init__()
        self.parent = DiagnosticPipe(self, native)

    def make_process(
        self, *, target: object, args: tuple[object, ...], daemon: bool
    ) -> FakeProcess:
        assert target == _worker and args == (self.child, ENDPOINT, None, False, True) and daemon
        return self.process


class DiagnosticTests(unittest.TestCase):
    def test_check_condition_has_exact_sense_and_only_returned_native_bytes(self) -> None:
        native = Native()
        result = native_report(cast(StorageApi, native), 1, 0x70)
        self.assertEqual(result["scsi_status"], 2)
        self.assertEqual(result["sense_hex"], "700003000000000a00000000110000000000")
        self.assertEqual(result["sense_length"], 18)
        self.assertEqual(result["transfer_bytes"], 0)
        self.assertEqual(result["data_hex"], "")
        self.assertEqual(
            len(bytes.fromhex(str(result["native_hex"]))), ctypes.sizeof(PassThrough) + 18
        )
        self.assertFalse(result["fatal"])
        self.assertFalse(result["successful_read"])

    def test_transport_malformed_and_short_stop_without_invented_data(self) -> None:
        for fault in ("ioctl", "malformed", "short"):
            with self.subTest(fault=fault):
                native = Native(fault)
                report = native_report(cast(StorageApi, native), 1, 0x70)
                self.assertTrue(report["fatal"])
                self.assertFalse(report["successful_read"])
                self.assertEqual(native.requests, [request_cdb(0x70)])
                if fault == "ioctl":
                    self.assertEqual(report["win32_error"], 1117)
                    self.assertEqual(report["native_hex"], "")
                    self.assertNotIn("sense_hex", report)

    def test_child_consumes_exact_three_tags_and_closes(self) -> None:
        native = Native()
        pipe = WorkerPipe([b"G", b"O", b"D", b"D", b"D", b"C"])
        with patch("tools.windows_updater_worker.StorageApi", return_value=native):
            _worker(cast(_Pipe, pipe), ENDPOINT, None, False, True)
        self.assertEqual(native.requests, [request_cdb(d) for d in DRIVES])
        self.assertTrue(native.closed)
        self.assertTrue(pipe.closed)
        responses = [json.loads(x[1:]) for x in pipe.responses[2:-1]]
        self.assertEqual([x["drive"] for x in responses], list(DRIVES))
        self.assertEqual([x["successful_read"] for x in responses], [False, True, True])

    def test_child_rejects_arbitrary_read_write_return_and_fourth_attempt(self) -> None:
        commands = [b"R" + request_cdb(0x70) + struct.pack("<I", READ_BYTES), b"W", b"X", b"D"]
        for command in commands:
            with self.subTest(command=command[:1]):
                native = Native()
                prefix = [b"D"] * 3 if command == b"D" else []
                pipe = WorkerPipe([b"G", b"O", *prefix, command])
                with (
                    patch("tools.windows_updater_worker.StorageApi", return_value=native),
                    self.assertRaises(SystemExit),
                ):
                    _worker(cast(_Pipe, pipe), ENDPOINT, None, False, True)
                self.assertEqual(len(native.requests), len(prefix))
                self.assertTrue(native.closed)
                self.assertTrue(pipe.responses[-1].startswith(b"1"))

    def test_child_never_continues_after_structural_failure(self) -> None:
        native = Native("malformed")
        pipe = WorkerPipe([b"G", b"O", b"D", b"D"])
        with (
            patch("tools.windows_updater_worker.StorageApi", return_value=native),
            self.assertRaises(SystemExit),
        ):
            _worker(cast(_Pipe, pipe), ENDPOINT, None, False, True)
        self.assertEqual(native.requests, [request_cdb(0x70)])

    def exercise(self, fault: str = "") -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            native = Native()
            context = DiagnosticContext(native)
            trace_path = root / "trace"
            trace_path.mkdir()
            trace = EventJournal(trace_path)
            if fault == "timeout":
                context.parent.timeout = b"D"
            if fault == "unknown":
                context.parent.timeout = b"D"
                context.process.stubborn = True
            directory_type = WindowsDirectory if sys.platform == "win32" else Directory
            with (
                directory_type(root / "out", create=True) as output,
                patch("tools.windows_updater_worker._Job", return_value=context.job),
                patch(
                    "tools.windows_updater_worker.multiprocessing.get_context", return_value=context
                ),
            ):
                if fault:
                    kind = UnconfirmedWorkerExitError if fault == "unknown" else TimeoutError
                    with self.assertRaises(kind):
                        capture(
                            ENDPOINT,
                            sha(b"identity"),
                            cast(WindowsDirectory, output),
                            trace,
                            lambda: None,
                        )
                    self.assertEqual(context.parent.sent.count(b"D"), 1)
                    self.assertFalse((root / "out" / "system-70-first.bin").exists())
                    self.assertEqual(context.process.closed, fault != "unknown")
                else:
                    result = capture(
                        ENDPOINT,
                        sha(b"identity"),
                        cast(WindowsDirectory, output),
                        trace,
                        lambda: None,
                    )
                    self.assertEqual(result["successful_reads"], 2)
                    self.assertTrue(result["worker_closed_successfully"])
                    self.assertFalse(result["actual_device_writes"])
                    self.assertFalse(result["return_command_sent"])
                    self.assertTrue(context.process.closed)
                    self.assertFalse((root / "out" / "system-70-first.bin").exists())
                    self.assertEqual(
                        (root / "out" / "system-60-first.bin").read_bytes(), b"\x60" * READ_BYTES
                    )
                    self.assertEqual(context.parent.sent.count(b"D"), 3)
                    self.assertNotIn(b"X", context.parent.sent)
                    self.assertNotIn(b"W", context.parent.sent)

    def test_capture_keeps_all_reports_and_closes_before_result(self) -> None:
        self.exercise()

    def test_diagnostic_timeout_has_one_attempt(self) -> None:
        self.exercise("timeout")

    def test_diagnostic_unknown_exit_keeps_process_owner(self) -> None:
        self.exercise("unknown")

    def test_parent_refuses_wrong_handle_before_diagnostic_command(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            context = DiagnosticContext(Native())
            with (
                patch("tools.windows_updater_worker._Job", return_value=context.job),
                patch(
                    "tools.windows_updater_worker.multiprocessing.get_context", return_value=context
                ),
            ):
                worker = WindowsDiagnosticWorker(ENDPOINT, EventJournal(Path(temporary)))
                worker.open(ENDPOINT)
                before = list(context.parent.sent)
                with self.assertRaises(OSError):
                    worker.first_block(2, 0x70)
                self.assertEqual(context.parent.sent, before)
                worker.close(1)
