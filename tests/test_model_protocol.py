"""QMP EOF is a shutdown boundary, never a valid partial operation reply."""

import json
import unittest
from unittest.mock import MagicMock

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
