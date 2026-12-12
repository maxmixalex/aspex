"""Read-only captured-journal inspection, including races and explicit absence."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from migration.journal_inspect import inspect_pair, read_slot
from migration.removal_protocol import encode
from tests.test_removal_protocol import fixtures


class CapturedJournalInspection(unittest.TestCase):
    def test_chain_single_and_corrupt_slots_never_authorize_apply(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            a, b = root / "slot0", root / "slot1"
            records = fixtures()
            a.write_bytes(encode(records[0]))
            b.write_bytes(encode(records[1]))
            before = a.read_bytes(), b.read_bytes()
            result = inspect_pair(a, b)
            self.assertEqual(result["structural_state"], "CHAIN")
            self.assertEqual(result["selected_slot"], 1)
            self.assertFalse(result["apply_authorized"])
            self.assertFalse(result["durability_barrier_verified"])
            self.assertEqual((a.read_bytes(), b.read_bytes()), before)
            self.assertEqual(inspect_pair(a, None)["structural_state"], "SINGLE")
            self.assertEqual(inspect_pair(None, None)["structural_state"], "EMPTY")
            b.write_bytes(before[1][:508] + b"bad!")
            self.assertEqual(inspect_pair(a, b)["structural_state"], "CORRUPT")
            b.unlink()
            with self.assertRaises(FileNotFoundError):
                inspect_pair(a, b)
            b.write_bytes(bytes(513))
            with self.assertRaisesRegex(ValueError, "512"):
                inspect_pair(a, b)

    def test_reopened_file_identity_change_is_not_a_stable_pair(self) -> None:
        wire = encode(fixtures()[0])
        with patch(
            "migration.journal_inspect.read_slot",
            side_effect=[(wire, (1, 2, 512, 4, 5)), (wire, (1, 3, 512, 4, 5))],
        ):
            with self.assertRaisesRegex(ValueError, "independent reopened"):
                inspect_pair(Path("captured-slot"), None)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "directory"
            path.mkdir()
            with self.assertRaisesRegex(ValueError, "regular file"):
                read_slot(path)

    def test_cli_requires_explicit_absence_and_runs_without_site_packages(self) -> None:
        command = [sys.executable, "-S", "-m", "migration.journal_inspect"]
        absent = subprocess.run(
            [*command, "--slot0-absent", "--slot1-absent"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(absent.returncode, 0, absent.stdout + absent.stderr)
        result = json.loads(absent.stdout)
        self.assertEqual(result["structural_state"], "EMPTY")
        self.assertFalse(result["apply_authorized"])
        missing_choice = subprocess.run(command, capture_output=True, check=False)
        self.assertNotEqual(missing_choice.returncode, 0)
        missing_file = subprocess.run(
            [*command, "--slot0", "/path/that/does/not/exist", "--slot1-absent"],
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(missing_file.returncode, 0)


if __name__ == "__main__":
    unittest.main()
