#!/usr/bin/env python3
"""Exercise the production ARM allocator adapter at original-service boundaries.

The normal Bootstrap binary supplies the actual adapter instructions. Original
allocation results are injected at its service boundary; this verifies calling
conventions, error handling and ownership accounting, not original-OS behavior.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import unittest
from pathlib import Path
from typing import ClassVar

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from catalog.tests.check_alias_sync import REGS, SAVED, ArmMachine, create_arm_machine

ROOT = Path(__file__).resolve().parents[2]
CODE = 0x6B85B0
STACK = 0x300FFF0
RETURN = 0x4000000
COUNT = 0x1939C
MAX_BYTES = 0x0FFFF000


def word(value: int) -> bytes:
    return struct.pack("<I", value)


class Stock:
    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0x19000, 0x1000),
            (0xEF000, 0x1000),
            (0x600000, 0x100000),
            (0x3000000, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(CODE, image)
        self.uc.mem_write(COUNT, word(17))
        self.symbols = symbols
        self.status = 0
        self.pointer = 0x50000
        self.guard = 0
        self.request = 0
        self.calls: list[str] = []
        self.stopped = False
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    @property
    def count(self) -> int:
        return int.from_bytes(self.uc.mem_read(COUNT, 4), "little")

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.stopped = True
            uc.emu_stop()
            return
        if 0x600000 <= address < 0x700000:
            return
        a, b, c, d = [uc.reg_read(register) for register in REGS]
        if address == 0xEF4C0:
            assert (b, c, d) == (self.request, 1, 2)
            assert self.count == 17
            assert int.from_bytes(uc.mem_read(a, 4), "little") == 0
            self.calls.append("allocate-status")
            # On failure the lower allocator may already have released a
            # partially prepared result. The adapter must not free it again.
            uc.mem_write(a, word(self.pointer))
            result = self.status
        elif address == 0xEF3D0:
            assert (a, b) == (self.pointer, self.request)
            assert self.count == 17
            self.calls.append("guard")
            result = self.guard
        elif address == 0xEF50E:
            assert a == self.pointer and self.count == 17
            self.calls.append("release-raw")
            result = 0
        elif address == 0xEF3FA:
            assert a == self.pointer and self.count == 18
            self.calls.append("release")
            uc.mem_write(COUNT, word(self.count - 1))
            result = 0
        else:
            raise AssertionError(f"unexpected original-OS boundary: 0x{address:x}")
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def invoke(self, name: str, argument: int) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        saved = [0x12340000 + index for index in range(len(SAVED))]
        for register, value in zip(SAVED, saved, strict=True):
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_R0, argument)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.stopped = False
        self.uc.emu_start(self.symbols[name] | 1, 0, count=10000)
        assert self.stopped, "adapter did not return within the instruction bound"
        assert self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert [self.uc.reg_read(register) for register in SAVED] == saved
        return self.uc.reg_read(UC_ARM_REG_R0)

    def allocate(self, count: int) -> int:
        self.request = count
        return self.invoke("ax_stock_allocate", count)


class MemoryContract(unittest.TestCase):
    image: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def fixture(self) -> Stock:
        return Stock(self.image, self.symbols)

    def test_zero_and_unrepresentable_page_counts_do_not_call_original_allocator(self) -> None:
        for count in (0, MAX_BYTES + 1, 0x10000000, 0xFFFFFFE8, 0xFFFFFFFF):
            with self.subTest(count=count):
                stock = self.fixture()
                self.assertEqual(stock.allocate(count), 0)
                self.assertEqual(stock.calls, [])
                self.assertEqual(stock.count, 17)

    def test_small_page_boundary_and_larger_requests_use_original_availability(self) -> None:
        for count in (1, 7, 4095, 4096, 4097, 4 * 1024 * 1024, MAX_BYTES):
            with self.subTest(count=count):
                stock = self.fixture()
                self.assertEqual(stock.allocate(count), stock.pointer)
                self.assertEqual(stock.calls, ["allocate-status", "guard"])
                self.assertEqual(stock.count, 18)
                stock.invoke("ax_stock_release", stock.pointer)
                self.assertEqual(stock.calls[-1], "release")
                self.assertEqual(stock.count, 17)

    def test_original_status_failures_return_without_guard_release_or_unwind(self) -> None:
        for status in (0xF0303001, 0xF0303002, 0xF0303003, 0xFFFFFFFF, 7):
            with self.subTest(status=status):
                stock = self.fixture()
                stock.status = status
                self.assertEqual(stock.allocate(4 * 1024 * 1024), 0)
                self.assertEqual(stock.calls, ["allocate-status"])
                self.assertEqual(stock.count, 17)

    def test_guard_failure_releases_unaccounted_ownership_once(self) -> None:
        stock = self.fixture()
        stock.guard = 1
        self.assertEqual(stock.allocate(64), 0)
        self.assertEqual(stock.calls, ["allocate-status", "guard", "release-raw"])
        self.assertEqual(stock.count, 17)

    def test_overflowing_success_range_releases_without_evaluating_stock_guard(self) -> None:
        stock = self.fixture()
        stock.pointer = 0xFFFFFFF0
        self.assertEqual(stock.allocate(64), 0)
        self.assertEqual(stock.calls, ["allocate-status", "release-raw"])
        self.assertEqual(stock.count, 17)

    def test_null_success_and_null_release_do_not_change_ownership(self) -> None:
        stock = self.fixture()
        stock.pointer = 0
        self.assertEqual(stock.allocate(64), 0)
        stock.invoke("ax_stock_release", 0)
        self.assertEqual(stock.calls, ["allocate-status"])
        self.assertEqual(stock.count, 17)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    output = args.out.resolve()
    if (output == ROOT or ROOT in output.parents) and not output.is_relative_to(ROOT / "build"):
        parser.error("--out must be outside the source repository or under build/")
    image = (args.build_dir / "addon.bin").read_bytes()
    symbols = {}
    for line in (args.build_dir / "symbols.txt").read_text().splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    MemoryContract.image, MemoryContract.symbols = image, symbols
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(MemoryContract)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    report = {
        "schema": "aspex.stock-memory.contract.v1",
        "scope": "production ARM adapter with original-service boundary fixtures",
        "original_os_acceptance": False,
        "device_acceptance": False,
        "binary_sha256": hashlib.sha256(image).hexdigest(),
        "tests": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "success": result.wasSuccessful(),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
