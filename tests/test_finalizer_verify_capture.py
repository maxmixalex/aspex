"""Independent verifier rejects inconsistent raw wire and captured content."""

import hashlib
import io
import json
import struct
import unittest
from typing import Any

from finalizer.verify_capture import Audit, Wire


def wire(pairs: list[tuple[str, str]]) -> Wire:
    rows: list[dict[str, Any]] = []
    for command, reply in pairs:
        for direction, body in (("tx", command), ("rx", reply)):
            rows.append({"seq": len(rows) + 1, "direction": direction, "body": body})
    return Wire(io.BytesIO(b"".join((json.dumps(row) + "\n").encode() for row in rows)))


class RawWire(unittest.TestCase):
    def test_all_registers_and_thread_are_independently_read(self) -> None:
        registers = {f"r{i}": i * 8 for i in range(16)} | {"cpsr": 19}
        pairs = [(f"p{i:x}", struct.pack("<I", registers[f"r{i}"]).hex()) for i in range(16)]
        pairs += [
            ("p19", struct.pack("<I", 19).hex()),
            ("m1bb90,4", "09000000"),
            ("m1939c,4", "02000000"),
        ]
        reader = wire(pairs)
        reader.advance(38)
        event = {"wire_seq": 38, "registers": registers, "thread": 9, "allocation_count": 2}
        reader.stop(event)
        event["thread"] = 10
        with self.assertRaisesRegex(ValueError, "differs"):
            reader.stop(event)

    def test_exact_chunked_memory_and_scope(self) -> None:
        data = bytes(range(256)) * 12
        pairs = [
            (f"m{0x3000 + offset:x},400", data[offset : offset + 1024].hex())
            for offset in (0, 1024, 2048)
        ]
        reader = wire(pairs)
        reader.advance(6)
        self.assertEqual(reader.memory(0x3000, 3072, 0), data)
        with self.assertRaisesRegex(ValueError, "missing"):
            reader.memory(0x3000, 3072, 2)

    def test_duplicate_or_physical_reply_cannot_supply_virtual_content(self) -> None:
        for pairs in (
            [("m3000,1", "00"), ("m3000,1", "00")],
            [("Qqemu.PhyMemMode:1", "OK"), ("m3000,1", "00")],
        ):
            reader = wire(pairs)
            reader.advance(4)
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                reader.memory(0x3000, 1, 0)

    def test_gaps_and_post_fence_writes_are_rejected(self) -> None:
        reader = Wire(io.BytesIO(b'{"seq":2,"direction":"tx","body":"c"}\n'))
        with self.assertRaisesRegex(ValueError, "continuous"):
            reader.next()
        for command in ("M3000,1:00", "P0=00000000", "c3000", "Z0,3000,2"):
            reader = wire([(command, "OK")])
            reader.fence_started = True
            with self.assertRaisesRegex(ValueError, "guest write"):
                reader.next()


class ReturnedBytes(unittest.TestCase):
    def fixture(
        self, size: int, offset: int, data: bytes, captured: bytes | None = None
    ) -> tuple[Audit, dict[str, Any]]:
        audit = Audit.__new__(Audit)
        audit.arena = 0x3000
        audit.pass_number = 1
        audit.stop_event = {"wire_seq": 0}
        audit.live = {"ordinal": 1, "size": size, "offset": offset, "handle": 3, "eof": False}
        audit.host = io.BytesIO(data if captured is None else captured)
        audit.content_hash = hashlib.sha256()
        audit.markers = 0
        audit.bindings = {"points": {"ax_fence_content_record": {"address": 0x6000}}}
        request = min(size - offset, 3072) if size > offset else 1
        audit.last_read = {
            "call": {"registers": {"r2": request}},
            "return": {"registers": {"r0": len(data)}},
        }
        values = (1, 1, size, offset, request, len(data), 0, int(size == offset))
        state = dict(
            zip(
                ("pass", "ordinal", "size", "offset", "requested", "result", "status", "eof"),
                values,
                strict=True,
            )
        )
        pairs = [("m30d4,20", struct.pack("<8I", *values).hex())]
        if data:
            pairs.append((f"m30f4,{len(data):x}", data.hex()))
        audit.wire = wire(pairs)
        audit.wire.advance(len(pairs) * 2)
        event = {
            "registers": {"r15": 0x6000, "r0": 0x30D4, "r1": 0x30F4},
            "evidence": {"state": state, "sha256": hashlib.sha256(data).hexdigest()},
        }
        return audit, event

    def test_short_positive_read_uses_wire_bytes_not_manifest_boolean(self) -> None:
        audit, event = self.fixture(7, 0, b"abc")
        audit.content(event)
        assert audit.live is not None
        self.assertEqual(audit.live["offset"], 3)
        self.assertFalse(audit.live["eof"])
        self.assertEqual(audit.content_hash.hexdigest(), hashlib.sha256(b"abc").hexdigest())

    def test_different_host_bytes_and_unproven_read_are_rejected(self) -> None:
        audit, event = self.fixture(3, 0, b"abc", b"abX")
        with self.assertRaisesRegex(ValueError, "host bytes"):
            audit.content(event)
        audit, event = self.fixture(3, 0, b"abc")
        audit.last_read = None
        with self.assertRaisesRegex(ValueError, "actual read pair"):
            audit.content(event)

    def test_early_eof_and_extra_tail_never_complete(self) -> None:
        for size, offset, data in ((7, 0, b""), (7, 7, b"x")):
            audit, event = self.fixture(size, offset, data)
            with self.assertRaisesRegex(ValueError, "exact independent EOF"):
                audit.content(event)
        audit, event = self.fixture(0, 0, b"")
        audit.content(event)
        assert audit.live is not None
        self.assertTrue(audit.live["eof"])


if __name__ == "__main__":
    unittest.main()
