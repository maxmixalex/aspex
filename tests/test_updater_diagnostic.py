"""Fixed diagnostic worker preserves CHECK CONDITION without granting write or retry."""

from __future__ import annotations

import ctypes
import json
import struct
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from aspex_manager.windows import U32
from finalizer.windows_output import UnconfirmedWorkerExitError, _Pipe
from tests.test_finalizer_windows_output import FakeProcess, WorkerPipe
from tests.test_windows_updater_worker import ENDPOINT, Context, ParentPipe
from tools import windows_updater_diagnostic as healthy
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


class HealthyReadWorker:
    def __init__(self, fault: str = "", capacity: int = healthy.HEALTHY_SPAN) -> None:
        self.fault = fault
        self.capacity = capacity
        self.closed = False
        self.aborted = False
        self.requests: list[bytes] = []
        self.table_reads = 0
        self.table = struct.pack(">H", 3) + b"".join(
            struct.pack(">BBBQ", tag, 1, tag, capacity) for tag in (0x50, 0x60, 0x70)
        )

    def endpoints(self) -> tuple[Endpoint, ...]:
        return (ENDPOINT,)

    def open(self, endpoint: Endpoint) -> int:
        assert endpoint == ENDPOINT
        return 1

    def identity(self, handle: int) -> bytes:
        assert handle == 1
        if self.fault == "identity" and any(c[:2] == b"\xc0\x13" for c in self.requests):
            return b"changed"
        return b"identity"

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        assert handle == 1
        self.requests.append(cdb)
        if cdb[:2] == b"\xc0\x05":
            if cdb[2] == 0:
                return self.table[:2]
            self.table_reads += 1
            if self.fault == "metadata" and self.table_reads == 2:
                return self.table[:-1] + bytes((self.table[-1] ^ 1,))
            return self.table
        assert cdb[2] in (0x50, 0x60)
        if cdb[:2] == b"\xc0\x12":
            return (1024 if self.fault == "sector" else 2048).to_bytes(4, "big")
        assert cdb[:2] == b"\xc0\x13" and cdb[15] == 0
        start, count = struct.unpack(">QI", cdb[3:15])
        assert 1 <= count <= 4 and length == count * 2048
        assert (start + count) * 2048 <= self.capacity
        in_tail = start * 2048 >= healthy.HEALTHY_SPAN
        if self.fault == "read" or (self.fault == "tail-read" and in_tail):
            raise OSError("Read failed with preserved autosense")
        if self.fault == "short" or (self.fault == "tail-short" and in_tail):
            return bytes(length - 1)
        data = bytes((cdb[2] ^ 0xFF if in_tail else cdb[2],)) * length
        return b"!" + data[1:] if self.fault == "mismatch" else data

    def close(self, handle: int) -> None:
        assert handle == 1
        if self.fault == "unknown":
            raise UnconfirmedWorkerExitError(Mock())
        self.closed = True

    def abort(self) -> None:
        self.aborted = True
        if self.fault == "unknown":
            raise UnconfirmedWorkerExitError(Mock())
        self.closed = True


class HealthyCaptureTests(unittest.TestCase):
    def exercise(self, fault: str = "") -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            trace = EventJournal(root)
            worker = HealthyReadWorker(fault)
            before = {tag: bytes((tag,)) * healthy.HEALTHY_SPAN for tag in (0x50, 0x60)}
            kind = WindowsDirectory if sys.platform == "win32" else Directory
            with (
                kind(root / "out", create=True) as output,
                patch.object(healthy, "WindowsReadWorker", return_value=worker),
            ):
                args = (
                    ENDPOINT,
                    sha(b"identity"),
                    worker.table,
                    before,
                    cast(WindowsDirectory, output),
                    trace,
                    lambda: None,
                )
                if fault:
                    with self.assertRaises((OSError, ValueError)):
                        healthy.capture_healthy(*args)
                else:
                    result = healthy.capture_healthy(*args)
                    self.assertTrue(result["healthy_preimages_verified"])
                    self.assertTrue(result["worker_closed_successfully"])
                    self.assertFalse(result["actual_device_writes"])
                    self.assertFalse(result["return_command_sent"])
                    for tag in (0x50, 0x60):
                        self.assertEqual(output.read(f"system-{tag:02x}-full.bin"), before[tag])
                reads = [c for c in worker.requests if c[:2] == b"\xc0\x13"]
                self.assertTrue(
                    all(c[:2] in (b"\xc0\x05", b"\xc0\x12", b"\xc0\x13") for c in worker.requests)
                )
                self.assertTrue(all(c[2] != 0x70 for c in worker.requests if c[:2] != b"\xc0\x05"))
                if not fault or fault in ("metadata", "unknown"):
                    self.assertEqual(
                        [(c[2], *struct.unpack(">QI", c[3:15])) for c in reads],
                        [(tag, start, 4) for tag in (0x50, 0x60) for start in range(0, 3196, 4)],
                    )
                elif fault == "sector":
                    self.assertEqual(reads, [])
                else:
                    self.assertEqual(len(reads), 1)
                self.assertEqual(worker.aborted, bool(fault))
                self.assertEqual(worker.closed, fault != "unknown")
                if fault in ("read", "short", "mismatch", "identity", "sector"):
                    self.assertFalse((root / "out" / "system-50-full.bin").exists())

    def test_exact_two_complete_frozen_spans_and_no_tag70_or_write(self) -> None:
        self.exercise()

    def test_first_read_mismatch_short_or_identity_failure_stops(self) -> None:
        for fault in ("read", "short", "mismatch", "identity", "sector"):
            with self.subTest(fault=fault):
                self.exercise(fault)

    def test_changed_final_metadata_cannot_complete(self) -> None:
        self.exercise("metadata")

    def test_unknown_close_cannot_complete(self) -> None:
        self.exercise("unknown")

    def test_wrong_frozen_span_is_rejected_before_worker(self) -> None:
        with patch.object(healthy, "WindowsReadWorker") as worker:
            with self.assertRaises(ValueError):
                healthy.capture_healthy(
                    ENDPOINT,
                    sha(b"identity"),
                    b"",
                    {0x50: b"", 0x60: b""},
                    cast(WindowsDirectory, None),
                    cast(EventJournal, None),
                    lambda: None,
                )
        worker.assert_not_called()


class HealthyCapacityTests(unittest.TestCase):
    def exercise(self, fault: str = "") -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            trace = EventJournal(root)
            worker = HealthyReadWorker(fault, healthy.HEALTHY_CAPACITY)
            before = {tag: bytes((tag,)) * healthy.HEALTHY_SPAN for tag in (0x50, 0x60)}
            kind = WindowsDirectory if sys.platform == "win32" else Directory
            local_reads: list[str] = []
            original_read = cast(Callable[[WindowsDirectory | Directory, str], bytes], kind.read)

            def read_saved(directory: WindowsDirectory | Directory, name: str) -> bytes:
                data = original_read(directory, name)
                local_reads.append(name)
                if fault == "local-tail" and name.endswith("-tail.bin"):
                    return b"!" + data[1:]
                return data

            with (
                kind(root / "out", create=True) as output,
                patch.object(healthy, "WindowsReadWorker", return_value=worker),
                patch.object(kind, "read", read_saved),
            ):
                args = (
                    ENDPOINT,
                    sha(b"identity"),
                    worker.table,
                    before,
                    cast(WindowsDirectory, output),
                    trace,
                    lambda: None,
                )
                if fault:
                    with self.assertRaises((OSError, ValueError)):
                        healthy.capture_healthy(*args, complete_capacity=True)
                else:
                    result = healthy.capture_healthy(*args, complete_capacity=True)
                    self.assertEqual(
                        result["schema"], "aspex.windows.healthy-system-capacity-capture.v1"
                    )
                    self.assertTrue(result["complete_capacities_captured"])
                    self.assertTrue(result["healthy_prefixes_verified"])
                    self.assertFalse(result["tail_has_prior_baseline"])
                    self.assertNotIn("healthy_preimages_verified", result)
                    self.assertFalse(result["actual_device_writes"])
                    self.assertFalse(result["return_command_sent"])
                    self.assertTrue(result["worker_closed_successfully"])
                    records = cast(list[dict[str, object]], result["replicas"])
                    self.assertEqual([record["tag"] for record in records], [0x50, 0x60])
                    for tag, record in zip((0x50, 0x60), records, strict=True):
                        tail = bytes((tag ^ 0xFF,)) * 925696
                        self.assertEqual(record["capacity_bytes"], 7471104)
                        self.assertEqual(record["prefix_verified_bytes"], 6545408)
                        self.assertEqual(record["expected_prefix_sha256"], sha(before[tag]))
                        self.assertEqual(record["observed_prefix_sha256"], sha(before[tag]))
                        self.assertEqual(record["tail_bytes"], 925696)
                        self.assertEqual(record["tail_sha256"], sha(tail))
                        self.assertFalse(record["tail_has_prior_baseline"])
                        self.assertEqual(record["capacity_sha256"], sha(before[tag] + tail))
                        self.assertIn(f"system-{tag:02x}-capacity.bin", local_reads)
                        self.assertIn(f"system-{tag:02x}-tail.bin", local_reads)
                        self.assertEqual(
                            output.read(f"system-{tag:02x}-capacity.bin"), before[tag] + tail
                        )
                        self.assertEqual(output.read(f"system-{tag:02x}-tail.bin"), tail)
            trace.seal()
            reads = [c for c in worker.requests if c[:2] == b"\xc0\x13"]
            self.assertTrue(
                all(c[:2] in (b"\xc0\x05", b"\xc0\x12", b"\xc0\x13") for c in worker.requests)
            )
            self.assertTrue(all(c[2] != 0x70 for c in worker.requests if c[:2] != b"\xc0\x05"))
            if not fault or fault in ("metadata", "unknown"):
                self.assertEqual(
                    [(c[2], *struct.unpack(">QI", c[3:15])) for c in reads],
                    [(tag, start, 4) for tag in (0x50, 0x60) for start in range(0, 3648, 4)],
                )
            elif fault == "local-tail":
                self.assertEqual(len(reads), 912)
            elif fault in ("tail-read", "tail-short"):
                self.assertEqual(len(reads), 800)
                self.assertFalse((root / "out" / "system-50-capacity.bin").exists())
            else:
                self.assertEqual(len(reads), 1)
            self.assertEqual(worker.closed, fault != "unknown")
            self.assertEqual(worker.aborted, bool(fault))

    def test_full_capacity_has_verified_prefix_and_unbaselined_reopened_tail(self) -> None:
        self.exercise()

    def test_bad_prefix_or_tail_read_stops_without_retry(self) -> None:
        for fault in ("mismatch", "tail-read", "tail-short"):
            with self.subTest(fault=fault):
                self.exercise(fault)

    def test_tail_local_readback_metadata_and_unknown_close_are_required(self) -> None:
        for fault in ("local-tail", "metadata", "unknown"):
            with self.subTest(fault=fault):
                self.exercise(fault)

    def test_frozen_capacity_mismatch_is_rejected_before_worker(self) -> None:
        worker = HealthyReadWorker()
        with patch.object(healthy, "WindowsReadWorker") as create:
            with self.assertRaises(ValueError):
                healthy.capture_healthy(
                    ENDPOINT,
                    sha(b"identity"),
                    worker.table,
                    {tag: bytes((tag,)) * healthy.HEALTHY_SPAN for tag in (0x50, 0x60)},
                    cast(WindowsDirectory, None),
                    cast(EventJournal, None),
                    lambda: None,
                    complete_capacity=True,
                )
        create.assert_not_called()
