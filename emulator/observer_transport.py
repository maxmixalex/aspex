import gzip
import json
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TextIO

from tools.model_protocol import RSP
from tools.run_resources import check_reserve


@contextmanager
def wire_log(path: Path) -> Iterator[TextIO]:
    with gzip.open(path, "wt", compresslevel=1, encoding="utf-8") as stream:
        yield stream


class ObservedRSP(RSP):
    def __init__(self, port: int, out: Path) -> None:
        self.output_directory = out
        check_reserve(out)
        self._streams = ExitStack()
        self.log = self._streams.enter_context(wire_log(out / "rsp-wire.jsonl.gz"))
        self.seq = 0
        self._pending_log_bytes = 0
        self._last_log_flush = time.monotonic()
        try:
            super().__init__(port)
        except BaseException:
            self._streams.close()
            raise

    def close(self) -> None:
        self._streams.close()

    def record(self, direction: str, body: str) -> None:
        if self.seq % 4096 == 0:
            check_reserve(self.output_directory)
        self.seq += 1
        line = json.dumps({"seq": self.seq, "direction": direction, "body": body}) + "\n"
        self.log.write(line)
        # Diagnostic wire records are appended once. Flush a bounded batch instead
        # of forcing gzip and a host write for each debug packet. The independent
        # USB write-intent journal keeps its own durable transaction boundaries.
        self._pending_log_bytes += len(line.encode("utf-8"))
        now = time.monotonic()
        if self._pending_log_bytes >= 65536 or now - self._last_log_flush >= 0.25:
            self.log.flush()
            self._pending_log_bytes = 0
            self._last_log_flush = now

    sealed = False

    def send(self, body: str) -> None:
        if self.sealed:
            if body.startswith(("M", "X", "P", "G", "Z0")):
                raise RuntimeError("Unexpected post-boot guest write: " + body[:40])
            if len(body) > 1 and body[0] in "cs" and body[1] in "0123456789abcdef":
                raise RuntimeError("Unexpected forced resume address")
        self.record("tx", body)
        return super().send(body)

    def receive(self, timeout: float = 10) -> str:
        body = super().receive(timeout)
        self.record("rx", body)
        return body

    def read(self, address: int, size: int) -> bytes:
        result = bytearray()
        for off in range(0, size, 1024):
            n = min(1024, size - off)
            reply = self.command(f"m{address + off:x},{n:x}")
            if len(reply) != n * 2 or reply.startswith("E"):
                raise RuntimeError(("memory read", hex(address + off), n, reply))
            result.extend(bytes.fromhex(reply))
        return bytes(result)

    def word(self, address: int) -> int:
        return int.from_bytes(self.read(address, 4), "little")

    def bp(self, address: int, enabled: bool = True) -> None:
        reply = self.command(f"{'Z' if enabled else 'z'}1,{address:x},2")
        if reply != "OK":
            raise RuntimeError(("hardware breakpoint", address, enabled, reply))

    def regs(self) -> dict[str, int]:
        return {**{f"r{i}": self.reg(i) for i in range(16)}, "cpsr": self.reg(25)}
