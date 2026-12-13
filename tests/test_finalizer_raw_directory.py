"""Synthetic identity evidence contracts, never a claim of a guest model pass."""

from __future__ import annotations

import struct
import unittest
from dataclasses import replace

from finalizer.raw_directory import RawDirectoryEvidence, RawSlot


def raw_sfn(name: bytes = b"FILE    BIN") -> bytes:
    return name + b"\x20" + bytes(14) + struct.pack("<HI", 9, 27)


def selected(slot: RawSlot, alias: bytes = b"FILE.BIN") -> bytes:
    return (
        struct.pack("<4I", slot.raw[11], int.from_bytes(slot.raw[28:], "little"), 0, slot.index + 1)
        + alias.ljust(16, b"\0")
        + struct.pack("<II", *slot.token)
    )


class RawDirectoryContract(unittest.TestCase):
    def test_exact_raw_sfn_and_zero_branch_return_chain(self) -> None:
        evidence = RawDirectoryEvidence()
        lfn = RawSlot(2, 0, b"\x41" + bytes(10) + b"\x0f" + bytes(20), (51, 0), 100, 120)
        evidence.add(lfn)
        slot = RawSlot(2, 1, raw_sfn(), (51, 32), 100, 140)
        evidence.add(slot)
        evidence.selected(selected(slot), 2)
        evidence.completed_find(100, 2)
        zero = RawSlot(2, 2, bytes(32), (51, 64), 200, 220)
        evidence.add(zero)
        evidence.zero_branch(200, 2, 0)
        evidence.zero_step(0x3B0CFE)
        evidence.completed_find(200, 0xF030501F)
        report = evidence.summary(1)
        self.assertTrue(report["raw_entry_to_slot_proven"])
        self.assertTrue(report["raw_directory_eof_proven"])
        self.assertEqual(report["lfn_slots_preserved"], 1)
        self.assertFalse(report["opened_file_handle_to_slot_proven"])
        self.assertFalse(report["lfn_names_resolved"])
        self.assertFalse(report["conversion_authorized"])

    def test_folded_read_error_and_zero_token_are_not_end_of_directory(self) -> None:
        for token in ((0xF030501D, 0xFFFFFFFF), (0, 0)):
            with self.subTest(token=token):
                evidence = RawDirectoryEvidence()
                evidence.add(RawSlot(2, 0, bytes(32), token, 100, 120))
                evidence.completed_find(100, 0xF030501F)
                self.assertFalse(evidence.summary(0)["raw_directory_eof_proven"])
                self.assertEqual(evidence.errors, 1)

    def test_zero_without_actual_taken_branch_or_same_parent_is_not_proven(self) -> None:
        evidence = RawDirectoryEvidence()
        evidence.add(RawSlot(2, 0, bytes(32), (51, 0), 100, 120))
        evidence.zero_branch(100, 2, 0)
        evidence.completed_find(100, 0xF030501F)
        self.assertFalse(evidence.summary(0)["raw_directory_eof_proven"])
        with self.assertRaisesRegex(ValueError, "exact EOF successor"):
            evidence.zero_step(0x3B0C16)
        evidence.zero_step(0x3B0CFE)
        evidence.completed_find(200, 0xF030501F)
        self.assertFalse(evidence.summary(0)["raw_directory_eof_proven"])
        with self.assertRaisesRegex(ValueError, "another original find"):
            evidence.zero_branch(200, 2, 0)

    def test_sequence_owner_token_and_size_mismatches_are_rejected(self) -> None:
        slot = RawSlot(2, 0, raw_sfn(), (51, 0), 100, 120)
        for bad in (replace(slot, index=1), replace(slot, directory=4096)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                RawDirectoryEvidence().add(bad)
        evidence = RawDirectoryEvidence()
        evidence.add(slot)
        with self.assertRaisesRegex(ValueError, "ownership changed"):
            evidence.add(replace(slot, index=1, directory=3))
        for offset in (0, 4, 12, 16, 32):
            entry = bytearray(selected(slot))
            entry[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                evidence.selected(bytes(entry), 2)

    def test_raw_05_escape_is_not_a_deleted_entry_or_unicode_name(self) -> None:
        evidence = RawDirectoryEvidence()
        slot = RawSlot(2, 0, raw_sfn(b"\x05ILE    BIN"), (51, 0), 100, 120)
        evidence.add(slot)
        evidence.selected(selected(slot, b"\xe5ILE.BIN"), 2)
        self.assertTrue(evidence.summary(1)["raw_entry_to_slot_proven"])

    def test_deleted_dot_lfn_and_zero_are_never_selected_as_sfn(self) -> None:
        for raw in (
            bytes(32),
            raw_sfn(b"\xe5ILE    BIN"),
            raw_sfn(b".          "),
            raw_sfn()[:11] + b"\x0f" + raw_sfn()[12:],
        ):
            evidence = RawDirectoryEvidence()
            slot = RawSlot(2, 0, raw, (51, 0), 100, 120)
            evidence.add(slot)
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "invalid, deleted"):
                evidence.selected(selected(slot), 2)


if __name__ == "__main__":
    unittest.main()
