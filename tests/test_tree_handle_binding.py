"""Versioned child-handle joins across a non-contiguous raw-token boundary."""

from __future__ import annotations

import struct
import unittest
from dataclasses import replace

from migration.msc_handle_binding import decode_handle_binding, decode_tree_handle_binding
from migration.msc_tree_records import decode_tree_scope
from migration.msc_v2_records import RawSlot, decode_identity, decode_open, u32
from tests.test_msc_v2 import open_record
from tests.test_msc_v3 import binding_record
from tests.test_msc_v4 import fixture, make_identity


class TreeHandleBindingTests(unittest.TestCase):
    def setUp(self) -> None:
        rows = fixture()
        root_raw = next(row[560:] for row in rows if u32(row, 4) == 14 and u32(row, 8) == 0)
        self.root = decode_tree_scope(root_raw, revision=17818)
        directory_raw = next(row[560:] for row in rows if u32(row, 4) == 9 and u32(row, 8) == 1)
        child_raw = next(row[560:] for row in rows if u32(row, 4) == 14 and u32(row, 8) == 2)
        self.scope = decode_tree_scope(
            child_raw,
            revision=17818,
            parent=self.root,
            identity=decode_identity(directory_raw, directory=True),
        )
        previous_raw = b"\xe5" + bytes(31)
        identity_raw = bytearray(
            make_identity(2, 128, b"BOUNDARY.DAT", 7, 200, previous_raw, cluster=112)
        )
        # Logical slot128 is the first entry in its actual sector. Its actual
        # predecessor is sector987, deliberately not guessed as sector199.
        struct.pack_into("<2I", identity_raw, 64, 200, 0)
        struct.pack_into("<2I", identity_raw, 104, 200, 0)
        struct.pack_into("<2I", identity_raw, 152, 987, 4064)
        self.identity = decode_identity(bytes(identity_raw))
        opened_raw = open_record(bytes(identity_raw))
        self.opened = decode_open(opened_raw, self.identity)
        self.previous = RawSlot(127, 0, 987, 4064, previous_raw)
        bound = bytearray(binding_record(bytes(identity_raw), opened_raw, 3))
        bound[:8] = b"AXHNDL02"
        struct.pack_into("<2I", bound, 12, 2, 17818)
        struct.pack_into("<I", bound, 140, 987)
        struct.pack_into("<I", bound, 144, 4064)
        self.binding = bytes(bound)

    def decode(self, data: bytes) -> object:
        return decode_tree_handle_binding(
            data, self.identity, self.opened, self.scope, self.previous, revision=17818
        )

    def test_actual_predecessor_token_crosses_sector_without_arithmetic(self) -> None:
        result = decode_tree_handle_binding(
            self.binding, self.identity, self.opened, self.scope, self.previous, revision=17818
        )
        self.assertEqual((u32(result.handle, 28), u32(result.handle, 32)), (987, 4064))
        self.assertEqual((u32(self.binding, 68), u32(self.binding, 72)), (200, 0))
        for sector, offset in ((200, 0), (199, 4064), (200, 4064)):
            changed = bytearray(self.binding)
            struct.pack_into("<I", changed, 140, sector)
            struct.pack_into("<I", changed, 144, offset)
            with self.subTest(sector=sector, offset=offset), self.assertRaises(ValueError):
                self.decode(bytes(changed))

    def test_previous_record_must_be_exact_same_scope_census_entry(self) -> None:
        variants = (
            None,
            replace(self.previous, index=126),
            replace(self.previous, role=3),
            replace(self.previous, token_low=986),
            replace(self.previous, token_high=4032),
            replace(self.previous, raw=b"\xe5" + b"changed" + bytes(24)),
        )
        for previous in variants:
            with self.subTest(previous=previous), self.assertRaises(ValueError):
                decode_tree_handle_binding(
                    self.binding, self.identity, self.opened, self.scope, previous, revision=17818
                )
        for scope in (
            self.root,
            replace(self.scope, descriptor=4),
            replace(self.scope, first_cluster=0),
        ):
            with self.assertRaises(ValueError):
                decode_tree_handle_binding(
                    self.binding, self.identity, self.opened, scope, self.previous, revision=17818
                )
        with self.assertRaises(ValueError):
            decode_tree_handle_binding(
                self.binding, self.identity, self.opened, self.scope, self.previous, revision=19148
            )

    def test_new_contract_is_never_a_legacy_or_root_fallback(self) -> None:
        with self.assertRaises(ValueError):
            decode_handle_binding(self.binding, self.identity, self.opened, 3, revision=17818)
        legacy = bytearray(self.binding)
        legacy[:8] = b"AXHNDL01"
        struct.pack_into("<I", legacy, 12, 1)
        with self.assertRaises(ValueError):
            self.decode(bytes(legacy))
        # The legacy contract still accepts the actual SFN location, unchanged.
        struct.pack_into("<I", legacy, 140, 200)
        struct.pack_into("<I", legacy, 144, 0)
        self.assertEqual(
            decode_handle_binding(bytes(legacy), self.identity, self.opened, 3, revision=17818).raw,
            bytes(legacy),
        )
        with self.assertRaises(ValueError):
            self.decode(bytes(legacy))

    def test_current_sfn_owner_mode_cluster_size_and_hash_checks_remain_mandatory(self) -> None:
        for offset in (
            0,
            8,
            12,
            16,
            20,
            24,
            28,
            32,
            36,
            40,
            44,
            48,
            52,
            56,
            60,
            64,
            68,
            72,
            76,
            80,
            112,
            114,
            116,
            120,
            124,
            132,
            140,
            144,
            152,
            156,
            160,
            192,
        ):
            changed = bytearray(self.binding)
            changed[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.decode(bytes(changed))


if __name__ == "__main__":
    unittest.main()
