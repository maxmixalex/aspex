"""Synthetic capture/ownership failures; these fixtures are not model evidence."""

import hashlib
import struct
import tempfile
import unittest
from pathlib import Path
from typing import Any

from finalizer.content import BUFFER_BYTES, E_STATE, ContentEvidence
from finalizer.name_evidence import NameEvidence, classify_name
from finalizer.raw_directory import RawSlot
from migration.msc_v2_records import LFN_OFFSETS, UNRESOLVED_LFN, derive_lfn, lfn_checksum


def sfn(size: int) -> bytes:
    raw = bytearray(b"EXAMPLE BIN" + bytes(21))
    raw[11] = 32
    struct.pack_into("<H", raw, 26, 42)
    struct.pack_into("<I", raw, 28, size)
    return bytes(raw)


def long_slots(name: bytes, short: bytes) -> tuple[bytes, ...]:
    units = list(struct.unpack("<" + "H" * (len(name) // 2), name))
    count = (len(units) + 12) // 13
    if len(units) % 13:
        units += [0] + [0xFFFF] * (count * 13 - len(units) - 1)
    rows = []
    for index in range(count):
        raw = bytearray(32)
        raw[0] = index + 1 + (0x40 if index + 1 == count else 0)
        raw[11:14] = bytes((15, 0, lfn_checksum(short)))
        for offset, value in zip(LFN_OFFSETS, units[index * 13 : (index + 1) * 13], strict=True):
            struct.pack_into("<H", raw, offset, value)
        rows.append(bytes(raw))
    return tuple(reversed(rows))


def identity(size: int) -> dict[str, Any]:
    raw = sfn(size)
    entry = (
        struct.pack("<4I", 32, size, 0, 2)
        + b"EXAMPLE.BIN".ljust(16, b"\0")
        + struct.pack("<II", 7, 32)
    )
    return {
        "ordinal": 1,
        "slot_index": 1,
        "token": [7, 32],
        "first_cluster": 42,
        "entry_hex": entry.hex(),
        "raw_slot_hex": raw.hex(),
        "identity_proven": True,
        "handle": 3,
    }


def directory() -> dict[str, Any]:
    return {
        "raw_directory_eof_proven": True,
        "raw_entry_to_slot_proven": True,
        "selected_entries": 1,
        "indexed_slot_stream_sha256": "a" * 64,
    }


class RawNameCapture(unittest.TestCase):
    def test_ordinary_and_opaque_preserve_exact_units_without_relaxing_v2(self) -> None:
        for raw_name, kind in (
            ("Normal.bin".encode("utf-16le"), "valid-lfn"),
            (
                struct.pack("<7H", 65, 0xD800, 0xFFFF, 46, 98, 105, 110),
                "opaque-utf16-sfn-open-only",
            ),
        ):
            short = sfn(0)
            rows = long_slots(raw_name, short)
            actual = classify_name(short, rows)
            self.assertEqual(actual["kind"], kind)
            self.assertEqual(actual["name_utf16_hex"], raw_name.hex())
            self.assertFalse(actual["long_name_api_proven"])
            if "opaque" in kind:
                self.assertEqual(derive_lfn(short, tuple(reversed(rows)))[0], UNRESOLVED_LFN)

    def test_bad_checksum_padding_ordinal_and_redundant_chain_stay_unresolved(self) -> None:
        short = sfn(0)
        rows = long_slots("A\uffff.bin".encode("utf-16le"), short)
        for offset, value in ((0, 0x42), (13, rows[0][13] ^ 1), (30, 0)):
            bad = bytearray(rows[0])
            bad[offset] = value
            self.assertEqual(classify_name(short, (bytes(bad),))["kind"], "unresolved-raw-lfn")

    def test_raw_adjacency_tokens_and_order_are_required(self) -> None:
        short = sfn(0)
        rows = long_slots("Name.bin".encode("utf-16le"), short)
        evidence = NameEvidence()
        evidence.add(RawSlot(2, 0, rows[0], (7, 0), 1, 2))
        selected = RawSlot(2, 1, short, (7, 32), 1, 4)
        evidence.add(selected)
        self.assertEqual(evidence.selected(selected)["kind"], "valid-lfn")
        evidence = NameEvidence()
        evidence.add(RawSlot(2, 0, rows[0], (7, 0), 1, 2))
        wrong = RawSlot(2, 2, short, (7, 64), 1, 4)
        evidence.add(wrong)
        with self.assertRaisesRegex(ValueError, "contiguous"):
            evidence.selected(wrong)


class ContentCapture(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.value = ContentEvidence(Path(self.temp.name))
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.value.finalize)

    def opened(self, data: bytes) -> None:
        self.value.opened(identity(len(data)), classify_name(sfn(len(data)), ()))

    def record(self, data: bytes, result: int | None = None) -> None:
        live = self.value.live
        assert live is not None
        left = live["size"] - live["offset"]
        requested = min(left, BUFFER_BYTES) if left else 1
        returned = len(data) if result is None else result
        error = (
            returned
            if returned & 0x80000000
            else (
                E_STATE
                if (left and (not returned or returned > requested)) or (not left and returned)
                else 0
            )
        )
        self.value.begin_read(3, 0x3000 + 244, requested, 0x3000, 100)
        self.value.returned(returned, 200)
        self.value.record(
            {
                "pass": self.value.pass_number,
                "ordinal": 1,
                "size": live["size"],
                "offset": live["offset"],
                "requested": requested,
                "result": returned,
                "status": error,
                "eof": int(not left and not error),
            },
            data,
        )

    def complete(self, data: bytes, chunk: int = BUFFER_BYTES) -> None:
        self.opened(data)
        for at in range(0, len(data), chunk):
            self.record(data[at : at + chunk])
        self.record(b"")
        self.value.closed(3, 0)
        self.value.finish_pass(directory())

    def test_two_passes_include_actual_short_reads_and_independent_zero_eof(self) -> None:
        data = bytes(range(251)) * 29
        self.value.begin_pass(1)
        self.complete(data, 29)
        self.assertFalse(self.value.summary()["content_two_pass_proven"])
        self.value.begin_pass(2)
        self.complete(data, 31)
        report = self.value.summary()
        self.assertTrue(report["content_two_pass_proven"])
        self.assertEqual(report["files"][0]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual((self.value.out / "000001.dat").read_bytes(), data)
        self.assertFalse(report["conversion_authorized"])
        self.assertFalse(report["global_writer_exclusion_proven"])

    def test_empty_file_still_requires_original_one_byte_read_returning_zero(self) -> None:
        for number in (1, 2):
            self.value.begin_pass(number)
            self.complete(b"")
        self.assertEqual(self.value.reads, 2)
        self.assertTrue(self.value.summary()["content_two_pass_proven"])

    def test_content_change_and_identity_change_are_rejected(self) -> None:
        self.value.begin_pass(1)
        self.complete(b"abc")
        self.value.begin_pass(2)
        wrong = identity(3)
        wrong["token"] = [7, 64]
        with self.assertRaisesRegex(ValueError, "identity"):
            self.value.opened(wrong, classify_name(sfn(3), ()))
        self.opened(b"abc")
        with self.assertRaisesRegex(ValueError, "actual bytes differ"):
            self.record(b"abX")

    def test_early_eof_and_read_error_allow_close_but_never_complete(self) -> None:
        self.value.begin_pass(1)
        self.opened(b"abc")
        self.record(b"")
        self.value.closed(3, 0)
        self.assertIsNone(self.value.live)
        self.assertIsNotNone(self.value.failed)
        with self.assertRaisesRegex(ValueError, "failed"):
            self.value.finish_pass(directory())

    def test_failed_close_retains_exact_owner(self) -> None:
        self.value.begin_pass(1)
        self.opened(b"")
        self.record(b"")
        self.value.closed(3, 0xFFFFFFE1)
        assert self.value.live is not None
        self.assertEqual(self.value.live["handle"], 3)
        self.assertFalse(self.value.summary()["content_two_pass_proven"])
        with self.assertRaisesRegex(ValueError, "previous pass"):
            self.value.begin_pass(2)

    def test_missing_entry_return_marker_or_wrong_buffer_is_rejected(self) -> None:
        self.value.begin_pass(1)
        self.opened(b"x")
        with self.assertRaisesRegex(ValueError, "actual call"):
            self.value.returned(1, 200)
        for handle, buffer, request in ((4, 0x30F4, 1), (3, 0x30F8, 1), (3, 0x30F4, 2)):
            with self.assertRaisesRegex(ValueError, "differs"):
                self.value.begin_read(handle, buffer, request, 0x3000, 100)
        self.value.begin_read(3, 0x30F4, 1, 0x3000, 100)
        with self.assertRaisesRegex(ValueError, "precedes read marker"):
            self.value.closed(3, 0)

    def test_directory_change_and_missing_eof_block_second_pass_completion(self) -> None:
        self.value.begin_pass(1)
        self.complete(b"")
        self.value.begin_pass(2)
        self.opened(b"")
        self.record(b"")
        self.value.closed(3, 0)
        wrong = directory()
        wrong["indexed_slot_stream_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "directory stream"):
            self.value.finish_pass(wrong)
        self.assertFalse(self.value.summary()["content_two_pass_proven"])

    def test_error_constant_is_the_actual_c_contract(self) -> None:
        header = Path(__file__).resolve().parents[1] / "finalizer/include/ax_fence.h"
        self.assertIn("#define AX_FENCE_E_STATE (-INT32_C(2))", header.read_text())
        self.assertEqual(E_STATE, (-2) & 0xFFFFFFFF)


if __name__ == "__main__":
    unittest.main()
