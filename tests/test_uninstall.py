"""User-facing removal plans and observation gates, with synthetic data only."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from migration.archive import write_archive
from migration.plan import make_plan
from migration.snapshot import FileRecord
from migration.uninstall import cleanup_selection, removal_plan, removal_receipt, write_json_new
from tests.test_migration import command, integer, profile, settings
from tools.json_data import list_value, object_value


class UninstallTests(unittest.TestCase):
    def test_cleanup_selection_is_exact_and_rejects_typed_user_objects(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "recovery.axm"
            files = (
                FileRecord("calc.settings", settings()),
                FileRecord("AXRT0.bin", b"code"),
                FileRecord("user.bin", b"keep"),
            )
            write_archive(archive, make_plan(files, profile()), {"complete": True})
            selected = cleanup_selection(archive, ["AXRT0.bin"])
            self.assertEqual(selected["names_utf16_hex"], [files[1].name_utf16.hex()])
            self.assertEqual(
                object_value(list_value(selected["files"])[0])["sha256"], files[1].sha256
            )
            for names in ([], ["AXRT0"], ["calc.settings"], ["AXRT0.bin", "AXRT0.bin"]):
                with self.assertRaises(ValueError):
                    cleanup_selection(archive, names)

    def test_plan_preserves_all_data_and_refuses_unpinned_profile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "recovery.axm"
            files = (
                FileRecord("calc.settings", settings(history=(command("ASPEX", integer(1)),))),
                FileRecord("ASPEXUSB.DAT", b"original primary container"),
                FileRecord("ASPEXALT.DAT", b"selected primary container"),
                FileRecord("U0000002A_private.bin", b"private bytes"),
            )
            write_archive(archive, make_plan(files, profile()), {"complete": True})
            plan = removal_plan(archive)
            self.assertFalse(plan["file_transformations_available"])
            self.assertFalse(plan["device_writes_performed"])
            retained = list_value(plan["retained_files"])
            self.assertIsInstance(retained, list)
            self.assertEqual(
                {object_value(row)["name"] for row in retained},
                {"ASPEXUSB.DAT", "ASPEXALT.DAT", "U0000002A_private.bin"},
            )
            self.assertEqual(len(list_value(plan["typed_transformations"])), 1)
            target = Path(directory) / "plan.json"
            write_json_new(target, plan)
            self.assertEqual(json.loads(target.read_text()), plan)
            with self.assertRaises(FileExistsError):
                write_json_new(target, {"replace": True})
            self.assertEqual(json.loads(target.read_text()), plan)

    def test_observations_are_required_and_never_inferred(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            observed = root / "observed.json"
            paths = {
                "archive": root / "a",
                "before": root / "b",
                "after": root / "c",
                "nand": root / "d",
                "base_image": root / "e",
                "stock_image": root / "f",
                "observations": observed,
            }
            observed.write_text(json.dumps({"schema": "aspex.uninstall-observations.v1"}))
            with self.assertRaises(KeyError):
                removal_receipt(**paths)
            record = {
                "schema": "aspex.uninstall-observations.v1",
                "cache_flush_status": 0,
                "media_flush_status": 0,
                "model_stopped": True,
                "normal_save_after_migration": False,
            }
            observed.write_text(json.dumps(record))
            with patch(
                "migration.uninstall.create_model_receipt", return_value={"verified": True}
            ) as gate:
                self.assertEqual(removal_receipt(**paths), {"verified": True})
                self.assertTrue(gate.call_args.kwargs["model_stopped"])
                self.assertFalse(gate.call_args.kwargs["normal_save_after_migration"])
            record["model_stopped"] = "yes"
            observed.write_text(json.dumps(record))
            with self.assertRaises(TypeError):
                removal_receipt(**paths)


if __name__ == "__main__":
    unittest.main()
