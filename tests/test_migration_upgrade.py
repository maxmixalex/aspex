"""Selective upgrade preparation keeps native workspace bytes for FAT migration."""

import tempfile
import unittest
from pathlib import Path

from aspex_manager.protocol import AppSections
from migration.archive import read_archive, write_archive
from migration.plan import make_plan
from migration.receipt import verify_transformed_inventory
from migration.snapshot import FileRecord
from migration.typed import write_records
from migration.values import parse_value
from tests.test_app_transfer import native_message
from tests.test_migration import command, integer, profile, settings


class UpgradePreparationTests(unittest.TestCase):
    def test_round_trip_preserves_workspace_and_runtime_binding(self) -> None:
        call = command("ASPEXRT", command("ASPEX", integer(42)))
        files = (
            FileRecord("Tally.hpapp", AppSections.parse(native_message()).body),
            FileRecord("Tally.hpappnote", "note\0".encode("utf-16le")),
            FileRecord("calc.settings", settings(("Tally",), (call,))),
            FileRecord("user.hpprgm", write_records([bytes(12), call, b"u\0\0\0"])),
        )
        plan = make_plan(files, profile(), "legacy")
        self.assertTrue(plan.transformable, plan.blockers)
        self.assertEqual(plan.files[0].replacement, files[0].data)
        self.assertEqual(plan.files[0].classification, "native-app-preserved")
        self.assertEqual(plan.files[1].replacement, files[1].data)
        self.assertEqual([ref["name"] for ref in plan.files[3].references], ["ASPEX"])
        after = tuple(FileRecord(row.original.name, row.replacement) for row in plan.files)
        self.assertEqual(len(verify_transformed_inventory(plan, after)), 2)
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "upgrade.axm"
            write_archive(archive, plan, {"complete": True})
            restored, _ = read_archive(archive)
            self.assertEqual(restored, plan)
            self.assertEqual(restored.mode, "legacy")
        self.assertEqual(parse_value(call).references[0].name, "ASPEXRT")


if __name__ == "__main__":
    unittest.main()
