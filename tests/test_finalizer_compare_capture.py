"""Synthetic inventory comparisons do not substitute for actual F5 wire replay."""

import unittest
from dataclasses import replace

from finalizer.compare_capture import compare_files
from migration.snapshot import FileRecord
from migration.typed import migrate_settings
from tests.test_migration import command, integer, profile, settings
from tests.test_migration_platform import original_stock_app, platform_app


class CompareCapture(unittest.TestCase):
    def setUp(self) -> None:
        self.before = (
            FileRecord("calc.settings", settings(("Aspex", "Function"))),
            FileRecord("Aspex.hpapp", platform_app()),
            FileRecord("Function.hpapp", original_stock_app()),
            FileRecord("opaque\ud800.bin", b"private content"),
            FileRecord("AXRT0.BIN", b"unselected platform bytes"),
        )
        transformed = migrate_settings(
            self.before[0].data, profile().configuration_tag, remove_platform=True
        ).data
        self.after = (replace(self.before[0], data=transformed), *self.before[2:])

    def test_exact_typed_change_and_every_unselected_file(self) -> None:
        result = compare_files(self.before, self.after, profile())
        self.assertTrue(result["verified"])
        self.assertTrue(result["canonical_entry_absent"])
        self.assertEqual(sum(row["typed_change"] for row in result["retained_files"]), 1)
        self.assertFalse(result["full_uninstall_accepted"])
        self.assertFalse(result["container_cleanup_authorized"])

    def test_canonical_reappearance_and_added_file_fail(self) -> None:
        for extra in (self.before[1], FileRecord("new.bin", b"new")):
            with self.subTest(extra=extra.name):
                result = compare_files(self.before, (*self.after, extra), profile())
                self.assertFalse(result["verified"])
                self.assertIn(extra.name_utf16.hex(), result["unexpected_names_utf16_hex"])

    def test_same_content_other_name_is_not_identity(self) -> None:
        changed = (*self.after[:2], replace(self.after[2], name="other.bin"), self.after[3])
        result = compare_files(self.before, changed, profile())
        self.assertFalse(result["verified"])
        self.assertEqual(result["missing_names_utf16_hex"], [self.after[2].name_utf16.hex()])

    def test_unselected_container_cannot_be_deleted(self) -> None:
        result = compare_files(self.before, self.after[:-1], profile())
        self.assertFalse(result["verified"])
        self.assertEqual(result["missing_names_utf16_hex"], [self.after[-1].name_utf16.hex()])

    def test_changed_content_or_attributes_fail(self) -> None:
        for change in ({"data": b"different"}, {"attributes": 0x21}):
            changed = (*self.after[:2], replace(self.after[2], **change), self.after[3])
            result = compare_files(self.before, changed, profile())
            self.assertFalse(result["verified"])

    def test_normal_save_does_not_allow_arbitrary_settings_changes(self) -> None:
        data = bytearray(self.after[0].data)
        data[8] ^= 1  # A changed preference is not the selected Catalog edit.
        result = compare_files(
            self.before, (replace(self.after[0], data=bytes(data)), *self.after[1:]), profile()
        )
        self.assertFalse(result["verified"])
        self.assertFalse(result["retained_files"][0]["expected_content_matches"])

    def test_extra_typed_conversion_is_not_native_catalog_scope(self) -> None:
        data = settings(("Aspex", "Function"), (command("ASPEX", integer(1)),))
        with self.assertRaisesRegex(ValueError, "another typed conversion"):
            compare_files(
                (replace(self.before[0], data=data), *self.before[1:]), self.after, profile()
            )


if __name__ == "__main__":
    unittest.main()
