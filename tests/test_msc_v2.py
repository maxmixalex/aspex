"""Adversarial archive-v2 fixtures, including colliding original name projections."""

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
from migration.msc_v2_records import (
    LFN_OFFSETS,
    NOT_FOUND,
    decode_identity,
    decode_open,
    decode_scope,
    derive_lfn,
)
from tests.test_msc_archive import begin as old_begin
from tests.test_msc_archive import fixture as old_fixture


def begin_v2() -> bytes:
    data = bytearray(old_begin())
    data[:8] = b"AXMSCAP2"
    struct.pack_into("<I", data, 8, 2)
    struct.pack_into("<I", data, 100, 0x30001)
    struct.pack_into("<I", data, 252, zlib.crc32(data[:252]))
    return bytes(data)


def raw_sfn(name: bytes, size: int, *, first: int | None = None) -> bytes:
    base, _, extension = name.partition(b".")
    result = bytearray(32)
    result[:11] = base.ljust(8, b" ") + extension.ljust(3, b" ")
    if first is not None:
        result[0] = first
    result[11] = 0x20
    struct.pack_into("<I", result, 28, size)
    return bytes(result)


def raw_lfn(sfn: bytes, name: str) -> list[bytes]:
    checksum = 0
    for value in sfn[:11]:
        checksum = ((checksum >> 1) | ((checksum & 1) << 7)) + value
        checksum &= 255
    encoded = name.encode("utf-16le", "surrogatepass")
    units = list(struct.unpack("<" + "H" * (len(encoded) // 2), encoded))
    count = (len(units) + 12) // 13
    if len(units) % 13:
        units.append(0)
        units += [0xFFFF] * (13 * count - len(units))
    result = []
    for index in range(count):
        slot = bytearray(32)
        slot[0] = index + 1 | (0x40 if index + 1 == count else 0)
        slot[11:14] = bytes((15, 0, checksum))
        for offset, value in zip(LFN_OFFSETS, units[13 * index : 13 * (index + 1)], strict=True):
            struct.pack_into("<H", slot, offset, value)
        result.append(bytes(slot))
    return result


def identity(
    ordinal: int,
    slot: int,
    name: bytes,
    size: int,
    *,
    long_name: str = "",
    malformed: bool = False,
    first: int | None = None,
) -> bytes:
    sfn = raw_sfn(name, size, first=first)
    lfn = raw_lfn(sfn, long_name) if long_name else []
    if malformed:
        damaged = bytearray(lfn[0])
        damaged[13] ^= 1
        lfn[0] = bytes(damaged)
    chain_status = 3 if malformed else 2 if lfn else 1
    name_units = len(long_name.encode("utf-16le", "surrogatepass")) // 2 if chain_status == 2 else 0
    boundary = 1 if slot == len(lfn) else 2
    count = 1 + len(lfn) + (boundary == 2)
    result = bytearray(96)
    result[:4] = b"AXI2"
    struct.pack_into("<7I", result, 4, 96 + 48 * count, ordinal, 0, slot, count, 3, chain_status)
    result[32] = 0x20
    struct.pack_into("<I", result, 36, size)
    struct.pack_into("<I", result, 44, slot + 1)
    result[48:64] = name.ljust(16, b"\0")
    struct.pack_into("<2I", result, 64, 100 + slot // 16, slot % 16 * 32)
    struct.pack_into("<3I", result, 72, name_units, 1, boundary)
    raw = [(1, sfn), *((2, item) for item in lfn)]
    if boundary == 2:
        outer = bytearray(32)
        outer[0] = 0xE5
        raw.append((3, bytes(outer)))
    for index, (role, item) in enumerate(raw):
        position = slot - index
        result += struct.pack("<4I", position, role, 100 + position // 16, position % 16 * 32)
        result += item
    return bytes(result)


def open_record(raw_identity: bytes, *, fallback: bool = True) -> bytes:
    item = decode_identity(raw_identity)
    long_name, alias_name = item.long_name, item.alias_name
    attempted = bool(long_name)
    use_alias = not attempted or fallback
    selected = alias_name if use_alias else long_name
    result = bytearray(80)
    result[:4] = b"AXO2"
    struct.pack_into("<I", result, 4, 80 + len(long_name) + len(alias_name) + len(selected))
    result[8:40] = hashlib.sha256(raw_identity).digest()
    struct.pack_into(
        "<IiIi6I",
        result,
        40,
        attempted,
        NOT_FOUND if attempted and fallback else 4 if attempted else 0,
        use_alias,
        4 if use_alias else 0,
        2 if use_alias else 1,
        len(long_name),
        len(alias_name),
        len(selected),
        1,
        0,
    )
    return bytes(result) + long_name + alias_name + selected


def scope_record() -> bytes:
    return struct.pack("<4s9I24s3s", b"AXD2", 67, 0, 1, 19148, 3, 3, 1, 1, 1, bytes(24), b"*.*")


def seal_record(raw_identity: bytes, content: bytes, *, excluded: bool = False) -> bytes:
    return hashlib.sha256(raw_identity).digest() + struct.pack(
        "<8I",
        len(content),
        zlib.crc32(content),
        0,
        0,
        0,
        (len(raw_identity) - 96) // 48,
        1,
        12 if excluded else 7,
    )


def end_record(count: int, last_slot: int) -> bytes:
    return (
        struct.pack("<4s7I", b"AXE2", 80, 0, count, last_slot, 0xF030501F, 0, 1)
        + hashlib.sha256(scope_record()).digest()
        + struct.pack("<I12s", 1, bytes(12))
    )


def frame(
    kind: int,
    ordinal: int,
    data: bytes = b"",
    *,
    total: int | None = None,
    offset: int = 0,
    attributes: int = 0x20,
) -> bytes:
    return (
        struct.pack(
            "<8IiI520s",
            0x32434D41,
            kind,
            ordinal,
            len(data) if total is None else total,
            offset,
            len(data),
            attributes,
            0,
            0,
            0,
            bytes(520),
        )
        + data
    )


def finish(frames: list[bytes], count: int, header: bytes | None = None) -> tuple[bytes, bytes]:
    numbered = [
        item[:36] + struct.pack("<I", index) + item[40:] for index, item in enumerate(frames)
    ]
    stream = (begin_v2() if header is None else header) + b"".join(numbered)
    complete = bytearray(96)
    complete[:8] = b"AXMSEND2"
    struct.pack_into("<6I", complete, 8, 2, 96, len(stream), len(frames), count, 1)
    complete[32:64] = hashlib.sha256(stream).digest()
    struct.pack_into("<I", complete, 64, 13)
    complete[68:84] = bytes(range(1, 17))
    struct.pack_into("<I", complete, 92, zlib.crc32(complete[:92]))
    return stream, bytes(complete)


def fixture(
    *,
    payload: bytes = b"same content at two locations!",
    empty: bool = False,
    backing_bytes: int = 69632,
) -> list[bytes]:
    frames = [
        frame(6, 0, bytes(400), attributes=2),
        frame(7, 0, begin_v2()[64:160], attributes=1),
        frame(12, 0, scope_record(), attributes=1),
    ]
    for ordinal, slot, name in ((0, 3, b"\xee\xff~1.HPA"), (1, 8, b"\xee\xffeOE_~1.HPA")):
        raw = identity(ordinal, slot, name, len(payload), long_name="\ueeee")
        frames += [
            frame(9, ordinal, raw, total=len(payload)),
            frame(10, ordinal, open_record(raw), total=len(payload)),
        ]
        for at in range(0, max(1, len(payload)), 4096):
            frames.append(frame(1, ordinal, payload[at : at + 4096], total=len(payload), offset=at))
        frames.append(
            frame(11, ordinal, seal_record(raw, payload), total=len(payload), offset=len(payload))
        )
    raw = identity(2, 20, b"ASPEXUSB.DAT", backing_bytes)
    frames += [
        frame(9, 2, raw, total=backing_bytes),
        frame(8, 2, total=backing_bytes),
        frame(11, 2, seal_record(raw, b"", excluded=True), total=backing_bytes),
    ]
    if empty:
        raw = identity(3, 25, b"EMPTY.DAT", 0)
        frames += [
            frame(9, 3, raw, total=0),
            frame(10, 3, open_record(raw), total=0),
            frame(1, 3, total=0),
            frame(11, 3, seal_record(raw, b""), total=0),
        ]
    frames.append(
        frame(
            2, 4 if empty else 3, end_record(4 if empty else 3, 25 if empty else 20), attributes=0
        )
    )
    return frames


class MSCV2Tests(unittest.TestCase):
    def test_name_and_content_collisions_keep_both_raw_identities_and_payloads(self) -> None:
        frames = fixture()
        stream, complete = finish(frames, 3)
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "native"
            result = scan_native(
                io.BytesIO(stream), decode_complete(complete), destination=destination
            )
            rows = [
                json.loads(line)
                for line in (destination / "manifest.jsonl").read_text().splitlines()
            ]
            self.assertEqual(rows[0]["derived_long_name_utf16_hex"], "eeee")
            self.assertEqual(rows[1]["derived_long_name_utf16_hex"], "eeee")
            self.assertNotEqual(rows[0]["sfn_slot"], rows[1]["sfn_slot"])
            self.assertNotEqual(rows[0]["raw_identity_sha256"], rows[1]["raw_identity_sha256"])
            self.assertNotEqual(
                rows[0]["selected_open_path_utf16_hex"], rows[1]["selected_open_path_utf16_hex"]
            )
            self.assertEqual(rows[0]["sha256"], rows[1]["sha256"])
            self.assertEqual(
                (destination / "00000000.dat").read_bytes(),
                (destination / "00000001.dat").read_bytes(),
            )
            self.assertFalse(result["conversion_authorized"])
            self.assertFalse(result["opened_handle_to_raw_slot_proven"])
            self.assertFalse(result["raw_directory_end_proven"])
            self.assertEqual(result["enumeration_completion"], "original-findnext-sentinel")
            self.assertEqual(
                scan_native(
                    io.BytesIO(stream), decode_complete(complete), verify_payloads=destination
                ),
                result,
            )
            (destination / "00000001.dat").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "readback"):
                scan_native(
                    io.BytesIO(stream), decode_complete(complete), verify_payloads=destination
                )

    def test_large_and_empty_files_partial_host_reads_and_external_backup(self) -> None:
        class Partial(io.BytesIO):
            def read(self, size: int | None = -1) -> bytes:
                return super().read(min(size, 7) if size is not None and size >= 0 else 7)

        stream, complete = finish(fixture(payload=bytes(range(256)) * 21, empty=True), 4)
        reference = scan_native(io.BytesIO(stream), decode_complete(complete))
        self.assertEqual(scan_native(Partial(stream), decode_complete(complete)), reference)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mount = root / "mount"
            relative = Path("System/Maintenance") / decode_begin(begin_v2()).directory
            capture = mount / relative
            capture.mkdir(parents=True)
            (capture / "native.axs").write_bytes(stream)
            (capture / "complete.axc").write_bytes(complete)
            output = root / "backup"
            with patch("migration.msc_archive.separate_destination"):
                result = copy_backup(mount, relative, output)
            self.assertEqual(verify_backup(output, str(result["receipt_sha256"])), result)
            self.assertEqual((output / "native/00000003.dat").read_bytes(), b"")

    def test_mixed_formats_unknown_helper_and_nonzero_legacy_names_fail(self) -> None:
        frames = fixture()
        for offset, value in ((0, 0x31434D41), (28, 2), (40, 1), (24, 256)):
            changed = bytearray(frames[5])
            struct.pack_into("<I", changed, offset, value)
            modified = [*frames[:5], bytes(changed), *frames[6:]]
            stream, complete = finish(modified, 3)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                scan_native(io.BytesIO(stream), decode_complete(complete))
        for version in (0x30000, 0x30002):
            header = bytearray(begin_v2())
            struct.pack_into("<I", header, 100, version)
            struct.pack_into("<I", header, 252, zlib.crc32(header[:252]))
            with self.assertRaises(ValueError):
                decode_begin(bytes(header))
        for old_header in (old_begin(),):
            stream, complete = finish(frames, 3, old_header)
            with self.assertRaisesRegex(ValueError, "Mixed"):
                scan_native(io.BytesIO(stream), decode_complete(complete))
        old_stream, old_complete, _ = old_fixture()
        self.assertEqual(
            scan_native(io.BytesIO(old_stream), decode_complete(old_complete))["schema"],
            "aspex.msc-native-summary.v1",
        )

    def test_missing_seals_duplicate_positions_bad_end_and_changed_close_fail(self) -> None:
        original = fixture()
        variants = [original[:6] + original[7:], [*original[:7], original[3], *original[7:]]]
        for frame_index, offset, value in (
            (7, 560 + 16, 3),
            (7, 560 + 64, 101),
            (6, 560 + 44, 1),
            (6, 560 + 48, 1),
            (6, 560 + 60, 12),
            (13, 560 + 60, 7),
            (14, 560 + 20, 0),
            (14, 560 + 24, 1),
            (14, 560 + 16, 19),
        ):
            changed = bytearray(original[frame_index])
            struct.pack_into("<I", changed, offset, value)
            variants.append([*original[:frame_index], bytes(changed), *original[frame_index + 1 :]])
        for frames in variants:
            stream, complete = finish(frames, 3)
            with self.subTest(frames=len(frames)), self.assertRaises(ValueError):
                scan_native(io.BytesIO(stream), decode_complete(complete))

        for repeat_slot in (True, False):
            raw = bytearray(identity(1, 3 if repeat_slot else 8, b"TWO.HPA", 30, long_name="x"))
            if not repeat_slot:
                # Keep a valid second slot/alias but reuse the first SFN location.
                struct.pack_into("<2I", raw, 64, 100, 96)
                struct.pack_into("<2I", raw, 104, 100, 96)
            replacement_identity = bytes(raw)
            payload = b"same content at two locations!"
            self.assertEqual(len(payload), 30)
            replacement = [
                frame(9, 1, replacement_identity, total=30),
                frame(10, 1, open_record(replacement_identity), total=30),
                frame(1, 1, payload, total=30),
                frame(11, 1, seal_record(replacement_identity, payload), total=30, offset=30),
            ]
            stream, complete = finish([*original[:7], *replacement, *original[11:]], 3)
            with self.assertRaisesRegex(ValueError, "Repeated raw SFN"):
                scan_native(io.BytesIO(stream), decode_complete(complete))

    def test_raw_record_bounds_and_classification_cannot_be_forged(self) -> None:
        raw = identity(0, 3, b"ONE.HPA", 30, long_name="\ueeee")
        for count in range(len(raw)):
            with self.assertRaises(ValueError):
                decode_identity(raw[:count])
        for offset, value in (
            (16, 0xFFFFFFFF),
            (20, 23),
            (24, 1),
            (28, 3),
            (72, 0),
            (80, 1),
            (84, 1),
            (96 + 12, 0x80000000),
        ):
            damaged = bytearray(raw)
            struct.pack_into("<I", damaged, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                decode_identity(bytes(damaged))
        malformed = identity(0, 3, b"ONE.HPA", 30, long_name="\ueeee", malformed=True)
        item = decode_identity(malformed)
        self.assertEqual(item.chain_status, 3)
        self.assertFalse(item.long_name)
        observed = decode_open(open_record(malformed), item)
        self.assertEqual((observed.long_attempted, observed.alias_attempted), (0, 1))
        start = decode_identity(identity(0, 0, b"ZERO.DAT", 0))
        self.assertEqual((start.boundary_kind, len(start.slots)), (1, 1))
        normalized = decode_identity(identity(0, 0, b"\xe5.DAT", 0, first=5))
        self.assertEqual(normalized.slots[0].raw[0], 5)
        self.assertEqual(normalized.alias_name[:2], b"\xe5\0")

    def test_lfn_maximum_and_malformed_padding_remain_raw_unresolved(self) -> None:
        raw = identity(0, 20, b"LONG.DAT", 1, long_name="x" * 255)
        item = decode_identity(raw)
        self.assertEqual((len(item.slots), len(item.long_name)), (21, 510))
        sfn = raw_sfn(b"ONE.DAT", 1)
        lfn = raw_lfn(sfn, "prefix")
        for field, replacement in ((LFN_OFFSETS[0], 0xFFFF), (LFN_OFFSETS[7], ord("x")), (26, 1)):
            damaged = bytearray(lfn[0])
            struct.pack_into("<H", damaged, field, replacement)
            self.assertEqual(derive_lfn(sfn, (bytes(damaged),))[0], 3)
        for name in (".", "..", "trailing.", "a/b", "\0bad", "x" * 256):
            self.assertEqual(derive_lfn(sfn, tuple(raw_lfn(sfn, name)))[0], 3)
        self.assertEqual(
            derive_lfn(sfn, tuple(raw_lfn(sfn, "x" * 13)))[1], ("x" * 13).encode("utf-16le")
        )

    def test_open_attempts_and_scope_metadata_are_exact_observations(self) -> None:
        raw = identity(0, 3, b"ONE.HPA", 30, long_name="\ueeee")
        item = decode_identity(raw)
        normal = open_record(raw, fallback=False)
        self.assertEqual(decode_open(normal, item).selected_kind, 1)
        for offset, value in (
            (40, 0),
            (44, 0xF030500D),
            (48, 0),
            (52, 0xFFFFFFFF),
            (56, 1),
            (72, 2),
            (76, 1),
        ):
            damaged = bytearray(open_record(raw))
            struct.pack_into("<I", damaged, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                decode_open(bytes(damaged), item)
        for offset in (12, 24, 28, 36, 40):
            damaged = bytearray(scope_record())
            struct.pack_into("<I", damaged, offset, 0xFFFFFFFF)
            with self.assertRaises(ValueError):
                decode_scope(bytes(damaged))

    def test_content_or_stream_corruption_and_failed_flush_do_not_complete(self) -> None:
        frames = fixture()
        damaged = bytearray(frames[5])
        damaged[-1] ^= 1
        frames[5] = bytes(damaged)
        stream, complete = finish(frames, 3)
        with self.assertRaisesRegex(ValueError, "seal"):
            scan_native(io.BytesIO(stream), decode_complete(complete))
        stream, complete = finish(fixture(), 3)
        for data in (stream[:-1], stream + b"x"):
            with self.assertRaises(ValueError):
                scan_native(io.BytesIO(data), decode_complete(complete))
        with tempfile.TemporaryDirectory() as temporary:
            with patch("migration.msc_v2.os.fsync", side_effect=OSError("failed flush")):
                with self.assertRaises(OSError):
                    scan_native(
                        io.BytesIO(stream),
                        decode_complete(complete),
                        destination=Path(temporary) / "native",
                    )


if __name__ == "__main__":
    unittest.main()
