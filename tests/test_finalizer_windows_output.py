"""Windows feature ownership contracts with fake native/worker boundaries.

No device, Windows driver, or physical acceptance is exercised on Linux.
"""

from __future__ import annotations

import ctypes
import json
import multiprocessing
import struct
import sys
import tempfile
import unittest
import zlib
from dataclasses import asdict, replace
from multiprocessing.connection import Connection
from pathlib import Path
from typing import cast
from unittest.mock import patch

from finalizer.output_host import FEATURE_BYTES, MAGIC, OutputSession
from finalizer.windows_output import (
    Field,
    Profile,
    WindowsFeatures,
    _BasicLimits,
    _decode_endpoint,
    _encode_endpoint,
    _Job,
    _JobLimits,
    _worker,
    command,
)
from tools.usb_journal import EventJournal
from tools.windows_updater import Endpoint

ENDPOINT = Endpoint(r"\\?\hid#vid_1209&pid_0001#fixture", "a" * 64, "b" * 64)
PROFILE = Profile(
    (0x1209, 1, 0x0300),
    (0xFF00, 1),
    (2, 0, FEATURE_BYTES),
    (1, 0, 2),
    (0, 0, 0),
    (
        Field(0, 0xFF00, 3, 0, 0, 8, 1, 3),
        Field(2, 0xFF00, 1, 0, 0, 8, 1056, 1),
        Field(2, 0xFF00, 2, 0, 0, 8, 1056, 2),
    ),
)


def request(operation: int, sequence: int = 1, selector: int = 0) -> bytes:
    header = struct.pack(
        "<7I", MAGIC, 0x10000 | operation, sequence, selector, 0, 1024 if operation == 2 else 0, 0
    )
    return b"\1" + header + struct.pack("<I", zlib.crc32(header)) + bytes(1024)


def reply(data: bytes) -> bytes:
    magic, operation, sequence, selector = struct.unpack_from("<4I", data, 1)
    size = {1: 192, 2: 1024, 3: 0}[operation & 0xFFFF]
    payload = bytes(size)
    header = struct.pack("<7I", magic, operation, sequence, 0, selector, size, zlib.crc32(payload))
    return b"\2" + header + struct.pack("<I", zlib.crc32(header)) + payload + bytes(1024 - size)


class FakeProcess:
    def __init__(self) -> None:
        self.pid: int | None = None
        self.exitcode: int | None = None
        self.alive = False
        self.closed = False
        self.stubborn = False
        self.calls: list[str] = []

    def start(self) -> None:
        self.calls.append("start")
        self.pid, self.alive = 17, True

    def terminate(self) -> None:
        self.calls.append("terminate")
        if not self.stubborn:
            self.alive, self.exitcode = False, -15

    def join(self, timeout: int) -> None:
        assert timeout == 1
        self.calls.append("join")

    def is_alive(self) -> bool:
        return self.alive

    def close(self) -> None:
        assert not self.alive
        self.calls.append("close")
        self.closed = True


class FakeJob:
    def __init__(self, process: FakeProcess) -> None:
        self.process = process
        self.assigned = False
        self.closed = False
        self.reject = False

    def assign(self, pid: int) -> None:
        assert pid == 17 and self.process.alive
        if self.reject:
            raise OSError("assignment failure")
        self.assigned = True

    def close(self) -> None:
        self.closed = True
        if self.process.alive and not self.process.stubborn:
            self.process.alive, self.process.exitcode = False, -9


class FakePipe:
    def __init__(self, job: FakeJob, process: FakeProcess) -> None:
        self.job, self.process = job, process
        self.sent: list[bytes] = []
        self.response = b""
        self.open_payload = b""
        self.pending = b""
        self.timeout = b""
        self.short = False
        self.error = False
        self.exit_failure = False
        self.closed = False

    def send_bytes(self, data: bytes) -> None:
        assert self.job.assigned, "No gate or native operation before job assignment"
        self.sent.append(data)
        if data == b"O":
            self.response = b"0" + self.open_payload
        elif data[:1] == b"S":
            self.pending = data[1:]
            self.response = b"0"
        elif data == b"G":
            self.response = b"0" + reply(self.pending)
        elif data == b"C":
            self.process.alive = False
            self.process.exitcode = 1 if self.exit_failure else 0
            self.response = b"0"
        else:
            raise AssertionError("Unexpected worker command")
        if self.short:
            self.response = self.response[:-1]
        if self.error:
            self.response = b"1native error"

    def poll(self, timeout: float) -> bool:
        assert 0 < timeout <= 10
        return not self.sent[-1].startswith(self.timeout) if self.timeout else True

    def recv_bytes(self, maximum: int) -> bytes:
        assert maximum == 4096 and len(self.response) <= maximum
        return self.response

    def close(self) -> None:
        self.closed = True


class ChildPipe:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeContext:
    def __init__(self) -> None:
        self.expected_endpoint: Endpoint | None = ENDPOINT
        self.process = FakeProcess()
        self.job = FakeJob(self.process)
        self.parent = FakePipe(self.job, self.process)
        self.child = ChildPipe()
        self.Pipe = self.make_pipe
        self.Process = self.make_process

    def make_pipe(self, *, duplex: bool) -> tuple[FakePipe, ChildPipe]:
        assert duplex
        return self.parent, self.child

    def make_process(
        self, *, target: object, args: tuple[object, ...], daemon: bool
    ) -> FakeProcess:
        assert target == _worker and args == (self.child, self.expected_endpoint) and daemon
        return self.process


class ProfileTests(unittest.TestCase):
    def test_complete_profile_is_distinct_from_nand_reader(self) -> None:
        PROFILE.require()
        variants = [
            replace(PROFILE, attributes=(0x1209, 1, 0x0200)),
            replace(PROFILE, attributes=(0x066F, 0x3770, 1)),
            replace(PROFILE, lengths=(2, 0, 2145)),
            replace(PROFILE, usage=(0xFF00, 2)),
            replace(PROFILE, buttons=(0, 0, 1)),
            replace(PROFILE, values=(1, 0, 3)),
            replace(PROFILE, fields=PROFILE.fields[:2]),
            replace(PROFILE, fields=(PROFILE.fields[0], PROFILE.fields[1], PROFILE.fields[1])),
        ]
        for field, value in (
            ("report_id", 4),
            ("alias", 1),
            ("ranged", 1),
            ("bits", 16),
            ("count", 2144),
            ("usage", 7),
        ):
            variants.append(
                replace(
                    PROFILE,
                    fields=(*PROFILE.fields[:2], replace(PROFILE.fields[2], **{field: value})),
                )
            )
        for profile in variants:
            with self.subTest(profile=profile), self.assertRaises(OSError):
                profile.require()

    def test_only_fixed_proof_commands_reach_native_feature(self) -> None:
        for operation, selector in ((1, 0), (2, 0), (2, 1), (3, 0)):
            self.assertEqual(command(request(operation, selector=selector)), operation)
        for data in (
            request(4),
            request(1, 0),
            request(2, selector=2),
            request(3, selector=1),
            request(1)[:-1],
            b"\2" + request(1)[1:],
            request(1)[:-1] + b"\1",
        ):
            with self.assertRaises(ValueError):
                command(data)
        for offset in (1, 5, 17, 25, 29):
            altered = bytearray(request(1))
            altered[offset] ^= 1
            with self.assertRaises(ValueError):
                command(bytes(altered))

    def test_windows_job_widths_do_not_use_host_long(self) -> None:
        self.assertEqual(_BasicLimits.flags.offset, 16)
        self.assertEqual(
            ctypes.sizeof(_JobLimits), 144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112
        )
        self.assertEqual(_JobLimits.io.offset, ctypes.sizeof(_BasicLimits))
        self.assertEqual(ctypes.sizeof(_JobLimits._fields_[1][1]), 48)
        self.assertEqual(ctypes.sizeof(_BasicLimits._fields_[2][1]), 4)


class SupervisorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.journal = EventJournal(Path(self.temporary.name))
        self.context = FakeContext()
        self.job_patch = patch("finalizer.windows_output._Job", return_value=self.context.job)
        self.context_patch = patch(
            "finalizer.windows_output.multiprocessing.get_context", return_value=self.context
        )
        self.job_patch.start()
        self.context_patch.start()
        self.addCleanup(self.job_patch.stop)
        self.addCleanup(self.context_patch.stop)

    def connect(self) -> WindowsFeatures:
        output = WindowsFeatures(ENDPOINT, self.journal)
        self.addCleanup(output.close)
        return output

    def records(self) -> list[dict[str, object]]:
        return [json.loads(line)["value"] for line in self.journal.path.read_text().splitlines()]

    def test_job_assignment_failure_never_releases_open_gate(self) -> None:
        self.context.job.reject = True
        with self.assertRaisesRegex(OSError, "assignment"):
            WindowsFeatures(ENDPOINT, self.journal)
        self.assertEqual(self.context.parent.sent, [])
        self.assertTrue(self.context.process.closed)
        self.assertTrue(self.context.child.closed)
        self.assertTrue(self.context.job.closed)

    def test_stop_waits_for_native_close_and_worker_zero_before_return(self) -> None:
        output = self.connect()
        self.assertEqual(self.context.parent.sent, [b"O"])
        session = OutputSession(output)
        self.assertEqual(session.exchange(3), b"")
        self.assertTrue(session.closed)
        self.assertTrue(self.context.process.closed)
        self.assertTrue(self.context.job.closed)
        self.assertEqual([m[:1] for m in self.context.parent.sent], [b"O", b"S", b"G", b"C"])
        self.assertEqual(self.records()[-1], {"kind": "finalizer-worker-closed", "exit_code": 0})

    def test_timeout_kills_joins_and_cannot_report_stop_or_retry(self) -> None:
        output = self.connect()
        self.context.parent.timeout = b"G"
        session = OutputSession(output)
        with self.assertRaises(TimeoutError):
            session.exchange(3)
        self.assertFalse(session.closed)
        self.assertTrue(session.failed)
        self.assertIn("terminate", self.context.process.calls)
        self.assertTrue(self.context.process.closed)
        self.assertTrue(self.context.job.closed)
        count = len(self.context.parent.sent)
        with self.assertRaises(OSError):
            output.set_report(3, 1, request(1))
        self.assertEqual(len(self.context.parent.sent), count)
        self.assertNotIn("finalizer-worker-closed", [row["kind"] for row in self.records()])
        self.assertIn("finalizer-worker-fault", [row["kind"] for row in self.records()])

    def test_native_error_short_reply_and_nonzero_exit_are_not_stop(self) -> None:
        for failure in ("short", "error", "exit_failure"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                context = FakeContext()
                with (
                    patch("finalizer.windows_output._Job", return_value=context.job),
                    patch(
                        "finalizer.windows_output.multiprocessing.get_context", return_value=context
                    ),
                ):
                    output = WindowsFeatures(ENDPOINT, EventJournal(Path(directory)))
                    setattr(context.parent, failure, True)
                    session = OutputSession(output)
                    with self.assertRaises(OSError):
                        session.exchange(3)
                    self.assertFalse(session.closed)
                    self.assertTrue(session.failed)
                    output.close()

    def test_unresolved_worker_retains_owner_and_never_reports_success(self) -> None:
        output = self.connect()
        self.context.process.stubborn = True
        self.context.parent.timeout = b"G"
        session = OutputSession(output)
        with self.assertRaisesRegex(OSError, "has not exited"):
            session.exchange(3)
        self.assertFalse(session.closed)
        self.assertFalse(output._closed)
        self.assertTrue(output._failed)
        self.assertFalse(self.context.process.closed)
        self.assertNotIn("finalizer-worker-closed", [row["kind"] for row in self.records()])
        count = len(self.context.parent.sent)
        with self.assertRaises(OSError):
            output.set_report(3, 1, request(1))
        self.assertEqual(len(self.context.parent.sent), count)
        self.context.process.alive = False
        self.context.process.exitcode = -9
        self.assertTrue(output.confirm_exit())

    def test_late_exit_checks_do_not_repeat_cancellation_or_any_feature(self) -> None:
        output = self.connect()
        self.context.process.stubborn = True
        self.context.parent.timeout = b"G"
        with self.assertRaisesRegex(OSError, "has not exited"):
            OutputSession(output).exchange(3)
        commands = list(self.context.parent.sent)
        cancellations = self.context.process.calls.count("terminate")
        for _ in range(3):
            self.assertFalse(output.confirm_exit())
            with self.assertRaisesRegex(OSError, "has not exited"):
                output.close()
        self.context.process.alive = False
        self.assertFalse(output.confirm_exit())
        self.context.process.exitcode = -9
        self.assertTrue(output.confirm_exit())
        self.assertTrue(output._closed)
        self.assertEqual(commands, self.context.parent.sent)
        self.assertEqual(cancellations, self.context.process.calls.count("terminate"))
        self.assertNotIn("finalizer-worker-closed", [row["kind"] for row in self.records()])

    def test_io_trace_failure_blocks_next_native_request(self) -> None:
        output = self.connect()
        with patch.object(self.journal, "append", side_effect=OSError("trace disk full")):
            with self.assertRaises(OSError):
                output.set_report(3, 1, request(1))
        self.assertEqual(self.context.parent.sent, [b"O"])
        self.assertTrue(self.context.process.closed)

    def test_order_and_sequence_cannot_insert_unreviewed_feature_commands(self) -> None:
        output = self.connect()
        with self.assertRaises(ValueError):
            output.get_report(3, 2, FEATURE_BYTES)
        for data in (request(1, 2), request(4)):
            with self.assertRaises(ValueError):
                output.set_report(3, 1, data)
        output.set_report(3, 1, request(1))
        with self.assertRaises(ValueError):
            output.set_report(3, 1, request(1, 2))
        self.assertEqual(len(output.get_report(3, 2, FEATURE_BYTES)), FEATURE_BYTES)
        with self.assertRaises(ValueError):
            output.set_report(3, 1, request(1, 1))

    def connect_current(self) -> WindowsFeatures:
        self.context.expected_endpoint = None
        self.context.parent.open_payload = _encode_endpoint(ENDPOINT)
        output = WindowsFeatures(None, self.journal)
        self.addCleanup(output.close)
        return output

    def test_current_connection_is_returned_by_gated_worker_and_stop_still_closes(self) -> None:
        output = self.connect_current()
        self.assertEqual(output.endpoint, ENDPOINT)
        self.assertIn(
            {"kind": "finalizer-current-connection", "endpoint": asdict(ENDPOINT)}, self.records()
        )
        self.assertEqual(OutputSession(output).exchange(3), b"")
        self.assertTrue(self.context.process.closed)
        self.assertEqual(self.records()[-1], {"kind": "finalizer-worker-closed", "exit_code": 0})

    def test_current_endpoint_response_is_exact_bounded_and_canonical(self) -> None:
        valid = _encode_endpoint(ENDPOINT)
        self.assertEqual(_decode_endpoint(valid), ENDPOINT)
        malformed = [
            b"",
            b"x" * 4096,
            b"{}",
            b"[]",
            valid + b" ",
            valid[:-1] + b',"path":"duplicate"}',
        ]
        for field, value in (
            ("path", True),
            ("path", r"\\?\disk#foreign"),
            ("instance_sha256", "0" * 64),
            ("port_sha256", "g" * 64),
            ("extra", "x"),
        ):
            malformed.append(json.dumps({**asdict(ENDPOINT), field: value}).encode())
        for raw in malformed:
            with self.subTest(raw=raw[:100]), self.assertRaises((ValueError, TypeError)):
                _decode_endpoint(raw)
        self.context.expected_endpoint = None
        self.context.parent.open_payload = b"{}"
        with self.assertRaises(ValueError):
            WindowsFeatures(None, self.journal)
        self.assertTrue(self.context.process.closed)
        self.assertEqual(self.context.parent.sent, [b"O"])

    def test_current_unknown_exit_retains_owner_and_never_reopens(self) -> None:
        output = self.connect_current()
        self.context.process.stubborn = True
        self.context.parent.timeout = b"G"
        with self.assertRaisesRegex(OSError, "has not exited"):
            OutputSession(output).exchange(3)
        commands = list(self.context.parent.sent)
        self.assertFalse(output.confirm_exit())
        with self.assertRaises(OSError):
            output.set_report(3, 1, request(1))
        self.assertEqual(commands, self.context.parent.sent)
        self.assertFalse(output._closed)
        self.context.process.alive, self.context.process.exitcode = False, -9
        self.assertTrue(output.confirm_exit())
        self.assertNotIn("finalizer-worker-closed", [row["kind"] for row in self.records()])


class WorkerPipe:
    def __init__(self, messages: list[bytes]) -> None:
        self.messages = messages
        self.responses: list[bytes] = []
        self.closed = False

    def recv_bytes(self, maximum: int) -> bytes:
        value = self.messages.pop(0)
        assert len(value) <= maximum
        return value

    def send_bytes(self, value: bytes) -> None:
        self.responses.append(value)

    def close(self) -> None:
        self.closed = True


class WorkerApi:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.pending = b""

    def endpoints(self) -> tuple[Endpoint, ...]:
        self.calls.append("inventory")
        return (ENDPOINT,)

    def open(self, endpoint: Endpoint) -> int:
        assert endpoint == ENDPOINT
        self.calls.append("open")
        return 17

    def profile(self, handle: int) -> Profile:
        assert handle == 17
        self.calls.append("profile")
        return PROFILE

    def set(self, handle: int, data: bytes) -> None:
        assert handle == 17
        command(data)
        self.pending = data
        self.calls.append("set")

    def get(self, handle: int) -> bytes:
        assert handle == 17
        self.calls.append("get")
        return reply(self.pending)

    def close(self, handle: int) -> None:
        assert handle == 17
        self.calls.append("close")


class WorkerTests(unittest.TestCase):
    def test_child_never_opens_api_before_parent_gate(self) -> None:
        pipe = WorkerPipe([b"X"])
        with patch(
            "finalizer.windows_output._FeatureApi",
            side_effect=AssertionError("native access before gate"),
        ) as factory:
            with self.assertRaises(SystemExit):
                _worker(cast(Connection, pipe), ENDPOINT)
            factory.assert_not_called()
        self.assertTrue(pipe.closed)
        self.assertTrue(pipe.responses[0].startswith(b"1"))

    def test_child_owns_handle_and_enforces_request_response_order(self) -> None:
        api = WorkerApi()
        pipe = WorkerPipe([b"O", b"S" + request(1), b"G", b"C"])
        with patch("finalizer.windows_output._FeatureApi", return_value=api):
            _worker(cast(Connection, pipe), ENDPOINT)
        self.assertEqual(pipe.responses, [b"0", b"0", b"0" + reply(request(1)), b"0"])
        self.assertEqual(
            [value for value in api.calls if value in ("set", "get", "close")],
            ["set", "get", "close"],
        )
        api = WorkerApi()
        with (
            patch("finalizer.windows_output._FeatureApi", return_value=api),
            self.assertRaises(SystemExit),
        ):
            _worker(cast(Connection, WorkerPipe([b"O", b"G"])), ENDPOINT)
        self.assertNotIn("get", api.calls)
        self.assertEqual(api.calls[-1], "close")

    def test_current_discovery_rejects_zero_or_two_before_open(self) -> None:
        for endpoints in ((), (ENDPOINT, replace(ENDPOINT, port_sha256="c" * 64))):
            api = WorkerApi()
            pipe = WorkerPipe([b"O"])
            with (
                self.subTest(endpoints=endpoints),
                patch("finalizer.windows_output._FeatureApi", return_value=api),
                patch.object(api, "endpoints", return_value=endpoints),
                self.assertRaises(SystemExit),
            ):
                _worker(cast(Connection, pipe), None)
            self.assertNotIn("open", api.calls)
            self.assertNotIn("set", api.calls)
            self.assertTrue(pipe.responses[0].startswith(b"1"))

    def test_current_discovery_opens_one_profile_and_reports_actual_endpoint(self) -> None:
        api = WorkerApi()
        pipe = WorkerPipe([b"O", b"S" + request(1), b"G", b"C"])
        with patch("finalizer.windows_output._FeatureApi", return_value=api):
            _worker(cast(Connection, pipe), None)
        self.assertEqual(
            pipe.responses,
            [b"0" + _encode_endpoint(ENDPOINT), b"0", b"0" + reply(request(1)), b"0"],
        )
        self.assertEqual(api.calls.count("open"), 1)
        self.assertEqual(api.calls.count("close"), 1)

    def test_current_bad_profile_or_changed_endpoint_rejects_before_features(self) -> None:
        for changed in (False, True):
            api = WorkerApi()
            pipe = WorkerPipe([b"O", b"S" + request(1)])
            with (
                self.subTest(changed=changed),
                patch("finalizer.windows_output._FeatureApi", return_value=api),
                patch.object(
                    api,
                    "endpoints",
                    side_effect=[(ENDPOINT,), ()] if changed else None,
                    return_value=(ENDPOINT,),
                ),
                patch.object(
                    api,
                    "profile",
                    return_value=PROFILE if changed else replace(PROFILE, usage=(1, 2)),
                ),
                self.assertRaises(SystemExit),
            ):
                _worker(cast(Connection, pipe), None)
            self.assertNotIn("set", api.calls)
            self.assertEqual(api.calls.count("close"), 1)


def _wait_for_job_owner(pipe: Connection) -> None:
    # This real-process smoke child never loads Windows HID or opens a device.
    pipe.send_bytes(b"ready")
    try:
        pipe.recv_bytes(1)
    finally:
        pipe.close()


@unittest.skipUnless(sys.platform == "win32", "Actual Windows JobObject test; no Linux substitute")
class NativeWindowsJobTests(unittest.TestCase):
    def test_job_membership_and_kill_on_close_with_no_device_access(self) -> None:
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe(duplex=True)
        process = context.Process(target=_wait_for_job_owner, args=(child,), daemon=True)
        job = _Job()
        try:
            process.start()
            child.close()
            self.assertIsNotNone(process.pid)
            assert process.pid is not None
            job.assign(process.pid)
            self.assertTrue(parent.poll(10), "Pipe-only worker did not start")
            self.assertEqual(parent.recv_bytes(5), b"ready")
            job.close()
            process.join(5)
            self.assertFalse(process.is_alive(), "Closing actual Windows job did not kill worker")
            self.assertIsNotNone(process.exitcode)
        finally:
            job.close()
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join(5)
                if not process.is_alive():
                    process.close()
            parent.close()
            child.close()


if __name__ == "__main__":
    unittest.main()
