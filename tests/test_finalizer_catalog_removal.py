"""Reject unrelated objects, stale witnesses and unexpected companion unlink."""

from __future__ import annotations

import struct
import unittest

from finalizer.catalog_removal import (
    APP_NAME,
    NOT_FOUND,
    PATHS,
    SELECTED_DELETE_RETURN,
    CatalogRemovalEvidence,
    Selection,
)


class NativeCatalogRemoval(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = struct.pack(
            "<15I", 15, 1, 0, 0, 4, 0, 32, 0x41435841, 1, 32, 0x41535058, 0x30000, 1, 1, 0
        )
        raw = bytearray(32)
        raw[:11] = b"ASPEX~1 HPA"
        raw[11] = 0x20
        struct.pack_into("<H", raw, 26, 74)
        struct.pack_into("<I", raw, 28, 60)
        self.selection = Selection(
            self.payload, bytes(raw), (53, 1984), 190, ("&Function", "Aspex", "User"), "a" * 64
        )
        self.record = bytearray(44)
        self.record[0] = self.record[2] = 1
        for at, value in [(4, 74), (12, 74), (28, 53), (32, 1984), (40, 60)]:
            struct.pack_into("<I", self.record, at, value)
        self.app = bytearray(108)
        self.app[: len(APP_NAME)] = APP_NAME
        self.app[72:96] = self.payload[:24]

    def fresh(self) -> CatalogRemovalEvidence:
        guard = CatalogRemovalEvidence(self.selection)
        guard.opened(3, bytes(self.record))
        guard.read(3, 0, self.payload[:24])
        guard.read(3, 24, self.payload[24:28])
        guard.read(3, 28, self.payload[28:])
        guard.closed(3, 0, bytes(44))
        return guard

    def start(self) -> CatalogRemovalEvidence:
        guard = self.fresh()
        guard.catalog_begin(
            SELECTED_DELETE_RETURN,
            (0x21000, 0x22000, 0x23000),
            self.selection.names,
            0x22000,
            bytes(self.app),
            self.payload[28:],
        )
        return guard

    def typed_sequence(self) -> CatalogRemovalEvidence:
        guard = self.start()
        for kind in (2, 7, 8):
            guard.typed_begin(kind, APP_NAME)
            guard.unlink_begin(PATHS[kind])
            if kind == 2:
                guard.unlink_slot(190, (53, 1984), self.selection.raw_slot)
            result = 0 if kind == 2 else NOT_FOUND
            guard.unlink_end(result)
            guard.typed_end(result)
        return guard

    def complete(self) -> CatalogRemovalEvidence:
        guard = self.typed_sequence()
        guard.catalog_end((0x21000, 0x23000), ("&Function", "User"), 0x21000)
        return guard

    def test_one_native_deletion_keeps_normal_save_and_uninstall_unproven(self) -> None:
        result = self.complete().summary()
        self.assertTrue(result["catalog_completed"])
        self.assertFalse(result["normal_save_verified"])
        self.assertFalse(result["full_uninstall_acceptance"])

    def test_requires_fresh_file_read_and_same_selected_callback(self) -> None:
        args = (
            SELECTED_DELETE_RETURN,
            (0x21000, 0x22000, 0x23000),
            self.selection.names,
            0x22000,
            bytes(self.app),
            self.payload[28:],
        )
        with self.assertRaisesRegex(ValueError, "fresh closed-file"):
            CatalogRemovalEvidence(self.selection).catalog_begin(*args)
        for caller, target, body in [
            (0x140CF5, 0x22000, self.payload[28:]),
            (SELECTED_DELETE_RETURN, 0x23000, self.payload[28:]),
            (SELECTED_DELETE_RETURN, 0x22000, bytes(32)),
        ]:
            with self.subTest(caller=caller, target=target), self.assertRaises(ValueError):
                self.fresh().catalog_begin(caller, args[1], args[2], target, args[4], body)

    def test_handle_modes_slot_cluster_and_length_are_independent(self) -> None:
        for offset in (0, 2, 4, 8, 12, 20, 28, 32, 40):
            record = self.record.copy()
            record[offset] ^= 1
            guard = CatalogRemovalEvidence(self.selection)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                guard.opened(3, bytes(record))
            self.assertEqual(guard.file_owner, 3)

    def test_metadata_and_partial_closes_do_not_grant_a_content_witness(self) -> None:
        guard = CatalogRemovalEvidence(self.selection)
        guard.opened(3, bytes(self.record))
        guard.closed(3, 0, bytes(44))
        self.assertIsNone(guard.file_owner)
        self.assertEqual((guard.fresh_closed, guard.metadata_closed), (0, 1))
        guard.opened(3, bytes(self.record))
        guard.read(3, 0, self.payload[:24])
        guard.closed(3, 0, bytes(44))
        self.assertIsNone(guard.file_owner)
        self.assertEqual((guard.fresh_closed, guard.partial_closed), (0, 1))
        with self.assertRaisesRegex(ValueError, "No fresh closed-file witness"):
            guard.catalog_begin(0, (), (), 0, b"", b"")
        # A later, separately bound handle must still read every byte itself.
        guard.opened(4, bytes(self.record))
        guard.read(4, 0, self.payload)
        guard.closed(4, 0, bytes(44))
        self.assertEqual(guard.fresh_closed, 1)

    def test_failed_close_keeps_the_actual_owner(self) -> None:
        guard = CatalogRemovalEvidence(self.selection)
        guard.opened(3, bytes(self.record))
        guard.read(3, 0, self.payload)
        with self.assertRaisesRegex(ValueError, "owner retained"):
            guard.closed(3, 0xF030500C, bytes(self.record))
        self.assertEqual(guard.file_owner, 3)

    def test_equal_content_cannot_replace_raw_identity(self) -> None:
        for index, token, raw in [
            (191, (53, 1984), self.selection.raw_slot),
            (190, (54, 32), self.selection.raw_slot),
            (190, (53, 1984), b"OTHER~1 HPA" + self.selection.raw_slot[11:]),
        ]:
            guard = self.start()
            guard.typed_begin(2, APP_NAME)
            guard.unlink_begin(PATHS[2])
            with self.assertRaisesRegex(ValueError, "slot/SFN/cluster"):
                guard.unlink_slot(index, token, raw)
            self.assertTrue(guard.unlink_active)

    def test_companion_resolution_is_rejected_before_mutation(self) -> None:
        guard = self.start()
        guard.typed_begin(2, APP_NAME)
        guard.unlink_begin(PATHS[2])
        guard.unlink_slot(190, (53, 1984), self.selection.raw_slot)
        guard.unlink_end(0)
        guard.typed_end(0)
        guard.typed_begin(7, APP_NAME)
        guard.unlink_begin(PATHS[7])
        with self.assertRaisesRegex(ValueError, "Unselected companion"):
            guard.unlink_slot(190, (53, 1984), self.selection.raw_slot)
        self.assertTrue(guard.unlink_active)

    def test_missing_slot_failed_unlink_wrong_order_and_early_end_are_rejected(self) -> None:
        guard = self.start()
        with self.assertRaisesRegex(ValueError, "Unexpected typed"):
            guard.typed_begin(8, APP_NAME)
        guard.typed_begin(2, APP_NAME)
        with self.assertRaisesRegex(ValueError, "path differs"):
            guard.unlink_begin(PATHS[7])
        guard.unlink_begin(PATHS[2])
        with self.assertRaises(ValueError):
            guard.unlink_end(0)
        with self.assertRaises(ValueError):
            guard.typed_end(0)
        guard.unlink_slot(190, (53, 1984), self.selection.raw_slot)
        with self.assertRaises(ValueError):
            guard.unlink_end(NOT_FOUND)
        self.assertTrue(guard.unlink_active)

    def test_regeneration_and_reordered_retained_objects_are_rejected(self) -> None:
        complete = self.complete()
        for guard in (self.start(), complete):
            with self.assertRaisesRegex(ValueError, "regeneration"):
                guard.platform_ensure()
        guard = self.typed_sequence()
        with self.assertRaisesRegex(ValueError, "retained/reordered"):
            guard.catalog_end((0x23000, 0x21000), ("User", "&Function"), 0x21000)


if __name__ == "__main__":
    unittest.main()
