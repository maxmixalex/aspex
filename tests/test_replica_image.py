"""Synthetic byte-boundary contracts; no proprietary SB/NAND or USB worker."""

from __future__ import annotations

import struct
import unittest
from collections.abc import Mapping
from dataclasses import replace
from typing import cast
from unittest.mock import patch

from firmware import replica_image as replica
from firmware.compatibility import FirmwareIdentity
from firmware.delta_image import SECTOR_BYTES, sha
from tools.model_deploy_journal import TAGS


def identity(data: bytes) -> FirmwareIdentity:
    return cast(
        FirmwareIdentity,
        {
            "revision": 17818,
            "profile": "synthetic-test-only",
            "profile_sha256": "1" * 64,
            "image_sha256": sha(data),
            "image_bytes": len(data),
        },
    )


def table(capacity: int = replica.CAPACITY_BYTES) -> bytes:
    return struct.pack(">H", 4) + b"".join(
        struct.pack(">BBBQ", drive, kind, tag, size)
        for drive, kind, tag, size in (
            (3, 1, 0x70, capacity),
            (8, 1, 0x60, capacity),
            (5, 1, 0x50, capacity),
            (1, 0, 0x0A, 100000),
        )
    )


class ReplicaImageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = b"original-SB" * 17
        self.target = b"replacement" * 17
        self.preimage = self.base + b"\xff" * (replica.CAPACITY_BYTES - len(self.base))
        self.patcher = patch.object(replica, "check", side_effect=identity)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def build(
        self,
        target: bytes,
        preimage: bytes,
        *,
        capacity_bytes: int = replica.CAPACITY_BYTES,
        expected_preimage_sha256: str | None = None,
        growth_replacement: replica.GrowthReplacement | None = None,
    ) -> bytes:
        return replica.build_image(
            self.base,
            target,
            preimage,
            capacity_bytes=capacity_bytes,
            expected_preimage_sha256=sha(preimage)
            if expected_preimage_sha256 is None
            else expected_preimage_sha256,
            growth_replacement=growth_replacement,
        )

    def test_same_size_update_preserves_replica_suffix_to_last_byte(self) -> None:
        preimage = self.preimage[:-32] + bytes(range(32))
        image = self.build(self.target, preimage)
        self.assertEqual(len(image), replica.CAPACITY_BYTES)
        self.assertEqual(image[: len(self.target)], self.target)
        self.assertEqual(image[len(self.target) :], preimage[len(self.target) :])

    def test_unchanged_sb_preserves_non_ff_tail_exactly(self) -> None:
        preimage = self.preimage[:8000] + b"native-metadata" + self.preimage[8015:]
        self.assertEqual(self.build(self.base, preimage), preimage)

    def test_shorter_sb_does_not_invent_padding_or_erase_old_suffix(self) -> None:
        target = self.target[:31]
        self.assertEqual(self.build(target, self.preimage), target + self.preimage[len(target) :])

    def test_growth_into_erased_bytes_preserves_unaligned_suffix(self) -> None:
        target = self.target + b"growth" * 5
        preimage = self.preimage[: len(target)] + b"TAIL" + self.preimage[len(target) + 4 :]
        image = self.build(target, preimage)
        self.assertEqual(image, target + preimage[len(target) :])

    def test_non_ff_growth_requires_explicit_exact_replacement(self) -> None:
        target = self.target + b"new-growth"
        start, end = len(self.base), len(target)
        preimage = self.preimage[:start] + b"old-growth" + self.preimage[end:]
        with self.assertRaisesRegex(ValueError, "explicit replacement"):
            self.build(target, preimage)
        approval = replica.GrowthReplacement(start, end, sha(preimage[start:end]), sha(target))
        image = self.build(target, preimage, growth_replacement=approval)
        self.assertEqual(image, target + preimage[end:])

    def test_growth_replacement_rejects_changed_bounds_bytes_or_target(self) -> None:
        target = self.target + b"new-growth"
        start, end = len(self.base), len(target)
        preimage = self.preimage[:start] + b"old-growth" + self.preimage[end:]
        approval = replica.GrowthReplacement(start, end, sha(preimage[start:end]), sha(target))
        for bad in (
            replace(approval, start=start - 1),
            replace(approval, end=end + 1),
            replace(approval, before_sha256="0" * 64),
            replace(approval, target_sha256="0" * 64),
        ):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Growth replacement"):
                self.build(target, preimage, growth_replacement=bad)

    def test_growth_approval_is_not_a_general_override(self) -> None:
        approval = replica.GrowthReplacement(
            0, len(self.target), sha(self.preimage), sha(self.target)
        )
        with self.assertRaisesRegex(ValueError, "Growth replacement"):
            self.build(self.target, self.preimage, growth_replacement=approval)

    def test_unknown_capacity_and_incomplete_preimage_are_rejected(self) -> None:
        for capacity in (
            0,
            replica.CAPACITY_BYTES - SECTOR_BYTES,
            replica.CAPACITY_BYTES + SECTOR_BYTES,
        ):
            with self.subTest(capacity=capacity), self.assertRaisesRegex(ValueError, "Unknown"):
                self.build(self.target, self.preimage, capacity_bytes=capacity)
        for preimage in (self.preimage[:-1], self.preimage + b"x"):
            with (
                self.subTest(size=len(preimage)),
                self.assertRaisesRegex(ValueError, "Complete replica"),
            ):
                self.build(self.target, preimage)

    def test_preimage_hash_and_base_prefix_are_both_required(self) -> None:
        with self.assertRaisesRegex(ValueError, "identity differs"):
            self.build(self.target, self.preimage, expected_preimage_sha256="0" * 64)
        changed = b"X" + self.preimage[1:]
        with self.assertRaisesRegex(ValueError, "bound base SB"):
            self.build(self.target, changed)

    def test_empty_and_oversize_sb_are_rejected(self) -> None:
        for target in (b"", b"x" * (replica.CAPACITY_BYTES + 1)):
            with self.subTest(size=len(target)), self.assertRaisesRegex(ValueError, "Complete SB"):
                self.build(target, self.preimage)

    def test_full_profile_identity_and_sb_integrity_are_not_bypassed(self) -> None:
        with patch.object(replica, "check", side_effect=ValueError("SB integrity failed")):
            with self.assertRaisesRegex(ValueError, "SB integrity"):
                self.build(self.target, self.preimage)
        different = identity(self.target)
        different["revision"] = 19148
        with patch.object(replica, "check", side_effect=[identity(self.base), different]):
            with self.assertRaisesRegex(ValueError, "Different firmware"):
                self.build(self.target, self.preimage)

    def planned(
        self,
        *,
        sector_bytes: Mapping[int, int] | None = None,
        expected_preimage_sha256: Mapping[int, str] | None = None,
        growth_replacements: Mapping[int, replica.GrowthReplacement] | None = None,
    ) -> replica.ReplicaPlan:
        images = {tag: self.preimage[:-1] + bytes([tag]) for tag in TAGS}
        return replica.plan(
            self.base,
            self.target,
            table(),
            images,
            sector_bytes=dict.fromkeys(TAGS, SECTOR_BYTES)
            if sector_bytes is None
            else sector_bytes,
            expected_preimage_sha256={tag: sha(image) for tag, image in images.items()}
            if expected_preimage_sha256 is None
            else expected_preimage_sha256,
            growth_replacements=growth_replacements,
        )

    def test_plan_keeps_distinct_full_replicas_and_actual_drive_numbers(self) -> None:
        plan = self.planned()
        self.assertEqual(
            [(x.tag, x.drive) for x in plan.replicas], [(0x70, 3), (0x60, 8), (0x50, 5)]
        )
        for image in plan.replicas:
            self.assertEqual(len(image.image), replica.CAPACITY_BYTES)
            self.assertEqual(image.image[-1], image.tag)
        record = plan.record()
        self.assertEqual(record["logical_table_sha256"], sha(table()))
        self.assertFalse(record["physical_device_admission"])
        self.assertFalse(record["device_writes_performed"])

    def test_plan_requires_all_inputs_and_known_replacement_tag(self) -> None:
        with self.assertRaisesRegex(ValueError, "All three"):
            self.planned(sector_bytes={0x50: SECTOR_BYTES})
        with self.assertRaisesRegex(ValueError, "All three"):
            self.planned(expected_preimage_sha256={})
        with self.assertRaisesRegex(ValueError, "unknown system tag"):
            self.planned(growth_replacements={0x0A: replica.GrowthReplacement(1, 2, "", "")})
        with self.assertRaisesRegex(ValueError, "sector size"):
            self.planned(sector_bytes=dict.fromkeys(TAGS, 512))

    def test_plan_rejects_unknown_capacity_duplicate_drive_or_tag(self) -> None:
        images = dict.fromkeys(TAGS, self.preimage)
        for bad in (
            table(replica.CAPACITY_BYTES + SECTOR_BYTES),
            table(replica.CAPACITY_BYTES - SECTOR_BYTES),
            table()[:13] + bytes([3]) + table()[14:],
            table()[:15] + bytes([0x70]) + table()[16:],
        ):
            with self.subTest(table=bad.hex()), self.assertRaises(ValueError):
                replica.plan(
                    self.base,
                    self.target,
                    bad,
                    images,
                    sector_bytes=dict.fromkeys(TAGS, SECTOR_BYTES),
                    expected_preimage_sha256=dict.fromkeys(TAGS, sha(self.preimage)),
                )

    def test_plan_records_explicit_growth_per_replica(self) -> None:
        target = self.target + b"new-growth"
        start, end = len(self.base), len(target)
        images = dict.fromkeys(TAGS, self.preimage)
        images[0x50] = self.preimage[:start] + b"old-growth" + self.preimage[end:]
        sectors = dict.fromkeys(TAGS, SECTOR_BYTES)
        hashes = {tag: sha(data) for tag, data in images.items()}
        with self.assertRaisesRegex(ValueError, "explicit replacement"):
            replica.plan(
                self.base,
                target,
                table(),
                images,
                sector_bytes=sectors,
                expected_preimage_sha256=hashes,
            )
        approval = replica.GrowthReplacement(start, end, sha(images[0x50][start:end]), sha(target))
        plan = replica.plan(
            self.base,
            target,
            table(),
            images,
            growth_replacements={0x50: approval},
            sector_bytes=sectors,
            expected_preimage_sha256=hashes,
        )
        self.assertIsNone(plan.replicas[0].record()["growth_replacement"])
        self.assertEqual(
            plan.replicas[2].record()["growth_replacement"],
            {
                "start": start,
                "end": end,
                "before_sha256": approval.before_sha256,
                "target_sha256": sha(target),
            },
        )


if __name__ == "__main__":
    unittest.main()
