"""Native tree archive end-to-end copy/readback; synthetic data grants no mutation."""

from __future__ import annotations

import ctypes
import hashlib
import io
import json
import os
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from migration.msc_archive import copy_backup, verify_backup
from migration.msc_format import decode_begin, decode_complete, scan_native
from migration.msc_tree_records import DirectoryDigest
from migration.msc_tree_stream import TreeStream
from migration.msc_v2_records import decode_identity, u32
from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as host_command
from tests.test_msc_v2 import frame as frame_v2
from tests.test_msc_v2 import identity, open_record, seal_record
from tests.test_msc_v3 import begin_v3, binding_record
from tests.test_msc_v3 import finish as finish_v3


def compile_command(output: Path, revision: int = 19148, *, shared: bool = False) -> list[str]:
    command = host_command(
        [
            "services/src/archive_tree.c",
            "services/src/archive_v2.c",
            "migration/src/archive_tree.c",
            "migration/src/archive_v2.c",
            "migration/src/archive_binding.c",
            "bootstrap/src/sha256.c",
            "services/tests/archive_tree_test.c",
        ],
        [f"ASPEX_STOCK_REVISION={revision}", *([] if shared else ["AX_ARCHIVE_TREE_TEST_MAIN=1"])],
        output,
    )
    command[1:1] = ["-I", str(ROOT / "services/src"), "-I", str(ROOT / "runtime/src")]
    if shared:
        command = [x for x in command if x not in ("-fsanitize=address,undefined", "-no-pie")]
        command[1:1] = ["-shared", "-fPIC"]
    return command


def begin_v4(revision: int = 19148) -> bytes:
    data = bytearray(begin_v3())
    data[:8] = b"AXMSCAP4"
    struct.pack_into("<I", data, 8, 4)
    struct.pack_into("<I", data, 28, revision)
    struct.pack_into("<I", data, 100, 0x30004)
    struct.pack_into("<I", data, 252, zlib.crc32(data[:252]))
    return bytes(data)


def frame(kind: int, index: int, data: bytes = b"", **kwargs: int) -> bytes:
    result = bytearray(frame_v2(kind, index, data, **kwargs))
    struct.pack_into("<I", result, 0, 0x34434D41)
    return bytes(result)


def finish(frames: list[bytes], revision: int = 19148, *, files: int = 4) -> tuple[bytes, bytes]:
    stream, complete = finish_v3(frames, files, header=begin_v4(revision))
    footer = bytearray(complete)
    footer[:8] = b"AXMSEND4"
    struct.pack_into("<I", footer, 8, 4)
    struct.pack_into("<I", footer, 92, zlib.crc32(footer[:92]))
    return stream, bytes(footer)


def member(
    ordinal: int,
    slot: int,
    name: bytes,
    size: int,
    cluster: int,
    physical: int,
    previous: bytes | None = None,
    directory: bool = False,
) -> bytes:
    result = bytearray(identity(ordinal, slot, name, size))
    attr = 0x10 if directory else 0x20
    result[32] = attr
    result[96 + 16 + 11] = attr
    struct.pack_into("<H", result, 96 + 16 + 26, cluster)
    struct.pack_into("<2I", result, 64, physical, slot * 32)
    for at in range(96, len(result), 48):
        index = u32(bytes(result), at)
        struct.pack_into("<2I", result, at + 8, physical, index * 32)
    if previous is not None:
        result[96 + 48 + 16 : 96 + 96] = previous
    return bytes(result)


def raw(index: int, physical: int, data: bytes) -> bytes:
    return struct.pack("<3I", index, physical, index * 32) + data


def dot(index: int, cluster: int) -> bytes:
    data = bytearray(32)
    data[:11] = (b".." if index else b".").ljust(11, b" ")
    data[11] = 0x10
    struct.pack_into("<H", data, 26, cluster)
    return bytes(data)


def scope(
    revision: int,
    descriptor: int,
    first: int,
    parent: bytes | None = None,
    raw_identity: bytes | None = None,
    physical: int = 100,
) -> bytes:
    result = bytearray(320)
    result[:8] = b"AXTREE04"
    if parent is None:
        sid, pid, depth, above = 0, 0xFFFFFFFF, 0, 0
    else:
        assert raw_identity is not None
        item = decode_identity(raw_identity, directory=True)
        sid, pid, depth, above = (
            item.ordinal + 1,
            u32(parent, 16),
            u32(parent, 24) + 1,
            u32(parent, 32),
        )
        result[40:72] = item.sha256
        result[72:104] = hashlib.sha256(parent).digest()
    struct.pack_into("<8I", result, 8, 320, revision, sid, pid, depth, descriptor, first, above)
    struct.pack_into("<6I", result, 104, 4, revision, 0xA3C4, 0xA3C4, first, above)
    for at in (128, 268):
        result[at] = 1
        struct.pack_into("<I", result, at + 4, first)
    result[270] = 0x11
    if first:
        for index in range(2):
            at = 172 + index * 48
            struct.pack_into("<4I", result, at, index, 1, physical, index * 32)
            result[at + 16 : at + 48] = dot(index, above if index else first)
    result[312:316] = b"*.*\0"
    return bytes(result)


def ending(
    record: bytes,
    slots: list[bytes],
    members: int,
    last: int,
    revision: int,
    parent: bytes | None = None,
    raw_identity: bytes | None = None,
) -> bytes:
    # The scope was already validated by the stream state; reconstruct only for
    # an independent fixture digest and do not confer any native authority.
    from migration.msc_tree_records import TreeScope

    bound = TreeScope(
        record,
        u32(record, 16),
        u32(record, 20),
        u32(record, 24),
        u32(record, 28),
        u32(record, 32),
        u32(record, 36),
    )
    digest = DirectoryDigest(bound, revision)
    for item in slots:
        digest.add(item)
    result = bytearray(144)
    result[:8] = b"AXTEND04"
    struct.pack_into("<6I", result, 8, 144, bound.scope_id, members, last, 0xF030501F, 0)
    result[32:64] = hashlib.sha256(record).digest()
    result[64:96] = result[96:128] = digest.digest()
    struct.pack_into("<2I", result, 128, len(slots), 7)
    return bytes(result)


def fixture(
    revision: int = 19148,
    *,
    noncontiguous: bool = False,
    payload: bytes = b"content",
    file_name: bytes = b"DESKTOP.INI",
    backing_bytes: int = 69632,
) -> list[bytes]:
    outer = member(0, 0, b"RECYCLER", 0, 111, 100, directory=True)
    root = scope(revision, 2, 0)
    first = scope(revision, 3, 111, root, outer, 200)
    nested = member(1, 2, b"RECYCLE", 0, 112, 200, dot(1, 0), directory=True)
    physical = 641 if noncontiguous else 201
    file_slot = 64 if noncontiguous else 2
    previous_raw = b"\xe5" + bytes(31) if noncontiguous else dot(1, 111)
    second = scope(revision, 4, 112, first, nested, physical)
    file = member(2, file_slot, file_name, len(payload), 113, physical, previous_raw)
    if noncontiguous:
        changed = bytearray(file)
        # Previous slot is the last entry in sector 641. SFN starts sector 907;
        # neither raw token is computed by subtracting from the other.
        struct.pack_into("<2I", changed, 64, 907, 0)
        struct.pack_into("<2I", changed, 104, 907, 0)
        file = bytes(changed)
    active = member(3, 1, b"ASPEXUSB.DAT", backing_bytes, 120, 100, outer[112:144])
    root_slots = [raw(0, 100, outer[112:144]), raw(1, 100, active[112:144]), raw(2, 100, bytes(32))]
    first_slots = [
        raw(0, 200, dot(0, 111)),
        raw(1, 200, dot(1, 0)),
        raw(2, 200, nested[112:144]),
        raw(3, 200, bytes(32)),
    ]
    second_slots = [
        raw(0, physical, dot(0, 112)),
        raw(1, physical, dot(1, 111)),
        *[raw(i, physical, previous_raw) for i in range(2, file_slot)],
        struct.pack(
            "<3I",
            file_slot,
            907 if noncontiguous else physical,
            0 if noncontiguous else file_slot * 32,
        )
        + file[112:144],
        struct.pack(
            "<3I",
            file_slot + 1,
            907 if noncontiguous else physical,
            32 if noncontiguous else (file_slot + 1) * 32,
        )
        + bytes(32),
    ]

    def census(kind: int, sid: int, slots: list[bytes]) -> list[bytes]:
        return [frame(kind, sid, row, offset=u32(row, 0), attributes=0) for row in slots]

    opened = bytearray(open_record(file))
    struct.pack_into("<i", opened, 52, 5)
    bound = bytearray(binding_record(file, bytes(opened), 4))
    bound[:8] = b"AXHNDL02"
    struct.pack_into("<I", bound, 12, 2)
    struct.pack_into("<I", bound, 16, revision)
    preceding = decode_identity(file).slots[1]
    bound[113] = preceding.token_high >> 12
    struct.pack_into("<2I", bound, 140, preceding.token_low, preceding.token_high & 4095)
    frames = [
        frame(6, 0, bytes(400), attributes=2),
        frame(7, 0, begin_v4(revision)[64:160], attributes=1),
        frame(15, 0, root, attributes=1),
        *census(17, 0, root_slots),
        frame(14, 0, outer, total=0, attributes=0x10),
        frame(15, 1, first, attributes=1),
        *census(17, 1, first_slots),
        frame(14, 1, nested, total=0, attributes=0x10),
        frame(15, 2, second, attributes=1),
        *census(17, 2, second_slots),
        frame(9, 2, file, total=len(payload)),
        frame(10, 2, bytes(opened), total=len(payload)),
        frame(13, 2, bytes(bound), total=len(payload)),
        frame(1, 2, payload, total=len(payload)),
        frame(11, 2, seal_record(file, payload), total=len(payload), offset=len(payload)),
        *census(18, 2, second_slots),
        frame(16, 2, ending(second, second_slots, 1, file_slot, revision), attributes=0),
        *census(18, 1, first_slots),
        frame(16, 1, ending(first, first_slots, 1, 2, revision), attributes=0),
        frame(9, 3, active, total=backing_bytes),
        frame(8, 3, total=backing_bytes),
        frame(11, 3, seal_record(active, b"", excluded=True), total=backing_bytes),
        *census(18, 0, root_slots),
        frame(2, 0, ending(root, root_slots, 2, 1, revision), attributes=0),
    ]
    return frames


class NativeTreeArchiveTests(unittest.TestCase):
    def test_actual_c_writer_replays_the_same_tree_and_failure_boundaries(self) -> None:
        for revision in (19148, 17818):
            with tempfile.TemporaryDirectory() as tmp, self.subTest(revision=revision):
                root = Path(tmp)
                exe, shared = root / "tree", root / "tree.so"
                subprocess.run(compile_command(exe, revision), check=True, capture_output=True)
                subprocess.run(
                    compile_command(shared, revision, shared=True), check=True, capture_output=True
                )
                library = ctypes.CDLL(str(shared))
                library.ax_archive_tree_accept.argtypes = [ctypes.c_void_p] * 3
                library.fixture_ended.argtypes = [ctypes.c_void_p]
                original = fixture(revision)

                def accept(
                    frames: list[bytes], lib: ctypes.CDLL = library, rev: int = revision
                ) -> bool:
                    state = ctypes.create_string_buffer(lib.fixture_writer_bytes())
                    for sequence, packet in enumerate(frames):
                        data = bytearray(packet)
                        struct.pack_into("<I", data, 36, sequence)
                        if not lib.ax_archive_tree_accept(state, begin_v4(rev), bytes(data)):
                            return False
                    return bool(lib.fixture_ended(state))

                self.assertTrue(accept(original))
                self.assertTrue(accept(fixture(revision, noncontiguous=True)))
                stream, _ = finish(original, revision)
                source = root / "stream"
                source.write_bytes(stream)
                result = subprocess.run(
                    [str(exe), str(source)],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for kind, offset in (
                    (15, 72),
                    (15, 270),
                    (17, 12),
                    (18, 12),
                    (16, 28),
                    (13, 24),
                    (13, 140),
                    (13, 144),
                ):
                    at = next(i for i, p in enumerate(original) if u32(p, 4) == kind and i > 6)
                    changed = bytearray(original[at])
                    changed[560 + offset] ^= 1
                    self.assertFalse(accept([*original[:at], bytes(changed), *original[at + 1 :]]))
                self.assertFalse(accept(original[:-1]))

    def test_full_nested_copy_and_independent_readback(self) -> None:
        for revision in (19148, 17818):
            with self.subTest(revision=revision), tempfile.TemporaryDirectory() as tmp:
                frames = fixture(revision)
                stream, footer = finish(frames, revision)
                complete = decode_complete(footer)
                output = Path(tmp) / "native"
                summary = scan_native(io.BytesIO(stream), complete, destination=output)
                self.assertEqual(summary["original_directory_count"], 2)
                self.assertEqual(summary["archived_original_files"], 1)
                self.assertTrue(summary["raw_directory_end_proven"])
                self.assertFalse(summary["deletion_authorized"])
                self.assertEqual(
                    scan_native(io.BytesIO(stream), complete, verify_payloads=output), summary
                )
                rows = [
                    json.loads(line)
                    for line in (output / "manifest.jsonl").read_text().splitlines()
                ]
                self.assertEqual({row["index"] for row in rows}, {0, 1, 2, 3})
                self.assertEqual((output / "00000002.dat").read_bytes(), b"content")
                mount = Path(tmp) / "mount"
                relative = Path("System/Maintenance") / decode_begin(begin_v4(revision)).directory
                capture = mount / relative
                capture.mkdir(parents=True)
                (capture / "native.axs").write_bytes(stream)
                (capture / "complete.axc").write_bytes(footer)
                with patch("migration.msc_archive.separate_destination"):
                    receipt = copy_backup(mount, relative, Path(tmp) / "backup")
                self.assertEqual(
                    verify_backup(Path(tmp) / "backup", str(receipt["receipt_sha256"])), receipt
                )
                (output / "00000002.dat").write_bytes(b"damaged")
                with self.assertRaisesRegex(ValueError, "readback"):
                    scan_native(io.BytesIO(stream), complete, verify_payloads=output)

    def test_noncontiguous_previous_locator_and_root_decoder_remain_distinct(self) -> None:
        from migration.msc_handle_binding import decode_handle_binding
        from migration.msc_v2_records import decode_open

        for revision in (19148, 17818):
            packets = fixture(revision, noncontiguous=True)
            stream, footer = finish(packets, revision)
            summary = scan_native(io.BytesIO(stream), decode_complete(footer))
            self.assertEqual(summary["handle_bindings"], 1)
            selected = next(p[560:] for p in packets if u32(p, 4) == 9 and u32(p, 8) == 2)
            opened = next(p[560:] for p in packets if u32(p, 4) == 10)
            bound = next(p[560:] for p in packets if u32(p, 4) == 13)
            identity = decode_identity(selected)
            self.assertEqual(identity.slots[0].token, (907, 0))
            self.assertEqual(identity.slots[1].token, (641, 2016))
            with self.assertRaisesRegex(ValueError, "header"):
                decode_handle_binding(
                    bound, identity, decode_open(opened, identity), 4, revision=revision
                )

    def test_public_member_kind_and_count_guards_survive_empty_extension(self) -> None:
        packets = fixture()
        tree = TreeStream(19148)
        tree.begin(next(p[560:] for p in packets if u32(p, 4) == 15))
        for packet in packets:
            if u32(packet, 4) == 17 and u32(packet, 8) == 0:
                tree.raw(packet[560:], after=False)
        directory = next(p[560:] for p in packets if u32(p, 4) == 14)
        with self.assertRaisesRegex(ValueError, "attributes"):
            tree.member(decode_identity(directory, directory=True), directory=False)
        self.assertEqual(tree.current.members, 0)
        tree.current.members = tree.current.before.members
        with self.assertRaisesRegex(ValueError, "exceeds"):
            tree.member(decode_identity(directory, directory=True), directory=True)

    def test_child_version_one_binding_is_never_a_format_four_fallback(self) -> None:
        packets = fixture()
        at = next(i for i, packet in enumerate(packets) if u32(packet, 4) == 13)
        changed = bytearray(packets[at])
        changed[560:568] = b"AXHNDL01"
        struct.pack_into("<I", changed, 572, 1)
        stream, footer = finish([*packets[:at], bytes(changed), *packets[at + 1 :]])
        with self.assertRaisesRegex(ValueError, "header"):
            scan_native(io.BytesIO(stream), decode_complete(footer))

    def test_empty_file_and_nested_backing_name_remain_ordinary_files(self) -> None:
        for payload, name in ((b"", b"DESKTOP.INI"), (b"content", b"ASPEXUSB.DAT")):
            stream, footer = finish(fixture(payload=payload, file_name=name))
            summary = scan_native(io.BytesIO(stream), decode_complete(footer))
            self.assertEqual(summary["handle_bindings"], 1)
            self.assertEqual(summary["archived_original_files"], 1)
            self.assertEqual(len(str(summary["root_directory_end_hex"])), 288)

    def test_parent_scope_raw_reread_and_native_close_cannot_be_substituted(self) -> None:
        original = fixture()
        variants = []
        for kind, offset in (
            (15, 72),
            (15, 270),
            (17, 12),
            (18, 12),
            (16, 28),
            (13, 24),
            (13, 140),
            (13, 144),
        ):
            at = next(i for i, packet in enumerate(original) if u32(packet, 4) == kind and i > 6)
            changed = bytearray(original[at])
            changed[560 + offset] ^= 1
            variants.append([*original[:at], bytes(changed), *original[at + 1 :]])
        child = next(i for i, packet in enumerate(original) if u32(packet, 4) == 15 and i > 6)
        variants.append([*original[:child], *original[child + 1 :]])
        variants.append(original[:-1])
        for index, packets in enumerate(variants):
            with self.subTest(case=index), self.assertRaises(ValueError):
                stream, footer = finish(packets)
                scan_native(io.BytesIO(stream), decode_complete(footer))


if __name__ == "__main__":
    unittest.main()
