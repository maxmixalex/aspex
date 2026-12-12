"""Independent Python/C wire agreement plus exact-extent sanitizer contracts."""

from __future__ import annotations

import ctypes
import hashlib
import os
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from migration.check_archive_v2 import compile_command, shared_compile_command
from migration.msc_v2_records import (
    decode_end,
    decode_identity,
    decode_open,
    decode_scope,
    decode_seal,
    derive_lfn,
    short_alias,
)
from tests.test_msc_v2 import (
    end_record,
    identity,
    open_record,
    raw_lfn,
    raw_sfn,
    scope_record,
    seal_record,
)

U32 = ctypes.c_uint32
I32 = ctypes.c_int32


class Identity(ctypes.Structure):
    _fields_ = [
        ("ordinal", U32),
        ("size", U32),
        ("attributes", U32),
        ("sfn_slot", U32),
        ("slot_count", U32),
        ("boundary_kind", U32),
        ("chain_status", U32),
        ("token_low", U32),
        ("token_high", U32),
        ("long_bytes", U32),
        ("alias_bytes", U32),
        ("lfn_reason", U32),
        ("sha256", ctypes.c_uint8 * 32),
        ("long_name", ctypes.c_uint8 * 510),
        ("alias_name", ctypes.c_uint8 * 30),
    ]


class Names(ctypes.Structure):
    _fields_ = [
        ("chain_status", U32),
        ("reason", U32),
        ("long_bytes", U32),
        ("alias_bytes", U32),
        ("long_name", ctypes.c_uint8 * 510),
        ("alias_name", ctypes.c_uint8 * 30),
    ]


class Open(ctypes.Structure):
    _fields_ = [
        ("long_attempted", U32),
        ("long_result", I32),
        ("alias_attempted", U32),
        ("alias_result", I32),
        ("selected_kind", U32),
    ]


class Scope(ctypes.Structure):
    _fields_ = [("descriptor", I32), ("sha256", ctypes.c_uint8 * 32)]


class Slot(ctypes.Structure):
    _fields_ = [
        ("index", U32),
        ("role", U32),
        ("token_low", U32),
        ("token_high", U32),
        ("raw", ctypes.c_uint8 * 32),
    ]


def damaged(data: bytes) -> list[bytes]:
    return [data[:i] + bytes((data[i] ^ 1,)) + data[i + 1 :] for i in range(len(data))]


def buffer(data: bytes) -> ctypes.Array[ctypes.c_char]:
    return ctypes.create_string_buffer(data, len(data))


class ArchiveV2CodecTests(unittest.TestCase):
    temporary: tempfile.TemporaryDirectory[str]
    code: ctypes.CDLL
    sanitizer_binary: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-archive-v2-")
        cls.addClassCleanup(cls.temporary.cleanup)
        folder = Path(cls.temporary.name)
        shared = folder / "codec.so"
        subprocess.run(shared_compile_command(shared), check=True, capture_output=True)
        cls.sanitizer_binary = folder / "sanitizer"
        subprocess.run(compile_command(cls.sanitizer_binary), check=True, capture_output=True)
        cls.code = ctypes.CDLL(str(shared))
        pointer = ctypes.c_void_p
        signatures = {
            "identity_decode": [pointer, U32, pointer],
            "open_decode": [pointer, U32, pointer, pointer],
            "scope_decode": [pointer, U32, pointer],
            "end_decode": [pointer, U32, pointer, U32, U32],
            "seal_decode": [pointer, U32, pointer, U32, U32, U32],
            "classify": [pointer, pointer, U32, pointer],
            "identity_encode": [U32, pointer, pointer, U32, U32, pointer, U32, pointer],
            "open_encode": [pointer, pointer, pointer, U32, pointer],
            "scope_encode": [I32, pointer, U32, pointer],
            "end_encode": [pointer, U32, U32, pointer, U32, pointer],
            "seal_encode": [pointer, U32, U32, U32, pointer, U32, pointer],
        }
        for name, arguments in signatures.items():
            function = getattr(cls.code, "ax_archive_v2_" + name)
            function.argtypes = arguments
            function.restype = I32

    def check_identity(self, data: bytes) -> Identity | None:
        output = Identity()
        ctypes.memset(ctypes.byref(output), 0xA5, ctypes.sizeof(output))
        before = bytes(output)
        status = int(
            self.code.ax_archive_v2_identity_decode(buffer(data), len(data), ctypes.byref(output))
        )
        try:
            expected = decode_identity(data)
        except ValueError:
            self.assertNotEqual(status, 0, data.hex())
            self.assertEqual(bytes(output), before)
            return None
        self.assertEqual(status, 0, data.hex())
        self.assertEqual(
            (output.ordinal, output.size, output.attributes, output.sfn_slot, output.slot_count),
            (
                expected.ordinal,
                expected.size,
                expected.attributes,
                expected.sfn_slot,
                len(expected.slots),
            ),
        )
        self.assertEqual((output.token_low, output.token_high), expected.slots[0].token)
        self.assertEqual(output.boundary_kind, expected.boundary_kind)
        self.assertEqual(output.chain_status, expected.chain_status)
        self.assertEqual(bytes(output.long_name[: output.long_bytes]), expected.long_name)
        self.assertEqual(bytes(output.alias_name[: output.alias_bytes]), expected.alias_name)
        self.assertEqual(bytes(output.sha256), expected.sha256)
        return output

    def check_open(self, data: bytes, raw_id: bytes, decoded_id: Identity) -> Open | None:
        output = Open()
        ctypes.memset(ctypes.byref(output), 0xA5, ctypes.sizeof(output))
        before = bytes(output)
        status = int(
            self.code.ax_archive_v2_open_decode(
                buffer(data), len(data), ctypes.byref(decoded_id), ctypes.byref(output)
            )
        )
        try:
            expected = decode_open(data, decode_identity(raw_id))
        except ValueError:
            self.assertNotEqual(status, 0, data.hex())
            self.assertEqual(bytes(output), before)
            return None
        self.assertEqual(status, 0, data.hex())
        self.assertEqual(
            (
                output.long_attempted,
                output.long_result,
                output.alias_attempted,
                output.alias_result,
                output.selected_kind,
            ),
            (
                expected.long_attempted,
                expected.long_result,
                expected.alias_attempted,
                expected.alias_result,
                expected.selected_kind,
            ),
        )
        return output

    def test_c_sanitizer_exact_extents_and_failure_atomicity(self) -> None:
        result = subprocess.run(
            [str(self.sanitizer_binary)],
            capture_output=True,
            text=True,
            env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS", result.stdout)

    def test_identity_boundaries_mutations_and_independent_python_output(self) -> None:
        fixtures = [identity(0, 0, b"A", 0), identity(65535, 0x03FFFFFE, b"LAST.BIN", 0x7FFFFFFF)]
        for units in (1, 13, 14, 254, 255):
            name = "\ueeee" * units
            count = (units + 12) // 13
            fixtures.extend(
                identity(4, count + outer, b"APXHAP~1.HPA", 30, long_name=name) for outer in (0, 3)
            )
        fixtures += [
            identity(1, 4, b"BAD~1.HPA", 30, long_name="\ueeee", malformed=True),
            identity(2, 5, b"\xe5FILE.HPA", 1, first=5),
            identity(3, 6, b"UTF~1.HPA", 1, long_name="\ud800X\udfff"),
        ]
        for raw in fixtures:
            with self.subTest(bytes=len(raw), prefix=raw[:32].hex()):
                item = self.check_identity(raw)
                self.assertIsNotNone(item)
                for changed in damaged(raw):
                    self.check_identity(changed)
                for length in range(0, len(raw), 47):
                    self.check_identity(raw[:length])
                self.check_identity(raw + b"\0")
        # Both same-name observations remain distinct; content equality is irrelevant.
        left = self.check_identity(identity(0, 3, b"ONE~1.HPA", 30, long_name="\ueeee"))
        right = self.check_identity(identity(1, 8, b"TWO~1.HPA", 30, long_name="\ueeee"))
        assert left is not None and right is not None
        self.assertEqual(bytes(left.long_name), bytes(right.long_name))
        self.assertNotEqual(bytes(left.sha256), bytes(right.sha256))
        self.assertNotEqual(left.sfn_slot, right.sfn_slot)

    def test_classify_raw_lfn_padding_headers_and_redundant_slots(self) -> None:
        sfn = raw_sfn(b"ASPEX.HPA", 30)
        chains = [
            [],
            raw_lfn(sfn, "\ueeee"),
            raw_lfn(sfn, "X" * 13),
            raw_lfn(sfn, "X" * 255),
            raw_lfn(sfn, "bad/name"),
            raw_lfn(sfn, "trail."),
        ]
        for chain in tuple(chains[1:]):
            for i in (0, 11, 12, 13, 26, 27):
                first = bytearray(chain[0])
                first[i] ^= 1
                chains.append([bytes(first), *chain[1:]])
        redundant = raw_lfn(sfn, "X" * 14)
        first, last = bytearray(redundant[0]), bytearray(redundant[1])
        for i, at in enumerate((1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30)):
            struct.pack_into("<H", first, at, ord("X") if i == 0 else 0 if i == 1 else 0xFFFF)
            struct.pack_into("<H", last, at, 0xFFFF)
        chains.append([bytes(first), bytes(last)])
        for chain in chains:
            buffers = [buffer(raw) for raw in chain]
            pointers = (ctypes.c_void_p * len(buffers))(*[ctypes.addressof(raw) for raw in buffers])
            names = Names()
            status = int(
                self.code.ax_archive_v2_classify(
                    buffer(sfn), pointers, len(chain), ctypes.byref(names)
                )
            )
            self.assertEqual(status, 0)
            classification, long_name, _ = derive_lfn(sfn, tuple(chain))
            self.assertEqual(names.chain_status, classification)
            self.assertEqual(bytes(names.long_name[: names.long_bytes]), long_name)
            self.assertEqual(bytes(names.alias_name[: names.alias_bytes]), short_alias(sfn))

    def test_open_exact_not_found_fallback_and_byte_mutations(self) -> None:
        for raw_id in (
            identity(0, 0, b"SFN.HPA", 30),
            identity(0, 25, b"LFN~1.HPA", 30, long_name="\ueeee" * 255),
            identity(0, 4, b"BAD~1.HPA", 30, long_name="long", malformed=True),
        ):
            item = self.check_identity(raw_id)
            assert item is not None
            for fallback in (False, True):
                raw = open_record(raw_id, fallback=fallback)
                decoded = self.check_open(raw, raw_id, item)
                self.assertIsNotNone(decoded)
                for changed in damaged(raw):
                    self.check_open(changed, raw_id, item)
                for length in range(0, len(raw), 29):
                    self.check_open(raw[:length], raw_id, item)

    def test_fixed_records_bind_actual_scope_and_identity(self) -> None:
        raw_scope = scope_record()
        scope = Scope()
        self.assertEqual(
            self.code.ax_archive_v2_scope_decode(buffer(raw_scope), 67, ctypes.byref(scope)), 0
        )
        self.assertEqual(bytes(scope.sha256), hashlib.sha256(raw_scope).digest())
        for raw in [*damaged(raw_scope), *(raw_scope[:n] for n in range(67))]:
            output = Scope()
            status = int(
                self.code.ax_archive_v2_scope_decode(buffer(raw), len(raw), ctypes.byref(output))
            )
            try:
                expected = decode_scope(raw)
            except ValueError:
                self.assertNotEqual(status, 0)
            else:
                self.assertEqual(status, 0)
                self.assertEqual(output.descriptor, expected.descriptor)
                self.assertEqual(bytes(output.sha256), expected.sha256)
        raw_end = end_record(8, 13)
        for raw in [raw_end, *damaged(raw_end), *(raw_end[:n] for n in range(80))]:
            status = int(
                self.code.ax_archive_v2_end_decode(
                    buffer(raw), len(raw), ctypes.byref(scope), 8, 13
                )
            )
            try:
                decode_end(raw, decode_scope(raw_scope), 8, 13)
            except ValueError:
                self.assertNotEqual(status, 0)
            else:
                self.assertEqual(status, 0)
        for content, excluded in ((b"", False), (b"A" * 30, False), (b"", True)):
            raw_id = identity(0, 3, b"CONTENT.BIN", len(content) if not excluded else 1000)
            item = self.check_identity(raw_id)
            assert item is not None
            raw_seal = seal_record(raw_id, content, excluded=excluded)
            for raw in [raw_seal, *damaged(raw_seal), *(raw_seal[:n] for n in range(64))]:
                status = int(
                    self.code.ax_archive_v2_seal_decode(
                        buffer(raw),
                        len(raw),
                        ctypes.byref(item),
                        len(content),
                        zlib.crc32(content),
                        excluded,
                    )
                )
                try:
                    decode_seal(
                        raw,
                        decode_identity(raw_id),
                        len(content),
                        zlib.crc32(content),
                        excluded=excluded,
                    )
                except ValueError:
                    self.assertNotEqual(status, 0)
                else:
                    self.assertEqual(status, 0)

    def test_encoders_reproduce_independent_python_wires_and_short_outputs(self) -> None:
        self.assertEqual(ctypes.sizeof(Slot), 48)
        raw_id = identity(2, 25, b"APXHAP~1.HPA", 30, long_name="\ueeee" * 255)
        item = self.check_identity(raw_id)
        assert item is not None
        count = (len(raw_id) - 96) // 48
        slots = (Slot * count)(
            *[Slot.from_buffer_copy(raw_id[96 + i * 48 : 144 + i * 48]) for i in range(count)]
        )
        output = buffer(b"\xa5" * 1152)
        written = U32(99)
        self.assertEqual(
            self.code.ax_archive_v2_identity_encode(
                2,
                buffer(raw_id[32:72]),
                slots,
                count,
                item.boundary_kind,
                output,
                1152,
                ctypes.byref(written),
            ),
            0,
        )
        self.assertEqual(bytes(output)[: written.value], raw_id)
        raw_open = open_record(raw_id)
        opened = self.check_open(raw_open, raw_id, item)
        assert opened is not None
        self.assertEqual(
            self.code.ax_archive_v2_open_encode(
                ctypes.byref(item), ctypes.byref(opened), output, 1152, ctypes.byref(written)
            ),
            0,
        )
        self.assertEqual(bytes(output)[: written.value], raw_open)
        for capacity in range(len(raw_open)):
            before = bytes(output)
            self.assertNotEqual(
                self.code.ax_archive_v2_open_encode(
                    ctypes.byref(item),
                    ctypes.byref(opened),
                    output,
                    capacity,
                    ctypes.byref(written),
                ),
                0,
            )
            self.assertEqual(written.value, 0)
            self.assertEqual(bytes(output), before)
        self.assertEqual(
            self.code.ax_archive_v2_scope_encode(3, output, 1152, ctypes.byref(written)), 0
        )
        self.assertEqual(bytes(output)[: written.value], scope_record())
        scope = Scope()
        self.assertEqual(self.code.ax_archive_v2_scope_decode(output, 67, ctypes.byref(scope)), 0)
        self.assertEqual(
            self.code.ax_archive_v2_end_encode(
                ctypes.byref(scope), 3, item.sfn_slot, output, 1152, ctypes.byref(written)
            ),
            0,
        )
        self.assertEqual(bytes(output)[: written.value], end_record(3, item.sfn_slot))
        content = b"X" * 30
        self.assertEqual(
            self.code.ax_archive_v2_seal_encode(
                ctypes.byref(item), 30, zlib.crc32(content), 0, output, 1152, ctypes.byref(written)
            ),
            0,
        )
        self.assertEqual(bytes(output)[: written.value], seal_record(raw_id, content))


if __name__ == "__main__":
    unittest.main()
