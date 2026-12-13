"""Synthetic target-page/lock evidence, without executing a model or firmware."""

import struct
import unittest

from finalizer.pager_identity import ExpandedPageEvidence
from finalizer.profile import ENTRY, OLD_PAGE_END

WORKER = 0x21000
PRIMARY = 0xA3C4


class Reader:
    def __init__(self) -> None:
        self.seq = 0
        self.memory: dict[int, int] = {}
        self.physical = False
        self.commands: list[str] = []
        self.page = bytes([0xA5]) * 4096
        self.put(0x1C960, OLD_PAGE_END, (OLD_PAGE_END - 0xE8000) // 2048, 0x35000, 0, 0, 0, 0)
        self.put(0x1C7E4, 0x68766D69, 0x50, OLD_PAGE_END + 4096, 0xE8000, 0x30000)
        self.put(0x1C94C, 1, 0x50000, 0, 0, 10)
        self.put(0x57AC, 2048)
        self.put(0x57D8, 0x31000)
        self.pool(True)
        self.mutex(0, PRIMARY)  # A zero-count owner may be historical.

    def put(self, address: int, *words: int) -> None:
        self.put_bytes(address, struct.pack("<" + "I" * len(words), *words))

    def put_bytes(self, address: int, value: bytes) -> None:
        self.memory.update((address + i, byte) for i, byte in enumerate(value))

    def mutex(self, count: int, owner: int) -> None:
        self.put_bytes(0x22050, bytes(64))
        self.put(0x22058, count, owner)

    def pool(self, locked: bool) -> None:
        self.put_bytes(
            0x31000, struct.pack("<4I3H6x", 0x1D1B4, 0x1D1C4, 0, 0, 74, 0, 74 if locked else 75)
        )
        self.put_bytes(0x1D1C4, int(locked).to_bytes(16, "little"))

    def read(self, address: int, size: int) -> bytes:
        self.seq += 2
        if address == 0x35000 and size == 4096:
            assert self.physical
            return self.page
        return bytes(self.memory.get(address + i, 0) for i in range(size))

    def word(self, address: int) -> int:
        return int.from_bytes(self.read(address, 4), "little")

    def command(self, body: str) -> str:
        assert body in ("Qqemu.PhyMemMode:0", "Qqemu.PhyMemMode:1")
        self.commands.append(body)
        self.physical = body.endswith("1")
        self.seq += 2
        return "OK"

    def system_registers(self) -> dict[str, str]:
        self.seq += 6
        return {
            "DFAR": struct.pack("<I", OLD_PAGE_END + 4).hex(),
            "DFSR": "0f000000",
            "IFSR": "0f000000",
        }


def regs(index: int = 0) -> dict[str, int]:
    return {
        "r0": 0x50,
        "r1": (OLD_PAGE_END - 0xE8000) // 2048 + 10 + index,
        "r2": 0x50000 + 2048 * index,
        "r4": 0x1C960,
        "r5": 0x30000,
        "r13": 0x76000,
        "r14": 0,
        "cpsr": 0x13,
    }


class PagerIdentityContract(unittest.TestCase):
    def fault(self, value: ExpandedPageEvidence, reader: Reader) -> None:
        value.abort(
            "data_abort_entry",
            {"r14": ENTRY + 208, "cpsr": 0x17},
            PRIMARY,
            reader,
            PRIMARY,
            ENTRY,
            OLD_PAGE_END,
        )

    def lock_pair(self, value: ExpandedPageEvidence, reader: Reader) -> None:
        entered = {"r13": 0x755F0, "r14": 0x26251, "r0": 0}
        reader.put(entered["r13"] - 4, entered["r14"])
        value.mutex_point("nand_take", entered, WORKER, reader)
        reader.mutex(1, WORKER)
        value.mutex_point("nand_take_return", entered | {"r13": entered["r13"] - 4}, WORKER, reader)
        value.mutex_point("nand_give", entered, WORKER, reader)
        reader.mutex(0, WORKER)
        value.mutex_point("nand_give_return", entered | {"r13": entered["r13"] - 4}, WORKER, reader)

    def prepared(self) -> tuple[ExpandedPageEvidence, Reader]:
        reader = Reader()
        value = ExpandedPageEvidence(reader.page)
        self.fault(value, reader)
        for index in range(2):
            value.sector(regs(index), WORKER, reader)
            self.lock_pair(value, reader)
            value.returned(regs(index) | {"r0": 0}, WORKER, reader)
        reader.pool(False)
        return value, reader

    def test_natural_fault_two_sector_reads_lock_pairs_exact_page_and_unlock(self) -> None:
        value, reader = self.prepared()
        value.complete(regs(), WORKER, reader)
        self.assertTrue(value.summary()["observed_extra_page_pass"])
        self.assertEqual((value.takes, value.gives), (2, 2))
        self.assertFalse(reader.physical)
        self.assertEqual(reader.commands, ["Qqemu.PhyMemMode:1", "Qqemu.PhyMemMode:0"])
        self.assertFalse(value.summary()["arbitrary_lock_held_paging_proven"])

    def test_faulting_nand_owner_and_execution_of_data_page_are_rejected(self) -> None:
        reader = Reader()
        value = ExpandedPageEvidence(reader.page)
        reader.mutex(1, PRIMARY)
        with self.assertRaisesRegex(ValueError, "caller held"):
            self.fault(value, reader)
        with self.assertRaisesRegex(ValueError, "execute the added data"):
            value.abort(
                "prefetch_abort_entry",
                {"r14": OLD_PAGE_END + 4, "cpsr": 0x17},
                PRIMARY,
                reader,
                PRIMARY,
                ENTRY,
                OLD_PAGE_END,
            )

    def test_missing_fault_wrong_sector_or_failed_read_is_not_fill_completion(self) -> None:
        reader = Reader()
        value = ExpandedPageEvidence(reader.page)
        with self.assertRaisesRegex(ValueError, "natural data fault"):
            value.sector(regs(), WORKER, reader)
        self.fault(value, reader)
        with self.assertRaisesRegex(ValueError, "read arguments differ"):
            value.sector(regs() | {"r1": 1}, WORKER, reader)

    def test_page_mismatch_restores_physical_mode_and_does_not_claim_fill(self) -> None:
        value, reader = self.prepared()
        reader.page = bytes(4096)
        with self.assertRaisesRegex(ValueError, "differs from exact"):
            value.complete(regs(), WORKER, reader)
        self.assertFalse(reader.physical)
        self.assertFalse(value.summary()["observed_extra_page_pass"])

    def test_wrong_mutex_return_frame_and_unreleased_page_fail(self) -> None:
        reader = Reader()
        value = ExpandedPageEvidence(reader.page)
        self.fault(value, reader)
        value.sector(regs(), WORKER, reader)
        value.mutex_point("nand_take", {"r13": 0x755F0, "r14": 123}, WORKER, reader)
        reader.mutex(1, WORKER)
        with self.assertRaisesRegex(ValueError, "saved frame"):
            value.mutex_point("nand_take_return", {"r13": 0x755EC, "r0": 0}, WORKER, reader)
        value, reader = self.prepared()
        reader.pool(True)
        with self.assertRaisesRegex(ValueError, "remained class-0 locked"):
            value.complete(regs(), WORKER, reader)


if __name__ == "__main__":
    unittest.main()
