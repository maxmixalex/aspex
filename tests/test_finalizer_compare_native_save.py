"""Narrow native SAVE equivalence; no model or filesystem writes are tested."""

import struct
import unittest
from dataclasses import replace

from finalizer import compare_capture
from finalizer.compare_native_save import compare_files, settings_comparison, value_record
from migration.snapshot import FileRecord
from migration.typed import SETTINGS_BYTES, migrate_settings
from tests.test_migration import command, integer, profile, settings
from tests.test_migration_platform import original_stock_app, platform_app


def sequence(*children: bytes, pointer: int = 0x30000, kind: int = 6) -> bytes:
    return (
        bytes((kind, 1, 0, 0))
        + struct.pack("<HH", len(children), 0)
        + b"".join(struct.pack("<I", pointer + 8 * i) for i in range(len(children)))
        + b"".join(reversed(children))
    )


def call(pointer: int = 0x40000) -> bytes:
    value = bytearray(command("SIN", integer(9)))
    struct.pack_into("<I", value, 12, pointer)
    return bytes(value)


class NativeSaveValues(unittest.TestCase):
    def assert_rejected(self, expected: bytes, actual: bytes) -> None:
        value = settings_comparison(
            settings(("Function",), (expected,)), settings(("Function",), (actual,))
        )
        self.assertFalse(value["verified"], value)
        self.assertIsNotNone(value["error"])

    def test_nested_child_pointers_have_explicit_node_and_file_offsets(self) -> None:
        old = sequence(integer(7), call(), sequence(integer(4)))
        new = sequence(
            integer(7), call(0x50000), sequence(integer(4), pointer=0x60000), pointer=0x70000
        )
        result = value_record(old, new, 0x1000)
        self.assertEqual(result["changed_child_pointer_words"], 5)
        self.assertEqual([row["kind"] for row in result["nodes"]], [6, 6, 1, 8, 1, 1])
        self.assertEqual(result["nodes"][0]["changed_child_pointers"][0]["file_offset"], 0x1008)
        full = settings_comparison(settings(("Function",), (old,)), settings(("Function",), (new,)))
        self.assertTrue(full["verified"])
        self.assertEqual(full["changed_child_pointer_words"], 5)

    def test_unknown_type_and_changed_tree_kind_fail(self) -> None:
        old = sequence(integer(1))
        for kind in (255, 10):
            with self.subTest(kind=kind):
                self.assert_rejected(old, bytes((kind,)) + old[1:])

    def test_invalid_lengths_counts_and_trailers_fail(self) -> None:
        old = sequence(integer(1))
        count = bytearray(old)
        struct.pack_into("<H", count, 4, 0xFFFF)
        for changed in (old[:-1], old + bytes(4), bytes(count)):
            with self.subTest(changed=changed.hex()):
                self.assert_rejected(old, changed)

    def test_leaf_order_and_nested_value_changes_fail(self) -> None:
        old = sequence(integer(1), sequence(integer(2)))
        for changed in (
            sequence(integer(1), sequence(integer(3))),
            sequence(sequence(integer(2)), integer(1)),
            sequence(integer(2), sequence(integer(1))),
        ):
            with self.subTest(changed=changed.hex()):
                self.assert_rejected(old, changed)

    def test_callee_and_descriptor_words_remain_exact(self) -> None:
        old = call()
        for offset, word in ((4, 1), (8, 2)):
            with self.subTest(offset=offset):
                changed = bytearray(old)
                struct.pack_into("<I", changed, offset, word)
                self.assert_rejected(old, bytes(changed))
        self.assert_rejected(old, old.replace("SIN".encode("utf-16le"), "COS".encode("utf-16le")))

    def test_child_null_presence_and_header_flags_fail(self) -> None:
        old = sequence(integer(1))
        for offset in (1, 8):
            changed = bytearray(old)
            if offset == 1:
                changed[offset] ^= 4
            else:
                struct.pack_into("<I", changed, offset, 0)
            self.assert_rejected(old, bytes(changed))

    def test_type10_pointer_changes_have_no_exception(self) -> None:
        self.assert_rejected(
            sequence(integer(1), kind=10), sequence(integer(1), pointer=0x50000, kind=10)
        )

    def test_iterative_tree_handles_deep_nesting_without_relaxing_leaves(self) -> None:
        old, new = integer(1), integer(1)
        for _ in range(1500):
            old, new = sequence(old), sequence(new, pointer=0x50000)
        result = value_record(old, new, 0)
        self.assertEqual(result["changed_child_pointer_words"], 1500)
        changed = bytearray(new)
        changed[-5] ^= 1
        self.assert_rejected(old, bytes(changed))

    def test_fixed_header_nonvalue_records_and_record_length_fail(self) -> None:
        old = settings(("Function",), (sequence(integer(1)),))
        for offset in (8, 0x1BC, 0x1C8, SETTINGS_BYTES, SETTINGS_BYTES + 4):
            with self.subTest(offset=offset):
                changed = bytearray(old)
                changed[offset] ^= 1
                self.assertFalse(settings_comparison(old, bytes(changed))["verified"])


class NativeSaveInventory(unittest.TestCase):
    def setUp(self) -> None:
        self.before = (
            FileRecord("calc.settings", settings(("Aspex", "Function"), (sequence(integer(7)),))),
            FileRecord("Aspex.hpapp", platform_app()),
            FileRecord("Function.hpapp", original_stock_app()),
            FileRecord("opaque\ud800.bin", b"unselected content"),
            FileRecord("AXRT0.BIN", b"unselected container"),
        )
        transformed = migrate_settings(
            self.before[0].data, profile().configuration_tag, remove_platform=True
        ).data
        changed = transformed.replace(sequence(integer(7)), sequence(integer(7), pointer=0x60000))
        self.after = (replace(self.before[0], data=changed), *self.before[2:])

    def test_semantic_result_is_separate_from_unchanged_strict_failure(self) -> None:
        strict = compare_capture.compare_files(self.before, self.after, profile())
        self.assertFalse(strict["verified"])
        result = compare_files(self.before, self.after, profile())
        self.assertTrue(result["verified"])
        self.assertFalse(result["byte_exact_comparison_verified"])
        self.assertFalse(result["strict_comparator_policy_changed"])
        self.assertFalse(result["physical_directory_identity_relaxed"])
        self.assertFalse(result["full_uninstall_accepted"])
        self.assertEqual(strict, compare_capture.compare_files(self.before, self.after, profile()))

    def test_unselected_contents_attributes_and_names_remain_exact(self) -> None:
        cases = [
            (replace(self.after[0], attributes=0x21), *self.after[1:]),
            (*self.after[:2], replace(self.after[2], data=b"different"), self.after[3]),
            (*self.after[:2], replace(self.after[2], name="new.bin"), self.after[3]),
            (*self.after[:2], replace(self.after[2], attributes=0x21), self.after[3]),
            self.after[:-1],
            (*self.after, self.before[1]),
        ]
        for changed in cases:
            with self.subTest(files=[item.name for item in changed]):
                self.assertFalse(compare_files(self.before, changed, profile())["verified"])


if __name__ == "__main__":
    unittest.main()
