"""Serialized dependency migration and exact recovery, without proprietary fixtures."""

import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from aspex_manager.protocol import AppSections
from firmware.layout import image_layout
from migration.archive import read_archive, write_archive
from migration.plan import StockProfile, make_plan
from migration.receipt import verify_transformed_inventory
from migration.snapshot import FileRecord, decode_snapshot, encode_snapshot
from migration.typed import (
    SETTINGS_BYTES,
    migrate_app,
    migrate_program,
    migrate_settings,
    read_records,
    write_records,
)
from migration.values import ValueFormatError, parse_value, unbind_native_calls
from tests.test_app_transfer import native_message, workspace_tlv


def integer(value: int) -> bytes:
    return bytes((1, 1, 0)) + value.to_bytes(5, "little", signed=True)


def command(name: str, *arguments: bytes) -> bytes:
    return (
        bytes((8, 1, 0, len(arguments)))
        + struct.pack("<II", 0, 1)
        + b"\0" * (4 * len(arguments))
        + name.encode("utf-16le")
        + b"\0\0"
        + b"".join(reversed(arguments))
    )


def settings(names: tuple[str, ...] = (), history: tuple[bytes, ...] = ()) -> bytes:
    header = bytearray(SETTINGS_BYTES)
    header[:4] = b"\x3c\0\0\0"
    struct.pack_into("<I", header, 0x1BC, len(names))
    struct.pack_into("<I", header, 0x1C8, len(history))
    records = [name.encode("utf-16le") + b"\0\0" for name in names]
    records.extend(history)
    records.extend([b""] * 7 + [integer(42), b"\0\0"])
    return bytes(header) + write_records(records)


def profile(revision: int | None = None) -> StockProfile:
    # Synthetic data exercises byte transformations, not original-OS acceptance.
    image = "0" * 64 if revision is None else image_layout(revision).original_sha256
    return StockProfile(image, b"\0" * 400, b"\x3c\0\0\0")


class SerializedValueMigrationTests(unittest.TestCase):
    def test_nested_calls_keep_arguments_but_remove_only_extended_bindings(self) -> None:
        original = command("SIN", command("ASPEX", integer(7), command("ASPEXCTL", integer(4))))
        changed, references = unbind_native_calls(original)
        self.assertEqual([item.name for item in references], ["ASPEX", "ASPEXCTL"])
        tree = parse_value(changed)
        self.assertEqual(tree.references, ())
        self.assertEqual(tree.nodes[0].command, "SIN")
        self.assertEqual(sum(node.kind == 7 for node in tree.nodes), 2)
        self.assertIn(integer(7), changed)
        self.assertIn(integer(4), changed)
        self.assertEqual(unbind_native_calls(changed), (changed, ()))

    def test_command_text_is_not_a_binding(self) -> None:
        text = "ASPEX(7,0,0)".encode("utf-16le")
        value = b"\2\1\0\0" + struct.pack("<H", len(text) // 2) + text + b"\0\0"
        self.assertEqual(unbind_native_calls(value), (value, ()))
        self.assertEqual(unbind_native_calls(command("ASPEX5"))[1], ())

    def test_untrusted_lengths_tags_and_trailers_are_rejected(self) -> None:
        original = command("ASPEX", integer(7), integer(0), integer(0))
        for size in range(len(original)):
            with self.subTest(size=size), self.assertRaises(ValueError):
                unbind_native_calls(original[:size])
        malformed = [
            original + b"\0",
            b"\x0c\0\0\0",
            b"\x04\0\0\0" + bytes(4) + struct.pack("<II", 0xFFFFFFFF, 0xFFFFFFFF),
            command("A" * 32),
            bytes.fromhex("ffffffff") + integer(1),
        ]
        for value in malformed:
            with self.subTest(value=value[:20]), self.assertRaises(ValueFormatError):
                parse_value(value)

    def test_deep_graph_has_no_python_recursion_dependency(self) -> None:
        value = integer(5)
        for _ in range(2000):
            value = command("ASPEX", value)
        changed, found = unbind_native_calls(value)
        self.assertEqual(len(found), 2000)
        self.assertEqual(parse_value(changed).references, ())

    def test_additional_callee_is_not_silently_discarded(self) -> None:
        name = b"A\0\0\0"
        callee = bytes((7, 1, 0, 0, 1, 0, 0, 0)) + name
        value = b"\x08\1\0\0" + struct.pack("<II", 1, 1) + callee + "ASPEX\0".encode("utf-16le")
        with self.assertRaisesRegex(ValueFormatError, "additional callee"):
            unbind_native_calls(value)


class TypedMigrationTests(unittest.TestCase):
    def test_program_source_and_symbol_table_survive(self) -> None:
        symbols = struct.pack("<III", 1, 0x100, 0x200)
        source = "EXPORT TEST() BEGIN RETURN ASPEX(7,0,0); END;\0".encode("utf-16le")
        original = write_records([symbols, command("ASPEX", integer(7)), integer(0), source])
        result = migrate_program(original)
        records = read_records(result.data)
        self.assertEqual(records[0], symbols)
        self.assertEqual(records[-1], source)
        self.assertEqual(result.references[0].reference.name, "ASPEX")
        self.assertEqual(parse_value(records[1]).references, ())
        with self.assertRaisesRegex(ValueError, "function count"):
            migrate_program(write_records([symbols, integer(0), source]))

    def test_native_placeholder_retains_original_numeric_settings(self) -> None:
        original = AppSections.parse(native_message(workspace_tlv(b"count", b"123"))).body
        transformed = migrate_app("Tally", original, profile().function_template)
        self.assertEqual(transformed.native_app_id, 9)
        self.assertEqual(transformed.data[8:24], original[8:24])
        self.assertEqual(struct.unpack_from("<II", transformed.data), (0, 26))
        self.assertEqual(len(read_records(transformed.data, 24)), 12)
        self.assertEqual(migrate_app("Tally", transformed.data, bytes(400)).data, transformed.data)

    def test_history_is_migrated_without_changing_real_values_or_names(self) -> None:
        original = settings(("Tally",), (command("ASPEXRT", integer(7)), integer(123)))
        result = migrate_settings(original, profile().configuration_tag)
        self.assertEqual(result.data[:SETTINGS_BYTES], original[:SETTINGS_BYTES])
        self.assertEqual(result.workspace_names, ("Tally",))
        self.assertEqual(len(result.references), 1)
        self.assertEqual(result.references[0].record, 1)
        self.assertEqual(read_records(result.data, SETTINGS_BYTES)[2], integer(123))

    def test_unknown_view_or_class_prevents_a_false_complete_plan(self) -> None:
        original = settings()
        records = read_records(original, SETTINGS_BYTES)
        records[0] = b"unclassified view"
        with self.assertRaisesRegex(ValueError, "view/editor"):
            migrate_settings(original[:SETTINGS_BYTES] + write_records(records), b"\x3c\0\0\0")
        with self.assertRaisesRegex(ValueError, "class 16"):
            migrate_app("Unknown", struct.pack("<6I", 16, 1, 0, 0, 4, 0), bytes(400))

    def test_original_home_inactive_view_is_preserved_exactly(self) -> None:
        original = settings()
        records = read_records(original, SETTINGS_BYTES)
        records[0] = b"\xff" * 4 + bytes(16)
        captured = original[:SETTINGS_BYTES] + write_records(records)
        self.assertEqual(migrate_settings(captured, b"\x3c\0\0\0").data, captured)
        for invalid in (records[0][:-1], records[0] + b"\0", records[0][:-1] + b"\1"):
            records[0] = invalid
            with self.assertRaisesRegex(ValueError, "view/editor"):
                migrate_settings(original[:SETTINGS_BYTES] + write_records(records), b"\x3c\0\0\0")

    def test_missing_catalog_file_is_not_ignored(self) -> None:
        plan = make_plan((FileRecord("calc.settings", settings(("Missing",))),), profile())
        self.assertFalse(plan.transformable)
        self.assertIn("Missing", plan.blockers[0])


class MigrationArchiveTests(unittest.TestCase):
    def test_removal_inventory_requires_every_planned_byte_and_no_native_binding(self) -> None:
        files = (
            FileRecord("calc.settings", settings(("Tally",), (command("ASPEX", integer(7)),))),
            FileRecord("Tally.hpapp", AppSections.parse(native_message()).body),
            FileRecord("AXRT0.bin", b"retain inactive Runtime bank"),
            FileRecord("private.dat", b"retain application data", 0x22),
        )
        plan = make_plan(files, profile())
        transformed = tuple(
            FileRecord(item.original.name, item.replacement, item.original.attributes)
            for item in plan.files
        )
        changed = verify_transformed_inventory(plan, transformed)
        self.assertEqual(len(changed), 2)
        self.assertEqual(changed[0]["before_sha256"], files[0].sha256)
        for incorrect in (
            files,
            transformed[:-1],
            (*transformed, FileRecord("unexpected.bin", b"")),
            (*transformed[:-1], FileRecord("private.dat", b"changed", 0x22)),
            (*transformed[:-1], FileRecord("private.dat", files[-1].data, 0x20)),
            transformed + transformed[:1],
        ):
            with self.subTest(inventory=incorrect[-1].name), self.assertRaises(ValueError):
                verify_transformed_inventory(plan, incorrect)

    def test_raw_legacy_utf16_names_round_trip_without_normalization(self) -> None:
        files = (
            FileRecord("calc.settings", settings()),
            FileRecord("legacy\ud800name.bin", b"preserve every code unit"),
        )
        self.assertEqual(decode_snapshot(encode_snapshot(files)), files)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "legacy.axm"
            write_archive(path, make_plan(files, profile()), {})
            restored, _ = read_archive(path)
        self.assertEqual(tuple(item.original for item in restored.files), files)
        self.assertEqual(restored.files[-1].original.name_utf16, files[-1].name_utf16)

    def test_archive_preserves_every_file_including_deduplicated_code_and_data(self) -> None:
        files = (
            FileRecord("calc.settings", settings(("Tally",))),
            FileRecord("Tally.hpapp", AppSections.parse(native_message()).body),
            FileRecord("AX00000011.dat", b"executable bank bytes\0\xff"),
            FileRecord("D0000000900.dat", b"shared application data"),
            FileRecord("unrecognized.bin", b"preserve this opaque resource"),
        )
        plan = make_plan(files, profile())
        self.assertTrue(plan.transformable)
        self.assertEqual(sum(item.changed for item in plan.files), 1)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "recovery.axm"
            write_archive(path, plan, {"model_only": True, "status": 0})
            restored, receipt = read_archive(path)
            self.assertEqual(tuple(item.original for item in restored.files), files)
            self.assertEqual(restored, plan)
            self.assertEqual(receipt["status"], 0)
            with self.assertRaises(FileExistsError):
                write_archive(path, plan, {})

    def test_corrupt_before_bytes_and_manifest_are_rejected(self) -> None:
        plan = make_plan((FileRecord("calc.settings", settings()),), profile())
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "original.axm"
            write_archive(source, plan, {})
            with zipfile.ZipFile(source) as archive:
                content = {name: archive.read(name) for name in archive.namelist()}
            manifest = json.loads(content["manifest.json"])
            original = "sha256/" + manifest["files"][0]["before_sha256"]
            content[original] = bytes(len(content[original]))
            changed = Path(temporary) / "changed.axm"
            with zipfile.ZipFile(changed, "w") as archive:
                for name, data in content.items():
                    archive.writestr(name, data)
            with self.assertRaisesRegex(ValueError, "checksum"):
                read_archive(changed)

    def test_snapshot_bounds_duplicate_names_and_paths_are_checked(self) -> None:
        files = (FileRecord("Tally.hpapp", b"data"), FileRecord("x.bin", b""))
        encoded = encode_snapshot(files)
        self.assertEqual(decode_snapshot(encoded), files)
        for count in range(len(encoded)):
            with self.subTest(count=count), self.assertRaises(ValueError):
                decode_snapshot(encoded[:count])
        for malformed in (
            (FileRecord("a", b""), FileRecord("A", b"")),
            (FileRecord("../escape", b""),),
            (FileRecord("directory", b"", 0x10),),
        ):
            with self.assertRaises(ValueError):
                encode_snapshot(malformed)


if __name__ == "__main__":
    unittest.main()
