from __future__ import annotations

import contextlib
import ctypes
import io
import tempfile
import unittest
import zipfile
from collections import deque
from pathlib import Path
from unittest.mock import patch

from aspex_manager.backup import read_backup, write_backup
from aspex_manager.operations import REV17818_IDENTITY, install_package, prepare_stream_packages
from aspex_manager.packages import control_source
from aspex_manager.packages import inspect as inspect_package
from aspex_manager.protocol import (
    AppSections,
    ProtocolError,
    StockClient,
    StockObject,
    messages,
    program_message,
    reports,
)
from aspex_manager.windows import (
    Attributes,
    Capabilities,
    Device,
    Guid,
    Overlapped,
    validate_device,
)
from catalog.tools.hpapp import package as app_distribution
from tests.test_app_transfer import native_message
from tests.test_distribution import executable

ACK = b"\x01\xff" + b"\xff" * 62
DONE = b"\x01\xff\0" + b"\xff" * 61


def response(data: bytes) -> list[bytes]:
    return [
        bytes((1, 0xFF if index == 0 else 1 + (index - 1) % 254))
        + data[first : first + 62].ljust(62, b"\xff")
        for index, first in enumerate(range(0, len(data), 62))
    ]


class RecordedTransport:
    def __init__(self, incoming: list[bytes]) -> None:
        self.incoming = deque(incoming)
        self.sent: list[bytes] = []
        self.closed = False

    def send_report(self, data: bytes) -> None:
        self.sent.append(data)

    def read_report(self, timeout: float = 4) -> bytes:
        if timeout <= 0:
            raise AssertionError("No read deadline")
        return self.incoming.popleft()

    def close(self) -> None:
        self.closed = True


class ManagerProtocolTests(unittest.TestCase):
    def test_complete_app_does_not_bypass_physical_native_gate(self) -> None:
        from aspex_manager.__main__ import main

        data = app_distribution(executable(), name="Initial workspace").item.message
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "unused"
            for identity in (REV17818_IDENTITY, REV17818_IDENTITY[:-1] + b"\x01"):
                with self.subTest(identity=identity):
                    transport = RecordedTransport([ACK, *response(identity), DONE])
                    client = StockClient(transport)
                    with self.assertRaisesRegex(ValueError, "FA alone cannot establish"):
                        install_package(client, data, output)
                    self.assertEqual(transport.sent, list(reports(b"\xfa")))
                    self.assertFalse(output.exists())
            with patch("aspex_manager.__main__.connect") as connect:
                with contextlib.redirect_stderr(io.StringIO()) as error:
                    self.assertEqual(main(["send-app", "unused.axapp", "--out", str(output)]), 1)
                self.assertIn("requires --model", error.getvalue())
                connect.assert_not_called()
                self.assertFalse(output.exists())

    def test_complete_app_is_distinct_from_an_executable_and_a_workspace_backup(self) -> None:
        data = app_distribution(executable(), name="Initial workspace").item.message
        inspected = inspect_package(data)
        self.assertEqual(
            (inspected.kind, inspected.name, inspected.app_id), ("AXAPP", "Initial workspace", 9)
        )
        with self.assertRaisesRegex(ValueError, "independent AXF"):
            inspect_package(native_message())
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "unused"
            with self.assertRaisesRegex(ValueError, "send-app"):
                prepare_stream_packages([data], output)
            self.assertFalse(output.exists())

    def test_physical_rev17818_program_response(self) -> None:
        # Exact two F8 input reports from the user's stock-OS USB capture.
        incoming = [
            bytes.fromhex(
                "01fff7010000005e060c003c4100530050004500580035004500580050004f00520054002000410053005000450058003500280029000a004200450047004900"
            ),
            bytes.fromhex(
                "01014e000a00520045005400550052004e00200032002b0033003b000a0045004e0044003b000a0053005000450058003500280029000a004200450047004900"
            ),
        ]
        device = RecordedTransport([ACK, *incoming, DONE])
        client = StockClient(device)
        program = StockObject.parse(client.get_program("ASPEX5"))
        self.assertEqual(program.source, "EXPORT ASPEX5()\nBEGIN\nRETURN 2+3;\nEND;\n")
        self.assertEqual(
            device.sent[0][:24].hex(), "0100f80100000010060c0000410053005000450058003500"
        )

    def test_sequence_wrap_and_exact_message(self) -> None:
        message = bytes(range(256)) * 65
        framed = list(reports(message))
        self.assertEqual([p[1] for p in framed[:3]], [0, 1, 2])
        self.assertEqual([p[1] for p in framed[254:257]], [254, 1, 2])
        self.assertEqual(b"".join(p[2:] for p in framed)[: len(message)], message)
        device = RecordedTransport([ACK] * (len(framed) - 1) + [ACK, DONE])
        StockClient(device).send_message(message)
        self.assertEqual(device.sent, framed)

    def test_broken_continuation_is_not_a_backup(self) -> None:
        message = program_message("LONG", "a" * 100)
        data = response(message)
        data[1] = b"\x01\x02" + data[1][2:]
        with self.assertRaisesRegex(ProtocolError, "out-of-order"):
            list(messages(data))
        with self.assertRaisesRegex(ProtocolError, "before the complete"):
            list(messages([response(message)[0], DONE]))
        with self.assertRaisesRegex(ProtocolError, "orphan"):
            list(messages([*response(message)[1:], DONE]))

    def test_directory_objects_keep_own_padding(self) -> None:
        first = program_message("ONE", "")
        second = program_message("TWO", "")
        self.assertEqual(
            list(messages([ACK, *response(first), *response(second), DONE])), [first, second]
        )

    def test_original_f9_directory_marker_is_not_an_orphan(self) -> None:
        # Exact Rev17818 marker: unused bytes retain an earlier Program name.
        marker = bytes.fromhex(
            "01fff90000000000000000004100530050004500580035000100000000000000000000000000000000000000ffffffffffffffffffffffffffffffffffffffff"
        )
        item = program_message("ASPEX5", "")
        transport = RecordedTransport([ACK, *response(item), marker, DONE])
        self.assertEqual(StockClient(transport).list_objects(), [StockObject.parse(item)])
        with self.assertRaisesRegex(ProtocolError, "Missing original directory"):
            list(messages([ACK, *response(item), DONE], directory=True))
        with self.assertRaisesRegex(ProtocolError, "orphan"):
            list(messages([marker, DONE]))
        with self.assertRaisesRegex(ProtocolError, "after directory"):
            list(messages([marker, *response(item), DONE], directory=True))

    def test_bad_ack_fails_before_next_write(self) -> None:
        device = RecordedTransport([DONE])
        with self.assertRaisesRegex(ProtocolError, "acknowledgement"):
            StockClient(device).send_message(b"a" * 100)
        self.assertEqual(len(device.sent), 1)

    def test_backup_roundtrip_and_corrupt_member(self) -> None:
        original = StockObject.parse(program_message("ONE", "EXPORT ONE() BEGIN RETURN 5; END;"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "personal.axb"
            receipt = write_backup(path, b"identity", [original])
            self.assertEqual(receipt.programs, 1)
            identity, objects = read_backup(path)
            self.assertEqual((identity, objects), (b"identity", [original]))
            with self.assertRaises(FileExistsError):
                write_backup(path, b"other", [])
            with zipfile.ZipFile(path, "a") as archive:
                archive.writestr("unexpected.bin", b"not an object")
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                read_backup(path)

    def test_management_arguments_cannot_inject_source(self) -> None:
        self.assertIn("ASPEXRT(4,0,0)", control_source("runtime-disable"))
        self.assertIn("ASPEXCTL(7,123)", control_source("app-enable", 123))
        with self.assertRaises(ValueError):
            control_source("app-remove", 0)
        with self.assertRaises(ValueError):
            control_source("sync", name='X();DELETE("all")')

    def test_app_backup_sections_and_undefined_header_byte(self) -> None:
        name = "GraphPad".encode("utf-16le")
        contents = (b"native workspace", "Note\n".encode("utf-16le"), b"")
        body = bytes((2, len(name), 0, 0)) + name
        body += b"".join(len(part).to_bytes(4, "big") + part for part in contents)
        message = b"\xf7\x01" + len(body).to_bytes(4, "big") + body
        self.assertEqual(AppSections.parse(message), AppSections(*contents))
        first = StockObject.parse(message)
        second = StockObject.parse(message[:9] + b"\x48" + message[10:])
        self.assertNotEqual(first.sha256, second.sha256)
        self.assertTrue(first.equivalent(second))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.axb"
            self.assertEqual(write_backup(path, b"identity", [first]).app_workspaces, 1)
            self.assertEqual(read_backup(path)[1], [first])
        corrupted = bytearray(message)
        offset = 10 + len(name)
        corrupted[offset : offset + 4] = (len(message) + 1).to_bytes(4, "big")
        with self.assertRaisesRegex(ProtocolError, "extent"):
            AppSections.parse(bytes(corrupted))

    def test_malformed_program_cannot_be_published_as_backup(self) -> None:
        message = bytearray(program_message("BAD", "X"))
        message.pop()
        message[2:6] = (len(message) - 6).to_bytes(4, "big")
        obj = StockObject.parse(bytes(message))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.axb"
            with self.assertRaisesRegex(ProtocolError, "UTF-16"):
                write_backup(path, b"identity", [obj])
            self.assertFalse(path.exists())

    def test_windows_ffi_layout_and_device_filter(self) -> None:
        self.assertEqual(ctypes.sizeof(Guid), 16)
        self.assertEqual(ctypes.sizeof(Attributes), 12)
        self.assertEqual(ctypes.sizeof(Capabilities), 64)
        self.assertEqual(
            ctypes.sizeof(Overlapped), 32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 20
        )
        validate_device(Device("path", 0x03F0, 0xD507, 1, 0xFF00, 1, 64, 64))
        with self.assertRaises(OSError):
            validate_device(Device("path", 0x03F0, 0xD507, 1, 0xFF00, 1, 65, 64))


if __name__ == "__main__":
    unittest.main()
