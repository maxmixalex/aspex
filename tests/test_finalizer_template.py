"""Immutable template data boundaries; synthetic inputs never authorize a device."""

from __future__ import annotations

import copy
import struct
import unittest
import zlib
from dataclasses import replace
from typing import Any

from finalizer.admission import MAX_PACKAGE, RESIDENT_FORMAT, SEGMENTS, pack, parse
from finalizer.loader_template import SCHEMA, sha, verify_instantiated_addon
from firmware.layout import image_layout
from migration.removal_protocol import Binding, Phase
from tests.test_removal_protocol import fixtures


def transaction(revision: int, marker: int, count: int = 12) -> bytes:
    # A real AXRT wire container with synthetic non-executed ARM code.
    code = bytearray(
        struct.pack("<16I", 0x54525841, 1, 64, revision, 0x30100, 4, 64, 0, 0, 68, 0, 0, 0, 0, 0, 0)
        + b"\xfe\xff\xff\xea"
    )
    struct.pack_into("<I", code, 40, zlib.crc32(code))
    segments = {binding: bytes([binding + 1]) * 32 for binding in SEGMENTS}
    segments[Binding.FINALIZER_IMAGE] = bytes(code)
    plan = bytearray(segments[Binding.PLAN])
    struct.pack_into("<I", plan, 16, count)
    segments[Binding.PLAN] = bytes(plan)
    record = next(row for row in fixtures() if row.phase == Phase.FINAL_PURGE_READY)
    hashes = list(record.hashes)
    for binding, value in segments.items():
        hashes[binding] = bytes.fromhex(sha(value))
    hashes[Binding.ORIGINAL_IMAGE] = bytes.fromhex(image_layout(revision).original_sha256)
    record = replace(
        record,
        generation=7,
        cursor=0,
        typed=0,
        transaction=bytes([marker]) * 16,
        hashes=tuple(hashes),
    )
    return pack(
        record,
        segments,
        original_bytes=2048,
        installed_bytes=4096,
        installed_sha256="a" * 64,
        source_nand_sha256="b" * 64,
    )


def fixture(revision: int, package: bytes) -> tuple[bytes, dict[str, Any]]:
    address = image_layout(revision).addon_address
    # 64 bytes of program, 8 bytes of dimensions, then a bounded zero data slot.
    blank = b"\xfe\xff\xff\xea" * 16 + bytes(8 + MAX_PACKAGE)
    record = {
        "schema": SCHEMA,
        "firmware_revision": revision,
        "component": parse(package).code,
        "package_capacity": MAX_PACKAGE,
        "resident_package_format": RESIDENT_FORMAT,
        "deployable_sb": False,
        "physical_device_admission": False,
        "native_member_capacity": 16,
        "binary_sha256": sha(blank),
        "symbols": {
            "ax_fence_entry": address,
            "ax_finalizer_dimensions": address + 64,
            "ax_finalizer_package": address + 72,
        },
    }
    return fill(blank, package), record


def fill(blank: bytes, package: bytes) -> bytes:
    result = bytearray(blank)
    offset = struct.unpack_from("<I", package, 640 + 8 * 5)[0]
    result[64:72] = struct.pack("<2I", len(package), offset)
    result[72:] = package + bytes(MAX_PACKAGE - len(package))
    return bytes(result)


class FinalizerTemplateDataTests(unittest.TestCase):
    def test_distinct_transactions_preserve_the_same_selected_program(self) -> None:
        for revision in (17818, 19148):
            with self.subTest(revision=revision):
                first, second = transaction(revision, 1), transaction(revision, 2)
                addon, record = fixture(revision, first)
                before = verify_instantiated_addon(addon, first, record)
                after = verify_instantiated_addon(fill(addon, second), second, record)
                self.assertNotEqual(before["addon_sha256"], after["addon_sha256"])
                self.assertNotEqual(before["admission_sha256"], after["admission_sha256"])
                self.assertEqual(before["component_sha256"], after["component_sha256"])
                self.assertEqual(before["template_binary_sha256"], after["template_binary_sha256"])

    def test_program_dimensions_data_and_unused_tail_mutations_are_rejected(self) -> None:
        package = transaction(17818, 1)
        addon, record = fixture(17818, package)
        for offset in (0, 63, 64, 68, 72 + len(package) // 2, len(addon) - 1):
            with self.subTest(offset=offset):
                changed = bytearray(addon)
                changed[offset] ^= 1
                with self.assertRaises(ValueError):
                    verify_instantiated_addon(bytes(changed), package, record)

    def test_bounds_overlap_alignment_and_entry_are_rejected(self) -> None:
        package = transaction(17818, 1)
        addon, record = fixture(17818, package)
        address = image_layout(17818).addon_address
        for key, value in (
            ("ax_finalizer_dimensions", address - 8),
            ("ax_finalizer_dimensions", address + 65),
            ("ax_finalizer_dimensions", address + 72),
            ("ax_finalizer_package", address + len(addon)),
            ("ax_fence_entry", address + 4),
        ):
            with self.subTest(key=key, value=value):
                changed = copy.deepcopy(record)
                changed["symbols"][key] = value
                with self.assertRaises(ValueError):
                    verify_instantiated_addon(addon, package, changed)

    def test_component_revision_and_member_budget_cannot_change(self) -> None:
        package = transaction(17818, 1)
        addon, record = fixture(17818, package)
        wrong_revision = transaction(19148, 1)
        over_budget = transaction(17818, 1, 17)
        for changed in (wrong_revision, over_budget):
            with self.assertRaises(ValueError):
                verify_instantiated_addon(fill(addon, changed), changed, record)
        changed_record = copy.deepcopy(record)
        changed_record["component"]["sha256"] = "c" * 64
        with self.assertRaises(ValueError):
            verify_instantiated_addon(addon, package, changed_record)

    def test_plain_receipt_cannot_claim_a_device_admission(self) -> None:
        package = transaction(17818, 1)
        addon, record = fixture(17818, package)
        for key in ("deployable_sb", "physical_device_admission"):
            changed = {**record, key: True}
            with self.assertRaises(ValueError):
                verify_instantiated_addon(addon, package, changed)


if __name__ == "__main__":
    unittest.main()
