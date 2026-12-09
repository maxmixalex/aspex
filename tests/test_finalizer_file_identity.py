"""Synthetic original handle/source-position evidence; never a model result."""

import struct
import unittest

from finalizer.file_identity import FileIdentityEvidence
from finalizer.raw_directory import RawSlot


def selected(cluster: int = 42) -> tuple[RawSlot, bytes]:
    raw = bytearray(b"FILE    BIN\x20" + bytes(20))
    struct.pack_into("<H", raw, 20, cluster >> 16)
    struct.pack_into("<H", raw, 26, cluster & 0xFFFF)
    struct.pack_into("<I", raw, 28, 27)
    entry = (
        struct.pack("<4I", 0x20, 27, 0, 5)
        + b"FILE.BIN".ljust(16, b"\0")
        + struct.pack("<II", 51, 128)
    )
    return RawSlot(2, 4, bytes(raw), (51, 128), 100, 120), entry


def handle(cluster: int = 42, constructed: bool = True) -> bytes:
    raw = bytearray(44)
    raw[0] = raw[2] = 1
    struct.pack_into("<I", raw, 40, 27)
    if constructed:
        struct.pack_into("<I", raw, 4, cluster)
        struct.pack_into("<I", raw, 12, cluster)
        struct.pack_into("<II", raw, 28, 51, 128)
    else:
        struct.pack_into("<II", raw, 16, 51, 128)
    return bytes(raw)


class FileIdentityContract(unittest.TestCase):
    def start(self, cluster: int = 42) -> FileIdentityEvidence:
        value = FileIdentityEvidence()
        slot, entry = selected(cluster)
        value.select(slot, entry, 1)
        value.begin_open("FILE.BIN\0".encode("utf-16le").ljust(26, b"\xa5"), b"r\0", 200)
        return value

    def construct(self, value: FileIdentityEvidence, cluster: int = 42) -> None:
        value.construct(3, cluster, handle(constructed=False), 220, 200)
        value.copy_boundary(handle(constructed=False), cluster)
        value.constructed(3, 0, handle(cluster))

    def test_exact_position_constructor_cluster_mode_and_close(self) -> None:
        for cluster in (0, 42, 0x123456):
            with self.subTest(cluster=cluster):
                value = self.start(cluster)
                self.construct(value, cluster)
                value.opened(3, handle(cluster))
                self.assertFalse(value.summary(1)["opened_file_handle_to_slot_proven"])
                value.close(3, 0)
                self.assertTrue(value.summary(1)["opened_file_handle_to_slot_proven"])
                self.assertFalse(value.summary(1)["lfn_names_resolved"])
                self.assertFalse(value.summary(1)["conversion_authorized"])

    def test_same_cluster_and_name_cannot_replace_directory_position(self) -> None:
        value = self.start()
        wrong = bytearray(handle(constructed=False))
        struct.pack_into("<I", wrong, 20, 160)
        with self.assertRaisesRegex(ValueError, "position differs"):
            value.construct(3, 42, bytes(wrong), 220, 200)

    def test_constructor_cannot_skip_copy_or_change_cluster(self) -> None:
        value = self.start()
        with self.assertRaisesRegex(ValueError, "first cluster differs"):
            value.construct(3, 43, handle(constructed=False), 220, 200)
        value.construct(3, 42, handle(constructed=False), 220, 200)
        with self.assertRaisesRegex(ValueError, "observed copy"):
            value.constructed(3, 0, handle())

    def test_direct_open_return_or_writable_mode_cannot_claim_identity(self) -> None:
        value = self.start()
        with self.assertRaisesRegex(ValueError, "natural constructor"):
            value.opened(3, handle())
        self.assertEqual(value.live["handle"], 3)  # type: ignore[index]
        value = self.start()
        self.construct(value)
        wrong = bytearray(handle())
        wrong[2] = 5
        with self.assertRaisesRegex(ValueError, "pinned original handle mode"):
            value.opened(3, bytes(wrong))

    def test_negative_open_has_no_file_owner_and_failed_close_keeps_one(self) -> None:
        value = self.start()
        value.opened(0xFFFFFFF7, None)
        self.assertIsNone(value.live)
        self.assertFalse(value.summary(1)["opened_file_handle_to_slot_proven"])

        value = self.start()
        self.construct(value)
        value.opened(3, handle())
        value.close(3, 0xFFFFFFE1)
        self.assertIsNotNone(value.live)
        self.assertEqual(value.closed, 0)
        self.assertFalse(value.summary(1)["opened_file_handle_to_slot_proven"])

    def test_update_open_requires_exact_mode_and_retains_unknown_negative_owner(self) -> None:
        value = FileIdentityEvidence("r+")
        slot, entry = selected()
        value.select(slot, entry, 1)
        name = "FILE.BIN\0".encode("utf-16le").ljust(26, b"\0")
        with self.assertRaisesRegex(ValueError, "pinned open mode"):
            value.begin_open(name, b"r\0", 200)
        value.begin_open(name, b"r+\0", 200)
        value.opened(0xFFFFFFF7, None)
        self.assertIsNotNone(value.live)
        assert value.live is not None
        self.assertTrue(value.live["unknown_original_owner"])
        self.assertIsNone(value.live["handle"])
        with self.assertRaisesRegex(ValueError, "exclusive selected"):
            value.begin_open(name, b"r+\0", 250)

    def test_update_handle_mode_is_three_not_truncate_or_append(self) -> None:
        for mode in (1, 2, 3, 4, 6):
            value = FileIdentityEvidence("r+")
            slot, entry = selected()
            value.select(slot, entry, 1)
            value.begin_open("FILE.BIN\0".encode("utf-16le").ljust(26, b"\0"), b"r+\0", 200)
            self.construct(value)
            raw = bytearray(handle())
            raw[2] = mode
            if mode == 3:
                value.opened(3, bytes(raw))
                value.close(3, 0)
                self.assertTrue(value.summary(1)["opened_file_handle_to_slot_proven"])
            else:
                with self.assertRaisesRegex(ValueError, "pinned original handle mode"):
                    value.opened(3, bytes(raw))


if __name__ == "__main__":
    unittest.main()
