"""Semantic-tree wire attacks and real-directory changes, without device mutation."""

from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import subprocess
import tempfile
import unittest
import zlib
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from migration import msc_tree
from migration.msc_tree import (
    CONTROL,
    DIRECTORY,
    FATFS_SOURCE_SHA256,
    FILE,
    HEADER_BYTES,
    MAX_DEPTH,
    RECORD,
    ROOT_PARENT,
    SLOT,
    ZERO_SHA,
    Context,
    ControlSlot,
    Entry,
    build_tree,
    fatfs_upper,
    load_declaration,
    path_bytes,
    scan_manifest,
    verify_tree,
)
from storage.fetch_fatfs import fetch

ROOT = Path(__file__).resolve().parents[1]
CASE_DIGEST = "d882b158e0ef06d39d74dc438e0b520f986dadae472fcfe63c7be8570948a97e"


def context() -> Context:
    return Context(13, bytes(range(1, 17)), 65536, bytes(range(1, 33)))


def reseal(data: bytes | bytearray) -> bytes:
    """Repair integrity fields, so malformed-structure tests cannot pass on CRC alone."""
    result = bytearray(data)
    result[152:184] = hashlib.sha256(result[HEADER_BYTES:]).digest()
    struct.pack_into("<I", result, 188, zlib.crc32(result[:188]))
    return bytes(result)


def wire(entries: list[Entry], *, ctx: Context | None = None) -> bytes:
    """Independent no-slot fixture encoder, including subtree byte endpoints."""
    ctx = context() if ctx is None else ctx
    offsets = [HEADER_BYTES]
    for entry in entries:
        offsets.append(offsets[-1] + 64 + len(entry.path.encode("utf-16le")))
    body = bytearray()
    for index, entry in enumerate(entries):
        end = index + 1
        if entry.kind == DIRECTORY:
            while end < len(entries) and entries[end].depth > entry.depth:
                end += 1
        encoded = entry.path.encode("utf-16le")
        body += (
            struct.pack(
                "<IIHHHHII32sQ",
                entry.ordinal,
                entry.parent,
                entry.kind,
                entry.depth,
                len(encoded),
                0,
                entry.size,
                entry.children,
                entry.sha256,
                offsets[end],
            )
            + encoded
        )
    header = bytearray(192)
    header[:8] = b"AXMSTRE2"
    struct.pack_into(
        "<12I2Q",
        header,
        8,
        2,
        192,
        64,
        16,
        0,
        ctx.sequence,
        ctx.sectors,
        len(entries),
        sum(e.kind == DIRECTORY for e in entries),
        sum(e.kind == FILE for e in entries),
        sum(e.kind == CONTROL for e in entries),
        0,
        sum(e.size for e in entries),
        offsets[-1],
    )
    header[72:88] = ctx.nonce
    header[88:120] = ctx.native_sha256
    header[120:152] = hashlib.sha256(b"").digest()
    return reseal(header + body)


def tree_fixture(root: Path) -> None:
    (root / "a/empty").mkdir(parents=True)
    (root / "a/file").write_bytes(b"subtree")
    (root / "b").write_bytes(b"")
    (root / ".hidden").write_bytes(b"hidden")
    (root / "\u00ff").write_bytes(b"255")
    (root / "\u0100").write_bytes(b"256")
    (root / "\U00010000").write_bytes(b"surrogate pair")
    (root / "\ue000").write_bytes(b"BMP after surrogate")


class SemanticWireTests(unittest.TestCase):
    def test_empty_root_and_no_authorization(self) -> None:
        entry = Entry(0, ROOT_PARENT, DIRECTORY, 0, "", 0, 0, ZERO_SHA)
        data = wire([entry])
        self.assertEqual(len(data), 256)
        actual: list[Entry] = []
        result = scan_manifest(
            io.BytesIO(data), expected_context=context(), expected_slots=(), visit=actual.append
        )
        self.assertEqual(
            (result.records, result.directories, result.files, result.controls), (1, 1, 0, 0)
        )
        self.assertEqual(actual, [replace(entry, subtree_end=256)])
        self.assertFalse(result.report()["conversion_authorized"])
        self.assertFalse(result.report()["device_identity_authenticated"])
        self.assertEqual(result.report()["semantic_sha256"], hashlib.sha256(data[:192]).hexdigest())
        self.assertEqual(RECORD.size, 64)
        self.assertEqual(SLOT.size, 16)
        self.assertEqual(HEADER_BYTES, 192)
        for length in range(len(data)):
            with self.subTest(truncated=length), self.assertRaises(ValueError):
                scan_manifest(io.BytesIO(data[:length]))
        for extra in (b"\0", b"another tree"):
            with self.assertRaises(ValueError):
                scan_manifest(io.BytesIO(data + extra))
        for magic in (b"AXMSCAP1", b"AXMSEND1", b"AXMSTRE1"):
            changed = bytearray(data)
            changed[:8] = magic
            with self.assertRaises(ValueError):
                scan_manifest(io.BytesIO(reseal(changed)))

    def test_parser_accepts_bounded_partial_reads(self) -> None:
        class Partial(io.BytesIO):
            def read(self, size: int | None = -1) -> bytes:
                if size is None or size < 0 or size > 8192:
                    raise ValueError("Unbounded parser read")
                return super().read(min(size, 7))

        data = wire([Entry(0, ROOT_PARENT, DIRECTORY, 0, "", 0, 0, ZERO_SHA)])
        self.assertEqual(scan_manifest(Partial(data)), scan_manifest(io.BytesIO(data)))

    def test_malicious_header_fields_with_valid_body_hash(self) -> None:
        original = wire([Entry(0, ROOT_PARENT, DIRECTORY, 0, "", 0, 0, ZERO_SHA)])
        changes = {
            8: 1,
            12: 196,
            16: 68,
            20: 20,
            24: 1,
            28: 0,
            32: 0xFFFFFFFF,
            36: 0,
            40: 0,
            44: 1,
            48: 7,
            52: 1,
            56: 512,
            64: 0xFFFFFFFF,
            184: 1,
        }
        for offset, value in changes.items():
            changed = bytearray(original)
            struct.pack_into("<I", changed, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                scan_manifest(io.BytesIO(reseal(changed)))
        for start, end in ((72, 88), (88, 120)):
            changed = bytearray(original)
            changed[start:end] = bytes(end - start)
            with self.assertRaises(ValueError):
                scan_manifest(io.BytesIO(reseal(changed)))
        for offset in (120, 152, 188):
            changed = bytearray(original)
            changed[offset] ^= 1
            with self.assertRaises(ValueError):
                scan_manifest(io.BytesIO(changed))

    def test_dfs_parent_children_boundaries_and_record_flags(self) -> None:
        entries = [
            Entry(0, ROOT_PARENT, DIRECTORY, 0, "", 0, 2, ZERO_SHA),
            Entry(1, 0, DIRECTORY, 1, "a", 0, 1, ZERO_SHA),
            Entry(2, 1, FILE, 2, "a/x", 0, 0, hashlib.sha256(b"").digest()),
            Entry(3, 0, FILE, 1, "b", 0, 0, hashlib.sha256(b"").digest()),
        ]
        original = wire(entries)
        scan_manifest(io.BytesIO(original))
        second = 192 + 64
        third = second + 64 + 2
        attacks = [
            (192, "I", 1),
            (192 + 4, "I", 0),
            (192 + 8, "H", FILE),
            (192 + 10, "H", 1),
            (192 + 16, "I", 1),
            (192 + 20, "I", 1),
            (192 + 20, "I", 1025),
            (192 + 24, "I", 1),
            (192 + 56, "Q", len(original) - 1),
            (second + 4, "I", 99),
            (second + 8, "H", 99),
            (second + 10, "H", 3),
            (second + 12, "H", 1),
            (second + 14, "H", 1),
            (second + 56, "Q", third + 1),
            (third + 4, "I", 0),
            (third + 8, "H", CONTROL),
            (third + 20, "I", 1),
            (third + 56, "Q", len(original)),
        ]
        for offset, fmt, value in attacks:
            changed = bytearray(original)
            struct.pack_into("<" + fmt, changed, offset, value)
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                scan_manifest(io.BytesIO(reseal(changed)))
        for path in ("b/x", "a/.", "a/\x00", "a/\uffff", "a/\\", "a/x/"):
            with self.subTest(path=repr(path)), self.assertRaises(ValueError):
                scan_manifest(
                    io.BytesIO(wire([*entries[:2], replace(entries[2], path=path), *entries[3:]]))
                )

    def test_utf16_order_case_alias_and_strict_parent_paths(self) -> None:
        base = Entry(0, ROOT_PARENT, DIRECTORY, 0, "", 0, 2, ZERO_SHA)
        file = Entry(1, 0, FILE, 1, "", 0, 0, hashlib.sha256(b"").digest())
        for first, second in (
            ("a", "a"),
            ("b", "a"),
            ("A", "a"),
            ("\u00c4", "\u00e4"),
            ("\u03c2", "\u03c3"),
            ("\u0100", "\u00ff"),
            ("\ue000", "\U00010000"),
        ):
            data = wire([base, replace(file, path=first), replace(file, ordinal=2, path=second)])
            with self.subTest(first=first, second=second), self.assertRaises(ValueError):
                scan_manifest(io.BytesIO(data))
        valid = wire(
            [base, replace(file, path="\U00010000"), replace(file, ordinal=2, path="\ue000")]
        )
        scan_manifest(io.BytesIO(valid))

    def test_depth_component_path_and_capacity_limits(self) -> None:
        entries = [Entry(0, ROOT_PARENT, DIRECTORY, 0, "", 0, 1, ZERO_SHA)]
        for depth in range(1, MAX_DEPTH + 1):
            entries.append(
                Entry(
                    depth,
                    depth - 1,
                    DIRECTORY,
                    depth,
                    "/".join(["x"] * depth),
                    0,
                    int(depth < MAX_DEPTH),
                    ZERO_SHA,
                )
            )
        scan_manifest(io.BytesIO(wire(entries)))
        entries[-1] = replace(entries[-1], children=1)
        entries.append(Entry(129, 128, DIRECTORY, 129, "/".join(["x"] * 129), 0, 0, ZERO_SHA))
        with self.assertRaises(ValueError):
            scan_manifest(io.BytesIO(wire(entries)))
        for path in (
            "x" * 256,
            "/".join(["x" * 32] * 128),
            "/a",
            "a/",
            "a//b",
            "a/..",
            "a. ",
            "x\ud800",
        ):
            with self.subTest(path=repr(path[:30])), self.assertRaises(ValueError):
                path_bytes(path)
        large = [
            Entry(0, ROOT_PARENT, DIRECTORY, 0, "", 0, 1, ZERO_SHA),
            Entry(1, 0, FILE, 1, "large", 513, 0, ZERO_SHA),
        ]
        with self.assertRaisesRegex(ValueError, "limits"):
            scan_manifest(io.BytesIO(wire(large, ctx=replace(context(), sectors=1))))

    def test_total_sibling_scan_budget_is_enforced_on_valid_structure(self) -> None:
        entries = [Entry(0, ROOT_PARENT, DIRECTORY, 0, "", 0, 8, ZERO_SHA)]
        empty_sha = hashlib.sha256(b"").digest()
        for directory in range(8):
            parent = len(entries)
            path = f"d{directory}"
            entries.append(Entry(parent, 0, DIRECTORY, 1, path, 0, 1024, ZERO_SHA))
            for index in range(1024):
                entries.append(
                    Entry(len(entries), parent, FILE, 2, f"{path}/f{index:04}", 0, 0, empty_sha)
                )
        with self.assertRaisesRegex(ValueError, "scan budget"):
            scan_manifest(io.BytesIO(wire(entries)))

    def test_full_mapping_matches_frozen_original_c(self) -> None:
        fetch(ROOT / "external/fatfs")
        source = ROOT / "external/fatfs/ffunicode.c"
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), FATFS_SOURCE_SHA256)
        expected = struct.pack("<65536H", *(fatfs_upper(unit) for unit in range(65536)))
        self.assertEqual(hashlib.sha256(expected).hexdigest(), CASE_DIGEST)
        with tempfile.TemporaryDirectory(prefix="aspex-tree-case-") as temporary:
            folder = Path(temporary)
            driver = folder / "case.c"
            driver.write_text(
                '#include <stdio.h>\n#include "ff.h"\nint main(void) {\n'
                " for (DWORD unit = 0; unit < 65536; ++unit) {\n"
                "  DWORD upper = ff_wtoupper(unit);\n"
                "  if (putchar((int)(upper & 255)) == EOF || putchar((int)(upper >> 8)) == EOF) return 1;\n"
                " }\n return 0;\n}\n"
            )
            binary = folder / "case"
            subprocess.run(
                [
                    os.environ.get("CC", "cc"),
                    "-std=c11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-Istorage",
                    "-Iexternal/fatfs",
                    str(driver),
                    str(source),
                    "-o",
                    str(binary),
                ],
                cwd=ROOT,
                check=True,
                capture_output=True,
            )
            actual = subprocess.run([str(binary)], check=True, capture_output=True).stdout
            self.assertEqual(actual, expected)


class MountedTreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="aspex-tree-")
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.root = self.base / "mounted"
        self.root.mkdir()
        self.output = self.base / "tree.axt"

    def test_build_is_canonical_dfs_and_semantics_ignore_host_metadata(self) -> None:
        tree_fixture(self.root)
        result = build_tree(self.root, self.output, context())
        entries: list[Entry] = []
        scan_manifest(io.BytesIO(self.output.read_bytes()), visit=entries.append)
        self.assertEqual(
            [e.path for e in entries],
            [
                "",
                ".hidden",
                "a",
                "a/empty",
                "a/file",
                "b",
                "\u00ff",
                "\u0100",
                "\U00010000",
                "\ue000",
            ],
        )
        self.assertEqual(result.files, 7)
        self.assertEqual(result.directories, 3)
        self.assertEqual(entries[2].subtree_end, entries[4].subtree_end)
        os.utime(self.root / "b", (100, 100))
        (self.root / "a/file").chmod(0o400)
        self.assertEqual(verify_tree(self.root, self.output, context(), ()), result)
        second = self.base / "second.axt"
        build_tree(self.root, second, context())
        self.assertEqual(second.read_bytes(), self.output.read_bytes())
        with self.assertRaises(FileExistsError):
            build_tree(self.root, self.output, context())
        with self.assertRaises(ValueError):
            build_tree(self.root, self.root / "self.axt", context())

    def test_control_slots_are_exact_preallocated_leaves_and_stay_non_authorizing(self) -> None:
        slots = (ControlSlot(1, 0, 512), ControlSlot(2, 1, 1024))
        for slot in slots:
            path = self.root / slot.path(context())
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(bytes(slot.size))
        ordinary = self.root / context().control_directory / "tree.axt"
        ordinary.write_bytes(b"full tree is an ordinary covered file")
        result = build_tree(self.root, self.output, context(), slots)
        self.assertEqual(result.controls, 2)
        self.assertEqual(result.file_bytes, 1536 + ordinary.stat().st_size)
        self.assertFalse(result.report()["conversion_authorized"])
        for slot in slots:
            (self.root / slot.path(context())).write_bytes(bytes([0xA5]) * slot.size)
        self.assertEqual(verify_tree(self.root, self.output, context(), slots), result)
        with self.assertRaisesRegex(ValueError, "predeclared"):
            verify_tree(self.root, self.output, context(), (*slots, ControlSlot(3, 0, 512)))
        with self.assertRaisesRegex(ValueError, "predeclared"):
            verify_tree(self.root, self.output, context(), ())
        ordinary.write_bytes(b"changed plan/tree cannot be hidden")
        with self.assertRaises(ValueError):
            verify_tree(self.root, self.output, context(), slots)

    def test_control_wire_rejects_role_path_padding_order_and_duplicate_tampering(self) -> None:
        slots = (ControlSlot(1, 0, 512), ControlSlot(2, 1, 1024))
        for slot in slots:
            target = self.root / slot.path(context())
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bytes(slot.size))
        build_tree(self.root, self.output, context(), slots)
        original = self.output.read_bytes()
        first_bytes = 16 + len(slots[0].path(context()).encode("utf-16le"))
        second_bytes = 16 + len(slots[1].path(context()).encode("utf-16le"))
        table_end = 192 + first_bytes + second_bytes

        def seal_table(data: bytearray) -> bytes:
            data[120:152] = hashlib.sha256(data[192:table_end]).digest()
            return reseal(data)

        for relative, fmt, value in (
            (0, "H", 4),
            (2, "H", 2),
            (4, "I", 513),
            (8, "H", 1),
            (10, "H", 1),
            (12, "I", 1),
            (16, "H", ord("s")),
        ):
            changed = bytearray(original)
            struct.pack_into("<" + fmt, changed, 192 + relative, value)
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                scan_manifest(io.BytesIO(seal_table(changed)))
        changed = bytearray(original)
        changed[192:table_end] = (
            original[192 + first_bytes : table_end] + original[192 : 192 + first_bytes]
        )
        with self.assertRaisesRegex(ValueError, "canonical"):
            scan_manifest(io.BytesIO(seal_table(changed)))
        # Descriptor identity is also bound by the independent declaration, even
        # when all on-wire hashes are valid and all control files still exist.
        with self.assertRaisesRegex(ValueError, "predeclared"):
            scan_manifest(io.BytesIO(original), expected_slots=(ControlSlot(1, 0, 1024), slots[1]))
        offset = table_end
        while offset < len(original):
            record = RECORD.unpack_from(original, offset)
            if record[2] == CONTROL:
                for relative, fmt, value in ((8, "H", FILE), (16, "I", 1), (24, "I", 1)):
                    changed = bytearray(original)
                    struct.pack_into("<" + fmt, changed, offset + relative, value)
                    with self.subTest(control_relative=relative), self.assertRaises(ValueError):
                        scan_manifest(io.BytesIO(reseal(changed)))
                break
            offset += 64 + record[4]
        else:
            self.fail("Fixture lacks a control record")

    def test_undeclared_control_filename_is_an_ordinary_hashed_file(self) -> None:
        path = self.root / ControlSlot(1, 0, 512).path(context())
        path.parent.mkdir(parents=True)
        path.write_bytes(bytes(512))
        result = build_tree(self.root, self.output, context())
        self.assertEqual((result.files, result.controls), (1, 0))
        path.write_bytes(bytes([1]) * 512)
        with self.assertRaises(ValueError):
            verify_tree(self.root, self.output, context(), ())

    def test_missing_wrong_size_directory_and_case_alias_control_fail(self) -> None:
        slot = ControlSlot(1, 0, 512)
        for mode in ("missing", "wrong-size", "directory", "case-alias"):
            folder = self.base / mode
            folder.mkdir()
            target = folder / slot.path(context())
            target.parent.mkdir(parents=True)
            if mode == "wrong-size":
                target.write_bytes(bytes(511))
            elif mode == "directory":
                target.mkdir()
            elif mode == "case-alias":
                target.with_name(target.name.upper()).write_bytes(bytes(512))
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                build_tree(folder, self.base / f"{mode}.axt", context(), (slot,))
        for slot in (
            ControlSlot(4, 0, 512),
            ControlSlot(1, 2, 512),
            ControlSlot(1, 0, 513),
            ControlSlot(1, 0, 0),
            ControlSlot(1, 0, 66048),
        ):
            with self.assertRaises(ValueError):
                slot.validate()

    def test_file_directory_deletion_addition_content_and_manifest_changes(self) -> None:
        tree_fixture(self.root)
        build_tree(self.root, self.output, context())
        target = self.root / "b"
        target.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            verify_tree(self.root, self.output, context(), ())
        target.write_bytes(b"")
        (self.root / "extra").mkdir()
        with self.assertRaises(ValueError):
            verify_tree(self.root, self.output, context(), ())
        (self.root / "extra").rmdir()
        (self.root / "a/empty").rmdir()
        with self.assertRaises(ValueError):
            verify_tree(self.root, self.output, context(), ())
        (self.root / "a/empty").mkdir()
        with self.assertRaises(ValueError):
            verify_tree(self.root, self.output, replace(context(), sequence=14), ())
        changed = bytearray(self.output.read_bytes())
        changed[-1] ^= 1
        self.output.write_bytes(changed)
        with self.assertRaises(ValueError):
            verify_tree(self.root, self.output, context(), ())

    def test_symlink_hardlink_special_and_fatfs_alias_fail_without_following(self) -> None:
        outside = self.base / "outside"
        outside.write_bytes(b"must not be followed")
        for kind in ("symlink", "directory-symlink", "hardlink", "fifo", "case"):
            folder = self.base / kind
            folder.mkdir()
            if kind == "symlink":
                (folder / "link").symlink_to(outside)
            elif kind == "directory-symlink":
                (folder / "link").symlink_to(self.root, target_is_directory=True)
            elif kind == "hardlink":
                os.link(outside, folder / "link")
            elif kind == "fifo":
                os.mkfifo(folder / "pipe")
            else:
                (folder / "\u00c4").write_bytes(b"first")
                (folder / "\u00e4").write_bytes(b"second")
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                build_tree(folder, self.base / f"{kind}.axt", context())

    def test_change_during_hash_and_second_pass_fails_and_retains_partial_output(self) -> None:
        target = self.root / "data"
        target.write_bytes(b"original")
        original = msc_tree._hash_file
        calls = 0

        def mutate(path: Path, expected: os.stat_result) -> bytes:
            nonlocal calls
            calls += 1
            digest = original(path, expected)
            if calls == 2:
                path.write_bytes(b"modified")
            return digest

        with (
            patch.object(msc_tree, "_hash_file", side_effect=mutate),
            self.assertRaises(ValueError),
        ):
            build_tree(self.root, self.output, context())
        self.assertTrue(self.output.exists())
        self.assertEqual(target.read_bytes(), b"modified")
        with self.assertRaises(ValueError):
            verify_tree(self.root, self.output, context(), ())

    def test_changed_directory_during_scan_and_fsync_failure(self) -> None:
        original = msc_tree._scan_directory
        invoked = False

        def mutate(path: Path) -> tuple[list[msc_tree._Child], bytes]:
            nonlocal invoked
            result = original(path)
            if not invoked:
                invoked = True
                (path / "new").write_bytes(b"new")
            return result

        with (
            patch.object(msc_tree, "_scan_directory", side_effect=mutate),
            self.assertRaises(ValueError),
        ):
            build_tree(self.root, self.output, context())
        second = self.base / "sync-fail.axt"
        with (
            patch.object(os, "fsync", side_effect=OSError("failed sync")),
            self.assertRaises(OSError),
        ):
            build_tree(self.root, second, context())
        self.assertTrue(second.exists())

    def test_manifest_change_during_live_recheck_is_rejected(self) -> None:
        (self.root / "file").write_bytes(b"content")
        build_tree(self.root, self.output, context())
        original = msc_tree._hash_file

        def mutate(path: Path, expected: os.stat_result) -> bytes:
            digest = original(path, expected)
            data = bytearray(self.output.read_bytes())
            struct.pack_into("<I", data, 28, 14)
            self.output.write_bytes(reseal(data))
            return digest

        with (
            patch.object(msc_tree, "_hash_file", side_effect=mutate),
            self.assertRaises(ValueError),
        ):
            verify_tree(self.root, self.output, context(), ())

    def test_declaration_is_bounded_and_cannot_supply_paths_or_authority(self) -> None:
        declaration: dict[str, object] = {
            "sequence": 13,
            "nonce_hex": context().nonce.hex(),
            "sectors": 65536,
            "native_sha256": context().native_sha256.hex(),
            "slots": [{"role": 1, "bank": 0, "size": 512}],
        }
        path = self.base / "declaration.json"
        path.write_text(json.dumps(declaration))
        self.assertEqual(load_declaration(path), (context(), (ControlSlot(1, 0, 512),)))
        declaration["conversion_authorized"] = True
        path.write_text(json.dumps(declaration))
        with self.assertRaises(ValueError):
            load_declaration(path)
        del declaration["conversion_authorized"]
        declaration["slots"] = [{"role": 1, "bank": 0, "size": 512, "path": "Documents/private"}]
        path.write_text(json.dumps(declaration))
        with self.assertRaises(ValueError):
            load_declaration(path)
        path.write_bytes(b" " * 8193)
        with self.assertRaises(ValueError):
            load_declaration(path)
        path.write_text('{"sequence":13,"sequence":14}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load_declaration(path)

    def test_cli_build_rejects_same_filesystem_before_creating_output(self) -> None:
        path = self.base / "declaration.json"
        path.write_text(
            json.dumps(
                {
                    "sequence": 13,
                    "nonce_hex": context().nonce.hex(),
                    "sectors": 65536,
                    "native_sha256": context().native_sha256.hex(),
                    "slots": [],
                }
            )
        )
        arguments = [
            "msc_tree",
            "build",
            str(self.output),
            "--mount",
            str(self.root),
            "--declaration",
            str(path),
        ]
        with patch("sys.argv", arguments), self.assertRaisesRegex(ValueError, "distinct"):
            msc_tree.main()
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
