"""Maintenance cleanup identity is derived from complete bytes, never a prefix."""

import hashlib
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from migration.archive import write_archive
from migration.maintenance import inspect_maintenance_files, intent_record
from migration.plan import make_plan
from migration.snapshot import FileRecord
from migration.uninstall import cleanup_selection, removal_plan
from runtime.tools.axf import checksum
from tests.test_distribution import executable
from tests.test_migration import profile, settings


def helper(*, app_id: int = 0x41584447, code: int = 0xE12FFF1E) -> bytes:
    data = bytearray(executable(version=0x30000, code=code))
    struct.pack_into("<I", data, 28, app_id)
    struct.pack_into("<I", data, 84, checksum(data))
    return bytes(data)


def intent(
    blob: bytes, *, sequence: int = 1, bank: int = 0, phase: int = 1, revision: int = 19148
) -> bytes:
    data = struct.pack(
        "<12I",
        0x31494D41,
        1,
        160,
        sequence,
        phase,
        1,
        revision,
        len(blob),
        0x30000,
        bank,
        0x30000,
        0,
    )
    data += bytes(range(1, 17)) + hashlib.sha256(blob).digest() + bytes(60)
    return data + struct.pack("<I", zlib.crc32(data))


class MaintenanceInventoryTests(unittest.TestCase):
    def test_intents_and_helpers_bind_to_one_known_original_revision(self) -> None:
        bank = helper()
        for revision, other in ((17818, 19148), (19148, 17818)):
            files = (
                FileRecord("AXMI0.dat", intent(bank, revision=revision)),
                FileRecord("AXMI1.dat", intent(bank, sequence=2, revision=revision)),
                FileRecord("AXMH0.axf", bank),
            )
            with self.subTest(revision=revision):
                report = inspect_maintenance_files(files, revision=revision)
                self.assertTrue(all(row["recognized"] for row in report.values()))
                self.assertTrue(report["AXMH0.axf"]["historical_journal_ownership_proven"])
                self.assertEqual(
                    intent_record(files[0].data).get("firmware_revision", 19148), revision
                )
                with self.assertRaises(ValueError):
                    intent_record(files[0].data, revision=other)
                mixed = (
                    files[0],
                    FileRecord("AXMI1.dat", intent(bank, sequence=2, revision=other)),
                    files[2],
                )
                for expected in (None, revision, other):
                    rejected = inspect_maintenance_files(mixed, revision=expected)
                    self.assertFalse(rejected["AXMI0.dat"]["recognized"])
                    self.assertFalse(rejected["AXMI1.dat"]["recognized"])
                    self.assertFalse(rejected["AXMH0.axf"]["historical_journal_ownership_proven"])
                rejected = inspect_maintenance_files(files, revision=other)
                self.assertFalse(rejected["AXMI0.dat"]["recognized"])
                self.assertFalse(rejected["AXMH0.axf"]["historical_journal_ownership_proven"])
        for revision in (0, 17819, 19149, 0xFFFFFFFF):
            with self.subTest(unknown=revision), self.assertRaises(ValueError):
                intent_record(intent(bank, revision=revision))

    def test_maintenance_selection_cannot_infer_an_unknown_archive_target(self) -> None:
        bank = helper()
        files = (FileRecord("calc.settings", settings()), FileRecord("AXMI0.dat", intent(bank)))
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "unknown.axm"
            write_archive(archive, make_plan(files, profile()), {"complete": True})
            with self.assertRaisesRegex(ValueError, "exact original firmware profile"):
                cleanup_selection(archive, ["AXMI0.dat"])

    def test_exact_intent_and_reserved_helper_identity_are_distinguished(self) -> None:
        bank = helper()
        files = (
            FileRecord("AXMI0.dat", intent(bank)),
            FileRecord("AXMI1.dat", intent(bank, sequence=2, phase=2)),
            FileRecord("AXMH0.axf", bank),
            FileRecord("AXMH1.axf", helper(code=0xE1A00000)),
            FileRecord("AXMH2.axf", bank),
            FileRecord("AXMI0.dat.copy", b"user data"),
        )
        observed = inspect_maintenance_files(files)
        self.assertEqual(set(observed), {row.name for row in files[:4]})
        self.assertTrue(all(row["recognized"] for row in observed.values()))
        self.assertTrue(all(not row["selected_for_deletion"] for row in observed.values()))
        self.assertEqual(observed["AXMH0.axf"]["matched_intent"], "AXMI1.dat")
        self.assertTrue(observed["AXMH0.axf"]["historical_journal_ownership_proven"])
        self.assertFalse(observed["AXMH1.axf"]["historical_journal_ownership_proven"])
        self.assertEqual(observed["AXMH1.axf"]["ownership_proof"], "reserved-AXDG-package-only")

    def test_torn_conflicting_or_replaced_records_are_not_cleanup_evidence(self) -> None:
        bank = helper()
        original = intent(bank)
        for offset in (0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 64, 96, 132, 156):
            changed = bytearray(original)
            changed[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                intent_record(bytes(changed))
        for count in range(len(original)):
            with self.subTest(count=count), self.assertRaises(ValueError):
                intent_record(original[:count])
        for data in (original + b"x", bytes(160)):
            with self.assertRaises(ValueError):
                intent_record(data)
        observed = inspect_maintenance_files(
            (
                FileRecord("AXMI0.dat", original),
                FileRecord("AXMI1.dat", intent(bank, phase=2)),
                FileRecord("AXMH0.axf", bank),
            )
        )
        self.assertFalse(observed["AXMI0.dat"]["recognized"])
        self.assertFalse(observed["AXMI1.dat"]["recognized"])
        self.assertFalse(observed["AXMH0.axf"]["historical_journal_ownership_proven"])
        observed = inspect_maintenance_files(
            (
                FileRecord("AXMI0.dat", original),
                FileRecord("AXMH0.axf", helper(code=0xE1A00000)),
                FileRecord("AXMH1.axf", helper(app_id=9)),
            )
        )
        self.assertFalse(observed["AXMH0.axf"]["eligible_for_explicit_cleanup"])
        self.assertFalse(observed["AXMH1.axf"]["recognized"])

    def test_selection_requires_complete_archive_and_marks_unreferenced_bank(self) -> None:
        bank = helper()
        files = (
            FileRecord("calc.settings", settings()),
            FileRecord("AXMI0.dat", intent(bank)),
            FileRecord("AXMI1.dat", b"incomplete"),
            FileRecord("AXMH0.axf", bank),
            FileRecord("AXMH1.axf", helper(code=0xE1A00000)),
        )
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "recovery.axm"
            write_archive(archive, make_plan(files, profile(19148)), {"complete": True})
            result = cleanup_selection(archive, ["AXMI0.dat", "AXMH0.axf", "AXMH1.axf"])
            self.assertEqual(
                result["names_utf16_hex"], [files[i].name_utf16.hex() for i in (1, 3, 4)]
            )
            with self.assertRaisesRegex(ValueError, "identify the exact maintenance"):
                cleanup_selection(archive, ["AXMI1.dat"])
            self.assertIn("maintenance_storage", removal_plan(archive))

    def test_protected_or_duplicate_entries_cannot_be_selected(self) -> None:
        bank = helper()
        observed = inspect_maintenance_files((FileRecord("AXMH0.axf", bank, 0x21),))
        self.assertTrue(observed["AXMH0.axf"]["recognized"])
        self.assertFalse(observed["AXMH0.axf"]["eligible_for_explicit_cleanup"])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            inspect_maintenance_files(
                (FileRecord("AXMH0.axf", bank), FileRecord("AXMH0.axf", bank))
            )


if __name__ == "__main__":
    unittest.main()
