"""Negative scopes for native model mapping checkpoints, without huge fixtures."""

from __future__ import annotations

import struct
import unittest

from tools.model_mapper_scope import BLOCK_BYTES, PAGE_BYTES, _inspect

ERASED_PAGE = b"\xff" * PAGE_BYTES
ERASED_BLOCK = b"\xff" * BLOCK_BYTES
ZONE = 193 * 64 + 2
PHYS = 194 * 64
USER = 200 * 64


class SparseMedium:
    def __init__(self, pages: dict[int, bytes]) -> None:
        self.pages = pages
        self.blocks = {page // 64 for page in pages}
        self.cache: dict[int, bytes] = {}

    def read(self, offset: int, size: int) -> bytes:
        page, within = divmod(offset, PAGE_BYTES)
        if within + size <= PAGE_BYTES:
            return self.pages.get(page, ERASED_PAGE)[within : within + size]
        if offset % BLOCK_BYTES == 0 and size == BLOCK_BYTES:
            block = offset // BLOCK_BYTES
            if block not in self.blocks:
                return ERASED_BLOCK
            if block not in self.cache:
                self.cache[block] = b"".join(
                    self.pages.get(block * 64 + i, ERASED_PAGE) for i in range(64)
                )
            return self.cache[block]
        raise AssertionError("Unexpected scope read")


def zone(count: int, start: int, owner: int | None = None) -> bytes:
    data = bytearray(ERASED_PAGE)
    struct.pack_into("<6I", data, 0, 2020434288, 2054123109, 512, 2, count, start)
    if owner is not None:
        struct.pack_into("<H", data, 24 + 193 * 2, owner)
    data[2050:2054] = b"LBAM"
    data[2064] = 0
    return bytes(data)


def fixture() -> tuple[dict[int, bytes], dict[int, bytes]]:
    user = bytearray(ERASED_PAGE)
    user[:4] = b"USER"
    struct.pack_into("<H", user, 2050, 193)
    before = {193 * 64: zone(1012, 0), 193 * 64 + 1: zone(12, 1012), USER: bytes(user)}
    physical = bytearray(ERASED_PAGE)
    struct.pack_into("<6I", physical, 0, 2020434288, 1885895027, 512, 2, 64, 0)
    physical[24:152] = bytes(128)
    for block in range(195, 1024):
        if block != 200:
            physical[24 + block // 8] |= 1 << (block % 8)
    checkpoint = zone(1012, 0, 200)
    physical[152:2048] = checkpoint[152:2048]
    physical[2050:2054] = b"EXMA"
    physical[2064] = 0
    after = {**before, ZONE: checkpoint, PHYS: bytes(physical)}
    return before, after


def run(before: dict[int, bytes], after: dict[int, bytes], tag: int = 0x70) -> dict[str, object]:
    return _inspect(SparseMedium(before).read, SparseMedium(after).read, tag)


class MapperCheckpoint(unittest.TestCase):
    def test_exact_checkpoint_preserves_original_owners(self) -> None:
        before, after = fixture()
        result = run(before, after)
        self.assertEqual(result["outside_pages"], [ZONE, PHYS])
        self.assertEqual(result["mapped_user_blocks"], 1)
        self.assertEqual(result["free_blocks"], 828)
        self.assertIs(result["raw_outside_unchanged"], False)
        self.assertIs(result["all_mapped_blocks_whole_raw_unchanged"], True)
        self.assertIs(result["physical_admission"], False)

    def test_mapping_cannot_redirect_alias_or_drop_original_owners(self) -> None:
        for physical, message in ((201, "OOB ownership"), (194, "aliases metadata")):
            before, after = fixture()
            after[ZONE] = zone(1012, 0, physical)
            with self.subTest(physical=physical), self.assertRaisesRegex(ValueError, message):
                run(before, after)
        for logical in (193, 194):
            before, after = fixture()
            data = bytearray(ERASED_PAGE)
            struct.pack_into("<H", data, 2050, logical)
            before[201 * 64] = after[201 * 64] = bytes(data)
            with self.subTest(logical=logical), self.assertRaisesRegex(ValueError, "OOB ownership"):
                run(before, after)

    def test_user_or_unexplained_page_change_is_rejected(self) -> None:
        for page in (USER, 193 * 64, 1023 * 64):
            before, after = fixture()
            data = bytearray(after.get(page, ERASED_PAGE))
            data[0] = 0
            after[page] = bytes(data)
            with self.subTest(page=page), self.assertRaisesRegex(ValueError, "exactly two"):
                run(before, after)

    def test_free_bitmap_cannot_release_data_or_reserve_empty_blocks(self) -> None:
        for block in (200, 201):
            before, after = fixture()
            data = bytearray(after[PHYS])
            data[24 + block // 8] ^= 1 << (block % 8)
            after[PHYS] = bytes(data)
            with self.subTest(block=block), self.assertRaisesRegex(ValueError, "erased-block set"):
                run(before, after)

    def test_existing_page_and_false_model_oob_are_rejected(self) -> None:
        before, after = fixture()
        before[ZONE] = b"\x00" + ERASED_PAGE[1:]
        with self.assertRaisesRegex(ValueError, "overwrites a page"):
            run(before, after)
        before, after = fixture()
        data = bytearray(after[PHYS])
        data[2065] = 0
        after[PHYS] = bytes(data)
        with self.assertRaisesRegex(ValueError, "unexpected model OOB"):
            run(before, after)

    def test_unexplained_physical_padding_is_rejected(self) -> None:
        before, after = fixture()
        data = bytearray(after[PHYS])
        data[160] ^= 1
        after[PHYS] = bytes(data)
        with self.assertRaisesRegex(ValueError, "physical-map padding"):
            run(before, after)

    def test_wrong_header_or_system_free_bit_is_rejected(self) -> None:
        before, after = fixture()
        data = bytearray(after[PHYS])
        struct.pack_into("<I", data, 16, 63)
        after[PHYS] = bytes(data)
        with self.assertRaisesRegex(ValueError, "physical-map header"):
            run(before, after)
        before, after = fixture()
        data = bytearray(after[PHYS])
        data[24] |= 1
        after[PHYS] = bytes(data)
        with self.assertRaisesRegex(ValueError, "System block"):
            run(before, after)


if __name__ == "__main__":
    unittest.main()
