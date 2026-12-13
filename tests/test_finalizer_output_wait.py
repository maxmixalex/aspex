"""Normal delayed completion remains separate from protocol STATUS_OUT."""

import unittest
from unittest.mock import create_autospec

from emulator.ui import BootRSP
from finalizer.model_output import wait_stop


class FinalizerOutputWait(unittest.TestCase):
    def test_original_sleep_can_outlive_host_status_completion(self) -> None:
        rsp = create_autospec(BootRSP, instance=True)
        rsp.word.side_effect = [3, 3, 4, 5]
        rsp.seq = 40
        result = wait_stop(rsp, 0x58828)
        self.assertEqual([row["value"] for row in result], [3, 3, 4, 5])
        self.assertEqual(rsp.run.call_count, 3)
        rsp.run.assert_called_with(0.02)
        rsp.command.assert_not_called()

    def test_failure_is_not_retried_and_wait_budget_is_finite(self) -> None:
        rsp = create_autospec(BootRSP, instance=True)
        rsp.word.return_value = 0x80000002
        rsp.seq = 40
        result = wait_stop(rsp, 0x58828)
        self.assertEqual(len(result), 1)
        rsp.run.assert_not_called()
        rsp.word.return_value = 3
        result = wait_stop(rsp, 0x58828)
        self.assertEqual(len(result), 100)
        self.assertEqual(rsp.run.call_count, 100)
        self.assertEqual(result[-1]["value"], 3)
        rsp.command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
