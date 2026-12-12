"""Reject unsupported native tree capacities before a compiler is launched."""

import tempfile
import unittest
from pathlib import Path

from finalizer.build_transaction_core import build


class NativeTreeCapacity(unittest.TestCase):
    def test_invalid_context_and_capacity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "unused"
            for capacity in (-1, 1, 257):
                with self.subTest(capacity=capacity), self.assertRaises(ValueError):
                    build(output, native_tree_members=capacity)
            with self.assertRaises(ValueError):
                build(output, native_finalizer=True, native_tree_members=257)
            with self.assertRaises(ValueError):
                build(output, native_finalizer=True, native_tree_members=2, revision=17818)
            with self.assertRaises(ValueError):
                build(output, model_only_finalizer=True, revision=17818)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
