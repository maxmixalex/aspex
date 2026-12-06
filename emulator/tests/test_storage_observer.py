"""Boundaries of opt-in storage observations; no guest write/call interface."""

import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from catalog.tools.observe_catalog import CatalogObserver
from emulator.contracts import Call
from emulator.tests.fixtures import NoExecutionRSP


class ReadOnlyMemory(NoExecutionRSP):
    def __init__(self) -> None:
        self.memory: dict[int, int] = {}
        self.reads: list[tuple[int, int]] = []
        self.breakpoints: set[int] = set()
        self.seq = 0

    def fixture(self, address: int, data: bytes) -> None:
        self.memory.update((address + i, value) for i, value in enumerate(data))

    def read(self, address: int, count: int) -> bytes:
        self.seq += 1
        self.reads.append((address, count))
        try:
            return bytes(self.memory[address + i] for i in range(count))
        except KeyError as error:
            raise RuntimeError("E14") from error

    def bp(self, address: int, enabled: bool = True) -> None:
        self.seq += 1
        if enabled:
            self.breakpoints.add(address)
        else:
            self.breakpoints.discard(address)


class StorageObservationTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.memory = ReadOnlyMemory()
        self.observer = CatalogObserver(
            self.memory, Path(directory.name), {}, [], observe_storage=True
        )
        self.registers = {f"r{i}": 0 for i in range(16)}
        self.registers.update({"r1": 5, "r2": 0x5000, "r3": 40, "r13": 0x7000})

    def test_read_keeps_saved_fifth_argument_and_exact_returned_record(self) -> None:
        memory, observer, g = self.memory, self.observer, self.registers
        memory.fixture(0x7000, struct.pack("<I", 0x7100))
        call: Call = {"name": "axl_file_read"}
        observer.storage_entry(call, g)
        # A nested call may use a different stack value. The observation must
        # retain the pointer captured at this function's actual entry.
        memory.fixture(0x7000, struct.pack("<I", 0xDEADBEEF))
        data = bytes(range(40))
        memory.fixture(0x5000, data)
        memory.fixture(0x7100, struct.pack("<I", len(data)))
        observer.storage_return(call, g, 0)
        state = call["storage"]
        self.assertEqual(state["file_id"], 5)
        self.assertEqual(state["bytes_pointer"]["value"], 0x7100)
        self.assertEqual(state["byte_count"]["value"], 40)
        self.assertEqual(state["read_data"]["hex"], data.hex())
        self.assertTrue(state["count_within_capacity"])
        self.assertFalse(state["read_data"]["truncated"])
        self.assertNotIn((0xDEADBEEF, 4), memory.reads)

    def test_read_rejects_overcount_and_never_reads_past_declared_capacity(self) -> None:
        memory, observer, g = self.memory, self.observer, self.registers
        memory.fixture(0x7000, struct.pack("<I", 0x7100))
        memory.fixture(0x7100, struct.pack("<I", 0xFFFFFFFF))
        memory.fixture(0x5000, bytes(40))
        call: Call = {"name": "axl_file_read"}
        observer.storage_entry(call, g)
        observer.storage_return(call, g, 0)
        state = call["storage"]
        self.assertFalse(state["count_within_capacity"])
        self.assertEqual(state["read_data"]["captured_bytes"], 40)
        self.assertTrue(all(address != 0x5000 or count == 40 for address, count in memory.reads))

    def test_missing_file_retains_zero_count_without_reading_uninitialized_buffer(self) -> None:
        memory, observer, g = self.memory, self.observer, self.registers
        memory.fixture(0x7000, struct.pack("<I", 0x7100))
        memory.fixture(0x7100, bytes(4))
        call: Call = {"name": "axl_file_read"}
        observer.storage_entry(call, g)
        observer.storage_return(call, g, 0xFFFFFFFF)
        self.assertEqual(call["storage"]["byte_count"]["value"], 0)
        self.assertEqual(call["storage"]["read_data"]["hex"], "")
        self.assertFalse(any(address == 0x5000 for address, _ in memory.reads))

    def test_catalog_snapshot_keeps_selected_records_and_bounds_malformed_count(self) -> None:
        memory, observer, g = self.memory, self.observer, self.registers
        g["r1"] = 0x6000
        memory.fixture(0x6000, struct.pack("<7I", 0x8000, 2, 1, 2, 6, 0, 1))
        data = bytes(range(72))
        memory.fixture(0x8000, data)
        call: Call = {"name": "catalog_read"}
        observer.storage_entry(call, g)
        observer.storage_return(call, g, 0)
        self.assertEqual(call["storage"]["slot_count"], 2)
        self.assertEqual(call["storage"]["extent"]["sequence"], 2)
        self.assertEqual(call["storage"]["records"]["hex"], data.hex())
        memory.fixture(0x6000, struct.pack("<7I", 0x8000, 0xFFFFFFFF, 0, 0, 0, 0, 0))
        memory.reads.clear()
        call = {"name": "catalog_read"}
        observer.storage_entry(call, g)
        observer.storage_return(call, g, 0)
        self.assertIn("overflows", call["storage"]["records_unavailable"])
        self.assertFalse(any(address == 0x8000 for address, _ in memory.reads))

    def test_original_open_captures_path_cwd_and_only_valid_returned_handle(self) -> None:
        memory, observer, g = self.memory, self.observer, self.registers
        g.update({"r0": 0xA000, "r1": 0xA100})
        memory.fixture(0xA000, "AX6C1.dat\0".encode("utf-16le"))
        memory.fixture(0xA100, b"r\0")
        memory.fixture(0x1F87C, struct.pack("<I", 0xB000))
        memory.fixture(0x24068, struct.pack("<I", 4))
        memory.fixture(0x480C, b"\x01")
        memory.fixture(0xB000, bytes(range(44)))
        memory.fixture(0xB058, bytes(range(44, 88)))
        call: Call = {"name": "original_file_open"}
        observer.storage_entry(call, g)
        observer.storage_return(call, g, 2)
        state = call["storage"]
        self.assertEqual(state["path"]["text"], "AX6C1.dat")
        self.assertEqual(state["mode"]["text"], "r")
        self.assertEqual(state["handles_after"]["handle"], 2)
        self.assertEqual(state["handles_after"]["opened_handle"]["address"], 0xB058)
        observer.storage_return(call, g, 0xF030500C)
        self.assertNotIn("opened_handle", state["handles_after"])

    def test_large_write_is_captured_at_existing_observation_budget_only(self) -> None:
        memory, observer, g = self.memory, self.observer, self.registers
        g["r3"] = 0xFFFFFFFF
        memory.fixture(0x5000, bytes(4096))
        call: Call = {"name": "axl_file_replace"}
        observer.storage_entry(call, g)
        data = call["storage"]["write_data"]
        self.assertEqual(data["captured_bytes"], 4096)
        self.assertTrue(data["truncated"])
        self.assertEqual(memory.reads, [(0x5000, 4096)])


if __name__ == "__main__":
    unittest.main()
