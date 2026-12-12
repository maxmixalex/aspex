"""Updater worker contracts reuse the existing job/process native-boundary fixtures."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path
from typing import cast
from unittest.mock import patch

from finalizer.windows_output import _Pipe
from tests.test_finalizer_windows_output import ChildPipe, FakeJob, FakeProcess, WorkerPipe
from tools.usb_journal import EventJournal
from tools.windows_updater import Endpoint, WindowsReadOnly
from tools.windows_updater_worker import MAX_IDENTITY, WindowsReadWorker, _worker

ENDPOINT = Endpoint(r"\\?\disk#vid_066f&pid_37ff#fixture", "a" * 64, "b" * 64)
CDB = b"\xc0\x13\x50" + struct.pack(">QI", 0, 4) + b"\0"


class ParentPipe:
    def __init__(self, job: FakeJob, process: FakeProcess) -> None:
        self.job, self.process = job, process
        self.sent: list[bytes] = []
        self.response = b""
        self.timeout = b""
        self.bad = b""
        self.closed = False
        self.exit_failure = False

    def send_bytes(self, data: bytes) -> None:
        assert self.job.assigned, "No native gate before actual job assignment"
        self.sent.append(data)
        if data in (b"G", b"E", b"O"):
            self.response = b"0"
        elif data == b"I":
            self.response = b"0identity"
        elif data[:1] == b"R":
            self.response = b"0" + bytes(struct.unpack_from("<I", data, 17)[0])
        elif data == b"C":
            self.response = b"0"
            self.process.alive = False
            self.process.exitcode = int(self.exit_failure)
        else:
            raise AssertionError("Unknown updater worker command")
        if self.bad:
            self.response = self.bad

    def poll(self, timeout: float) -> bool:
        assert timeout == 15
        return self.sent[-1][:1] != self.timeout

    def recv_bytes(self, maximum: int) -> bytes:
        assert maximum == MAX_IDENTITY + 1
        return self.response

    def close(self) -> None:
        self.closed = True


class Context:
    def __init__(self) -> None:
        self.process = FakeProcess()
        self.job = FakeJob(self.process)
        self.parent = ParentPipe(self.job, self.process)
        self.child = ChildPipe()
        self.Pipe = self.make_pipe
        self.Process = self.make_process

    def make_pipe(self, *, duplex: bool) -> tuple[ParentPipe, ChildPipe]:
        assert duplex
        return self.parent, self.child

    def make_process(
        self, *, target: object, args: tuple[object, ...], daemon: bool
    ) -> FakeProcess:
        assert target == _worker and args == (self.child, ENDPOINT) and daemon
        return self.process


class SupervisorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.journal = EventJournal(Path(self.temporary.name))
        self.context = Context()
        patches = (
            patch("tools.windows_updater_worker._Job", return_value=self.context.job),
            patch(
                "tools.windows_updater_worker.multiprocessing.get_context",
                return_value=self.context,
            ),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def records(self) -> list[dict[str, object]]:
        return [json.loads(line)["value"] for line in self.journal.path.read_text().splitlines()]

    def connect(self) -> WindowsReadWorker:
        api = WindowsReadWorker(ENDPOINT, self.journal)
        self.assertEqual(api.endpoints(), (ENDPOINT,))
        self.assertEqual(api.open(ENDPOINT), 1)
        self.addCleanup(api.close, 1)
        return api

    def test_assignment_failure_never_releases_child(self) -> None:
        self.context.job.reject = True
        with self.assertRaisesRegex(OSError, "assignment"):
            WindowsReadWorker(ENDPOINT, self.journal)
        self.assertEqual(self.context.parent.sent, [])
        self.assertTrue(self.context.process.closed)
        self.assertTrue(self.context.job.closed)

    def test_default_native_backend_is_supervised_and_closes_before_success(self) -> None:
        reader = WindowsReadOnly(ENDPOINT, self.journal)
        self.assertIsInstance(reader._api, WindowsReadWorker)
        self.assertEqual(reader._read(CDB, 8192), bytes(8192))
        reader.close()
        self.assertEqual(self.context.parent.sent[:3], [b"G", b"E", b"O"])
        self.assertTrue(self.context.process.closed)
        self.assertTrue(self.context.job.closed)
        self.assertIn("updater-worker-closed", [r["kind"] for r in self.records()])

    def test_timeout_terminates_joins_and_never_retries(self) -> None:
        api = self.connect()
        self.context.parent.timeout = b"R"
        with self.assertRaises(TimeoutError):
            api.read(1, CDB, 8192)
        self.assertTrue(api._failed)
        self.assertTrue(self.context.process.closed)
        self.assertIn("terminate", self.context.process.calls)
        self.assertIn("join", self.context.process.calls)
        count = len(self.context.parent.sent)
        with self.assertRaises(OSError):
            api.read(1, CDB, 8192)
        self.assertEqual(count, len(self.context.parent.sent))
        self.assertNotIn("updater-worker-closed", [r["kind"] for r in self.records()])

    def test_unresolved_child_retains_owner_and_cannot_resume(self) -> None:
        api = self.connect()
        self.context.process.stubborn = True
        self.context.parent.timeout = b"R"
        with self.assertRaisesRegex(OSError, "has not exited"):
            api.read(1, CDB, 8192)
        self.assertTrue(api._failed)
        self.assertFalse(api._closed)
        self.assertFalse(self.context.process.closed)
        with self.assertRaises(OSError):
            api.identity(1)
        self.context.process.alive = False
        self.context.process.exitcode = -9
        self.assertTrue(api.confirm_exit())

    def test_late_exit_confirmation_never_repeats_cancellation_or_device_commands(self) -> None:
        api = self.connect()
        self.context.process.stubborn = True
        self.context.parent.timeout = b"R"
        with self.assertRaisesRegex(OSError, "has not exited"):
            api.read(1, CDB, 8192)
        commands = list(self.context.parent.sent)
        cancellations = self.context.process.calls.count("terminate")
        for _ in range(3):
            self.assertFalse(api.confirm_exit())
        self.context.process.alive = False
        self.assertFalse(api.confirm_exit(), "Missing process exit code cannot confirm exit")
        self.context.process.exitcode = -9
        self.assertTrue(api.confirm_exit())
        self.assertTrue(api._closed)
        self.assertEqual(self.context.parent.sent, commands)
        self.assertEqual(self.context.process.calls.count("terminate"), cancellations)
        self.assertNotIn("updater-worker-closed", [r["kind"] for r in self.records()])

    def test_trace_failure_blocks_request_before_native_boundary(self) -> None:
        api = self.connect()
        before = list(self.context.parent.sent)
        with patch.object(self.journal, "append", side_effect=OSError("trace disk full")):
            with self.assertRaises(OSError):
                api.read(1, CDB, 8192)
        self.assertEqual(self.context.parent.sent, before)
        self.assertTrue(self.context.process.closed)

    def test_deadline_also_bounds_inventory_open_identity_and_close(self) -> None:
        for operation in (b"E", b"O", b"I", b"C"):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as directory:
                context = Context()
                with (
                    patch("tools.windows_updater_worker._Job", return_value=context.job),
                    patch(
                        "tools.windows_updater_worker.multiprocessing.get_context",
                        return_value=context,
                    ),
                ):
                    api = WindowsReadWorker(ENDPOINT, EventJournal(Path(directory)))
                    if operation in (b"I", b"C"):
                        api.open(ENDPOINT)
                    context.parent.timeout = operation
                    with self.assertRaises(TimeoutError):
                        if operation == b"E":
                            api.endpoints()
                        elif operation == b"O":
                            api.open(ENDPOINT)
                        elif operation == b"I":
                            api.identity(1)
                        else:
                            api.close(1)
                    self.assertTrue(api._failed)
                    self.assertTrue(context.process.closed)
                    api.close(1)

    def test_no_write_cdb_or_alternate_handle_can_reach_worker(self) -> None:
        api = self.connect()
        before = list(self.context.parent.sent)
        with self.assertRaises(ValueError):
            api.read(1, b"\xc1" + CDB[1:], 8192)
        with self.assertRaises(OSError):
            api.read(2, CDB, 8192)
        with self.assertRaises(ValueError):
            api.open(ENDPOINT)
        self.assertEqual(self.context.parent.sent, before)
        api._owner = -1
        with self.assertRaises(OSError):
            api.read(1, CDB, 8192)
        import threading

        api._owner = threading.get_ident()
        self.assertEqual(self.context.parent.sent, before)

    def test_short_native_error_or_nonzero_exit_is_not_success(self) -> None:
        for bad in (b"0short", b"1native-error", b"?unexpected"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as directory:
                context = Context()
                with (
                    patch("tools.windows_updater_worker._Job", return_value=context.job),
                    patch(
                        "tools.windows_updater_worker.multiprocessing.get_context",
                        return_value=context,
                    ),
                ):
                    api = WindowsReadWorker(ENDPOINT, EventJournal(Path(directory)))
                    api.open(ENDPOINT)
                    context.parent.bad = bad
                    with self.assertRaises(OSError):
                        api.read(1, CDB, 8192)
                    self.assertTrue(api._failed)
                    api.close(1)
        api = self.connect()
        self.context.parent.exit_failure = True
        with self.assertRaisesRegex(OSError, "exit 1"):
            api.close(1)
        self.assertNotIn("updater-worker-closed", [r["kind"] for r in self.records()])


class NativeBoundary:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.identity_bytes = b"identity"
        self.close_failure = False
        self.change_identity = False

    def endpoints(self) -> tuple[Endpoint, ...]:
        self.calls.append("endpoints")
        return (ENDPOINT,)

    def open(self, endpoint: Endpoint) -> int:
        assert endpoint == ENDPOINT
        self.calls.append("open")
        return 42

    def identity(self, handle: int) -> bytes:
        assert handle == 42
        self.calls.append("identity")
        if self.change_identity and self.calls.count("identity") > 1:
            return b"changed identity"
        return self.identity_bytes

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        assert handle == 42 and cdb == CDB and length == 8192
        self.calls.append("read")
        return bytes(length)

    def close(self, handle: int) -> None:
        assert handle == 42
        self.calls.append("close")
        if self.close_failure:
            raise OSError("unknown native close")


class ChildTests(unittest.TestCase):
    def test_no_native_api_before_gate_and_one_exact_handle(self) -> None:
        with patch("tools.windows_updater_worker.StorageApi") as factory:
            with self.assertRaises(SystemExit):
                _worker(cast(_Pipe, WorkerPipe([b"O"])), ENDPOINT)
            factory.assert_not_called()
        native = NativeBoundary()
        pipe = WorkerPipe([b"G", b"E", b"O", b"I", b"R" + CDB + struct.pack("<I", 8192), b"C"])
        with patch("tools.windows_updater_worker.StorageApi", return_value=native):
            _worker(cast(_Pipe, pipe), ENDPOINT)
        self.assertEqual(pipe.responses, [b"0", b"0", b"0", b"0identity", b"0" + bytes(8192), b"0"])
        self.assertEqual(native.calls.count("open"), 1)
        self.assertEqual(native.calls.count("read"), 1)
        self.assertEqual(native.calls.count("close"), 1)

    def test_child_rejects_write_and_never_retries_unknown_close(self) -> None:
        for message, close_failure in (
            (b"R\xc1" + CDB[1:] + struct.pack("<I", 8192), False),
            (b"C", True),
        ):
            native = NativeBoundary()
            native.close_failure = close_failure
            with patch("tools.windows_updater_worker.StorageApi", return_value=native):
                with self.assertRaises(SystemExit):
                    _worker(cast(_Pipe, WorkerPipe([b"G", b"O", message])), ENDPOINT)
            self.assertNotIn("read", native.calls)
            self.assertEqual(native.calls.count("close"), 1)

    def test_changed_same_handle_identity_prevents_native_read(self) -> None:
        native = NativeBoundary()
        native.change_identity = True
        with patch("tools.windows_updater_worker.StorageApi", return_value=native):
            with self.assertRaises(SystemExit):
                _worker(
                    cast(_Pipe, WorkerPipe([b"G", b"O", b"R" + CDB + struct.pack("<I", 8192)])),
                    ENDPOINT,
                )
        self.assertNotIn("read", native.calls)
        self.assertEqual(native.calls.count("close"), 1)
