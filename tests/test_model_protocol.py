"""QMP EOF is a shutdown boundary, never a valid partial operation reply."""

import json
import struct
import unittest
from typing import cast
from unittest.mock import MagicMock, call, patch

from tools.model_protocol import QMP, RSP, arm_core_prefix


class QMPShutdown(unittest.TestCase):
    def transport(self, *lines: bytes) -> QMP:
        qmp = object.__new__(QMP)
        qmp.file = MagicMock()
        qmp.file.readline.side_effect = lines
        qmp.events = []
        qmp.shutdown_fragment = None
        return qmp

    def test_truncated_shutdown_is_retained_only_at_quit_eof(self) -> None:
        fragment = b'{"event":"SHUTDOWN","timestamp":{'
        qmp = self.transport(fragment)
        self.assertIsNone(qmp.command("quit"))
        self.assertEqual(qmp.shutdown_fragment, fragment)
        qmp = self.transport(fragment)
        with self.assertRaises(json.JSONDecodeError):
            qmp.command("query-status")

    def test_complete_invalid_reply_and_reported_error_still_fail(self) -> None:
        with self.assertRaises(json.JSONDecodeError):
            self.transport(b'{"event":}\n').command("quit")
        with self.assertRaises(RuntimeError):
            self.transport(b'{"error":{"desc":"failed"}}\n').command("quit")

    def test_shutdown_event_then_reply_and_clean_eof(self) -> None:
        qmp = self.transport(b'{"event":"SHUTDOWN"}\n', b'{"return":{}}\n')
        self.assertEqual(qmp.command("quit"), {})
        self.assertEqual(qmp.events, [{"event": "SHUTDOWN"}])
        self.assertIsNone(qmp.shutdown_fragment)
        self.assertIsNone(self.transport(b"").command("quit"))


class QMPBuffering(unittest.TestCase):
    def test_command_is_flushed_before_waiting_for_reply(self) -> None:
        qmp = QMPShutdown().transport(b'{"return": {"status": "running"}}\n')
        self.assertEqual(qmp.command("query-status"), {"status": "running"})
        cast(MagicMock, qmp.file).assert_has_calls(
            [call.write(b'{"execute": "query-status"}\n'), call.flush(), call.readline()]
        )

    def test_handshake_uses_buffered_socket_and_flushes_capabilities(self) -> None:
        sock = MagicMock()
        sock.makefile.return_value.readline.side_effect = [b'{"QMP": {}}\n', b'{"return": {}}\n']
        with patch("tools.model_protocol.socket.socket", return_value=sock):
            qmp = QMP(1234, MagicMock())
        sock.makefile.assert_called_once_with("rwb", buffering=8192)
        self.assertEqual(qmp.greeting, {"QMP": {}})
        sock.makefile.return_value.assert_has_calls(
            [call.write(b'{"execute": "qmp_capabilities"}\n'), call.flush(), call.readline()]
        )


class ARMRegisterSnapshot(unittest.TestCase):
    def test_xml_must_bind_all_sixteen_general_registers(self) -> None:
        entries = [f'<reg name="r{i}" bitsize="32"/>' for i in range(13)]
        entries += [f'<reg name="{name}" bitsize="32"/>' for name in ("sp", "lr", "pc")]
        xml = (
            "l<feature>"
            + "".join(entries)
            + '<reg name="cpsr" bitsize="32" regnum="25"/></feature>'
        )
        self.assertTrue(arm_core_prefix(xml))
        for changed in (
            xml[1:],
            xml.replace('name="r3"', 'name="other"'),
            xml.replace('bitsize="32"', 'bitsize="64"', 1),
            xml.replace(entries[2], ""),
            "l<broken",
        ):
            with self.subTest(xml=changed):
                self.assertFalse(arm_core_prefix(changed))

    def test_snapshot_batches_general_registers_and_reads_cpsr_explicitly(self) -> None:
        rsp = object.__new__(RSP)
        rsp._bulk_core = True
        values = tuple(0x10203000 + i * 4 for i in range(16))
        prefix = struct.pack("<16I", *values).hex()
        with patch.object(rsp, "command", side_effect=[prefix + "xx" * 128, "d3000000"]) as command:
            snapshot = rsp.core_registers()
        self.assertEqual(
            snapshot, {**{f"r{i}": value for i, value in enumerate(values)}, "cpsr": 0xD3}
        )
        self.assertEqual(command.call_args_list, [call("g"), call("p19")])

    def test_unavailable_bulk_reply_keeps_the_original_scalar_contract(self) -> None:
        rsp = object.__new__(RSP)
        rsp._bulk_core = True
        values = [struct.pack("<I", i + 1).hex() for i in range(17)]
        with patch.object(rsp, "command", side_effect=["E01", *values, *values]) as command:
            first = rsp.registers()
            second = rsp.registers()
        self.assertEqual(first, second)
        self.assertEqual(first["r15"], "0x10")
        self.assertEqual(first["cpsr"], "0x11")
        self.assertEqual(command.call_args_list.count(call("g")), 1)
        self.assertFalse(rsp._bulk_core)
