"""Host observer regression; it does not substitute for a device transfer."""

import unittest
from unittest.mock import patch

from emulator.usb_transport import HidHost
from tools.json_data import list_value
from tools.model_protocol import RunStop


class Rsp:
    def __init__(self, stops: list[tuple[int, int, int, bool]]) -> None:
        self.stops = list(stops)
        self.commands: list[str] = []
        self.status = 0
        self.pc = 0
        self.step_status = 0

    def run(self, seconds: float | None = None) -> RunStop:
        self.pc, self.status, self.step_status, timeout = self.stops.pop(0)
        return {"reason": "T05thread:p01.01;watch:800801b0;", "timeout": timeout}

    def reg(self, n: int) -> int:
        return self.pc if n == 15 else 0

    def command(self, text: str) -> str:
        self.commands.append(text)
        if text == "s":
            self.status = self.step_status
            return "T05thread:p01.01;"
        return "OK"

    def bp(self, address: int, enabled: bool = True) -> None:
        raise AssertionError("dispatch breakpoints are not used by this fixture")

    def read(self, address: int, size: int) -> bytes:
        raise AssertionError("memory reads are not used by this fixture")

    def write(self, address: int, data: bytes) -> None:
        raise AssertionError("memory writes are not used by this fixture")

    def registers(self) -> dict[str, str]:
        raise AssertionError("register dumps are not used by this fixture")


class Host(HidHost):
    def __init__(self, stops: list[tuple[int, int, int, bool]]) -> None:
        self.fixture = Rsp(stops)
        self.dispatch_breakpoints = set()
        self.log = {}
        self.rsp = self.fixture

    def run(self, seconds: float | None = None) -> RunStop:
        return self.fixture.run(seconds)

    def word(self, address: int) -> int:
        if address == 0x800801B8:
            return self.fixture.status
        if address == 0x80080158:
            return 0x30000
        if address == 0x3000C:
            return 0x80 if self.fixture.status & 1 else 0
        return 0


class PrimeTests(unittest.TestCase):
    def test_other_endpoint_then_control_store(self) -> None:
        host = Host([(0x2C370, 0, 0x10000, False), (0x2C374, 0x10000, 0x10001, False)])
        event: dict[str, object] = {}
        host.observe_control_out(event)
        self.assertEqual(len(list_value(event["out_prime_observations"])), 2)
        self.assertEqual(
            host.fixture.commands, ["z2,800801b0,4", "s", "Z2,800801b0,4", "z2,800801b0,4", "s"]
        )

    def test_already_completed_store_needs_no_step(self) -> None:
        host = Host([(0x2C370, 1, 1, False)])
        event: dict[str, object] = {}
        host.observe_control_out(event)
        self.assertEqual(host.fixture.commands, ["z2,800801b0,4"])

    def test_timeout_always_removes_observer(self) -> None:
        host = Host([(0x2C370, 0, 0, True)])
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            host.observe_control_out({})
        self.assertEqual(host.fixture.commands, ["z2,800801b0,4"])

    def test_final_response_uses_remaining_command_budget(self) -> None:
        host = Host([])
        budgets: list[float] = []
        packets = iter([b"\x01" + b"\xff" * 63, b"\x01\xff\x00" + b"\xff" * 61])

        def read_report(timeout: float) -> bytes:
            budgets.append(timeout)
            return next(packets)

        self.enterContext(patch.object(host, "read_report", read_report))
        with patch("emulator.usb_transport.time.monotonic", side_effect=[10, 10, 20]):
            self.assertEqual(len(host.read_until_done(timeout=120)), 2)
        self.assertEqual(budgets, [120, 110])

    def test_command_deadline_is_not_reset_by_intermediate_response(self) -> None:
        host = Host([])
        budgets: list[float] = []

        def read_report(timeout: float) -> bytes:
            budgets.append(timeout)
            return b"\x01" + b"\xff" * 63

        self.enterContext(patch.object(host, "read_report", read_report))
        with patch("emulator.usb_transport.time.monotonic", side_effect=[10, 10, 131]):
            with self.assertRaisesRegex(RuntimeError, "completion timed out"):
                host.read_until_done(timeout=120)
        self.assertEqual(budgets, [120])


if __name__ == "__main__":
    unittest.main()
