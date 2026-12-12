"""Parse host manifests with the actual resident entry before any firmware I/O."""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import ClassVar

from finalizer.inventory_plan import encode
from migration.msc_v2_records import LFN_OFFSETS, RawSlot, lfn_checksum
from tests.test_catalog_control import ROOT
from tests.test_finalizer_inventory_plan import member
from tests.test_finalizer_inventory_tree import fixture
from tests.test_stock_purge import compile_command as purge_command


def compile_plan_command(binary: Path) -> list[str]:
    # Link the actual purge initializer and its existing fail-closed ABI fixture.
    # The fixture's normal entry remains available to its own independent test.
    command = purge_command(binary)
    command += [
        "-DAX_FINALIZER_MEMBER_CAPACITY=8",
        "-DAX_FINALIZER_TREE_CAPACITY=8",
        "-DAX_STOCK_PURGE_TEST_MAIN=stock_purge_fixture_main",
        str(ROOT / "finalizer/tests/finalizer_plan_test.c"),
    ]
    return command


class NativePlan(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    folder: ClassVar[Path]
    binary: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-resident-plan-")
        cls.folder = Path(cls.temporary.name)
        cls.binary = cls.folder / "plan"
        built = subprocess.run(
            compile_plan_command(cls.binary), capture_output=True, text=True, check=False
        )
        if built.returncode:
            cls.temporary.cleanup()
            raise AssertionError(built.stdout + built.stderr)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def parse(self, raw: bytes, mode: int = 0) -> tuple[int, ...]:
        source = self.folder / "input.plan"
        source.write_bytes(raw)
        result = subprocess.run(
            [str(self.binary), str(source), *([str(mode)] if mode else [])],
            capture_output=True,
            text=True,
            check=False,
            env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        fields = tuple(int(value) for value in result.stdout.split())
        self.assertEqual(len(fields), 6 if mode else 3, result.stdout)
        return fields

    def test_both_wire_versions_enter_the_real_resident_parser(self) -> None:
        roots, tree = fixture()
        self.assertEqual(self.parse(encode(roots)), (0, 1, 0))
        self.assertEqual(self.parse(encode(roots, tree=tree)), (0, 1, 3))
        legacy = (
            member("AX3MIG0.DAT", b"AX3MIG0 DAT", 0),
            member("KEEP.TXT", b"KEEP    TXT", 1),
            member("ASPEXUSB.DAT", b"ASPEXUSBDAT", 2),
        )
        self.assertEqual(self.parse(encode(legacy)), (0, 3, 0))

    def test_tree_plan_retires_scratch_before_real_purge_init(self) -> None:
        roots, tree = fixture()
        self.assertEqual(self.parse(encode(roots, tree=tree), 1), (0, 1, 3, 0, 0, 0))
        self.assertEqual(self.parse(encode(roots), 1), (0, 1, 0, 0, 0, 0))
        # An unrelated dirty field must still fail the complete zero-state gate.
        self.assertEqual(self.parse(encode(roots, tree=tree), 2), (0, 1, 3, -8, 0, 1))

    def test_tree_digest_failure_also_retires_only_its_scratch(self) -> None:
        roots, tree = fixture()
        raw = encode(roots, tree=tree)
        changed = bytearray(raw)
        changed[32] ^= 1  # Successful digest, mismatched expected result.
        self.assertEqual(self.parse(bytes(changed), 1), (-9, 1, 3, -1, 0, 0))
        # The last child reuses the root cluster: the real validator first sets
        # earlier bitmap bits, then rejects this collision during the same walk.
        changed = bytearray(raw)
        tail = struct.unpack_from("<I", raw, 28)[0]
        child = tail + 16 + 2 * 176
        slots = struct.unpack_from("<I", raw, child + 12)[0]
        links = struct.unpack_from("<I", raw, child + 20)[0]
        struct.pack_into("<H", changed, slots + 16 + 26, 2)
        struct.pack_into("<I", changed, links, 2)
        self.assertEqual(self.parse(bytes(changed), 1), (-9, 1, 3, -1, 0, 0))
        self.assertEqual(self.parse(bytes(changed), 2), (-9, 1, 3, -1, 0, 1))

    def test_installed_catalog_is_rejected_only_at_root(self) -> None:
        roots, tree = fixture()
        child = tree[-1].member
        raw = bytearray(child.slots[0].raw)
        raw[:11] = b"ASPEX~1 HPA"
        lfn = bytearray(32)
        lfn[0], lfn[11], lfn[13] = 0x41, 15, lfn_checksum(bytes(raw))
        units = [*map(ord, "Aspex.hpapp"), 0, 0xFFFF]
        for offset, unit in zip(LFN_OFFSETS, units, strict=True):
            struct.pack_into("<H", lfn, offset, unit)
        child = replace(
            child,
            name="Aspex.hpapp".encode("utf-16le"),
            slots=(
                replace(child.slots[0], index=3, token_high=96, raw=bytes(raw)),
                RawSlot(2, 2, child.slots[0].token_low, 64, bytes(lfn)),
            ),
        )
        self.assertNotEqual(self.parse(encode((child,)))[0], 0)
        retained = (*tree[:-1], replace(tree[-1], member=child))
        self.assertEqual(self.parse(encode(roots, tree=retained)), (0, 1, 3))

    def test_bad_structure_digest_and_extent_are_rejected_before_io(self) -> None:
        roots, tree = fixture()
        raw = encode(roots, tree=tree)
        tail = struct.unpack_from("<I", raw, 28)[0]
        first = tail + 16
        second = first + 176
        third = second + 176
        # Every input reaches the real parser in its own clean address space.
        offsets = (
            0,
            8,
            12,
            16,
            20,
            24,
            28,
            32,
            64,
            68,
            76,
            80,
            84,
            88,
            92,
            tail,
            tail + 4,
            tail + 8,
            tail + 12,
            first,
            first + 64,
            first + 68,
            first + 72,
            first + 76,
            first + 80 + 4,
            first + 128 + 4,
            second + 64,
            third + 68,
            third + 80,
        )
        for offset in offsets:
            changed = bytearray(raw)
            changed[offset] ^= 1
            with self.subTest(offset=offset):
                self.assertNotEqual(self.parse(bytes(changed))[0], 0)
        for length in (0, 8, 63, tail - 1, tail, first, first + 175, len(raw) - 1):
            with self.subTest(length=length):
                self.assertNotEqual(self.parse(raw[:length])[0], 0)
        extra = bytearray(raw + bytes(4))
        struct.pack_into("<I", extra, 12, len(extra))
        self.assertNotEqual(self.parse(bytes(extra))[0], 0)
        child_slots = struct.unpack_from("<I", raw, third + 12)[0]
        changed = bytearray(raw)
        changed[child_slots + 16 + 11] |= 0x10
        self.assertNotEqual(self.parse(bytes(changed))[0], 0)


if __name__ == "__main__":
    unittest.main()
