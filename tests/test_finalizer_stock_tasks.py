"""Created-ring evidence must not be inferred from a current-task pointer."""

import struct
import unittest

from finalizer.stock_tasks import TCB_MAGIC, collect
from tests.test_finalizer_update_io import Memory


class CreatedRing(unittest.TestCase):
    def setUp(self) -> None:
        self.reader = Memory()
        self.reader.put(0x1BB94, 0x30000)
        self.reader.put(0x1BB7C, 2)
        self.reader.put(0x1BB90, 0x31000)
        self.reader.put(0x1BB8C, 0x31000)
        self.records: list[tuple[str, dict[str, object]]] = []
        for address, other in ((0x30000, 0x31000), (0x31000, 0x30000)):
            words = [0] * 39
            words[0] = TCB_MAGIC
            words[36:38] = [other, other]
            self.reader.put_bytes(address, struct.pack("<39I", *words))

    def run_collect(self) -> dict[str, object]:
        return collect(self.reader, lambda kind, row: self.records.append((kind, row)))

    def test_head_and_current_remain_distinct_and_all_raw_records_are_retained(self) -> None:
        result = self.run_collect()
        self.assertEqual(result["head"], 0x30000)
        self.assertEqual(result["current"], 0x31000)
        self.assertEqual(result["created_objects"], 2)
        self.assertTrue(result["complete_created_ring"])
        self.assertFalse(result["global_writer_exclusion_proven"])
        self.assertEqual(
            [row["address"] for kind, row in self.records if kind.endswith("node")],
            [0x30000, 0x31000],
        )

    def test_wrong_count_early_cycle_and_broken_backlink_are_rejected(self) -> None:
        for address, value in (
            (0x1BB7C, 1),
            (0x1BB7C, 3),
            (0x30000 + 144, 0x30000),
            (0x31000 + 148, 0x31000),
        ):
            with self.subTest(address=address, value=value):
                self.setUp()
                self.reader.put(address, value)
                with self.assertRaises(ValueError):
                    self.run_collect()
                self.assertNotIn("original_task_list_complete", [kind for kind, _ in self.records])

    def test_magic_and_pointer_bounds_fail_without_relabeling_current_as_head(self) -> None:
        for address, value in ((0x30000, 0), (0x1BB94, 0xFFFFFFFF), (0x1BB94, 0), (0x1BB7C, 65)):
            with self.subTest(address=address, value=value):
                self.setUp()
                self.reader.put(address, value)
                with self.assertRaises(ValueError):
                    self.run_collect()


if __name__ == "__main__":
    unittest.main()
