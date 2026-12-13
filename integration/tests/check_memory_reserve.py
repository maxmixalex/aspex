#!/usr/bin/env python3
"""Run the actual Runtime ARM adapter with an authored query semantic fixture.

Original allocation/free outcomes are boundary fixtures. The query is compiled
from our own assembly source, not copied firmware instructions. It executes against
a bounded synthetic descriptor; this is neither original-code nor OS proof.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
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
from tools.axrt import parse

ROOT = Path(__file__).resolve().parents[2]
BASE, STACK, RETURN = 0x600000, 0x300FFF0, 0x4000000
COUNT, TABLE, DESCRIPTOR, QUERY = 0x1939C, 0x57D8, 0x1D208, 0x2BA6E
QUERY_SOURCE = ROOT / "integration/tests/memory_query_fixture.S"


def word(value: int) -> bytes:
    return struct.pack("<I", value)


class Stock:
    def __init__(self, image: bytes, symbols: dict[str, int], query_code: bytes) -> None:
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0x5000, 0x1000),
            (0x19000, 0x1000),
            (0x1D000, 0x1000),
            (0x2B000, 0x1000),
            (0xEF000, 0x1000),
            (BASE, 0x100000),
            (0x3000000, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(BASE, image)
        self.uc.mem_write(QUERY, query_code)
        self.query_bytes = len(query_code)
        self.uc.mem_write(TABLE, word(DESCRIPTOR))
        self.uc.mem_write(COUNT, word(17))
        self.pages = 20
        self.symbols, self.status, self.pointer, self.guard = symbols, 0, 0x50000, 0
        self.request, self.stopped = 0, False
        self.post_allocation_pages: int | None = None
        self.restore_pages = self.pages
        self.calls: list[str] = []
        self.live: set[int] = set()
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    @property
    def count(self) -> int:
        return int.from_bytes(self.uc.mem_read(COUNT, 4), "little")

    @property
    def pages(self) -> int:
        return int.from_bytes(self.uc.mem_read(DESCRIPTOR + 20, 2), "little")

    @pages.setter
    def pages(self, value: int) -> None:
        self.uc.mem_write(DESCRIPTOR + 20, struct.pack("<H", value))

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.stopped = True
            uc.emu_stop()
            return
        if BASE <= address < BASE + 0x100000:
            return
        if QUERY <= address < QUERY + self.query_bytes:
            if address == QUERY:
                assert uc.reg_read(UC_ARM_REG_R0) == 0
                assert self.count == self.before_count
                self.calls.append("read-fixture-unlocked")
            return  # Execute the compiled semantic fixture, not an injected result.
        a, b, c, d = [uc.reg_read(register) for register in REGS]
        if address == 0xEF4C0:
            assert (b, c, d) == (self.request, 1, 2) and self.count == self.before_count
            assert int.from_bytes(uc.mem_read(a, 4), "little") == 0
            self.calls.append("allocate-status")
            uc.mem_write(a, word(self.pointer))
            if not self.status and self.pointer:
                assert self.pointer not in self.live
                self.live.add(self.pointer)
                if self.post_allocation_pages is not None:
                    self.pages = self.post_allocation_pages
            result = self.status
        elif address == 0xEF3D0:
            assert (a, b) == (self.pointer, self.request) and self.count == self.before_count
            self.calls.append("guard")
            result = self.guard
        elif address == 0xEF50E:
            assert a in self.live and self.count == self.before_count
            self.live.remove(a)
            self.pages = self.restore_pages
            self.calls.append("release-raw")
            result = 0
        elif address == 0xEF3FA:
            assert a in self.live
            self.live.remove(a)
            self.calls.append("release-counted")
            uc.mem_write(COUNT, word(self.count - 1))
            result = 0
        else:
            raise AssertionError(f"unexpected original boundary: 0x{address:x}")
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def invoke(self, name: str, argument: int) -> int:
        self.before_count = self.count
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        saved = [0x12340000 + i for i in range(len(SAVED))]
        for register, value in zip(SAVED, saved, strict=True):
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_R0, argument)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.stopped = False
        self.uc.emu_start(self.symbols[name], 0, count=10000)
        assert self.stopped and self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert [self.uc.reg_read(register) for register in SAVED] == saved
        return self.uc.reg_read(UC_ARM_REG_R0)

    def allocate(self, size: int) -> int:
        self.request, self.restore_pages = size, self.pages
        return self.invoke("ax_stock_allocate", size)


class ReserveContract(unittest.TestCase):
    image: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]
    query_code: ClassVar[bytes]

    def fixture(self) -> Stock:
        return Stock(self.image, self.symbols, self.query_code)

    def test_seven_page_boundary_and_original_argument_pair(self) -> None:
        for pages in (0, 4, 5, 6, 7, 8, 75, 76, 0xFFFF):
            with self.subTest(pages=pages):
                stock = self.fixture()
                stock.post_allocation_pages = pages
                accepted = 7 <= pages <= 75
                self.assertEqual(stock.allocate(68967), stock.pointer if accepted else 0)
                self.assertEqual(
                    stock.calls[:3], ["allocate-status", "guard", "read-fixture-unlocked"]
                )
                self.assertEqual(stock.count, 18 if accepted else 17)
                if accepted:
                    stock.invoke("ax_stock_release", stock.pointer)
                    self.assertEqual(stock.calls[-1], "release-counted")
                else:
                    self.assertEqual(stock.calls[-1], "release-raw")
                    self.assertEqual(stock.pages, 20)
                self.assertFalse(stock.live)
                self.assertEqual(stock.count, 17)

    def test_small_blocks_and_page_rounding_receive_same_admission_policy(self) -> None:
        for size in (1, 7, 2048, 2080, 4095, 4096, 4097, 68967, 0x0FFFF000):
            with self.subTest(size=size):
                stock = self.fixture()
                stock.post_allocation_pages = 6
                self.assertEqual(stock.allocate(size), 0)
                self.assertEqual(stock.count, 17)
                self.assertEqual(stock.calls[-2:], ["read-fixture-unlocked", "release-raw"])

    def test_original_failure_does_not_query_or_release_partial_output(self) -> None:
        for status in (0xF0303001, 0xF0303002, 0xF0303003, 0xFFFFFFFF):
            with self.subTest(status=status):
                stock = self.fixture()
                stock.status = status
                self.assertEqual(stock.allocate(2048), 0)
                self.assertEqual(stock.calls, ["allocate-status"])
                self.assertEqual(stock.count, 17)

    def test_pointer_guard_failure_does_not_query(self) -> None:
        stock = self.fixture()
        stock.guard = 1
        self.assertEqual(stock.allocate(64), 0)
        self.assertEqual(stock.calls, ["allocate-status", "guard", "release-raw"])
        self.assertEqual(stock.count, 17)

    def test_range_overflow_does_not_query_or_enter_pointer_guard(self) -> None:
        stock = self.fixture()
        stock.pointer = 0xFFFFFFF0
        self.assertEqual(stock.allocate(64), 0)
        self.assertEqual(stock.calls, ["allocate-status", "release-raw"])

    def test_absent_original_descriptor_returns_zero_and_rejects(self) -> None:
        stock = self.fixture()
        stock.uc.mem_write(TABLE, word(0))
        self.assertEqual(stock.allocate(64), 0)
        self.assertEqual(stock.calls[-2:], ["read-fixture-unlocked", "release-raw"])
        self.assertEqual(stock.count, 17)

    def test_rejected_new_block_preserves_existing_block_and_release(self) -> None:
        stock = self.fixture()
        first = stock.allocate(64)
        self.assertEqual(stock.count, 18)
        stock.pointer += 4096
        stock.post_allocation_pages = 6
        self.assertEqual(stock.allocate(68967), 0)
        self.assertEqual(stock.live, {first})
        self.assertEqual(stock.count, 18)
        stock.pages = 0
        stock.calls.clear()
        stock.invoke("ax_stock_release", first)
        self.assertEqual(stock.calls, ["release-counted"])
        self.assertEqual(stock.count, 17)

    def test_small_allocation_recovers_after_rejected_page_request(self) -> None:
        stock = self.fixture()
        stock.post_allocation_pages = 6
        self.assertEqual(stock.allocate(68967), 0)
        stock.post_allocation_pages = 7
        self.assertEqual(stock.allocate(1024), stock.pointer)
        stock.invoke("ax_stock_release", stock.pointer)
        self.assertEqual(stock.count, 17)
        self.assertFalse(stock.live)

    def test_zero_unrepresentable_and_null_success_never_query(self) -> None:
        for size in (0, 0x0FFFF001, 0x10000000, 0xFFFFFFFF):
            stock = self.fixture()
            self.assertEqual(stock.allocate(size), 0)
            self.assertEqual(stock.calls, [])
        stock = self.fixture()
        stock.pointer = 0
        self.assertEqual(stock.allocate(64), 0)
        stock.invoke("ax_stock_release", 0)
        self.assertEqual(stock.calls, ["allocate-status"])


def compile_query(prefix: str) -> bytes:
    with tempfile.TemporaryDirectory(prefix="aspex-memory-query-") as temporary:
        directory = Path(temporary)
        elf, binary = directory / "query.elf", directory / "query.bin"
        subprocess.run(
            [
                prefix + "gcc",
                "-mcpu=arm926ej-s",
                "-mthumb",
                "-mfloat-abi=soft",
                "-Os",
                "-ffreestanding",
                "-fno-builtin",
                "-fno-pic",
                "-fno-pie",
                "-fno-ident",
                "-fno-stack-protector",
                "-fno-unwind-tables",
                "-fno-asynchronous-unwind-tables",
                "-nostdlib",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wl,--build-id=none",
                f"-Wl,-Ttext=0x{QUERY:x}",
                "-Wl,-e,ax_test_query_unlocked",
                str(QUERY_SOURCE),
                "-o",
                str(elf),
            ],
            check=True,
        )
        names = subprocess.check_output([prefix + "nm", "--defined-only", str(elf)], text=True)
        entries = [
            int(line.split()[0], 16)
            for line in names.splitlines()
            if len(line.split()) == 3 and line.split()[2] == "ax_test_query_unlocked"
        ]
        if entries != [QUERY]:
            raise RuntimeError("Semantic query fixture entry differs from mapped test boundary")
        subprocess.run(
            [prefix + "objcopy", "-O", "binary", "-j", ".text", str(elf), str(binary)], check=True
        )
        code = binary.read_bytes()
        if not code or len(code) > 0x1000 - (QUERY & 0xFFF):
            raise RuntimeError("Semantic query fixture exceeds its bounded mapping")
        return code


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--toolchain-prefix", default="arm-none-eabi-")
    args = parser.parse_args()
    build = json.loads((args.build_dir / "build.json").read_text())
    if build.get("experimental_memory_reserve_pages") != 2:
        parser.error("requires the explicitly enabled experimental reserve candidate")
    data = (args.build_dir / "dist/aspex-runtime.axrt").read_bytes()
    meta = parse(data)
    image = bytearray(data[64 : 64 + meta["image_bytes"]])
    for offset in struct.unpack_from(f"<{meta['reloc_count']}I", data, 64 + len(image)):
        struct.pack_into("<I", image, offset, struct.unpack_from("<I", image, offset)[0] + BASE)
    image.extend(bytes(meta["bss_bytes"]))
    symbols = {}
    for line in (args.build_dir / "symbols.txt").read_text().splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16) + BASE
    ReserveContract.image, ReserveContract.symbols = bytes(image), symbols
    ReserveContract.query_code = compile_query(args.toolchain_prefix)
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(ReserveContract)
    )
    report = {
        "schema": "aspex.experimental-memory-reserve.contract.v2",
        "scope": "actual Runtime ARM adapter with independently authored query semantic fixture; allocator boundaries are fixtures",
        "runtime_sha256": meta["sha256"],
        "query_fixture_source_sha256": hashlib.sha256(QUERY_SOURCE.read_bytes()).hexdigest(),
        "query_fixture_code_sha256": hashlib.sha256(ReserveContract.query_code).hexdigest(),
        "original_query_instructions_executed": False,
        "tests": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "success": result.wasSuccessful(),
        "original_os_acceptance": False,
        "physical_device_acceptance": False,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
