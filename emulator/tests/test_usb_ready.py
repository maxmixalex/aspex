"""A stale endpoint status must not trigger a virtual-host DMA transfer."""

import unittest
from unittest.mock import patch

from tools.model_protocol import RunStop
from tools.usb_updater import EndpointStallError, Host


class ReadyHost(Host):
    def __init__(self, states: list[dict[int, int]]) -> None:
        self.states = states
        self.runs = 0
        self.log = {}

    def word(self, address: int) -> int:
        return self.states[min(self.runs, len(self.states) - 1)].get(address, 0)

    def run(self, seconds: float | None = None) -> RunStop:
        self.runs += 1
        return {"timeout": True, "reason": "fixture advances original driver"}

    def state(self, full: bool = False) -> dict[str, object]:
        return {"fixture_runs": self.runs}


def control_in(token: int, status: int = 0x10000) -> dict[int, int]:
    return {0x800801B8: status, 0x80080158: 0x30000, 0x3004C: token}


class ReadyTests(unittest.TestCase):
    def test_observed_stale_status_requires_new_active_overlay(self) -> None:
        # Actual failed model readback: ENDPTSTAT=0x10000, overlay token=0.
        # The old original dTD held IOC=0x8000, which is also not ACTIVE.
        host = ReadyHost([control_in(0), control_in(0x8000), control_in(0x128080)])
        host.wait_ready(0, True)
        self.assertEqual(host.runs, 2)
        self.assertIn("inactive_endpoint_observations", host.log)

    def test_active_overlay_without_primed_status_is_not_ready(self) -> None:
        host = ReadyHost([control_in(0x80, 0), control_in(0x80)])
        host.wait_ready(0, True)
        self.assertEqual(host.runs, 1)

    def test_zero_length_active_status_transfer_is_ready(self) -> None:
        host = ReadyHost([control_in(0x8080)])
        host.wait_ready(0, True)
        self.assertEqual(host.runs, 0)

    def test_out_overlay_and_endpoint_index_are_independent(self) -> None:
        host = ReadyHost([{0x800801B8: 2, 0x80080158: 0x30000, 0x3008C: 0x80}])
        self.assertTrue(host.endpoint_ready(1, False))
        self.assertFalse(host.endpoint_ready(0, False))
        self.assertFalse(host.endpoint_ready(1, True))

    def test_uninitialized_queue_head_and_stale_timeout_remain_bounded(self) -> None:
        host = ReadyHost([{0x800801B8: 0x10000}])
        self.assertFalse(host.endpoint_ready(0, True))
        host = ReadyHost([control_in(0)])
        with patch("tools.usb_updater.time.monotonic", side_effect=[10.0, 10.1, 12.0]):
            with self.assertRaisesRegex(RuntimeError, "not ready"):
                host.wait_ready(0, True, 2)
        self.assertEqual(host.runs, 1)

    def test_guest_stall_is_not_retried(self) -> None:
        state = control_in(0x8080)
        state[0x800801C0] = 0x10000
        host = ReadyHost([state])
        with self.assertRaises(EndpointStallError):
            host.wait_ready(0, True)
        self.assertEqual(host.runs, 0)


if __name__ == "__main__":
    unittest.main()
