"""Canonical v3 platform removal keeps original Catalog ordering and preferences."""

import json
import struct
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from migration.archive import read_archive, write_archive
from migration.check import compile_command
from migration.plan import make_plan
from migration.receipt import verify_transformed_inventory
from migration.snapshot import FileRecord
from migration.typed import (
    PLATFORM_APP_ID,
    PLATFORM_APP_NAME,
    SETTINGS_BYTES,
    is_platform_entry,
    migrate_file,
    migrate_settings,
    read_records,
    write_records,
)
from migration.values import EXTENDED_COMMANDS
from tests.test_migration import command, integer, profile, settings


def platform_app() -> bytes:
    return struct.pack(
        "<15I",
        15,
        1,
        3,
        2,
        9,
        1,
        32,
        0x41435841,
        1,
        32,
        PLATFORM_APP_ID,
        0x00030000,
        1,
        1,
        0,
    )


def ordered_settings(names: tuple[str, ...]) -> bytes:
    original = settings(names, (command("ASPEX", integer(7)), integer(123)))
    header = bytearray(original[:SETTINGS_BYTES])
    # The complete header is deliberately non-default. Only known parser fields
    # are restored, so accidental treatment of a preference as an ordinal fails.
    for index in range(4, SETTINGS_BYTES):
        header[index] = (index * 37 + 11) & 255
    struct.pack_into("<I", header, 0x1BC, len(names))
    struct.pack_into("<I", header, 0x1C0, 2)
    struct.pack_into("<I", header, 0x1C4, 0x5A731201)
    struct.pack_into("<I", header, 0x1C8, 2)
    records = read_records(original, SETTINGS_BYTES)
    records[len(names) + 2] = b"\xff" * 4 + bytes(16)
    records[len(names) + 9] = command("ASPEXRT", integer(42))
    return bytes(header) + write_records(records)


def original_stock_app() -> bytes:
    # Class 11 has a 32-byte fixed body and no string/array records.
    return struct.pack("<6I", 11, 12, 0, 0, 4, 0) + write_records([bytes(32)])


class MigrationPlatformTests(unittest.TestCase):
    def test_identity_requires_exact_file_name_and_fixed_marker_words(self) -> None:
        original = platform_app()
        self.assertTrue(is_platform_entry(PLATFORM_APP_NAME, original))
        for index in (2, 3, 4, 5):
            changed = bytearray(original)
            struct.pack_into("<I", changed, index * 4, 0xFFFFFFFF - index)
            self.assertTrue(is_platform_entry(PLATFORM_APP_NAME, bytes(changed)))
        for name in ("aspex.hpapp", "ASPEX.hpapp", "UserAspex.hpapp", "Aspex.hpappnote"):
            self.assertFalse(is_platform_entry(name, original))
        for index in (0, 1, *range(6, 15)):
            changed = bytearray(original)
            changed[index * 4] ^= 1
            self.assertFalse(is_platform_entry(PLATFORM_APP_NAME, bytes(changed)))
        for truncated in (original[:-1], original + b"\0", original + bytes(8), b""):
            self.assertFalse(is_platform_entry(PLATFORM_APP_NAME, truncated))

    def test_removal_changes_only_count_name_and_selected_command_bindings(self) -> None:
        for names in (
            ("Aspex", "Function", "Stats"),
            ("Function", "Aspex", "Stats"),
            ("Function", "Stats", "Aspex"),
        ):
            with self.subTest(names=names):
                original = ordered_settings(names)
                ordinary = migrate_settings(original, profile().configuration_tag)
                removed = migrate_settings(
                    original, profile().configuration_tag, remove_platform=True
                )
                expected_header = bytearray(ordinary.data[:SETTINGS_BYTES])
                struct.pack_into("<I", expected_header, 0x1BC, len(names) - 1)
                records = read_records(ordinary.data, SETTINGS_BYTES)
                del records[names.index("Aspex")]
                self.assertEqual(removed.data, bytes(expected_header) + write_records(records))
                self.assertEqual(removed.workspace_names, tuple(n for n in names if n != "Aspex"))
                # Reference positions continue to describe the archived source.
                self.assertEqual(removed.references, ordinary.references)
                self.assertEqual(removed.data[0x1C0:0x1C8], original[0x1C0:0x1C8])
                # Cold restore uses the first retained raw-array name.
                self.assertEqual(
                    read_records(removed.data, SETTINGS_BYTES)[0],
                    removed.workspace_names[0].encode("utf-16le") + b"\0\0",
                )

    def test_missing_name_is_unchanged_but_duplicate_empty_and_last_name_refuse(self) -> None:
        original = ordered_settings(("Function", "Stats"))
        self.assertEqual(
            migrate_settings(original, b"\x3c\0\0\0", remove_platform=True),
            migrate_settings(original, b"\x3c\0\0\0"),
        )
        for names in (
            ("Aspex",),
            ("Aspex", "Aspex", "Function"),
            ("Function", "Function", "Aspex"),
            ("", "Aspex", "Function"),
            ("ASPEX", "Function"),
            ("aspex", "Function"),
            ("A\u017fpex", "Function"),
        ):
            with self.subTest(names=names), self.assertRaises(ValueError):
                migrate_settings(ordered_settings(names), b"\x3c\0\0\0", remove_platform=True)

    def test_explicit_plan_archives_original_entry_and_preserves_user_companions(self) -> None:
        note = b"user note stays byte-identical"
        program = write_records(
            [bytes(12), command("ASPEX", integer(1)), "RETURN ASPEX(1);\0".encode("utf-16le")]
        )
        files = (
            FileRecord("calc.settings", ordered_settings(("Aspex", "Function"))),
            FileRecord(PLATFORM_APP_NAME, platform_app()),
            FileRecord("Function.hpapp", original_stock_app()),
            FileRecord("Aspex.hpappnote", note),
            FileRecord("Aspex.hpappprgm", program),
        )
        plan = make_plan(files, profile(), remove_platform=True)
        self.assertTrue(plan.transformable, plan.blockers)
        self.assertTrue(plan.remove_platform)
        self.assertEqual(plan.files[1].classification, "platform-entry-removal")
        self.assertEqual(plan.files[1].replacement, files[1].data)
        self.assertEqual(plan.files[3].replacement, note)
        self.assertEqual(read_records(plan.files[4].replacement)[-1], read_records(program)[-1])
        retained = tuple(
            FileRecord(item.original.name, item.replacement, item.original.attributes)
            for item in plan.files
        )
        with self.assertRaises(ValueError):
            verify_transformed_inventory(plan, retained)
        selected = (files[1].name_utf16,)
        after = tuple(item for item in retained if item.name != PLATFORM_APP_NAME)
        changed = verify_transformed_inventory(plan, after, selected)
        self.assertEqual(len(changed), 2)  # Settings and the companion Program only.
        for invalid in ((), (files[1].name_utf16, files[3].name_utf16)):
            with self.subTest(selected=invalid), self.assertRaises(ValueError):
                verify_transformed_inventory(plan, after, invalid)
        with self.assertRaises(ValueError):
            verify_transformed_inventory(make_plan(files, profile()), after, selected)
        with self.assertRaises(ValueError):
            verify_transformed_inventory(plan, (files[0], *after[1:]), selected)
        with self.assertRaises(ValueError):
            verify_transformed_inventory(plan, after[:-1], selected)
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "platform.axm"
            write_archive(archive, plan, {"model_only": True})
            restored, _ = read_archive(archive)
            self.assertEqual(restored, plan)
            self.assertEqual(tuple(item.original for item in restored.files), files)
            with zipfile.ZipFile(archive) as stored:
                self.assertIs(json.loads(stored.read("manifest.json"))["remove_platform"], True)

    def test_removal_needs_proven_canonical_source_and_cannot_run_in_upgrade_mode(self) -> None:
        settings_file = FileRecord("calc.settings", settings(("Function",)))
        function = FileRecord("Function.hpapp", original_stock_app())
        for entry in (
            (),
            (FileRecord("aspex.hpapp", platform_app()),),
            (FileRecord(PLATFORM_APP_NAME, platform_app() + bytes(4)),),
            (FileRecord(PLATFORM_APP_NAME, original_stock_app()),),
        ):
            with self.subTest(entry=entry):
                plan = make_plan((settings_file, function, *entry), profile(), remove_platform=True)
                self.assertFalse(plan.transformable)
        with self.assertRaisesRegex(ValueError, "legacy"):
            make_plan((settings_file, function), profile(), "legacy", remove_platform=True)
        with self.assertRaisesRegex(ValueError, "canonical"):
            migrate_file(
                PLATFORM_APP_NAME,
                original_stock_app(),
                profile().function_template,
                profile().configuration_tag,
                remove_platform=True,
            )

    def test_archive_removal_flag_cannot_be_changed_or_coerced(self) -> None:
        files = (
            FileRecord("calc.settings", settings(("Aspex", "Function"))),
            FileRecord(PLATFORM_APP_NAME, platform_app()),
            FileRecord("Function.hpapp", original_stock_app()),
        )
        plan = make_plan(files, profile(), remove_platform=True)
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source.axm"
            write_archive(source, plan, {})
            with zipfile.ZipFile(source) as archive:
                contents = {name: archive.read(name) for name in archive.namelist()}
            for index, flag in enumerate(("true", 1, False)):
                manifest = json.loads(contents["manifest.json"])
                manifest["remove_platform"] = flag
                altered = Path(temporary) / f"altered-{index}.axm"
                with zipfile.ZipFile(altered, "w") as archive:
                    for name, content in contents.items():
                        archive.writestr(
                            name, json.dumps(manifest) if name == "manifest.json" else content
                        )
                with self.subTest(flag=flag), self.assertRaises((TypeError, ValueError)):
                    read_archive(altered)

    def test_default_archive_manifest_and_settings_remain_backward_compatible(self) -> None:
        plan = make_plan((FileRecord("calc.settings", settings()),), profile())
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "default.axm"
            write_archive(archive, plan, {})
            restored, _ = read_archive(archive)
            self.assertEqual(restored, plan)
            with zipfile.ZipFile(archive) as stored:
                self.assertNotIn("remove_platform", json.loads(stored.read("manifest.json")))


class MigrationPlatformCTests(unittest.TestCase):
    temporary: tempfile.TemporaryDirectory[str]
    driver: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory()
        cls.driver = Path(cls.temporary.name) / "migration-platform-test"
        subprocess.run(compile_command(cls.driver), check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def run_c(
        self, data: bytes, *, kind: int = 3, fail_at: int = 0, mask: int = 15
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            [str(self.driver), str(kind), str(fail_at), str(mask), "1"],
            input=data,
            capture_output=True,
            check=False,
        )

    def test_body_identity_matches_python_and_preserves_numeric_preferences(self) -> None:
        original = platform_app()
        candidates = [original, original[:-1], original + bytes(4), b""]
        for index in range(15):
            changed = bytearray(original)
            changed[index * 4] ^= 1
            candidates.append(bytes(changed))
        for data in candidates:
            with self.subTest(data=data.hex()):
                result = self.run_c(data, kind=5)
                self.assertEqual(result.returncode == 0, is_platform_entry(PLATFORM_APP_NAME, data))
                self.assertEqual(result.stdout, b"")

    def test_settings_match_python_under_both_command_masks_and_allocation_faults(self) -> None:
        for names in (
            ("Aspex", "Function", "Stats"),
            ("Function", "Aspex", "Stats"),
            ("Function", "Stats", "Aspex"),
            ("Function", "Stats"),
        ):
            for mask in (7, 15):
                with self.subTest(names=names, mask=mask):
                    original = ordered_settings(names)
                    commands = EXTENDED_COMMANDS if mask == 15 else EXTENDED_COMMANDS - {"ASPEXRT"}
                    expected = migrate_settings(
                        original, b"\x3c\0\0\0", commands, remove_platform=True
                    ).data
                    result = self.run_c(original, mask=mask)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, expected)
                    for fail_at in range(1, 100):
                        result = self.run_c(original, mask=mask, fail_at=fail_at)
                        if result.returncode == 0:
                            self.assertEqual(result.stdout, expected)
                            break
                        self.assertEqual(result.returncode, 4, result.stderr)
                        self.assertEqual(result.stdout, b"")
                    else:
                        self.fail("Settings removal allocation sweep did not complete")

    def test_duplicate_empty_sole_and_truncated_settings_never_emit_partial_output(self) -> None:
        for names in (
            ("Aspex",),
            ("Aspex", "Aspex", "Function"),
            ("Function", "Function", "Aspex"),
            ("", "Aspex", "Function"),
            ("ASPEX", "Function"),
            ("aspex", "Function"),
            ("A\u017fpex", "Function"),
        ):
            result = self.run_c(ordered_settings(names))
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertEqual(result.stdout, b"")
        valid = ordered_settings(("Aspex", "Function"))
        for size in range(len(valid)):
            result = self.run_c(valid[:size])
            self.assertEqual(result.returncode, 3, (size, result.stderr))
            self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
