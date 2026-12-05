import gzip
import json
from model_protocol import RSP


class ObservedRSP(RSP):
    def __init__(self, port, out):
        self.log = gzip.open(out / "rsp-wire.jsonl.gz", "wt")
        self.seq = 0
        super().__init__(port)

    def record(self, direction, body):
        self.seq += 1
        self.log.write(json.dumps({"seq": self.seq, "direction": direction, "body": body}) + "\n")
        self.log.flush()

    sealed = False

    def send(self, body):
        if self.sealed:
            if body.startswith(("M", "X", "P", "G", "Z0")):
                raise RuntimeError("Unexpected post-boot guest write: " + body[:40])
            if len(body) > 1 and body[0] in "cs" and body[1] in "0123456789abcdef":
                raise RuntimeError("Unexpected forced resume address")
        self.record("tx", body)
        return super().send(body)

    def receive(self, timeout=10):
        body = super().receive(timeout)
        self.record("rx", body)
        return body

    def read(self, address, size):
        result = bytearray()
        for off in range(0, size, 1024):
            n = min(1024, size - off)
            reply = self.command(f"m{address + off:x},{n:x}")
            if len(reply) != n * 2 or reply.startswith("E"):
                raise RuntimeError(("memory read", hex(address + off), n, reply))
            result.extend(bytes.fromhex(reply))
        return bytes(result)

    def word(self, address):
        return int.from_bytes(self.read(address, 4), "little")

    def bp(self, address, enabled=True):
        reply = self.command(f"{'Z' if enabled else 'z'}1,{address:x},2")
        if reply != "OK":
            raise RuntimeError(("hardware breakpoint", address, enabled, reply))

    def regs(self):
        return {**{f"r{i}": self.reg(i) for i in range(16)}, "cpsr": self.reg(25)}
