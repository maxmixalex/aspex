"""Independent update verifier must consume exact raw replies, not booleans."""

import struct
import unittest

from finalizer.verify_update_io import UpdateAudit
from tests.test_finalizer_verify_capture import wire


class IndependentUpdateWire(unittest.TestCase):
    def test_handle_table_pointer_count_and_body_all_require_actual_replies(self) -> None:
        raw = b"\x01\x00\x03\x00" + bytes(40)
        audit = UpdateAudit.__new__(UpdateAudit)
        audit.wire = wire(
            [("m1f87c,4", "00000200"), ("m24068,4", "05000000"), ("m20084,2c", raw.hex())]
        )
        audit.wire.advance(6)
        row = {
            "table": 0x20000,
            "count": 5,
            "handle": 3,
            "address": 0x20084,
            "raw_hex": raw.hex(),
            "wire_seq": 6,
        }
        self.assertEqual(audit.update_handle(row), raw)
        for field, value in (
            ("table", 0x30000),
            ("count", 6),
            ("raw_hex", bytes(44).hex()),
            ("wire_seq", 4),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit.update_handle(dict(row, **{field: value}))

    def test_mutex_owner_cannot_be_claimed_without_raw_count_and_owner(self) -> None:
        fs = struct.pack("<4I", 0x4D555445, 0, 1, 0xA3C4)
        nand = struct.pack("<4I", 0x4D555445, 0, 0, 0xA3C4)
        audit = UpdateAudit.__new__(UpdateAudit)
        audit.wire = wire(
            [("m1f878,4", "4cf80100"), ("m1f84c,10", fs.hex()), ("m22050,10", nand.hex())]
        )
        audit.wire.advance(6)
        event = {
            "mutexes": {
                "fs": {
                    "address": 0x1F84C,
                    "raw_hex": fs.hex(),
                    "count": 1,
                    "owner": 0xA3C4,
                    "wire_seq": 4,
                },
                "nand": {
                    "address": 0x22050,
                    "raw_hex": nand.hex(),
                    "count": 0,
                    "owner": 0xA3C4,
                    "wire_seq": 6,
                },
            }
        }
        audit.mutex_snapshot(event)
        event["mutexes"]["nand"]["count"] = 1
        with self.assertRaisesRegex(ValueError, "raw object"):
            audit.mutex_snapshot(event)

    def test_virtual_owner_cannot_be_backed_by_physical_read(self) -> None:
        audit = UpdateAudit.__new__(UpdateAudit)
        audit.wire = wire([("Qqemu.PhyMemMode:1", "OK"), ("m1f878,4", "4cf80100")])
        audit.wire.advance(4)
        with self.assertRaisesRegex(ValueError, "physical mode"):
            audit.raw_pair(4, 0x1F878, bytes.fromhex("4cf80100"))

    def test_fault_register_numbers_come_from_actual_target_xml(self) -> None:
        xml = '<feature><reg name="DFAR" regnum="42"/><reg name="IFSR" regnum="57"/></feature>'
        middle = 35
        reader = wire(
            [
                ("qXfer:features:read:system-registers.xml:0,fff", "m" + xml[:middle]),
                (f"qXfer:features:read:system-registers.xml:{middle:x},fff", "l" + xml[middle:]),
            ]
        )
        reader.advance(4)
        self.assertEqual(reader.system_fields, {"DFAR": 42, "IFSR": 57})


if __name__ == "__main__":
    unittest.main()
