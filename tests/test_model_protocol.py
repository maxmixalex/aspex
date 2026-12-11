"""QMP EOF is a shutdown boundary, never a valid partial operation reply."""

import json
import unittest
from typing import cast
from unittest.mock import MagicMock, call, patch

from tools.model_protocol import QMP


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
