"""Static page accounting distinguishes simultaneous owners and input tables."""

import unittest

from tests.test_axrt import package
from tools.runtime_memory import report


class RuntimeMemory(unittest.TestCase):
    def test_module_pages_are_rounded_separately_and_retire_before_axf(self) -> None:
        shell = package(image=bytes(4096), bss=8)
        result = report(package(image=bytes(4096), shell=shell))
        self.assertEqual(result["core"]["rounded_pages"], 2)
        self.assertEqual(result["temporary_shell"]["rounded_pages"], 2)
        self.assertEqual(result["simultaneous_code_pages_in_shell"], 4)
        self.assertEqual(result["code_pages_during_axf"], 2)
        self.assertEqual(result["optimistic_pages_after_core_and_original_floor"], 68)
        self.assertIsNone(result["previous_whole_file_loader"])

    def test_relocation_input_is_not_counted_as_live_module_storage(self) -> None:
        result = report(package(image=bytes(4096), sites=tuple(range(0, 4096, 4))))
        self.assertEqual(result["core"]["requested_bytes"], 4167)
        assert result["previous_whole_file_loader"] is not None
        self.assertEqual(result["previous_whole_file_loader"]["requested_bytes"], 8263)
        self.assertEqual(result["temporary_shell"]["rounded_pages"], 0)
        self.assertEqual(result["physical_pool"]["bytes"], 307200)


if __name__ == "__main__":
    unittest.main()
