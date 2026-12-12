"""Synthetic raw I/O ownership checks; these are not original-OS runs."""

from __future__ import annotations

import struct
import unittest
from typing import Any

from finalizer.profile import UPDATE_IO_POINTS
from finalizer.update_io import UpdateIOEvidence, handle

THREAD = 0xA3C4
STACK = 0x3004F00
TABLE = 0x20000
CACHE = 0x3008000


def regs(name: str, **values: int) -> dict[str, int]:
    result = {f"r{i}": 0 for i in range(16)} | {"cpsr": 0x13}
    result.update(r13=STACK, r14=0x101001, r15=UPDATE_IO_POINTS[name][0])
    result.update(values)
    return result


class Memory:
    def __init__(self) -> None:
        self.seq = 1000
        self.data: dict[int, int] = {}
        self.put(0x1F878, 0x1F84C)
        self.put(0x1F84C, 0x4D555445, 0, 0, 0)
        self.put(0x22050, 0x4D555445, 0, 0, 0)
        self.put(0x1F87C, TABLE)
        self.put(0x24068, 5)

    def put(self, address: int, *values: int) -> None:
        self.put_bytes(address, struct.pack("<" + "I" * len(values), *values))

    def put_bytes(self, address: int, value: bytes) -> None:
        self.data.update((address + i, v) for i, v in enumerate(value))

    def read(self, address: int, length: int) -> bytes:
        self.seq += 2
        return bytes(self.data[address + i] for i in range(length))

    def word(self, address: int) -> int:
        return int.from_bytes(self.read(address, 4), "little")

    def system_registers(self) -> dict[str, str]:
        self.seq += 2
        return {"DFAR": "00403200", "DFSR": "07000000", "IFSR": "05000000"}


class UpdateIOContract(unittest.TestCase):
    def setUp(self) -> None:
        self.reader = Memory()
        self.value = UpdateIOEvidence()
        slot = bytearray(b"FILE    BIN\x20" + bytes(20))
        struct.pack_into("<H", slot, 26, 42)
        struct.pack_into("<I", slot, 28, 27)
        self.slot = bytes(slot)
        self.selected: dict[str, Any] = {
            "raw_slot_hex": self.slot.hex(),
            "token": [51, 128],
            "open_entry_wire_seq": 200,
            "ordinal": 1,
            "handle": 3,
        }
        raw = bytearray(44)
        raw[0] = 1
        raw[2] = 3
        struct.pack_into("<I", raw, 4, 42)
        struct.pack_into("<I", raw, 12, 42)
        struct.pack_into("<II", raw, 16, 51, 160)
        struct.pack_into("<II", raw, 28, 51, 128)
        struct.pack_into("<I", raw, 40, 27)
        self.reader.put_bytes(TABLE + 3 * 44, bytes(raw))
        self.open_parent = {"sequence": 200, "name": "open_readonly", "registers": {"r13": STACK}}
        self.close_parent = {"sequence": 500, "name": "close", "registers": {"r13": STACK, "r0": 3}}

    def open_slot(self) -> dict[str, Any]:
        self.reader.put_bytes(STACK - 84 + 32, self.slot)
        return self.value.point(
            "update_open_slot",
            self.reader,
            regs("update_open_slot", r13=STACK - 84, r4=3, r0=51, r1=128),
            THREAD,
            self.open_parent,
            self.selected,
        )

    def close_slot(self) -> None:
        self.value.point(
            "io_close_update",
            self.reader,
            regs("io_close_update", r13=STACK - 24, r14=0x3DAE31, r0=3),
            THREAD,
            self.close_parent,
            self.selected,
        )
        self.reader.put(0x1F84C + 8, 1, THREAD)
        self.reader.put_bytes(CACHE + 128, self.slot)
        self.reader.put(STACK - 64 + 16, 0x11223344)
        self.value.point(
            "update_close_slot",
            self.reader,
            regs("update_close_slot", r13=STACK - 64, r7=3, r0=CACHE),
            THREAD,
            self.close_parent,
            self.selected,
        )

    def test_open_uses_returned_raw_token_before_directory_seek_back(self) -> None:
        row = self.open_slot()
        self.assertEqual(row["raw_slot_hex"], self.slot.hex())
        self.assertEqual(
            int.from_bytes(bytes.fromhex(row["handle"]["raw_hex"])[20:24], "little"), 160
        )
        self.assertTrue(row["metadata_equal"])

    def test_same_alias_cannot_substitute_token_cluster_or_length(self) -> None:
        for offset in (0, 26, 28):
            with self.subTest(offset=offset):
                self.value = UpdateIOEvidence()
                self.open_slot()
                changed = bytearray(self.slot)
                changed[offset] ^= 1
                self.reader.put_bytes(STACK - 52, bytes(changed))
                with self.assertRaisesRegex(ValueError, "SFN, cluster or length"):
                    self.value.point(
                        "update_open_slot",
                        self.reader,
                        regs("update_open_slot", r13=STACK - 84, r4=3, r0=51, r1=128),
                        THREAD,
                        self.open_parent,
                        self.selected,
                    )
        with self.assertRaisesRegex(ValueError, "directory token"):
            self.value.point(
                "update_open_slot",
                self.reader,
                regs("update_open_slot", r13=STACK - 84, r4=3, r0=51, r1=160),
                THREAD,
                self.open_parent,
                self.selected,
            )

    def test_timestamp_change_is_retained_separately_from_identity(self) -> None:
        self.open_slot()
        changed = bytearray(self.slot)
        changed[14] = 1
        self.reader.put_bytes(STACK - 52, bytes(changed))
        row = self.value.point(
            "update_open_slot",
            self.reader,
            regs("update_open_slot", r13=STACK - 84, r4=3, r0=51, r1=128),
            THREAD,
            self.open_parent,
            self.selected,
        )
        self.assertFalse(row["metadata_equal"])
        self.assertEqual(self.value.metadata_differences, 1)

    def test_close_needs_pinned_cache_slot_actual_equal_branch_and_return(self) -> None:
        self.open_slot()
        self.close_slot()
        self.value.point(
            "update_close_equal",
            self.reader,
            regs("update_close_equal", r13=STACK - 64, r7=3, r4=27, r3=27, cpsr=0x40000013),
            THREAD,
            self.close_parent,
            self.selected,
        )
        self.value.stepped(0x3B322E, 0x3B3268)
        row = self.value.file_closed(500, self.selected, 0)
        self.assertTrue(row["metadata_equal"])
        self.assertFalse(self.value.summary(1)["observed_update_open_close_pass"])
        self.reader.put(0x1F84C + 8, 0, THREAD)
        returned = self.value.returned(
            self.reader, regs("io_close_update", r15=0x3DAE30, r13=STACK - 24), THREAD
        )
        self.assertIsNotNone(returned)
        self.assertTrue(self.value.summary(1)["observed_update_open_close_pass"])

    def test_failed_close_preserves_both_slots_and_does_not_claim_release(self) -> None:
        self.open_slot()
        self.close_slot()
        self.assertFalse(self.value.file_closed(500, self.selected, 0xFFFFFFFF)["closed"])
        self.assertEqual(len(self.value.open_slots), 1)
        self.assertEqual(len(self.value.close_slots), 1)
        self.assertFalse(self.value.summary(1)["observed_update_open_close_pass"])

    def test_equal_registers_without_actual_branch_do_not_complete_close(self) -> None:
        self.open_slot()
        self.close_slot()
        with self.assertRaisesRegex(ValueError, "raw-slot and length-branch"):
            self.value.file_closed(500, self.selected, 0)

    def test_cache_slot_without_fs_owner_is_rejected(self) -> None:
        self.close_slot()
        self.reader.put(0x1F84C + 8, 1, THREAD + 4)
        with self.assertRaisesRegex(ValueError, "FS mutex owner"):
            self.value.point(
                "update_close_slot",
                self.reader,
                regs("update_close_slot", r13=STACK - 64, r7=3, r0=CACHE),
                THREAD,
                self.close_parent,
                self.selected,
            )

    def test_wrong_equal_branch_successor_is_rejected(self) -> None:
        self.close_slot()
        self.value.point(
            "update_close_equal",
            self.reader,
            regs("update_close_equal", r13=STACK - 64, r7=3, r4=27, r3=27, cpsr=0x40000013),
            THREAD,
            self.close_parent,
            self.selected,
        )
        with self.assertRaisesRegex(ValueError, "equal-length successor"):
            self.value.stepped(0x3B322E, 0x3B3230)

    def test_original_mutex_return_needs_same_stack_thread_and_actual_owner(self) -> None:
        self.value.point("io_nand_take", self.reader, regs("io_nand_take"), THREAD, None, None)
        self.assertIsNone(
            self.value.returned(
                self.reader, regs("io_nand_take", r15=0x101000, r13=STACK - 4), THREAD
            )
        )
        self.assertIsNone(
            self.value.returned(self.reader, regs("io_nand_take", r15=0x101000), THREAD + 4)
        )
        with self.assertRaisesRegex(ValueError, "actual ownership"):
            self.value.returned(self.reader, regs("io_nand_take", r15=0x101000), THREAD)
        self.assertEqual(len(self.value.pending), 1)
        self.reader.put(0x22050 + 8, 1, THREAD)
        self.assertIsNotNone(
            self.value.returned(self.reader, regs("io_nand_take", r15=0x101000), THREAD)
        )

    def test_aborts_capture_actual_fault_registers_and_both_lock_owners(self) -> None:
        self.reader.put(0x1F84C + 8, 2, THREAD)
        for name, correction in (("io_data_abort", 8), ("io_prefetch_abort", 4)):
            row = self.value.point(
                name, self.reader, regs(name, r14=0x654324, cpsr=0x17), THREAD, None, None
            )
            self.assertEqual(row["fault_pc"], 0x654324 - correction)
            self.assertTrue(row["fs_owned_by_faulting_thread"])
            self.assertFalse(row["nand_owned_by_faulting_thread"])
            self.assertIn("IFSR", row["system_registers_raw"])

    def test_sector_dispatch_preserves_wrapper_arguments_and_actual_vtable(self) -> None:
        self.value.point(
            "io_sector_write",
            self.reader,
            regs("io_sector_write", r0=0x50, r1=42, r2=CACHE),
            THREAD,
            None,
            None,
        )
        self.reader.put_bytes(0x30000, struct.pack("<I", 0x31000) + bytes(52))
        self.reader.put(0x31000 + 28, 0x123455)
        row = self.value.point(
            "io_sector_dispatch",
            self.reader,
            regs("io_sector_dispatch", r13=STACK - 28, r0=0x30000, r1=42, r2=CACHE, r7=0x123455),
            THREAD,
            None,
            None,
        )
        self.assertEqual(row["callback"], 0x123455)
        self.assertEqual(self.value.summary(0)["logical_sector_write_set"], [[0x50, 42]])
        with self.assertRaisesRegex(ValueError, "arguments changed"):
            self.value.point(
                "io_sector_dispatch",
                self.reader,
                regs("io_sector_dispatch", r13=STACK - 28, r0=0x30000, r1=43, r2=CACHE),
                THREAD,
                None,
                None,
            )

    def test_write_and_truncate_do_not_become_authorized_by_selected_owner(self) -> None:
        for name in ("io_file_write", "io_truncate"):
            with self.assertRaisesRegex(ValueError, "write or truncate"):
                self.value.point(
                    name, self.reader, regs(name), THREAD, self.open_parent, self.selected
                )

    def test_original_zero_descriptor_and_changed_mutex_pointer_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "descriptor bounds"):
            handle(self.reader, 0)
        self.reader.put(0x1F878, 0xDEADBEEF)
        with self.assertRaisesRegex(ValueError, "mutex pointer"):
            self.value.point("io_fs_take", self.reader, regs("io_fs_take"), THREAD, None, None)


if __name__ == "__main__":
    unittest.main()
