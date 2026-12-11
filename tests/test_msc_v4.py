"""Complete directory archive copy/readback; synthetic, no device authority."""

from __future__ import annotations

import hashlib
import io
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from migration.msc_archive import copy_backup, verify_backup
from migration.msc_format import decode_begin, decode_complete, scan_native
from migration.msc_tree_stream import TreeStream
from migration.msc_v2_records import decode_identity, u32
from tests.test_msc_v2 import begin_v2, finish, frame, identity, open_record, seal_record
from tests.test_msc_v3 import binding_record


def begin_v4(revision: int = 17818) -> bytes:
    data = bytearray(begin_v2())
    data[:8] = b"AXMSCAP4"
    for at, value in ((8, 4), (28, revision), (100, 0x30004)):
        struct.pack_into("<I", data, at, value)
    struct.pack_into("<I", data, 252, zlib.crc32(data[:252]))
    return bytes(data)


def dot(index: int, first: int) -> bytes:
    raw = bytearray(32)
    raw[:11] = (b".." if index else b".").ljust(11, b" ")
    raw[11] = 0x10
    struct.pack_into("<H", raw, 26, first)
    return bytes(raw)


def record(raw: bytes, index: int, sector: int) -> bytes:
    return struct.pack("<3I", index, sector, index * 32) + raw


def make_identity(
    ordinal: int,
    slot: int,
    name: bytes,
    size: int,
    sector: int,
    previous: bytes | None,
    *,
    directory: bool = False,
    cluster: int = 0,
) -> bytes:
    raw = bytearray(identity(ordinal, slot, name, size))
    struct.pack_into("<2I", raw, 64, sector, slot * 32)
    raw[32] = raw[123] = 0x10 if directory else 0x20
    struct.pack_into("<H", raw, 138, cluster)
    struct.pack_into("<2I", raw, 104, sector, slot * 32)
    if previous is not None:
        raw[160:192] = previous
        struct.pack_into("<2I", raw, 152, sector, (slot - 1) * 32)
    return bytes(raw)


def scope(
    scope_id: int,
    descriptor: int,
    first: int,
    sector: int,
    revision: int,
    parent: bytes | None = None,
    member: bytes | None = None,
) -> bytes:
    raw = bytearray(320)
    above = u32(parent, 32) if parent is not None else 0
    depth = u32(parent, 24) + 1 if parent is not None else 0
    raw[:8] = b"AXTREE04"
    struct.pack_into(
        "<8I",
        raw,
        8,
        320,
        revision,
        scope_id,
        u32(parent, 16) if parent is not None else 0xFFFFFFFF,
        depth,
        descriptor,
        first,
        above,
    )
    if member is not None and parent is not None:
        raw[40:72] = hashlib.sha256(member).digest()
        raw[72:104] = hashlib.sha256(parent).digest()
    struct.pack_into("<6I", raw, 104, 4, revision, 0xA3C4, 0xA3C4, first, above)
    raw[128] = raw[268] = 1
    struct.pack_into("<I", raw, 132, first)
    struct.pack_into("<I", raw, 272, first)
    if first:
        for index, cluster in ((0, first), (1, above)):
            at = 172 + index * 48
            struct.pack_into("<4I", raw, at, index, 1, sector, index * 32)
            raw[at + 16 : at + 48] = dot(index, cluster)
    raw[312:316] = b"*.*\0"
    return bytes(raw)


def end(scope_raw: bytes, raw_slots: list[bytes], members: int, last_slot: int) -> bytes:
    revision, first, above = u32(scope_raw, 12), u32(scope_raw, 32), u32(scope_raw, 36)
    digest = hashlib.sha256(
        b"AXDIRS01"
        + struct.pack("<3I", revision, first, above)
        + b"".join(raw_slots)
        + struct.pack("<I", len(raw_slots) - 1)
    ).digest()
    return (
        b"AXTEND04"
        + struct.pack("<6I", 144, u32(scope_raw, 16), members, last_slot, 0xF030501F, 0)
        + hashlib.sha256(scope_raw).digest()
        + digest
        + digest
        + struct.pack("<4I", len(raw_slots), 7, 0, 0)
    )


def tree_frame(
    kind: int,
    index: int,
    data: bytes = b"",
    *,
    total: int | None = None,
    offset: int = 0,
    attributes: int = 0,
) -> bytes:
    raw = bytearray(frame(kind, index, data, total=total, offset=offset, attributes=attributes))
    struct.pack_into("<I", raw, 0, 0x34434D41)
    return bytes(raw)


def fixture(
    revision: int = 17818,
    payload: bytes = b"desktop",
    file_name: bytes = b"DESKTOP.INI",
    *,
    backing_bytes: int = 69632,
) -> list[bytes]:
    active = make_identity(0, 0, b"ASPEXUSB.DAT", backing_bytes, 100, None)
    directory = make_identity(1, 1, b"SUBDIR", 0, 100, active[112:144], directory=True, cluster=111)
    file = make_identity(2, 2, file_name, len(payload), 200, dot(1, 0), cluster=112)
    empty = make_identity(3, 3, b"EMPTY", 0, 200, file[112:144], directory=True, cluster=222)
    root = scope(0, 2, 0, 100, revision)
    child = scope(2, 3, 111, 200, revision, root, directory)
    grandchild = scope(4, 4, 222, 300, revision, child, empty)
    root_slots = [
        record(raw, index, 100)
        for index, raw in enumerate((active[112:144], directory[112:144], bytes(32)))
    ]
    child_slots = [
        record(raw, index, 200)
        for index, raw in enumerate(
            (dot(0, 111), dot(1, 0), file[112:144], empty[112:144], bytes(32))
        )
    ]
    grandchild_slots = [
        record(raw, index, 300) for index, raw in enumerate((dot(0, 222), dot(1, 111), bytes(32)))
    ]
    opened = open_record(file)
    bound = bytearray(binding_record(file, opened, 3))
    bound[:8] = b"AXHNDL02"
    struct.pack_into("<2I", bound, 12, 2, revision)
    previous = decode_identity(file).slots[1]
    bound[113] = previous.token_high >> 12
    struct.pack_into("<I", bound, 140, previous.token_low)
    struct.pack_into("<I", bound, 144, previous.token_high & 4095)
    rows = [
        tree_frame(6, 0, bytes(400), attributes=2),
        tree_frame(7, 0, begin_v4(revision)[64:160], attributes=1),
        tree_frame(14, 0, root, attributes=1),
    ]

    def raw_frames(kind: int, scope_id: int, records: list[bytes]) -> list[bytes]:
        return [tree_frame(kind, scope_id, raw, offset=index) for index, raw in enumerate(records)]

    rows += raw_frames(15, 0, root_slots)
    rows += [
        tree_frame(9, 0, active, total=backing_bytes, attributes=0x20),
        tree_frame(8, 0, total=backing_bytes, attributes=0x20),
        tree_frame(
            11, 0, seal_record(active, b"", excluded=True), total=backing_bytes, attributes=0x20
        ),
        tree_frame(9, 1, directory, total=0, attributes=0x10),
        tree_frame(14, 2, child, attributes=1),
    ]
    rows += raw_frames(15, 2, child_slots)
    rows += [
        tree_frame(9, 2, file, total=len(payload), attributes=0x20),
        tree_frame(10, 2, opened, total=len(payload), attributes=0x20),
        tree_frame(13, 2, bytes(bound), total=len(payload), attributes=0x20),
        tree_frame(1, 2, payload, total=len(payload), attributes=0x20),
        tree_frame(
            11,
            2,
            seal_record(file, payload),
            total=len(payload),
            offset=len(payload),
            attributes=0x20,
        ),
        tree_frame(9, 3, empty, total=0, attributes=0x10),
        tree_frame(14, 4, grandchild, attributes=1),
    ]
    rows += raw_frames(15, 4, grandchild_slots) + raw_frames(16, 4, grandchild_slots)
    rows += [tree_frame(17, 4, end(grandchild, grandchild_slots, 0, 0))]
    rows += raw_frames(16, 2, child_slots)
    rows += [tree_frame(17, 2, end(child, child_slots, 2, 3))]
    rows += raw_frames(16, 0, root_slots)
    rows += [tree_frame(17, 0, end(root, root_slots, 2, 1)), tree_frame(2, 4)]
    return rows


def stream_for(rows: list[bytes], revision: int = 17818) -> tuple[bytes, bytes]:
    stream, footer = finish(rows, 4, begin_v4(revision))
    raw = bytearray(footer)
    raw[:8] = b"AXMSEND4"
    struct.pack_into("<I", raw, 8, 4)
    struct.pack_into("<I", raw, 92, zlib.crc32(raw[:92]))
    return stream, bytes(raw)


class NativeArchiveV4(unittest.TestCase):
    def scan(self, frames: list[bytes], revision: int = 17818) -> dict[str, object]:
        stream, footer = stream_for(frames, revision)
        return scan_native(io.BytesIO(stream), decode_complete(footer))

    def test_complete_nested_tree_copy_and_independent_readback_both_revisions(self) -> None:
        for revision in (17818, 19148):
            with self.subTest(revision=revision), tempfile.TemporaryDirectory() as temporary:
                stream, footer = stream_for(fixture(revision), revision)
                root = Path(temporary)
                mount = root / "mount"
                relative = Path("System/Maintenance") / decode_begin(begin_v4(revision)).directory
                capture = mount / relative
                capture.mkdir(parents=True)
                (capture / "native.axs").write_bytes(stream)
                (capture / "complete.axc").write_bytes(footer)
                output = root / "backup"
                with patch("migration.msc_archive.separate_destination"):
                    saved = copy_backup(mount, relative, output)
                self.assertEqual(saved, verify_backup(output, str(saved["receipt_sha256"])))
                receipt = json.loads((output / "receipt.json").read_bytes())
                native = receipt["native"]
                self.assertEqual(
                    (
                        native["original_entry_count"],
                        native["archived_original_files"],
                        native["archived_original_directories"],
                        native["directory_scopes"],
                    ),
                    (4, 1, 2, 3),
                )
                self.assertTrue(native["raw_directory_end_proven"])
                self.assertEqual(native["handle_bindings"], 1)
                self.assertFalse(native["deletion_authorized"])
                rows = [
                    json.loads(line)
                    for line in (output / "native/manifest.jsonl").read_text().splitlines()
                ]
                self.assertEqual(
                    {row["index"]: row["scope_id"] for row in rows}, {0: 0, 1: 0, 2: 2, 3: 2}
                )
                bound_file = next(row for row in rows if row["kind"] == "file")
                self.assertEqual(bound_file["handle_binding_version"], 2)
                self.assertEqual(
                    bound_file["handle_location_binding"], "same-scope-preceding-raw-slot"
                )
                self.assertEqual(len(bound_file["handle_scope_sha256"]), 64)
                self.assertEqual((output / "native/00000002.dat").read_bytes(), b"desktop")
                self.assertFalse((output / "native/00000001.dat").exists())
                (output / "native/00000002.dat").write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    verify_backup(output, str(saved["receipt_sha256"]))

    def test_empty_file_still_requires_handle_binding_and_seal(self) -> None:
        summary = self.scan(fixture(payload=b""))
        self.assertEqual(summary["handle_bindings"], 1)
        self.assertEqual(summary["archived_original_files"], 1)

    def test_nested_active_container_name_is_a_regular_captured_file(self) -> None:
        summary = self.scan(fixture(file_name=b"ASPEXUSB.DAT"))
        self.assertEqual(summary["archived_original_files"], 1)
        self.assertEqual(summary["handle_bindings"], 1)

    def test_existing_format_three_python_path_keeps_previous_summary(self) -> None:
        from tests.test_msc_v3 import finish as finish_v3
        from tests.test_msc_v3 import fixture as fixture_v3

        stream, footer = finish_v3(fixture_v3())
        summary = scan_native(io.BytesIO(stream), decode_complete(footer))
        self.assertEqual(summary["schema"], "aspex.msc-native-summary.v3")
        self.assertEqual(summary["handle_bindings"], 3)
        self.assertFalse(summary["raw_directory_end_proven"])
        self.assertNotIn("archived_original_directories", summary)

    def test_missing_moved_and_duplicate_tree_frames_are_rejected(self) -> None:
        rows = fixture()
        for kind in (9, 14, 15, 16, 17, 13):
            at = next(i for i, value in enumerate(rows) if u32(value, 4) == kind and i > 2)
            for variant in (rows[:at] + rows[at + 1 :], [*rows[:at], rows[at], *rows[at:]]):
                with self.subTest(kind=kind), self.assertRaises(ValueError):
                    self.scan(variant)
        directory = next(
            i for i, value in enumerate(rows) if u32(value, 4) == 9 and u32(value, 24) == 0x10
        )
        moved = list(rows)
        moved[directory + 1], moved[directory + 2] = moved[directory + 2], moved[directory + 1]
        with self.assertRaises(ValueError):
            self.scan(moved)
        with self.assertRaises(ValueError):
            self.scan(rows[:-2] + rows[-1:])

    def test_header_scope_parent_revision_and_raw_slot_tampering_rejected(self) -> None:
        rows = fixture()
        for kind, offsets in (
            (14, (8, 12, 16, 24, 572, 580, 600, 632)),
            (15, (8, 12, 16, 24, 560, 564, 572)),
            (16, (8, 12, 16, 24, 560, 564, 572)),
            (17, (8, 12, 16, 24, 576, 592, 624, 688)),
        ):
            at = next(
                i for i, value in enumerate(rows) if u32(value, 4) == kind and u32(value, 8) == 2
            )
            for offset in offsets:
                changed = bytearray(rows[at])
                changed[offset] ^= 1
                with self.subTest(kind=kind, offset=offset), self.assertRaises(ValueError):
                    self.scan([*rows[:at], bytes(changed), *rows[at + 1 :]])

    def test_stream_member_boolean_cannot_override_raw_directory_attributes(self) -> None:
        rows = fixture()
        tree = TreeStream(17818)
        tree.begin(next(row[560:] for row in rows if u32(row, 4) == 14))
        for row in rows:
            if u32(row, 4) == 15 and u32(row, 8) == 0:
                tree.raw(row[560:], after=False)
        active = next(row[560:] for row in rows if u32(row, 4) == 9)
        with self.assertRaisesRegex(ValueError, "attributes"):
            tree.member(decode_identity(active), directory=True)
        self.assertEqual(tree.current.members, 0)
        tree.member(decode_identity(active), directory=False)
        directory = next(row[560:] for row in rows if u32(row, 4) == 9 and u32(row, 24) == 0x10)
        with self.assertRaisesRegex(ValueError, "attributes"):
            tree.member(decode_identity(directory, directory=True), directory=False)
        self.assertEqual(tree.current.members, 1)

    def test_child_requires_new_binding_and_old_format_cannot_absorb_it(self) -> None:
        rows = fixture()
        at = next(i for i, row in enumerate(rows) if u32(row, 4) == 13)
        for legacy in (False, True):
            changed = bytearray(rows[at])
            if legacy:
                changed[560:568] = b"AXHNDL01"
                struct.pack_into("<I", changed, 572, 1)
            # The SFN location is not a substitute for the exact previous slot.
            struct.pack_into("<I", changed, 560 + 144, 64)
            with self.subTest(legacy=legacy), self.assertRaises(ValueError):
                self.scan([*rows[:at], bytes(changed), *rows[at + 1 :]])

    def test_root_format_four_file_keeps_version_one_binding(self) -> None:
        active = make_identity(0, 0, b"ASPEXUSB.DAT", 69632, 100, None)
        file = make_identity(1, 1, b"ROOT.DAT", 4, 100, active[112:144], cluster=112)
        root = scope(0, 2, 0, 100, 17818)
        raw = [
            record(value, index, 100)
            for index, value in enumerate((active[112:144], file[112:144], bytes(32)))
        ]
        opened = open_record(file)
        binding = bytearray(binding_record(file, opened, 2))
        struct.pack_into("<I", binding, 16, 17818)
        rows = [
            tree_frame(6, 0, bytes(400), attributes=2),
            tree_frame(7, 0, begin_v4()[64:160], attributes=1),
            tree_frame(14, 0, root, attributes=1),
        ]
        rows += [tree_frame(15, 0, value, offset=index) for index, value in enumerate(raw)]
        rows += [
            tree_frame(9, 0, active, total=69632, attributes=0x20),
            tree_frame(8, 0, total=69632, attributes=0x20),
            tree_frame(
                11, 0, seal_record(active, b"", excluded=True), total=69632, attributes=0x20
            ),
            tree_frame(9, 1, file, total=4, attributes=0x20),
            tree_frame(10, 1, opened, total=4, attributes=0x20),
            tree_frame(13, 1, bytes(binding), total=4, attributes=0x20),
            tree_frame(1, 1, b"root", total=4, attributes=0x20),
            tree_frame(11, 1, seal_record(file, b"root"), total=4, offset=4, attributes=0x20),
        ]
        rows += [tree_frame(16, 0, value, offset=index) for index, value in enumerate(raw)]
        rows += [tree_frame(17, 0, end(root, raw, 2, 1)), tree_frame(2, 2)]

        def scan(values: list[bytes]) -> dict[str, object]:
            stream, footer = finish(values, 2, begin_v4())
            changed = bytearray(footer)
            changed[:8] = b"AXMSEND4"
            struct.pack_into("<I", changed, 8, 4)
            struct.pack_into("<I", changed, 92, zlib.crc32(changed[:92]))
            return scan_native(io.BytesIO(stream), decode_complete(bytes(changed)))

        self.assertEqual(scan(rows)["handle_bindings"], 1)
        at = next(i for i, row in enumerate(rows) if u32(row, 4) == 13)
        changed = bytearray(rows[at])
        changed[560:568] = b"AXHNDL02"
        struct.pack_into("<I", changed, 572, 2)
        with self.assertRaises(ValueError):
            scan([*rows[:at], bytes(changed), *rows[at + 1 :]])

    def test_helper_format_pair_is_exact_and_old_formats_cannot_absorb_tree(self) -> None:
        for helper in (0x30000, 0x30001, 0x30002, 0x30003):
            header = bytearray(begin_v4())
            struct.pack_into("<I", header, 100, helper)
            struct.pack_into("<I", header, 252, zlib.crc32(header[:252]))
            with self.assertRaises(ValueError):
                decode_begin(bytes(header))
        rows = fixture()
        changed = bytearray(rows[2])
        struct.pack_into("<I", changed, 0, 0x33434D41)
        with self.assertRaises(ValueError):
            self.scan([*rows[:2], bytes(changed), *rows[3:]])


if __name__ == "__main__":
    unittest.main()
