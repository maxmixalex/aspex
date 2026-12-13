"""Cross-revision wire bindings; synthetic records confer no native admission."""

from __future__ import annotations

import ctypes
import hashlib
import io
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import ClassVar

from migration.msc_format import decode_begin, decode_complete, scan_native
from migration.msc_v2_records import u32
from tests.test_msc_v3 import begin_v3, compile_command, finish, fixture


def selected_records(revision: int) -> tuple[bytes, list[bytes]]:
    header = bytearray(begin_v3())
    struct.pack_into("<I", header, 28, revision)
    struct.pack_into("<I", header, 252, zlib.crc32(header[:252]))
    frames = [bytearray(item) for item in fixture()]
    scope = b""
    for item in frames:
        kind = u32(bytes(item), 4)
        if kind in (12, 13):
            struct.pack_into("<I", item, 560 + 16, revision)
        if kind == 12:
            scope = bytes(item[560:])
        if kind == 2:
            item[560 + 32 : 560 + 64] = hashlib.sha256(scope).digest()
    return bytes(header), [bytes(item) for item in frames]


class ArchiveRevisions(unittest.TestCase):
    codec: ClassVar[ctypes.CDLL]

    @classmethod
    def setUpClass(cls) -> None:
        directory = tempfile.TemporaryDirectory(prefix="aspex-archive-17818-")
        cls.addClassCleanup(directory.cleanup)
        library = Path(directory.name) / "codec.so"
        command = compile_command(library, shared=True)
        command.insert(1, "-DASPEX_STOCK_REVISION=17818")
        subprocess.run(command, check=True, capture_output=True)
        cls.codec = ctypes.CDLL(str(library))
        cls.codec.ax_archive_v2_accept.argtypes = [ctypes.c_void_p] * 3
        cls.codec.fixture_ended.argtypes = [ctypes.c_void_p]
        cls.codec.ax_archive_v2_scope_encode.argtypes = [
            ctypes.c_int32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]
        cls.codec.ax_archive_binding_decode.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_int32,
            ctypes.c_void_p,
        ]
        cls.codec.ax_archive_binding_encode.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]

    def accepts(self, header: bytes, frames: list[bytes]) -> bool:
        state = ctypes.create_string_buffer(self.codec.fixture_writer_bytes())
        for sequence, frame in enumerate(frames):
            item = bytearray(frame)
            struct.pack_into("<I", item, 36, sequence)
            if not self.codec.ax_archive_v2_accept(state, header, bytes(item)):
                return False
        return bool(self.codec.fixture_ended(state))

    def test_selected_native_encoders_match_independent_records(self) -> None:
        header, frames = selected_records(17818)
        self.assertEqual(decode_begin(header).revision, 17818)
        self.assertTrue(self.accepts(header, frames))
        stream, complete = finish(frames, header=header)
        summary = scan_native(io.BytesIO(stream), decode_complete(complete))
        self.assertEqual(summary["firmware_revision"], 17818)
        self.assertFalse(summary["deletion_authorized"])
        scope = next(item[560:] for item in frames if u32(item, 4) == 12)
        output = ctypes.create_string_buffer(67)
        written = ctypes.c_uint32()
        self.assertEqual(
            self.codec.ax_archive_v2_scope_encode(3, output, 67, ctypes.byref(written)), 0
        )
        self.assertEqual((written.value, output.raw), (67, scope))
        identity = next(item[560:] for item in frames if u32(item, 4) == 9)
        opened = next(item[560:] for item in frames if u32(item, 4) == 10)
        bound = next(item[560:] for item in frames if u32(item, 4) == 13)
        snapshot = ctypes.create_string_buffer(132)
        self.assertEqual(
            self.codec.ax_archive_binding_decode(
                bound, len(bound), identity, len(identity), opened, len(opened), 3, snapshot
            ),
            0,
        )
        encoded = ctypes.create_string_buffer(224)
        self.assertEqual(
            self.codec.ax_archive_binding_encode(
                identity,
                len(identity),
                opened,
                len(opened),
                snapshot,
                encoded,
                224,
                ctypes.byref(written),
            ),
            0,
        )
        self.assertEqual((written.value, encoded.raw), (224, bound))

    def test_header_scope_and_handle_must_match_the_same_revision(self) -> None:
        header, frames = selected_records(17818)
        for kind in (12, 13):
            changed = [bytearray(item) for item in frames]
            target = next(item for item in changed if u32(bytes(item), 4) == kind)
            struct.pack_into("<I", target, 576, 19148)
            if kind == 12:
                end = next(item for item in changed if u32(bytes(item), 4) == 2)
                end[592:624] = hashlib.sha256(target[560:]).digest()
            selected = [bytes(item) for item in changed]
            stream, complete = finish(selected, header=header)
            with self.subTest(kind=kind):
                self.assertFalse(self.accepts(header, selected))
                with self.assertRaises(ValueError):
                    scan_native(io.BytesIO(stream), decode_complete(complete))
        for revision in (19148, 0, 99999):
            wrong, _ = selected_records(revision)
            stream, complete = finish(frames, header=wrong)
            with self.subTest(header_revision=revision):
                self.assertFalse(self.accepts(wrong, frames))
                with self.assertRaises(ValueError):
                    scan_native(io.BytesIO(stream), decode_complete(complete))
