"""Host observer regression; it does not substitute for a device transfer."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "usb_transport", Path(__file__).resolve().parents[1] / "usb_transport.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Rsp:
    def __init__(self, stops):
        self.stops = list(stops)
        self.commands = []
        self.status = 0
        self.pc = 0
        self.step_status = 0

    def run(self, seconds):
        self.pc, self.status, self.step_status, timeout = self.stops.pop(0)
        return {"reason": "T05thread:p01.01;watch:800801b0;", "timeout": timeout}

    def reg(self, n):
        return self.pc if n == 15 else 0

    def command(self, text):
        self.commands.append(text)
        if text == "s":
            self.status = self.step_status
            return "T05thread:p01.01;"
        return "OK"


class Base:
    def __init__(self, stops):
        self.rsp = Rsp(stops)
        self.log = {}

    def run(self, seconds):
        return self.rsp.run(seconds)

    def word(self, address):
        return self.rsp.status if address == 0x800801B8 else 0


Host = module.make_host_class(Base)


class PrimeTests(unittest.TestCase):
    def test_other_endpoint_then_control_store(self):
        host = Host([(0x2C370, 0, 0x10000, False), (0x2C374, 0x10000, 0x10001, False)])
        event = {}
        host.observe_control_out(event)
        self.assertEqual(len(event["out_prime_observations"]), 2)
        self.assertEqual(
            host.rsp.commands, ["z2,800801b0,4", "s", "Z2,800801b0,4", "z2,800801b0,4", "s"]
        )

    def test_already_completed_store_needs_no_step(self):
        host = Host([(0x2C370, 1, 1, False)])
        event = {}
        host.observe_control_out(event)
        self.assertEqual(host.rsp.commands, ["z2,800801b0,4"])

    def test_timeout_always_removes_observer(self):
        host = Host([(0x2C370, 0, 0, True)])
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            host.observe_control_out({})
        self.assertEqual(host.rsp.commands, ["z2,800801b0,4"])

    def test_final_response_uses_remaining_command_budget(self):
        host = Host([])
        budgets = []
        packets = iter([b"\x01" + b"\xff" * 63, b"\x01\xff\x00" + b"\xff" * 61])

        def read_report(timeout):
            budgets.append(timeout)
            return next(packets)

        host.read_report = read_report
        with patch.object(module.time, "monotonic", side_effect=[10, 10, 20]):
            self.assertEqual(len(host.read_until_done(timeout=120)), 2)
        self.assertEqual(budgets, [120, 110])

    def test_command_deadline_is_not_reset_by_intermediate_response(self):
        host = Host([])
        budgets = []

        def read_report(timeout):
            budgets.append(timeout)
            return b"\x01" + b"\xff" * 63

        host.read_report = read_report
        with patch.object(module.time, "monotonic", side_effect=[10, 10, 131]):
            with self.assertRaisesRegex(RuntimeError, "completion timed out"):
                host.read_until_done(timeout=120)
        self.assertEqual(budgets, [120])


if __name__ == "__main__":
    unittest.main()
