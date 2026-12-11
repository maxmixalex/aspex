"""Resource ordering preserves the complete native inventory transitions."""

import hashlib
import struct
import unittest

from finalizer.inventory_plan import EOF_CLUSTER, Member, actions, encode, inventory_digest
from migration.msc_v2_records import RawSlot


def member(name: str, short: bytes, slot: int) -> Member:
    raw = bytearray(32)
    raw[:11] = short
    raw[11] = 0x20
    struct.pack_into("<H", raw, 26, 10 + slot)
    struct.pack_into("<I", raw, 28, 1)
    return Member(
        name.encode("utf-16le"),
        1,
        (RawSlot(slot, 1, 51, 32 * slot, bytes(raw)),),
        ((10 + slot, EOF_CLUSTER),),
        hashlib.sha256(bytes([slot])).digest(),
    )


class InventoryPlan(unittest.TestCase):
    def test_container_first_with_exact_inventory_before_and_after(self) -> None:
        members = (
            member("AX3MIG0.DAT", b"AX3MIG0 DAT", 0),
            member("KEEP.TXT", b"KEEP    TXT", 1),
            member("ASPEXUSB.DAT", b"ASPEXUSBDAT", 2),
        )
        first, second = actions(members)
        self.assertEqual(struct.unpack_from("<I", first, 16)[0], 2)
        self.assertEqual(struct.unpack_from("<I", second, 16)[0], 0)
        self.assertEqual(first[128:160], inventory_digest(members))
        self.assertEqual(first[160:192], inventory_digest(members, frozenset({2})))
        self.assertEqual(second[128:160], first[160:192])
        self.assertEqual(second[160:192], inventory_digest(members, frozenset({0, 2})))
        plan = encode(members)
        self.assertEqual(plan[32:64], first[128:160])
        # The manifest remains in physical SFN order despite action priority.
        for index in range(3):
            slots_offset = struct.unpack_from("<I", plan, 64 + index * 64 + 12)[0]
            self.assertEqual(struct.unpack_from("<I", plan, slots_offset)[0], index)
