"""Format-3 consumer contracts; synthetic evidence never authorizes mutation."""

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
from typing import ClassVar
from unittest.mock import patch

from migration.msc_archive import copy_backup, verify_backup
from migration.msc_format import decode_begin, decode_complete, scan_native
from migration.msc_v2_records import decode_identity, decode_open, u32
from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as host_command
from tests.test_msc_v2 import begin_v2, frame
from tests.test_msc_v2 import finish as v2_finish
from tests.test_msc_v2 import fixture as v2_fixture


def compile_command(output: Path, *, shared: bool = False) -> list[str]:
    command = host_command(
        [
            "services/src/archive_v2.c",
            "migration/src/archive_v2.c",
            "migration/src/archive_binding.c",
            "bootstrap/src/sha256.c",
            "services/tests/archive_v3_test.c",
        ],
        [] if shared else ["AX_ARCHIVE_V3_TEST_MAIN=1"],
        output,
    )
    for directory in ("services/src", "runtime/src"):
        command[1:1] = ["-I", str(ROOT / directory)]
    if shared:
        command = [
            item for item in command if item not in ("-fsanitize=address,undefined", "-no-pie")
        ]
        command[1:1] = ["-shared", "-fPIC"]
    return command


def begin_v3() -> bytes:
    data = bytearray(begin_v2())
    data[:8] = b"AXMSCAP3"
    struct.pack_into("<I", data, 8, 3)
    struct.pack_into("<I", data, 100, 0x30003)
    struct.pack_into("<I", data, 252, zlib.crc32(data[:252]))
    return bytes(data)


def binding_record(raw: bytes, opened: bytes, directory: int = 3) -> bytes:
    identity = decode_identity(raw)
    observation = decode_open(opened, identity)
    selected = (
        observation.long_result if observation.selected_kind == 1 else observation.alias_result
    )
    slot = identity.slots[0]
    data = bytearray(224)
    data[:8] = b"AXHNDL01"
    thread, table = 0xA3C4, 0x1A704
    struct.pack_into(
        "<17I",
        data,
        8,
        224,
        1,
        19148,
        identity.ordinal,
        directory,
        selected,
        table,
        8,
        table + selected * 44,
        thread,
        0x1F84C,
        0x4D555445,
        1,
        thread,
        slot.index,
        slot.token_low,
        slot.token_high,
    )
    data[80:112] = slot.raw
    data[112:115] = bytes((1, slot.token_high >> 12, 1))
    cluster = int.from_bytes(slot.raw[20:22], "little") << 16 | int.from_bytes(
        slot.raw[26:28], "little"
    )
    for offset, value in (
        (4, cluster),
        (12, cluster),
        (28, slot.token_low),
        (32, slot.token_high & 4095),
        (40, identity.size),
    ):
        struct.pack_into("<I", data, 112 + offset, value)
    data[160:192] = identity.sha256
    data[192:224] = hashlib.sha256(opened).digest()
    return bytes(data)


def fixture(*, empty: bool = True) -> list[bytes]:
    result: list[bytes] = []
    raw = b""
    for item in v2_fixture(empty=empty):
        changed = bytearray(item)
        struct.pack_into("<I", changed, 0, 0x33434D41)
        kind = u32(item, 4)
        if kind == 7:
            changed[560:] = begin_v3()[64:160]
        result.append(bytes(changed))
        if kind == 9:
            raw = item[560:]
        if kind == 10:
            bound = bytearray(
                frame(13, u32(item, 8), binding_record(raw, item[560:]), total=u32(item, 12))
            )
            struct.pack_into("<I", bound, 0, 0x33434D41)
            result.append(bytes(bound))
    return result


def finish(
    frames: list[bytes], count: int = 4, *, header: bytes | None = None
) -> tuple[bytes, bytes]:
    stream, footer = v2_finish(frames, count, begin_v3() if header is None else header)
    complete = bytearray(footer)
    complete[:8] = b"AXMSEND3"
    struct.pack_into("<I", complete, 8, 3)
    struct.pack_into("<I", complete, 92, zlib.crc32(complete[:92]))
    return stream, bytes(complete)


class NativeArchiveV3(unittest.TestCase):
    directory: ClassVar[tempfile.TemporaryDirectory[str]]
    codec: ClassVar[ctypes.CDLL]
    executable: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        cls.directory = tempfile.TemporaryDirectory(prefix="aspex-archive-v3-")
        cls.addClassCleanup(cls.directory.cleanup)
        output = Path(cls.directory.name)
        shared = output / "consumer.so"
        cls.executable = output / "consumer"
        subprocess.run(compile_command(shared, shared=True), check=True)
        subprocess.run(compile_command(cls.executable), check=True)
        cls.codec = ctypes.CDLL(str(shared))
        cls.codec.ax_archive_v2_accept.argtypes = [ctypes.c_void_p] * 3
        cls.codec.fixture_pending.argtypes = [ctypes.c_void_p]
        cls.codec.fixture_bound_files.argtypes = [ctypes.c_void_p]
        cls.codec.fixture_ended.argtypes = [ctypes.c_void_p]
        cls.codec.ax_archive_binding_join_identity.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        cls.codec.ax_archive_binding_join_open.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        cls.codec.ax_archive_binding_decode_joined.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int32,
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

    def c_accept(self, frames: list[bytes], *, version: int = 3) -> bool:
        state = ctypes.create_string_buffer(self.codec.fixture_writer_bytes())
        begin = begin_v3() if version == 3 else begin_v2()
        for sequence, item in enumerate(frames):
            packet = bytearray(item)
            struct.pack_into("<I", packet, 36, sequence)
            if not self.codec.ax_archive_v2_accept(state, begin, bytes(packet)):
                return False
            if u32(item, 4) in (13, 11):
                self.assertEqual(self.codec.fixture_pending(state), 0)
        self.assertEqual(self.codec.fixture_pending(state), 0)
        return bool(self.codec.fixture_ended(state))

    def reject_both(self, frames: list[bytes]) -> None:
        stream, complete = finish(frames)
        with self.assertRaises(ValueError):
            scan_native(io.BytesIO(stream), decode_complete(complete))
        self.assertFalse(self.c_accept(frames))

    def test_valid_bound_stream_keeps_logical_tree_and_read_only_scope(self) -> None:
        frames = fixture()
        stream, complete = finish(frames)
        with tempfile.TemporaryDirectory(prefix="aspex-v3-readback-") as temporary:
            destination = Path(temporary) / "archive"
            summary = scan_native(
                io.BytesIO(stream), decode_complete(complete), destination=destination
            )
            self.assertTrue(summary["opened_handle_to_raw_slot_proven"])
            self.assertEqual(summary["handle_bindings"], 3)
            self.assertEqual(summary["guarantee_level"], "logical-tree")
            self.assertFalse(summary["raw_directory_end_proven"])
            self.assertFalse(summary["conversion_authorized"])
            self.assertFalse(summary["deletion_authorized"])
            rows = [
                json.loads(line)
                for line in (destination / "manifest.jsonl").read_text().splitlines()
            ]
            self.assertEqual(sum(row["kind"] == "file" for row in rows), 3)
            for row in rows:
                if row["kind"] == "file":
                    self.assertTrue(row["opened_handle_to_raw_slot_proven"])
                    self.assertEqual(len(bytes.fromhex(row["handle_binding_hex"])), 224)
            self.assertEqual(
                scan_native(
                    io.BytesIO(stream), decode_complete(complete), verify_payloads=destination
                ),
                summary,
            )
            input_file = Path(temporary) / "stream"
            input_file.write_bytes(stream)
            checked = subprocess.run(
                [str(self.executable), str(input_file)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(
                    os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1"
                ),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertTrue(self.c_accept(frames))
        # v4 retains the v3 state and adds the previous raw-slot index/token
        # (three words), then one writer word identifying a nested scope.
        self.assertEqual(self.codec.fixture_join_bytes(), 104 + 3 * ctypes.sizeof(ctypes.c_uint32))
        self.assertEqual(
            self.codec.fixture_writer_bytes(), 796 + 4 * ctypes.sizeof(ctypes.c_uint32)
        )

    def test_external_copy_and_verify_preserve_binding_evidence(self) -> None:
        stream, complete = finish(fixture())
        with tempfile.TemporaryDirectory(prefix="aspex-v3-copy-") as temporary:
            root = Path(temporary)
            mount = root / "mount"
            relative = Path("System/Maintenance") / decode_begin(begin_v3()).directory
            capture = mount / relative
            capture.mkdir(parents=True)
            (capture / "native.axs").write_bytes(stream)
            (capture / "complete.axc").write_bytes(complete)
            output = root / "backup"
            with patch("migration.msc_archive.separate_destination"):
                receipt = copy_backup(mount, relative, output)
            self.assertEqual(verify_backup(output, str(receipt["receipt_sha256"])), receipt)
            self.assertEqual((output / "native/00000003.dat").read_bytes(), b"")

    def test_v2_remains_unbound_and_cannot_absorb_a_new_binding(self) -> None:
        frames = v2_fixture(empty=True)
        stream, complete = v2_finish(frames, 4)
        summary = scan_native(io.BytesIO(stream), decode_complete(complete))
        self.assertFalse(summary["opened_handle_to_raw_slot_proven"])
        self.assertEqual(summary["schema"], "aspex.msc-native-summary.v2")
        self.assertTrue(self.c_accept(frames, version=2))
        binding = bytearray(next(item for item in fixture() if u32(item, 4) == 13))
        struct.pack_into("<I", binding, 0, 0x32434D41)
        frames.insert(5, bytes(binding))
        stream, complete = v2_finish(frames, 4)
        with self.assertRaises(ValueError):
            scan_native(io.BytesIO(stream), decode_complete(complete))
        self.assertFalse(self.c_accept(frames, version=2))

    def test_binding_is_required_once_immediately_after_each_open(self) -> None:
        frames = fixture()
        at = next(i for i, item in enumerate(frames) if u32(item, 4) == 13)
        cases = [frames[:at] + frames[at + 1 :], [*frames[:at], frames[at], *frames[at:]]]
        moved = list(frames)
        moved[at], moved[at + 1] = moved[at + 1], moved[at]
        cases.append(moved)
        moved = list(frames)
        moved[at], moved[at - 1] = moved[at - 1], moved[at]
        cases.append(moved)
        second = next(i for i in range(at + 1, len(frames)) if u32(frames[i], 4) == 13)
        swapped = list(frames)
        swapped[at] = frames[at][:560] + frames[second][560:]
        cases.append(swapped)
        cases.append(frames[:-1])
        cases.append([*frames, frames[at]])
        # The excluded active backing file has no OPEN and cannot acquire a binding.
        excluded = next(i for i, item in enumerate(frames) if u32(item, 4) == 8)
        extra = bytearray(frames[at])
        struct.pack_into("<I", extra, 8, u32(frames[excluded], 8))
        struct.pack_into("<I", extra, 12, u32(frames[excluded], 12))
        cases.append([*frames[: excluded + 1], bytes(extra), *frames[excluded + 1 :]])
        for index, case in enumerate(cases):
            with self.subTest(case=index):
                self.reject_both(case)

    def test_bound_frame_header_and_all_evidence_fields_are_checked(self) -> None:
        frames = fixture()
        at = next(i for i, item in enumerate(frames) if u32(item, 4) == 13)
        offsets = (0, 8, 12, 16, 20, 24, 28, 32, 40, 559)
        payload_offsets = (
            0,
            8,
            12,
            16,
            20,
            24,
            28,
            32,
            36,
            40,
            44,
            48,
            52,
            56,
            60,
            64,
            68,
            72,
            76,
            80,
            112,
            113,
            114,
            116,
            120,
            124,
            132,
            140,
            144,
            152,
            156,
            160,
            192,
            223,
        )
        for offset in (*offsets, *(560 + item for item in payload_offsets)):
            changed = bytearray(frames[at])
            changed[offset] ^= 1
            with self.subTest(offset=offset):
                self.reject_both([*frames[:at], bytes(changed), *frames[at + 1 :]])

    def test_binding_rejection_does_not_advance_or_modify_c_state(self) -> None:
        state = ctypes.create_string_buffer(self.codec.fixture_writer_bytes())
        for sequence, item in enumerate(fixture()):
            packet = bytearray(item)
            struct.pack_into("<I", packet, 36, sequence)
            if u32(item, 4) == 13:
                before = state.raw
                invalid = bytearray(packet)
                invalid[560 + 192] ^= 1
                self.assertEqual(
                    self.codec.ax_archive_v2_accept(state, begin_v3(), bytes(invalid)), 0
                )
                self.assertEqual(state.raw, before)
                self.assertEqual(
                    self.codec.ax_archive_v2_accept(state, begin_v3(), bytes(packet)), 1
                )
                self.assertEqual(self.codec.fixture_pending(state), 0)
                break
            self.assertEqual(self.codec.ax_archive_v2_accept(state, begin_v3(), bytes(packet)), 1)

    def test_disk_and_helper_versions_are_exact_pairs(self) -> None:
        for version in (1, 2, 3):
            for helper in (0x30000, 0x30001, 0x30002, 0x30003):
                data = bytearray(begin_v3())
                data[:8] = b"AXMSCAP" + str(version).encode()
                struct.pack_into("<I", data, 8, version)
                struct.pack_into("<I", data, 100, helper)
                struct.pack_into("<I", data, 252, zlib.crc32(data[:252]))
                valid = helper in {1: (0x30000,), 2: (0x30001, 0x30002), 3: (0x30003,)}[version]
                with self.subTest(version=version, helper=helper):
                    if valid:
                        self.assertEqual(decode_begin(bytes(data)).format, version)
                    else:
                        with self.assertRaises(ValueError):
                            decode_begin(bytes(data))

    def test_compact_join_owns_inputs_and_rejects_every_context_mutation(self) -> None:
        frames = fixture()
        raw = next(item[560:] for item in frames if u32(item, 4) == 9)
        opened = next(item[560:] for item in frames if u32(item, 4) == 10)
        binding = next(item[560:] for item in frames if u32(item, 4) == 13)
        identity = ctypes.create_string_buffer(self.codec.fixture_identity_bytes())
        context = ctypes.create_string_buffer(self.codec.fixture_join_bytes())
        raw_buffer = ctypes.create_string_buffer(raw)
        self.assertEqual(
            self.codec.ax_archive_binding_join_identity(raw_buffer, len(raw), identity, context), 0
        )
        ctypes.memset(raw_buffer, 0xA5, len(raw))
        prepared = context.raw
        bad_open = bytearray(opened)
        bad_open[8] ^= 1
        self.assertNotEqual(
            self.codec.ax_archive_binding_join_open(
                bytes(bad_open), len(bad_open), identity, context
            ),
            0,
        )
        self.assertEqual(context.raw, prepared)
        open_buffer = ctypes.create_string_buffer(opened)
        self.assertEqual(
            self.codec.ax_archive_binding_join_open(open_buffer, len(opened), identity, context), 0
        )
        ctypes.memset(open_buffer, 0x5A, len(opened))
        joined = context.raw
        expected = ctypes.create_string_buffer(132)
        self.assertEqual(
            self.codec.ax_archive_binding_decode(
                binding, len(binding), raw, len(raw), opened, len(opened), 3, expected
            ),
            0,
        )
        actual = ctypes.create_string_buffer(132)
        self.assertEqual(
            self.codec.ax_archive_binding_decode_joined(
                binding, len(binding), identity, context, 3, actual
            ),
            0,
        )
        self.assertEqual(actual.raw, expected.raw)
        rejected = ctypes.create_string_buffer(b"Z" * 132, 132)
        self.assertNotEqual(
            self.codec.ax_archive_binding_decode(
                binding, len(binding), raw, len(raw), opened, 0xFFFFFFFF, 3, rejected
            ),
            0,
        )
        self.assertEqual(rejected.raw, b"Z" * 132)
        for offset in range(len(joined)):
            changed = bytearray(joined)
            changed[offset] ^= 1
            output = ctypes.create_string_buffer(b"Z" * 132, 132)
            with self.subTest(context_byte=offset):
                self.assertNotEqual(
                    self.codec.ax_archive_binding_decode_joined(
                        binding, len(binding), identity, bytes(changed), 3, output
                    ),
                    0,
                )
                self.assertEqual(output.raw, b"Z" * 132)
        # Every defined integer, wire hash, and used name is fingerprinted.
        for offset in (*range(0, 48, 4), 48, 79, 80, 590):
            changed = bytearray(identity.raw)
            changed[offset] ^= 1
            output = ctypes.create_string_buffer(b"Z" * 132, 132)
            with self.subTest(identity_byte=offset):
                self.assertNotEqual(
                    self.codec.ax_archive_binding_decode_joined(
                        binding, len(binding), bytes(changed), context, 3, output
                    ),
                    0,
                )
                self.assertEqual(output.raw, b"Z" * 132)
        # The stage cannot accept a duplicate OPEN and failed preparation is atomic.
        self.assertNotEqual(
            self.codec.ax_archive_binding_join_open(opened, len(opened), identity, context), 0
        )
        self.assertEqual(context.raw, joined)
        identity_before = identity.raw
        bad_identity = bytes([raw[0] ^ 1]) + raw[1:]
        self.assertNotEqual(
            self.codec.ax_archive_binding_join_identity(
                bad_identity, len(bad_identity), identity, context
            ),
            0,
        )
        self.assertEqual((identity.raw, context.raw), (identity_before, joined))


if __name__ == "__main__":
    unittest.main()
