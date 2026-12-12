"""Fixed return, native acknowledgement and actual worker-closure boundaries."""

from __future__ import annotations

import ctypes
import struct
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from aspex_manager import inspection
from aspex_manager.windows import U32
from finalizer.windows_output import UnconfirmedWorkerExitError, _Pipe
from tests import test_updater_inspection as inspection_fixture
from tests.test_finalizer_windows_output import WorkerPipe
from tests.test_windows_updater_worker import ENDPOINT, Context, NativeBoundary
from tools.model_deploy_journal import canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_updater import PassThrough, StorageApi, WindowsReadOnly, read_command
from tools.windows_updater_return import (
    CDB,
    WindowsReturnWorker,
    finish_inspection,
    request_return,
    return_packet,
)
from tools.windows_updater_worker import _worker


class ReturnPackets(unittest.TestCase):
    def test_only_fixed_zero_length_input_packet_and_read_whitelist_unchanged(self) -> None:
        address = struct.pack("<IBBBB", 8, 0, 2, 3, 0)
        request = return_packet(address)
        header = PassThrough.from_buffer(request)
        self.assertEqual(bytes(header.cdb), b"\xc0\x31" + bytes(14))
        self.assertEqual((header.direction, header.transfer, header.cdb_length), (1, 0, 16))
        self.assertEqual((header.path, header.target, header.lun), (2, 3, 0))
        self.assertEqual(len(request), header.data_offset)
        with self.assertRaises(ValueError):
            read_command(CDB, 0)
        with self.assertRaises(ValueError):
            return_packet(address[:-1] + b"\x01")

    def test_zero_payload_requires_only_complete_actual_output_ranges(self) -> None:
        size = ctypes.sizeof(PassThrough)
        capacity = len(return_packet(struct.pack("<IBBBB", 8, 0, 2, 3, 0)))
        for returned, sense_length, accepted in (
            (size, 0, True),
            (capacity, 0, True),
            (size + 8, 8, True),
            (size - 1, 0, False),
            (capacity + 1, 0, False),
            (size, 32, False),
            (size + 7, 8, False),
        ):
            native = Mock(spec=StorageApi)
            native.query.return_value = struct.pack("<IBBBB", 8, 0, 2, 3, 0)

            def control(
                handle: int,
                code: int,
                incoming: ctypes.Array[ctypes.c_char],
                incoming_bytes: int,
                outgoing: ctypes.Array[ctypes.c_char],
                outgoing_bytes: int,
                result: object,
                overlapped: object,
                returned: int = returned,
                sense_length: int = sense_length,
            ) -> int:
                self.assertEqual((handle, code, overlapped), (42, 0x4D004, None))
                self.assertIs(incoming, outgoing)
                self.assertEqual((incoming_bytes, outgoing_bytes), (len(outgoing), len(outgoing)))
                header = PassThrough.from_buffer(outgoing)
                self.assertEqual(
                    (header.length, header.transfer, bytes(header.cdb)), (size, 0, CDB)
                )
                header.sense_length = sense_length
                ctypes.cast(cast(ctypes.c_void_p, result), ctypes.POINTER(U32))[0] = returned
                return 1

            native.control = Mock(side_effect=control)
            with self.subTest(returned=returned, sense_length=sense_length):
                if accepted:
                    request_return(cast(StorageApi, native), 42)
                else:
                    with self.assertRaises(OSError):
                        request_return(cast(StorageApi, native), 42)
                self.assertEqual(native.control.call_count, 1)

    def test_native_error_short_reply_status_and_changed_fields_never_succeed(self) -> None:
        for fault in ("", "native", "short", "status", "sense", "transfer", "cdb", "direction"):
            native = Mock(spec=StorageApi)
            native.query.return_value = struct.pack("<IBBBB", 8, 0, 2, 3, 0)
            native.error.return_value = OSError("native failure")

            def control(
                handle: int,
                code: int,
                incoming: ctypes.Array[ctypes.c_char],
                incoming_bytes: int,
                outgoing: ctypes.Array[ctypes.c_char],
                outgoing_bytes: int,
                returned: object,
                overlapped: object,
                fault: str = fault,
            ) -> int:
                self.assertEqual((handle, code, overlapped), (42, 0x4D004, None))
                self.assertIs(incoming, outgoing)
                self.assertEqual((incoming_bytes, outgoing_bytes), (len(incoming), len(incoming)))
                header = PassThrough.from_buffer(outgoing)
                self.assertEqual(bytes(header.cdb), CDB)
                self.assertEqual((header.transfer, header.direction), (0, 1))
                if fault == "native":
                    return 0
                if fault == "status":
                    header.status = 1
                elif fault == "sense":
                    outgoing[header.sense_offset] = b"\x70"
                elif fault == "transfer":
                    header.transfer = 1
                elif fault == "cdb":
                    header.cdb[1] = 0x42
                elif fault == "direction":
                    header.direction = 0
                ctypes.cast(cast(ctypes.c_void_p, returned), ctypes.POINTER(U32))[0] = len(
                    outgoing
                ) - (fault == "short")
                return 1

            native.control = Mock(side_effect=control)
            with self.subTest(fault=fault):
                if fault:
                    with self.assertRaises(OSError):
                        request_return(cast(StorageApi, native), 42)
                else:
                    request_return(cast(StorageApi, native), 42)
                self.assertEqual(native.control.call_count, 1)


class ReturnChild(unittest.TestCase):
    def test_default_child_rejects_return_and_dedicated_child_closes_exactly_once(self) -> None:
        for enabled in (False, True):
            native = NativeBoundary()
            pipe = WorkerPipe([b"G", b"O", b"X", b"X"])
            with (
                patch("tools.windows_updater_worker.StorageApi", return_value=native),
                patch("tools.windows_updater_return.request_return") as send,
                self.subTest(enabled=enabled),
            ):
                if enabled:
                    _worker(cast(_Pipe, pipe), ENDPOINT, None, True)
                    send.assert_called_once_with(native, 42)
                    self.assertEqual(pipe.responses, [b"0", b"0", b"0"])
                else:
                    with self.assertRaises(SystemExit):
                        _worker(cast(_Pipe, pipe), ENDPOINT)
                    send.assert_not_called()
                self.assertEqual(native.calls.count("close"), 1)

    def test_identity_loss_failed_return_and_uncertain_close_never_emit_success(self) -> None:
        for fault in ("identity", "return", "close"):
            native = NativeBoundary()
            native.change_identity = fault == "identity"
            native.close_failure = fault == "close"
            pipe = WorkerPipe([b"G", b"O", b"X"])
            with (
                patch("tools.windows_updater_worker.StorageApi", return_value=native),
                patch(
                    "tools.windows_updater_return.request_return",
                    side_effect=OSError("uncertain return") if fault == "return" else None,
                ) as send,
                self.subTest(fault=fault),
                self.assertRaises(SystemExit),
            ):
                _worker(cast(_Pipe, pipe), ENDPOINT, None, True)
            self.assertEqual(send.call_count, 0 if fault == "identity" else 1)
            self.assertEqual(native.calls.count("close"), 1)
            self.assertTrue(pipe.responses[-1].startswith(b"1"))


class ReturnSession(unittest.TestCase):
    def test_terminal_session_accepts_only_successful_reply_and_observed_worker_exit(self) -> None:
        for fault in ("", "timeout", "exit", "short", "unconfirmed"):
            context = Context()
            original_send = context.parent.send_bytes

            def send(
                data: bytes,
                original_send: Callable[[bytes], None] = original_send,
                context: Context = context,
                fault: str = fault,
            ) -> None:
                if data == b"X" and fault == "unconfirmed":
                    context.parent.sent.append(data)
                    return
                original_send(b"C" if data == b"X" else data)
                if data == b"X":
                    context.parent.sent[-1] = b"X"
                    if fault == "short":
                        context.parent.response = b"0unexpected"

            with (
                tempfile.TemporaryDirectory() as directory,
                patch("tools.windows_updater_worker._Job", return_value=context.job),
                patch(
                    "tools.windows_updater_worker.multiprocessing.get_context", return_value=context
                ),
                patch.object(context, "Process", return_value=context.process) as process,
                patch.object(context.parent, "send_bytes", side_effect=send),
                self.subTest(fault=fault),
            ):
                trace = EventJournal(Path(directory))
                worker = WindowsReturnWorker(ENDPOINT, trace)
                self.assertEqual(
                    process.call_args.kwargs["args"], (context.child, ENDPOINT, None, True)
                )
                session = WindowsReadOnly(ENDPOINT, trace, worker)
                if fault in ("timeout", "unconfirmed"):
                    context.parent.timeout = b"X"
                    context.process.stubborn = fault == "unconfirmed"
                elif fault == "exit":
                    context.parent.exit_failure = True
                if fault:
                    failure = UnconfirmedWorkerExitError if fault == "unconfirmed" else OSError
                    with self.assertRaises(failure):
                        finish_inspection(session)
                else:
                    result = finish_inspection(session)
                    self.assertTrue(result["updater_exit_command_accepted"])
                    self.assertFalse(result["updater_exit_verified"])
                    self.assertFalse(result["normal_stock_restart_verified"])
                before = list(context.parent.sent)
                with self.assertRaises(OSError):
                    finish_inspection(session)
                if fault == "unconfirmed":
                    self.assertFalse(worker.confirm_exit())
                    self.assertFalse(context.process.closed)
                    context.process.alive = False
                    context.process.exitcode = -9
                    self.assertTrue(worker.confirm_exit())
                session.close()
                self.assertEqual(context.parent.sent, before)
                self.assertEqual(before.count(b"X"), 1)
                self.assertTrue(context.process.closed)
                self.assertEqual('"phase":"accepted"' in trace.path.read_text(), not fault)

    def test_return_selection_is_bound_to_fixed_loader_and_revision(self) -> None:
        document = inspection_fixture.SelectionTests().document()
        document["return_command"] = "c031"
        bindings = cast(dict[str, object], document["bindings"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "permit.json"
            path.write_bytes(canonical(document))
            with self.assertRaisesRegex(ValueError, "fixed Rev17818 loader"):
                inspection.load_selection(path, sha(path.read_bytes()))
            bindings["fixed_updater_loader_sha256"] = "d" * 64
            path.write_bytes(canonical(document))
            self.assertEqual(
                inspection.load_selection(path, sha(path.read_bytes())).return_command, "c031"
            )
            for value in (True, "c042", "C031", "", 0):
                document["return_command"] = value
                path.write_bytes(canonical(document))
                with self.subTest(value=value), self.assertRaises(ValueError):
                    inspection.load_selection(path, sha(path.read_bytes()))


if __name__ == "__main__":
    unittest.main()
