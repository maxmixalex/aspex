"""Original read-only descriptor/raw-slot association, separate from old receipts."""

from __future__ import annotations

import ctypes
import hashlib
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.msc_handle_binding import decode_handle_binding
from migration.msc_v2_records import decode_identity, decode_open
from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as host_command
from tests.test_msc_v2 import identity, open_record


def compile_command(output: Path) -> list[str]:
    return host_command(
        [
            "migration/src/archive_binding.c",
            "migration/src/archive_v2.c",
            "bootstrap/src/sha256.c",
            "migration/tests/archive_binding_test.c",
        ],
        (),
        output,
    )


def shared_compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O1",
        "-shared",
        "-fPIC",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        str(ROOT / "migration/include"),
        "-I",
        str(ROOT / "bootstrap/include"),
        str(ROOT / "migration/src/archive_binding.c"),
        str(ROOT / "migration/src/archive_v2.c"),
        str(ROOT / "bootstrap/src/sha256.c"),
        "-o",
        str(output),
    ]


def fixture() -> tuple[bytes, bytes, bytes]:
    raw = identity(0, 0, b"FILE.DAT", 30)
    opened = open_record(raw)
    selected = decode_identity(raw)
    observation = decode_open(opened, selected)
    descriptor = observation.alias_result
    data = bytearray(224)
    data[:8] = b"AXHNDL01"
    table, count, thread = 0x1A704, 8, 0xA3C4
    values = (
        224,
        1,
        19148,
        0,
        3,
        descriptor,
        table,
        count,
        table + 44 * descriptor,
        thread,
        0x1F84C,
        0x4D555445,
        1,
        thread,
        selected.sfn_slot,
        selected.slots[0].token_low,
        selected.slots[0].token_high,
    )
    struct.pack_into("<17I", data, 8, *values)
    data[80:112] = selected.slots[0].raw
    data[112:115] = bytes((1, selected.slots[0].token_high >> 12, 1))
    struct.pack_into("<I", data, 112 + 28, selected.slots[0].token_low)
    struct.pack_into("<I", data, 112 + 32, selected.slots[0].token_high & 4095)
    struct.pack_into("<I", data, 112 + 40, 30)
    data[160:192] = selected.sha256
    data[192:224] = hashlib.sha256(opened).digest()
    return bytes(data), raw, opened


class ArchiveBinding(unittest.TestCase):
    def test_c_codec_matches_independent_python_record(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-binding-parity-") as temporary:
            library = Path(temporary) / "binding.so"
            compiled = subprocess.run(
                shared_compile_command(library), capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            codec = ctypes.CDLL(str(library))
            codec.ax_archive_binding_decode.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_int32,
                ctypes.c_void_p,
            ]
            codec.ax_archive_binding_encode.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_void_p,
            ]
            data, raw, opened = fixture()
            snapshot = ctypes.create_string_buffer(132)
            self.assertEqual(
                codec.ax_archive_binding_decode(
                    data, len(data), raw, len(raw), opened, len(opened), 3, snapshot
                ),
                0,
            )
            output = ctypes.create_string_buffer(224)
            written = ctypes.c_uint32()
            self.assertEqual(
                codec.ax_archive_binding_encode(
                    raw, len(raw), opened, len(opened), snapshot, output, 224, ctypes.byref(written)
                ),
                0,
            )
            self.assertEqual((written.value, output.raw), (224, data))

    def test_native_codec_rejects_descriptor_and_owner_redirection(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-archive-binding-") as temporary:
            executable = Path(temporary) / "binding"
            result = subprocess.run(
                compile_command(executable), capture_output=True, text=True, check=False
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            checked = subprocess.run(
                [str(executable)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_independent_decoder_requires_all_three_exact_sources(self) -> None:
        data, raw, opened = fixture()
        selected = decode_identity(raw)
        observation = decode_open(opened, selected)
        bound = decode_handle_binding(data, selected, observation, 3)
        self.assertEqual(bound.descriptor, observation.alias_result)
        for at in (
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
        ):
            changed = bytearray(data)
            changed[at] ^= 1
            with self.subTest(offset=at), self.assertRaises(ValueError):
                decode_handle_binding(bytes(changed), selected, observation, 3)
        with self.assertRaises(ValueError):
            decode_handle_binding(data, selected, observation, 2)
        self.assertFalse(observation.manifest()["opened_handle_to_raw_slot_proven"])


if __name__ == "__main__":
    unittest.main()
