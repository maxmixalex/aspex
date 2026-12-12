"""Negative scopes for native model mapping checkpoints, without huge fixtures."""

from __future__ import annotations

import copy
import hashlib
import struct
import unittest
from typing import Any

from tools.model_mapper_scope import (
    BLOCK_BYTES,
    NAND_BYTES,
    PAGE_BYTES,
    _active_zone_pages,
    _inspect,
)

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


def medium_sha256(pages: dict[int, bytes]) -> str:
    """Hash the full sparse medium without materializing a 138 MiB fixture."""
    reader = SparseMedium(pages).read
    digest = hashlib.sha256()
    for offset in range(0, NAND_BYTES, BLOCK_BYTES):
        digest.update(reader(offset, BLOCK_BYTES))
    return digest.hexdigest()


def physical_map(free: set[int], padding: bytes) -> bytes:
    data = bytearray(ERASED_PAGE)
    struct.pack_into("<6I", data, 0, 2020434288, 1885895027, 512, 2, 64, 0)
    data[24:152] = bytes(128)
    for block in free:
        data[24 + block // 8] |= 1 << (block % 8)
    data[152:2048] = padding
    data[2050:2054] = b"EXMA"
    data[2064] = 0
    return bytes(data)


def initialization_record(
    before: dict[int, bytes], initialized: dict[int, bytes]
) -> dict[str, Any]:
    return {
        "source_nand_sha256": medium_sha256(before),
        "initialized_sha256": medium_sha256(initialized),
        "native_initialization_is_not_host_rewrite": True,
        "changed_pages": [
            {
                "page": page,
                "before_sha256": hashlib.sha256(before.get(page, ERASED_PAGE)).hexdigest(),
                "after_hex": initialized.get(page, ERASED_PAGE).hex(),
            }
            for page in sorted(before.keys() | initialized.keys())
            if before.get(page, ERASED_PAGE) != initialized.get(page, ERASED_PAGE)
        ],
    }


def initialized_fixture() -> tuple[
    dict[int, bytes], dict[int, bytes], dict[int, bytes], dict[str, Any]
]:
    old_phys = 195 * 64
    old_section_one = bytearray(zone(12, 1012))
    old_section_one[2050:2054] = b"TTPN"
    before, _ = fixture()
    before[193 * 64] = zone(1012, 0, 200)
    before[193 * 64 + 1] = bytes(old_section_one)
    # Existing EXMA padding is unrelated metadata, unlike the new checkpoint.
    before[old_phys] = physical_map(set(range(193, 1024)) - {193, 195, 200}, b"\xa5" * (2048 - 152))
    initialized = {
        **before,
        193 * 64: zone(1012, 0),
        193 * 64 + 1: zone(12, 1012),
        old_phys: ERASED_PAGE,
    }
    after = {
        **initialized,
        ZONE: before[193 * 64],
        PHYS: physical_map(set(range(193, 1024)) - {193, 194, 200}, before[193 * 64][152:2048]),
    }
    return before, initialized, after, initialization_record(before, initialized)


def run_initialized(
    before: dict[int, bytes], after: dict[int, bytes], initialization: dict[str, Any]
) -> dict[str, object]:
    return _inspect(SparseMedium(before).read, SparseMedium(after).read, 0x70, initialization)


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
            with (
                self.subTest(physical=physical),
                self.assertRaisesRegex(ValueError, message),
            ):
                run(before, after)
        for logical in (193, 194):
            before, after = fixture()
            data = bytearray(ERASED_PAGE)
            struct.pack_into("<H", data, 2050, logical)
            before[201 * 64] = after[201 * 64] = bytes(data)
            with (
                self.subTest(logical=logical),
                self.assertRaisesRegex(ValueError, "OOB ownership"),
            ):
                run(before, after)

    def test_user_or_unexplained_page_change_is_rejected(self) -> None:
        for page in (USER, 193 * 64, 1023 * 64):
            before, after = fixture()
            data = bytearray(after.get(page, ERASED_PAGE))
            data[0] = 0
            after[page] = bytes(data)
            with (
                self.subTest(page=page),
                self.assertRaisesRegex(ValueError, "exactly two"),
            ):
                run(before, after)

    def test_free_bitmap_cannot_release_data_or_reserve_empty_blocks(self) -> None:
        for block in (200, 201):
            before, after = fixture()
            data = bytearray(after[PHYS])
            data[24 + block // 8] ^= 1 << (block % 8)
            after[PHYS] = bytes(data)
            with (
                self.subTest(block=block),
                self.assertRaisesRegex(ValueError, "erased-block set"),
            ):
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


class InitializedMapperCheckpoint(unittest.TestCase):
    def test_exact_initialization_and_checkpoint_preserve_user_blocks(self) -> None:
        before, initialized, after, initialization = initialized_fixture()
        self.assertNotEqual(before[195 * 64][152:2048], before[193 * 64][152:2048])
        self.assertEqual(
            [record["page"] for record in initialization["changed_pages"]],
            [193 * 64, 193 * 64 + 1, 195 * 64],
        )
        self.assertEqual(_active_zone_pages(SparseMedium(initialized).read), {0: 12352, 1: 12353})
        self.assertEqual(_active_zone_pages(SparseMedium(after).read), {0: 12354, 1: 12353})
        result = run_initialized(before, after, initialization)
        self.assertEqual(result["outside_pages"], [12352, 12353, 12354, 12416, 12480])
        self.assertEqual(result["mapped_user_blocks"], 1)
        self.assertEqual(result["free_blocks"], 828)
        self.assertIs(result["all_mapped_blocks_whole_raw_unchanged"], True)
        self.assertIs(result["raw_outside_unchanged"], False)
        self.assertIs(result["physical_admission"], False)
        with self.assertRaises(ValueError):
            run(before, after)

    def test_initialization_identity_and_page_evidence_are_not_optional(self) -> None:
        before, _, after, original = initialized_fixture()
        for field in ("source_nand_sha256", "initialized_sha256"):
            initialization = copy.deepcopy(original)
            initialization[field] = "0" * 64
            with self.subTest(field=field), self.assertRaises(ValueError):
                run_initialized(before, after, initialization)
        for mutation in ("flag", "before", "after", "missing", "duplicate"):
            initialization = copy.deepcopy(original)
            records = initialization["changed_pages"]
            if mutation == "flag":
                initialization["native_initialization_is_not_host_rewrite"] = False
            elif mutation == "before":
                records[0]["before_sha256"] = "0" * 64
            elif mutation == "after":
                records[0]["after_hex"] = "00" + records[0]["after_hex"][2:]
            elif mutation == "missing":
                records.pop()
            else:
                records.append(copy.deepcopy(records[0]))
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                run_initialized(before, after, initialization)

    def test_extra_user_write_cannot_hide_in_initialization_or_checkpoint(self) -> None:
        for phase in ("initialization", "checkpoint"):
            before, initialized, after, initialization = initialized_fixture()
            changed = bytearray(after[USER])
            changed[0] ^= 1
            after[USER] = bytes(changed)
            if phase == "initialization":
                initialized[USER] = bytes(changed)
                initialization = initialization_record(before, initialized)
            with self.subTest(phase=phase), self.assertRaises(ValueError):
                run_initialized(before, after, initialization)

    def test_old_bitmap_and_old_metadata_alias_are_checked(self) -> None:
        for mutation in ("bitmap", "metadata-alias"):
            before, initialized, after, _ = initialized_fixture()
            if mutation == "bitmap":
                changed = bytearray(before[195 * 64])
                changed[24 + 200 // 8] |= 1 << (200 % 8)
                before[195 * 64] = bytes(changed)
            else:
                before[193 * 64] = zone(1012, 0, 195)
                after[ZONE] = before[193 * 64]
                after[PHYS] = physical_map(
                    set(range(193, 1024)) - {193, 194, 200}, after[ZONE][152:2048]
                )
            initialization = initialization_record(before, initialized)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                run_initialized(before, after, initialization)

    def test_competing_metadata_and_checkpoint_after_a_hole_are_rejected(self) -> None:
        before, initialized, after, _ = initialized_fixture()
        # Keep a second source EXMA outside the three initialized pages. Both
        # bitmaps account for its occupied block, so a free-bit mismatch cannot
        # stand in for rejecting competing metadata.
        old_bitmap = physical_map(
            set(range(193, 1024)) - {193, 195, 196, 200}, b"\xa5" * (2048 - 152)
        )
        before[195 * 64] = before[196 * 64] = old_bitmap
        initialized[196 * 64] = after[196 * 64] = old_bitmap
        after[PHYS] = physical_map(
            set(range(193, 1024)) - {193, 194, 196, 200}, after[ZONE][152:2048]
        )
        with self.assertRaises(ValueError):
            run_initialized(before, after, initialization_record(before, initialized))
        before, _, after, initialization = initialized_fixture()
        after[ZONE + 1] = after.pop(ZONE)
        with self.assertRaises(ValueError):
            run_initialized(before, after, initialization)
        before, _, after, initialization = initialized_fixture()
        after[PHYS + 1] = after[PHYS]
        with self.assertRaises(ValueError):
            run_initialized(before, after, initialization)

    def test_active_zone_selection_overwrites_each_section_and_rejects_holes(
        self,
    ) -> None:
        pages = {
            12352: zone(1012, 0, 200),
            12353: zone(12, 1012),
            12354: zone(1012, 0, 201),
            12355: zone(12, 1012),
        }
        self.assertEqual(_active_zone_pages(SparseMedium(pages).read), {0: 12354, 1: 12355})
        pages[12356] = pages.pop(12355)
        with self.assertRaises(ValueError):
            _active_zone_pages(SparseMedium(pages).read)

    def test_new_physical_padding_still_matches_active_zone(self) -> None:
        before, _, after, initialization = initialized_fixture()
        changed = bytearray(after[PHYS])
        changed[160] ^= 1
        after[PHYS] = bytes(changed)
        with self.assertRaises(ValueError):
            run_initialized(before, after, initialization)


def migrated_fixture() -> tuple[
    dict[int, bytes], dict[int, bytes], dict[int, bytes], dict[str, Any]
]:
    before, _, _, _ = initialized_fixture()
    old_zone = 194 * 64
    before[old_zone] = before.pop(193 * 64)
    before[old_zone + 1] = before.pop(193 * 64 + 1)
    before[195 * 64] = physical_map(set(range(193, 1024)) - {194, 195, 200}, b"\xa5" * (2048 - 152))
    initialized = {
        **before,
        193 * 64: zone(1012, 0),
        193 * 64 + 1: zone(12, 1012),
        old_zone: ERASED_PAGE,
        old_zone + 1: ERASED_PAGE,
        195 * 64: ERASED_PAGE,
    }
    after = {
        **initialized,
        ZONE: before[old_zone],
        PHYS: physical_map(set(range(193, 1024)) - {193, 194, 200}, before[old_zone][152:2048]),
    }
    return before, initialized, after, initialization_record(before, initialized)


class MigratedMapperCheckpoint(unittest.TestCase):
    def test_five_page_initialization_preserves_mapping_across_six_page_change(self) -> None:
        before, initialized, after, initialization = migrated_fixture()
        self.assertEqual(
            [row["page"] for row in initialization["changed_pages"]],
            [12352, 12353, 12416, 12417, 12480],
        )
        self.assertEqual(SparseMedium(before).read(193 * BLOCK_BYTES, BLOCK_BYTES), ERASED_BLOCK)
        self.assertEqual(after[12354], before[12416])
        self.assertEqual(_active_zone_pages(SparseMedium(initialized).read), {0: 12352, 1: 12353})
        self.assertEqual(_active_zone_pages(SparseMedium(after).read), {0: 12354, 1: 12353})
        result = run_initialized(before, after, initialization)
        self.assertEqual(result["outside_pages"], [12352, 12353, 12354, 12416, 12417, 12480])
        self.assertEqual(
            result["reinitialized_metadata_pages"],
            [
                {
                    "page": row["page"],
                    "before_sha256": row["before_sha256"],
                    "after_sha256": hashlib.sha256(initialized[row["page"]]).hexdigest(),
                }
                for row in initialization["changed_pages"]
            ],
        )
        self.assertEqual(result["mapped_user_blocks"], 1)
        self.assertEqual(result["source_free_blocks"], 828)
        self.assertEqual(result["free_blocks"], 828)
        self.assertIs(result["persisted_zone_contents_unchanged"], True)
        self.assertIs(result["all_original_oob_owners_matched"], True)
        self.assertIs(result["all_mapped_blocks_whole_raw_unchanged"], True)
        self.assertIs(result["raw_outside_unchanged"], False)
        self.assertIs(result["physical_admission"], False)
        with self.assertRaises(ValueError):
            run(before, after)

    def test_competing_source_zone_is_rejected_with_consistent_bitmap(self) -> None:
        before, initialized, after, _ = migrated_fixture()
        before[193 * 64] = before[194 * 64]
        before[195 * 64] = physical_map(
            set(range(193, 1024)) - {193, 194, 195, 200}, b"\xa5" * (2048 - 152)
        )
        with self.assertRaisesRegex(ValueError, "Competing or unsupported original zone"):
            run_initialized(before, after, initialization_record(before, initialized))

    def test_nonempty_destination_is_rejected_with_consistent_bitmap(self) -> None:
        before, initialized, after, _ = migrated_fixture()
        occupied = b"\x00" + ERASED_PAGE[1:]
        before[12359] = initialized[12359] = after[12359] = occupied
        before[195 * 64] = physical_map(
            set(range(193, 1024)) - {193, 194, 195, 200}, b"\xa5" * (2048 - 152)
        )
        with self.assertRaisesRegex(ValueError, "destination was not wholly erased"):
            run_initialized(before, after, initialization_record(before, initialized))

    def test_extra_source_zone_page_cannot_be_retired(self) -> None:
        before, initialized, after, _ = migrated_fixture()
        occupied = b"\x00" + ERASED_PAGE[1:]
        before[12418] = initialized[12418] = after[12418] = occupied
        with self.assertRaisesRegex(ValueError, "qualified populated zone/TTPN state"):
            run_initialized(before, after, initialization_record(before, initialized))


if __name__ == "__main__":
    unittest.main()
