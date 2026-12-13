"""Saved Catalog assessment never manufactures a removal permit."""

from __future__ import annotations

import hashlib
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aspex_manager.__main__ import main
from aspex_manager.catalog_preparation import assess_saved, prepare_catalog
from aspex_manager.protocol import AppSections
from finalizer.backup_inventory import ArchivedMember, VerifiedBackup
from migration.msc_v2_records import decode_identity
from tests.test_app_transfer import native_message
from tests.test_migration import command, integer, profile, settings
from tests.test_migration_platform import original_stock_app, platform_app
from tests.test_msc_v2 import identity
from tools.json_data import list_value


def saved(root: Path, files: dict[str, bytes], *, child: str | None = None) -> VerifiedBackup:
    """Typed-format fixture; the separate v4 test exercises archive admission."""
    native = root / "native"
    native.mkdir()
    (native / "template.dat").write_bytes(bytes(400))
    members = []
    for index, (name, data) in enumerate(files.items()):
        raw = identity(index, index * 4 + 3, f"FILE{index}.DAT".encode(), len(data), long_name=name)
        if "\uffff" in name:
            captured = bytearray(raw)
            struct.pack_into("<I", captured, 28, 3)
            struct.pack_into("<I", captured, 72, 0)
            raw = bytes(captured)
        leaf = f"{index:08x}.dat"
        (native / leaf).write_bytes(data)
        members.append(
            ArchivedMember(
                {"kind": "file", "payload": leaf, "sha256": hashlib.sha256(data).hexdigest()},
                decode_identity(raw),
                1 if child == name else 0,
            )
        )
    return VerifiedBackup(root, "a" * 64, {}, 17818, tuple(members), {}, {})


class CatalogPreparationTests(unittest.TestCase):
    def setUp(self) -> None:
        # Typed-format fixtures use synthetic Function bytes, never device evidence.
        fixture_profile = patch(
            "migration.plan.TEMPLATE_SHA256", hashlib.sha256(bytes(400)).hexdigest()
        )
        fixture_profile.start()
        self.addCleanup(fixture_profile.stop)

    def test_supported_opaque_suffix_classifies_payload_without_resolving_name(self) -> None:
        name = "用户\uffff.hplist"
        with tempfile.TemporaryDirectory() as temp:
            backup = saved(Path(temp), {"calc.settings": settings(), name: integer(7)})
            with patch("aspex_manager.catalog_preparation.load_backup") as load:
                result = assess_saved(backup, profile(17818))
            load.assert_not_called()
            self.assertTrue(result["saved_typed_dependencies_zero"])
            self.assertEqual(result["blockers"], [])
            opaque = list_value(result["opaque_name_classifications"])
            self.assertEqual(len(opaque), 1)
            self.assertEqual(
                opaque[0],
                {
                    "raw_identity_sha256": backup.members[1].identity.sha256.hex(),
                    "lookup_name_utf16_hex": "FILE1.DAT".encode("utf-16le").hex(),
                    "classification_name_utf16_hex": name.encode("utf-16le").hex(),
                    "suffix": "hplist",
                    "long_name_resolved": False,
                    "rename_authorized": False,
                    "deletion_authorized": False,
                },
            )
            self.assertFalse(result["conversion_authorized"])

    def test_opaque_typed_binding_and_unknown_typed_layout_still_block(self) -> None:
        for name, data in (
            ("用户\uffff.hplist", command("ASPEXRT", integer(7))),
            ("用户\uffff.hpgraph", b"unknown graph"),
            ("用户\uffff.hplist", b"malformed value"),
        ):
            with self.subTest(name=name, data=data), tempfile.TemporaryDirectory() as temp:
                result = assess_saved(
                    saved(Path(temp), {"calc.settings": settings(), name: data}), profile(17818)
                )
                self.assertFalse(result["saved_typed_dependencies_zero"])
                self.assertTrue(result["blockers"])
                if b"A\x00S\x00P\x00E\x00X\x00R\x00T\x00" in data:
                    self.assertIn("ASPEXRT", str(result["native_dependencies"]))

    def test_opaque_app_uses_exact_saved_catalog_code_units_and_actual_class(self) -> None:
        name = "用户\uffff"
        for body, typed_zero in (
            (original_stock_app(), True),
            (AppSections.parse(native_message()).body, False),
        ):
            with self.subTest(typed_zero=typed_zero), tempfile.TemporaryDirectory() as temp:
                result = assess_saved(
                    saved(Path(temp), {"calc.settings": settings((name,)), name + ".hpapp": body}),
                    profile(17818),
                )
                self.assertEqual(result["saved_typed_dependencies_zero"], typed_zero)
                self.assertFalse(result["catalog_only_candidate"])
                self.assertIsNone(result["canonical_platform_entry"])

    def test_opaque_without_an_exact_ascii_suffix_cannot_be_skipped_as_a_resource(self) -> None:
        for name in ("用户\uffff", "用户.hp\ufffflist", "用户\uffff.", "用户\uffff.扩展"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                result = assess_saved(
                    saved(Path(temp), {"calc.settings": settings(), name: b"data"}), profile(17818)
                )
                self.assertFalse(result["saved_typed_dependencies_zero"])
                self.assertIn("unresolved", str(result["blockers"]))

    def test_opaque_typed_payload_reopened_and_profile_revision_checked(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            backup = saved(
                Path(temp), {"calc.settings": settings(), "用户\uffff.hplist": integer(7)}
            )
            with self.assertRaisesRegex(ValueError, "revision"):
                assess_saved(backup, profile(19148))
            (backup.root / "native" / "00000001.dat").write_bytes(integer(8))
            with self.assertRaisesRegex(ValueError, "changed"):
                assess_saved(backup, profile(17818))

    def test_other_native_app_requires_conversion_not_catalog_deletion(self) -> None:
        files = {
            "calc.settings": settings(("Tally",)),
            "Tally.hpapp": AppSections.parse(native_message()).body,
        }
        with tempfile.TemporaryDirectory() as temp:
            result = assess_saved(saved(Path(temp), files), profile(17818))
            self.assertFalse(result["catalog_only_candidate"])
            self.assertFalse(result["saved_typed_dependencies_zero"])
            self.assertIn("native-app-to-function", str(result["required_typed_changes"]))
            self.assertIn("Tally.hpapp", str(result["blockers"]))

    def test_exact_catalog_only_sequence_and_same_name_child_are_distinct(self) -> None:
        files = {
            "calc.settings": settings(("Function", "Aspex")),
            "Function.hpapp": original_stock_app(),
            "Aspex.hpapp": platform_app(),
        }
        with tempfile.TemporaryDirectory() as temp:
            result = assess_saved(saved(Path(temp), files), profile(17818))
            self.assertTrue(result["catalog_only_candidate"])
            self.assertFalse(result["saved_typed_dependencies_zero"])
            for flag in (
                "normal_save_verified",
                "removal_authorized",
                "ordinary_catalog_path_model_verified",
            ):
                self.assertFalse(result[flag])
            self.assertEqual(result["blockers"], [])
            self.assertIn("stage", str(list_value(result["preparation_steps"])[1]))
            self.assertIn("Reopening Apps or Shell", str(result["preparation_steps"]))
        files["calc.settings"] = settings(("Function",))
        with tempfile.TemporaryDirectory() as temp:
            result = assess_saved(saved(Path(temp), files, child="Aspex.hpapp"), profile(17818))
            self.assertTrue(result["saved_typed_dependencies_zero"])
            self.assertIsNone(result["canonical_platform_entry"])
            self.assertEqual(result["preparation_steps"], [])

    def test_compiled_binding_survives_deletion_and_blocks_catalog_only(self) -> None:
        files = {
            "calc.settings": settings(("Function", "Aspex"), (command("ASPEXRT", integer(7)),)),
            "Function.hpapp": original_stock_app(),
            "Aspex.hpapp": platform_app(),
        }
        with tempfile.TemporaryDirectory() as temp:
            result = assess_saved(saved(Path(temp), files), profile(17818))
            self.assertFalse(result["catalog_only_candidate"])
            self.assertFalse(result["saved_typed_dependencies_zero"])
            self.assertIn("ASPEXRT", str(result["native_dependencies"]))
            self.assertIn("Catalog deletion alone", str(result["blockers"]))

    def test_companions_noncanonical_platform_unknown_layout_and_orphan_stop_preparation(
        self,
    ) -> None:
        original = {
            "calc.settings": settings(("Function", "Aspex")),
            "Function.hpapp": original_stock_app(),
            "Aspex.hpapp": platform_app(),
        }
        for changed in (
            {"Aspex.hpappnote": b"user note"},
            {"Aspex.hpapp": original_stock_app()},
            {"unknown.hpgraph": b"unclassified"},
            {"calc.settings": settings(("Function",))},
            {"calc.settings": b"truncated"},
        ):
            with self.subTest(changed=tuple(changed)), tempfile.TemporaryDirectory() as temp:
                result = assess_saved(saved(Path(temp), {**original, **changed}), profile(17818))
                self.assertFalse(result["catalog_only_candidate"])
                self.assertFalse(result["saved_typed_dependencies_zero"])
                self.assertTrue(result["blockers"])

    def test_changed_payload_and_unresolved_root_name_cannot_be_promoted(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            backup = saved(Path(temp), {"calc.settings": settings()})
            path = backup.root / "native" / "00000000.dat"
            path.write_bytes(path.read_bytes() + b"extra")
            with self.assertRaisesRegex(ValueError, "changed"):
                assess_saved(backup, profile(17818))
            raw = identity(0, 3, b"SETTINGS.DAT", 0, long_name="calc.settings", malformed=True)
            member = ArchivedMember({"kind": "file"}, decode_identity(raw), 0)
            result = assess_saved(replace(backup, members=(member,)), profile(17818))
            self.assertFalse(result["saved_typed_dependencies_zero"])
            self.assertIn("unresolved", str(result["blockers"]))

    def test_exact_receipt_and_original_template_are_mandatory(self) -> None:
        for digest in ("", "A" * 64, "0" * 63):
            with patch("aspex_manager.catalog_preparation.load_backup") as load:
                with self.assertRaisesRegex(ValueError, "lowercase"):
                    prepare_catalog(Path("unused"), digest)
                load.assert_not_called()
        with tempfile.TemporaryDirectory() as temp:
            backup = saved(Path(temp), {"calc.settings": settings()})
            with (
                patch("aspex_manager.catalog_preparation.load_backup", return_value=backup),
                patch("migration.plan.TEMPLATE_SHA256", "f" * 64),
            ):
                with self.assertRaisesRegex(ValueError, "original profile"):
                    prepare_catalog(backup.root, backup.receipt_sha256)

    def test_complete_v4_is_verified_and_missing_root_settings_still_blocks(self) -> None:
        from tests.test_backup_inventory import fixture

        with tempfile.TemporaryDirectory() as temp:
            _, backup, receipt_sha256 = fixture(Path(temp))
            # Public protocol fixture uses an intentionally synthetic template.
            with patch("migration.plan.TEMPLATE_SHA256", hashlib.sha256(bytes(400)).hexdigest()):
                result = prepare_catalog(backup, receipt_sha256)
            self.assertFalse(result["saved_typed_dependencies_zero"])
            self.assertIn("calc.settings", str(result["blockers"]))
            self.assertFalse(result["conversion_authorized"])

    def test_cli_calls_local_verifier_without_opening_a_device(self) -> None:
        with (
            patch(
                "aspex_manager.catalog_preparation.prepare_catalog", return_value={"ok": True}
            ) as prepare,
            patch("aspex_manager.__main__.connect") as connect,
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(
                main(["catalog-preparation", "backup", "--receipt-sha256", "a" * 64]), 0
            )
        prepare.assert_called_once_with(Path("backup"), "a" * 64)
        connect.assert_not_called()
        self.assertEqual(json.loads(out.getvalue()), {"ok": True})
