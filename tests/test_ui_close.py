"""Malformed quit replies must not bypass joining the actual owned process."""

import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

from emulator.ui import Panel


class PanelTeardown(unittest.TestCase):
    def test_malformed_quit_reply_preserves_error_and_still_joins_closes_and_saves(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            seed = Path(temporary) / "seed.bin"
            seed.write_bytes(b"unchanged fixture")
            process = Mock(returncode=-15)
            process.poll.return_value = None
            error = json.JSONDecodeError("bad quit reply", '{"return":', 10)
            qmp = Mock()
            qmp.command.side_effect = error
            panel: Any = Panel.__new__(Panel)
            panel.closed = False
            panel.process = process
            panel.qmp = qmp
            panel.qmp_lock = threading.Lock()
            panel.rsp = Mock()
            panel.errors = Mock()
            panel.nand = Path(temporary) / "missing-nand.bin"
            panel.args = SimpleNamespace(seed=seed)
            panel.report = {"seed_sha256": hashlib.sha256(seed.read_bytes()).hexdigest()}
            panel.save = Mock()
            panel.close()
            process.terminate.assert_called_once()
            process.wait.assert_called_once_with(timeout=5)
            panel.rsp.close.assert_called_once()
            panel.rsp.s.close.assert_called_once()
            qmp.file.close.assert_called_once()
            qmp.socket.close.assert_called_once()
            panel.errors.close.assert_called_once()
            panel.save.assert_called_once()
            self.assertEqual(panel.report["shutdown_errors"], [repr(error)])
            self.assertTrue(panel.report["closed"])
            self.assertTrue(panel.report["seed_unchanged"])
            panel.close()
            process.terminate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
