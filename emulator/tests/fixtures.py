"""Fail-closed debugger methods for read-only observation fixtures."""

from tools.model_protocol import RunStop


class NoExecutionRSP:
    seq = 0

    def read(self, address: int, size: int) -> bytes:
        raise AssertionError("this fixture supplies no memory")

    def word(self, address: int) -> int:
        return int.from_bytes(self.read(address, 4), "little")

    def reg(self, index: int) -> int:
        raise AssertionError("this fixture supplies no register state")

    def regs(self) -> dict[str, int]:
        raise AssertionError("this fixture supplies no register state")

    def bp(self, address: int, enabled: bool = True) -> None:
        raise AssertionError("this fixture permits no breakpoint changes")

    def command(self, body: str) -> str:
        raise AssertionError("this fixture permits no debugger commands")

    def run(self, seconds: float) -> RunStop:
        raise AssertionError("this fixture permits no execution")

    def wait_running(self, seconds: float) -> RunStop:
        raise AssertionError("this fixture permits no execution")

    def system_registers(self) -> dict[str, str]:
        raise AssertionError("this fixture supplies no system register state")
