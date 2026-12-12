"""Exercise real publication failure and host-space admission boundaries."""

from __future__ import annotations

import errno
import json
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest.mock import patch

from tools.model_checkpoint import NAND_BYTES
from tools.run_resources import MIB, HostSpaceError, admit_run, atomic_json, check_reserve

Usage = namedtuple("Usage", "total used free")


class HostRunResources(unittest.TestCase):
    def test_refusal_keeps_a_report_without_creating_a_working_medium(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with (
                patch("tools.run_resources.shutil.disk_usage", return_value=Usage(100, 99, 1)),
                self.assertRaises(HostSpaceError),
            ):
                admit_run(root)
            report = json.loads((root / "host-budget.json").read_text())
            self.assertFalse(report["admitted"])
            self.assertFalse(report["guest_acceptance"])
            self.assertEqual(list(root.iterdir()), [root / "host-budget.json"])

    def test_boundary_counts_checkpoint_expansion_and_existing_seed_only_once(self) -> None:
        required = 2 * NAND_BYTES + MIB + 42 + 23
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch(
                "tools.run_resources.shutil.disk_usage", return_value=Usage(required, 0, required)
            ):
                report = admit_run(root, evidence_bytes=42, reserve_bytes=23)
            self.assertTrue(report["admitted"])
            self.assertFalse(report["space_reserved"])
            self.assertEqual(report["required_free_bytes"], required)

    def test_failed_replacement_preserves_previous_completed_report(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "report.json"
            atomic_json(path, {"completed_commands": 9, "result": "原厂保存"})
            previous = path.read_bytes()
            with (
                patch("pathlib.Path.replace", side_effect=OSError(errno.ENOSPC, "full")),
                self.assertRaises(OSError),
            ):
                atomic_json(path, {"completed_commands": 10})
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(list(root.iterdir()), [path])

    def test_failed_flush_preserves_previous_report(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "report.json"
            atomic_json(path, {"completed_commands": 9})
            previous = path.read_bytes()
            with (
                patch("tools.run_resources.os.fsync", side_effect=OSError(errno.ENOSPC, "full")),
                self.assertRaises(OSError),
            ):
                atomic_json(path, {"completed_commands": 10})
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(list(root.iterdir()), [path])

    def test_runtime_pressure_is_a_host_error_and_negative_budgets_fail(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch("tools.run_resources.shutil.disk_usage", return_value=Usage(100, 91, 9)):
                self.assertEqual(check_reserve(root, 9), 9)
                with self.assertRaisesRegex(HostSpaceError, "not a guest product failure"):
                    check_reserve(root, 10)
            with self.assertRaises(ValueError):
                admit_run(root, working_media=-1)
            with self.assertRaises(ValueError):
                check_reserve(root, -1)


if __name__ == "__main__":
    unittest.main()
