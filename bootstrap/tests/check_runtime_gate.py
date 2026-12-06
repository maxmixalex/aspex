#!/usr/bin/env python3
"""Exercise the production ARM Bootstrap against bounded stock-I/O fixtures.

This checks Runtime selection and publication, not original-OS or device
acceptance. The unchanged normal build runs in Unicorn; only stock file,
allocation, synchronization and the final Runtime-call boundary are supplied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import unittest
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, TypedDict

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
from tests.test_axrt import package
from tools.axrt import parse

ROOT = Path(__file__).resolve().parents[2]
CODE = 0x6B85B0
HEAP = 0x2000000
SCRATCH = 0x3000000
STACK = SCRATCH + 0xFFF0
RETURN = 0x4000000
MISSING = 0xF030500C
SUPPORTED = 0x20100
OLD = 0x20003
VERSION_ERROR = -8


def words(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}I", *values)


def journal(blob: bytes | bytearray, *, sequence: int, bank: int) -> bytes:
    metadata = parse(blob)
    prefix = words(
        0x4A525841,
        1,
        sequence,
        bank,
        metadata["module_version"],
        metadata["crc32"],
        len(blob),
    )
    return prefix + words(zlib.crc32(prefix))


@dataclass
class FileHandle:
    name: str
    position: int
    writable: bool


class Dispatch(TypedDict):
    version: int
    abi: int
    capabilities: int


class Stock:
    """Strict boundary fixtures; all Bootstrap decision logic is real ARM code."""

    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0x20000, 0x20000),
            (0x3B0000, 0x10000),
            (0x600000, 0x100000),
            (HEAP, 0x400000),
            (SCRATCH, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(CODE, image)
        self.symbols = symbols
        self.files: dict[str, bytearray] = {}
        self.handles: dict[int, FileHandle] = {}
        self.next_handle = 1
        self.next_allocation = HEAP
        self.live: dict[int, int] = {}
        self.allocations = 0
        self.writes: list[str] = []
        self.syncs = 0
        self.published: list[tuple[int, int]] = []
        self.dispatched: list[Dispatch] = []
        self.stopped = False
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def word(self, address: int) -> int:
        return int.from_bytes(self.uc.mem_read(address, 4), "little")

    def text(self, address: int) -> str:
        result = bytearray()
        for index in range(16):
            unit = bytes(self.uc.mem_read(address + index * 2, 2))
            if unit == bytes(2):
                return result.decode("utf-16le")
            result += unit
        raise AssertionError("unterminated original file name")

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.stopped = True
            uc.emu_stop()
            return
        a, b, c, _ = [uc.reg_read(reg) for reg in REGS]
        if address == 0x3B0944:
            name = self.text(a)
            mode = bytes(uc.mem_read(b, 2))
            assert mode in (b"r\0", b"w\0")
            writable = mode == b"w\0"
            if not writable and name not in self.files:
                result = MISSING
            else:
                if writable:
                    self.files[name] = bytearray()
                    self.writes.append(name)
                result = self.next_handle
                self.next_handle += 1
                self.handles[result] = FileHandle(name, 0, writable)
        elif address == 0x29000:
            handle = self.handles[a]
            assert not handle.writable
            data = bytes(self.files[handle.name][handle.position : handle.position + c])
            if data:
                uc.mem_write(b, data)
            handle.position += len(data)
            result = len(data)
        elif address == 0x28F76:
            handle = self.handles[a]
            assert handle.writable
            data = bytes(uc.mem_read(b, c))
            self.files[handle.name][handle.position : handle.position + c] = data
            handle.position += c
            result = c
        elif address == 0x28F58:
            self.handles.pop(a)
            result = 0
        elif address == self.symbols["ax_boot_read_u31"]:
            assert a == SCRATCH
            uc.mem_write(b, words(0))
            result = 0
        elif address == self.symbols["ax_stock_allocate"]:
            assert 0 < a < 0x10000
            result = self.next_allocation
            self.next_allocation += (a + 7) & ~7
            assert self.next_allocation < HEAP + 0x400000
            self.live[result] = a
            self.allocations += 1
            # Require the production unload path to erase the whole owned block.
            uc.mem_write(result, b"\xa5" * a)
        elif address == self.symbols["ax_stock_release"]:
            count = self.live.pop(a)
            assert bytes(uc.mem_read(a, count)) == bytes(count)
            result = 0
        elif address == self.symbols["ax_stock_storage_sync"]:
            self.syncs += 1
            result = 0
        elif address == self.symbols["ax_stock_publish_code"]:
            assert any(start <= a < start + count for start, count in self.live.items())
            self.published.append((a, b))
            result = 0
        elif address == self.symbols["ax_boot_call"]:
            api = struct.unpack("<8I", uc.mem_read(b, 32))
            assert api == (
                0x31544241,
                0x10001,
                32,
                19148,
                self.symbols["ax_catalog_class"],
                1,
                0,
                0,
            )
            assert c == SCRATCH + 32 and self.word(c) == 2
            base = a & ~1
            version = self.word(base - 64 + 16)
            assert version >= SUPPORTED
            image_bytes, bss_bytes = self.word(base - 44), self.word(base - 40)
            assert bytes(uc.mem_read(base + image_bytes, bss_bytes)) == bytes(bss_bytes)
            self.dispatched.append({"version": version, "abi": api[1], "capabilities": api[5]})
            result = 42
        elif 0x600000 <= address < 0x700000:
            return
        else:
            raise AssertionError(f"unexpected original-OS boundary: 0x{address:x}")
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def invoke(self, name: str, *args: int) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        saved = [0x12340000 + index for index in range(len(SAVED))]
        for reg, value in zip(SAVED, saved, strict=True):
            self.uc.reg_write(reg, value)
        for reg, value in zip(REGS, args, strict=False):
            self.uc.reg_write(reg, value)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.stopped = False
        self.uc.emu_start(self.symbols[name] | 1, 0, count=2000000)
        assert self.stopped, "Bootstrap did not return within the instruction bound"
        assert not self.handles and not self.live, "file or allocation escaped the call"
        assert self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert [self.uc.reg_read(reg) for reg in SAVED] == saved
        value = self.uc.reg_read(UC_ARM_REG_R0)
        return value if value < 0x80000000 else value - 0x100000000

    def manage(self, operation: int, offset: int = 0) -> tuple[int, int]:
        status = self.invoke("ax_boot_manage", operation, offset, SCRATCH, SCRATCH + 16)
        return status, self.word(SCRATCH + 16)

    def dispatch(self) -> int:
        self.uc.mem_write(SCRATCH + 32, words(2, 0, 0, 7, 0, 0, 0, 0))
        return self.invoke("ax_boot_dispatch", SCRATCH + 32)

    def install(self, version: int, *, bank: int, slot: int, sequence: int) -> None:
        blob = package(module_version=version, bss=16)
        self.files[f"AXRT{bank}.bin"] = blob
        self.files[f"AXRJ{slot}.dat"] = bytearray(journal(blob, sequence=sequence, bank=bank))

    def snapshot(self) -> dict[str, bytes]:
        return {name: bytes(data) for name, data in self.files.items()}


class RuntimeGate(unittest.TestCase):
    image: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def setUp(self) -> None:
        self.stock = Stock(self.image, self.symbols)

    def test_old_staging_cannot_publish_or_replace_current_runtime(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
        stock.files["AXRTSTG.bin"] = package(module_version=OLD)
        before = stock.snapshot()
        self.assertEqual(stock.manage(3), (VERSION_ERROR, 0))
        self.assertEqual(stock.snapshot(), before)
        self.assertEqual((stock.allocations, stock.syncs), (0, 0))
        self.assertFalse(stock.writes)

    def test_old_active_bank_is_invalid_and_never_executes(self) -> None:
        stock = self.stock
        stock.install(OLD, bank=0, slot=0, sequence=1)
        before = stock.snapshot()
        self.assertEqual(stock.manage(0, 0), (0, 0))
        self.assertEqual(stock.manage(0, 1), (0, 3))
        self.assertEqual(stock.manage(0, 7), (0, -VERSION_ERROR))
        self.assertEqual(stock.invoke("ax_boot_catalog_state"), 3)
        self.assertEqual(stock.dispatch(), VERSION_ERROR)
        self.assertEqual(stock.allocations, 0)
        self.assertFalse(stock.published or stock.dispatched or stock.writes)
        self.assertEqual(stock.snapshot(), before)

    def test_corrupt_current_bank_cannot_fall_back_to_old_runtime(self) -> None:
        stock = self.stock
        stock.install(OLD, bank=0, slot=0, sequence=1)
        stock.install(SUPPORTED, bank=1, slot=1, sequence=2)
        stock.files["AXRT1.bin"][-1] ^= 1
        before = stock.snapshot()
        self.assertEqual(stock.invoke("ax_boot_catalog_state"), 3)
        self.assertEqual(stock.manage(0, 7), (0, -VERSION_ERROR))
        self.assertEqual(stock.dispatch(), VERSION_ERROR)
        self.assertFalse(stock.published or stock.dispatched or stock.writes)
        self.assertEqual(stock.snapshot(), before)

    def test_old_newest_bank_can_only_fall_back_to_supported_runtime(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
        stock.install(OLD, bank=1, slot=1, sequence=2)
        before = stock.snapshot()
        self.assertEqual(stock.manage(0, 0), (0, SUPPORTED))
        self.assertEqual(stock.invoke("ax_boot_catalog_state"), 1)
        self.assertEqual(stock.dispatch(), 42)
        self.assertEqual([call["version"] for call in stock.dispatched], [SUPPORTED])
        self.assertEqual(len(stock.published), 1)
        self.assertFalse(stock.writes)
        self.assertEqual(stock.snapshot(), before)

    def test_rollback_does_not_publish_old_previous_bank(self) -> None:
        stock = self.stock
        stock.install(OLD, bank=0, slot=0, sequence=1)
        stock.install(SUPPORTED, bank=1, slot=1, sequence=2)
        before = stock.snapshot()
        self.assertEqual(stock.manage(5), (VERSION_ERROR, 0))
        self.assertEqual(stock.snapshot(), before)
        self.assertEqual((stock.allocations, stock.syncs), (0, 0))
        self.assertFalse(stock.writes)
        self.assertEqual(stock.manage(0, 0), (0, SUPPORTED))

    def test_supported_staging_commits_and_hands_off_bootstrap_contract(self) -> None:
        stock = self.stock
        stock.files["AXRTSTG.bin"] = package(module_version=SUPPORTED, bss=16)
        self.assertEqual(stock.manage(3), (0, SUPPORTED))
        self.assertEqual(stock.writes, ["AXRT0.bin", "AXRJ0.dat"])
        self.assertEqual(stock.syncs, 2)
        self.assertEqual(stock.manage(0, 6), (0, 0x10001))
        self.assertEqual(stock.manage(0, 0), (0, SUPPORTED))
        self.assertEqual(stock.dispatch(), 42)
        self.assertEqual(
            stock.dispatched, [{"version": SUPPORTED, "abi": 0x10001, "capabilities": 1}]
        )

    def test_rollback_to_supported_previous_bank_still_works(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
        stock.install(SUPPORTED + 1, bank=1, slot=1, sequence=2)
        self.assertEqual(stock.manage(5), (0, SUPPORTED))
        self.assertEqual(stock.syncs, 2)
        self.assertEqual(stock.manage(0, 0), (0, SUPPORTED))
        self.assertEqual(stock.dispatch(), 42)
        self.assertEqual([call["version"] for call in stock.dispatched], [SUPPORTED])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    output = args.out.resolve()
    if (output == ROOT or ROOT in output.parents) and not output.is_relative_to(ROOT / "build"):
        parser.error("--out must be outside the source repository or under build/")
    build_dir = args.build_dir.resolve()
    image = (build_dir / "addon.bin").read_bytes()
    symbols = {}
    for line in (build_dir / "symbols.txt").read_text().splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    RuntimeGate.image, RuntimeGate.symbols = image, symbols
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RuntimeGate)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    report = {
        "schema": "aspex.bootstrap.runtime-gate.v1",
        "scope": "production ARM Bootstrap with bounded original-OS boundary fixtures",
        "original_os_acceptance": False,
        "device_acceptance": False,
        "binary_sha256": hashlib.sha256(image).hexdigest(),
        "minimum_runtime": SUPPORTED,
        "rejected_runtime": OLD,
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
