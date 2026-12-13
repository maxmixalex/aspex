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
RUNTIME_RETURN = RETURN + 4
MISSING = 0xF030500C
SUPPORTED = 0x30000
OLD = 0x20205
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
        self.home_input = "ax_boot_home_capture" in symbols
        self.bootstrap_abi = 0x10006 if self.home_input else 0x10005
        self.bootstrap_bytes = 48 if self.home_input else 44
        self.home_capability = 64 if self.home_input else 0
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0x9000, 0x1000),  # A null original G0 has no Catalog cache to invalidate.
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
        self.allocation_requests: list[int] = []
        self.fail_allocations = False
        self.read_limits: dict[tuple[str, int], int] = {}
        self.read_limits_after_write: dict[tuple[str, int], int] = {}
        self.read_failures: set[tuple[str, int]] = set()
        self.seek_failures: set[tuple[str, int]] = set()
        self.write_limit: int | None = None
        self.write_limits: dict[str, int] = {}
        self.corrupt_written_bank = False
        self.close_failures: set[str] = set()
        self.fail_sync_on: int | None = None
        self.reads: list[tuple[str, int, int]] = []
        self.write_counts: list[int] = []
        self.writes: list[str] = []
        self.syncs = 0
        self.published: list[tuple[int, int]] = []
        self.dispatched: list[Dispatch] = []
        self.callback_updates: list[bytearray] = []
        self.callback_results: list[tuple[int, int]] = []
        self.callback_slots: list[int] = []
        self.callback_address = 0
        self.runtime_return = 0
        self.fail_allocations_during_callback = False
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
        if address == RUNTIME_RETURN:
            assert self.live, "the calling Runtime must remain resident during publication"
            status = uc.reg_read(UC_ARM_REG_R0)
            if status >= 0x80000000:
                status -= 0x100000000
            self.callback_results.append((status, self.word(SCRATCH + 16)))
            if self.callback_updates:
                self.call_update()
            else:
                uc.reg_write(UC_ARM_REG_R0, 42)
                uc.reg_write(UC_ARM_REG_PC, self.runtime_return)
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
            self.reads.append((handle.name, handle.position, c))
            count = min(c, self.read_limits.get((handle.name, handle.position), c))
            if self.writes:
                count = min(
                    count, self.read_limits_after_write.get((handle.name, handle.position), count)
                )
            data = bytes(self.files[handle.name][handle.position : handle.position + count])
            if (handle.name, handle.position) in self.read_failures:
                result = -1
            else:
                if data:
                    uc.mem_write(b, data)
                handle.position += len(data)
                result = len(data)
        elif address == 0x28F76:
            handle = self.handles[a]
            assert handle.writable
            self.write_counts.append(c)
            count = min(c, self.write_limit) if self.write_limit is not None else c
            count = min(count, self.write_limits.get(handle.name, count))
            written = bytearray(uc.mem_read(b, count))
            if self.corrupt_written_bank and handle.name.startswith("AXRT") and written:
                written[-1] ^= 1
            self.files[handle.name][handle.position : handle.position + count] = written
            handle.position += count
            result = count
        elif address == 0x28FA4:
            handle = self.handles[a]
            assert not handle.writable and c == 0 and b <= len(self.files[handle.name])
            result = -1 if (handle.name, b) in self.seek_failures else 0
            if not result:
                handle.position = b
        elif address == 0x28F58:
            handle = self.handles.pop(a)
            result = -1 if handle.name in self.close_failures else 0
        elif address == self.symbols["ax_boot_read_u31"]:
            assert a == SCRATCH
            uc.mem_write(b, words(0))
            result = 0
        elif address == self.symbols["ax_stock_allocate"]:
            assert a > 0
            self.allocation_requests.append(a)
            if self.fail_allocations or a > HEAP + 0x400000 - self.next_allocation:
                result = 0
            else:
                result = self.next_allocation
                self.next_allocation += (a + 7) & ~7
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
            result = -1 if self.syncs == self.fail_sync_on else 0
        elif address == self.symbols["ax_stock_publish_code"]:
            assert any(start <= a < start + count for start, count in self.live.items())
            assert not self.handles, "Runtime published before its input was closed"
            self.published.append((a, b))
            result = 0
        elif address == self.symbols["ax_boot_call"]:
            api = struct.unpack("<8I", uc.mem_read(b, 32))
            assert api[:5] == (
                0x31544241,
                self.bootstrap_abi,
                self.bootstrap_bytes,
                19148,
                self.symbols["ax_catalog_class"],
            )
            assert api[7] == 0
            assert struct.unpack("<2I", uc.mem_read(b + 32, 8)) == (
                self.symbols["ax_boot_maintenance_arm"] | 1,
                self.symbols["ax_boot_maintenance_cancel"] | 1,
            )
            callbacks = [self.symbols[name] | 1 for name in ("runtime_seal0", "runtime_seal1")]
            assert api[6] in callbacks
            slot = callbacks.index(api[6])
            self.callback_slots.append(slot)
            assert c == SCRATCH + 32 and self.word(c) == 6
            base = a & ~1
            version = self.word(base - 64 + 16)
            assert version >= SUPPORTED
            assert struct.unpack_from("<I", self.files[f"AXRJ{slot}.dat"], 16)[0] == version
            image_bytes, bss_bytes = self.word(base - 44), self.word(base - 40)
            assert bytes(uc.mem_read(base + image_bytes, bss_bytes)) == bytes(bss_bytes)
            # Compare every relocated byte with the closed, journal-selected
            # source. The load allocation must not retain the relocation table.
            bank = struct.unpack_from("<I", self.files[f"AXRJ{slot}.dat"], 12)[0]
            source = self.files[f"AXRT{bank}.bin"]
            metadata = parse(source)
            paired = metadata["format"] == 2
            assert api[5] == ((44 if paired else 12) | self.home_capability)
            if self.home_input:
                descriptor = struct.unpack("<3I", uc.mem_read(self.word(b + 44), 12))
                assert descriptor[0] == 12
                assert descriptor[2] == self.symbols["ax_boot_home_capture"] | 1
                assert uc.reg_read(UC_ARM_REG_SP) <= descriptor[1] < STACK
            reader = self.word(b + 40)
            if paired:
                fields = struct.unpack("<7I", uc.mem_read(reader, 28))
                assert fields[:5] == (
                    28,
                    0x10000,
                    metadata["shell"]["file_bytes"],
                    version,
                    metadata["shell"]["crc32"],
                )
                assert fields[6] == self.symbols["read_shell_module"] | 1
                bank_identity, start, expected_header = struct.unpack(
                    "<3I", uc.mem_read(fields[5], 12)
                )
                assert (
                    bank_identity == bank
                    and start == 64 + image_bytes + 4 * metadata["reloc_count"]
                )
                assert bytes(uc.mem_read(expected_header, 64)) == source[:64]
            else:
                assert not reader
            expected = bytearray(source[64 : 64 + image_bytes])
            for site in struct.unpack_from(
                f"<{metadata['reloc_count']}I", source, 64 + image_bytes
            ):
                target = struct.unpack_from("<I", expected, site)[0]
                struct.pack_into("<I", expected, site, base + target)
            assert bytes(uc.mem_read(base, image_bytes)) == expected
            assert next(iter(self.live.values())) == 64 + image_bytes + bss_bytes + 7
            self.dispatched.append({"version": version, "abi": api[1], "capabilities": api[5]})
            if self.callback_updates:
                self.callback_address = api[6]
                self.runtime_return = uc.reg_read(UC_ARM_REG_LR)
                self.call_update()
                return
            result = 42
        elif 0x600000 <= address < 0x700000:
            return
        else:
            raise AssertionError(f"unexpected original-OS boundary: 0x{address:x}")
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def call_update(self) -> None:
        """Supply a closed staging file at the resident Runtime-call boundary."""
        assert self.live and self.callback_address and self.callback_updates
        self.files["AXRTSTG.bin"] = bytearray(self.callback_updates.pop(0))
        if self.fail_allocations_during_callback:
            self.fail_allocations = True
        self.uc.reg_write(UC_ARM_REG_R0, SCRATCH + 16)
        self.uc.reg_write(UC_ARM_REG_LR, RUNTIME_RETURN)
        self.uc.reg_write(UC_ARM_REG_PC, self.callback_address)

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
        self.uc.emu_start(self.symbols[name] | 1, 0, count=20000000)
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
        self.uc.mem_write(SCRATCH + 32, words(6, 0, 0, 0x41535058, 0, 0, 0, 0))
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
        self.assertEqual(stock.manage(0, 6), (0, stock.bootstrap_abi))
        self.assertEqual(stock.manage(0, 0), (0, SUPPORTED))
        self.assertEqual(stock.dispatch(), 42)
        self.assertEqual(
            stock.dispatched,
            [
                {
                    "version": SUPPORTED,
                    "abi": stock.bootstrap_abi,
                    "capabilities": 12 | stock.home_capability,
                }
            ],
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

    def test_file_update_callback_reuses_protected_bank_and_seals_after_close(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
        previous = bytes(stock.files["AXRT0.bin"])
        stock.files["AXRTSTG.bin"] = package(module_version=SUPPORTED + 1, bss=16)
        self.assertEqual(stock.invoke("runtime_seal0", SCRATCH + 16), 0)
        self.assertEqual(stock.word(SCRATCH + 16), SUPPORTED + 1)
        self.assertEqual(stock.files["AXRT0.bin"], previous)
        self.assertEqual(stock.manage(0, 0), (0, SUPPORTED + 1))
        self.assertGreaterEqual(stock.syncs, 2)
        before = stock.snapshot()
        self.assertEqual(stock.invoke("runtime_seal0", SCRATCH + 16), VERSION_ERROR)
        self.assertEqual(stock.snapshot(), before)

    def test_seal_and_catalog_need_no_execution_allocation_but_dispatch_does(self) -> None:
        stock = self.stock
        stock.fail_allocations = True
        blob = package(
            image=words(0xE12FFF1E) + bytes(4092),
            bss=128 * 1024 * 1024,
            module_version=SUPPORTED,
        )
        stock.files["AXRTSTG.bin"] = blob
        self.assertEqual(stock.manage(3), (0, SUPPORTED))
        self.assertEqual(stock.files["AXRT0.bin"], blob)
        self.assertEqual(stock.invoke("ax_boot_catalog_state"), 1)
        self.assertFalse(stock.allocation_requests or stock.published or stock.dispatched)
        self.assertLessEqual(max(count for _, _, count in stock.reads), 512)
        self.assertLessEqual(max(stock.write_counts), 512)
        self.assertEqual(stock.dispatch(), -4)
        self.assertEqual(stock.allocation_requests, [64 + 4096 + 128 * 1024 * 1024 + 7])
        self.assertFalse(stock.published or stock.dispatched)

    def test_resident_fallback_remains_protected_across_two_callback_updates(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
        large = package(bss=128 * 1024 * 1024, module_version=SUPPORTED + 1)
        stock.files["AXRT1.bin"] = large
        stock.files["AXRJ1.dat"] = bytearray(journal(large, sequence=2, bank=1))
        protected = {name: bytes(stock.files[name]) for name in ("AXRT0.bin", "AXRJ0.dat")}
        stock.callback_updates = [
            package(bss=128 * 1024 * 1024, module_version=SUPPORTED + 2),
            package(bss=128 * 1024 * 1024, module_version=SUPPORTED + 3),
        ]
        stock.fail_allocations_during_callback = True
        self.assertEqual(stock.dispatch(), 42)
        self.assertEqual(stock.callback_slots, [0])
        self.assertEqual(stock.callback_results, [(0, SUPPORTED + 2), (0, SUPPORTED + 3)])
        self.assertEqual([call["version"] for call in stock.dispatched], [SUPPORTED])
        self.assertEqual(len(stock.allocation_requests), 2)
        self.assertGreater(stock.allocation_requests[0], 128 * 1024 * 1024)
        self.assertLess(stock.allocation_requests[1], 128)
        self.assertEqual(stock.writes, ["AXRT1.bin", "AXRJ1.dat"] * 2)
        for name, data in protected.items():
            self.assertEqual(stock.files[name], data)
        stock.fail_allocations = False
        self.assertEqual(stock.dispatch(), 42)
        self.assertEqual(stock.dispatched[-1]["version"], SUPPORTED)

    def test_context_free_seal_rejects_uncertain_execution_bank_on_oom(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
        large = package(bss=128 * 1024 * 1024, module_version=SUPPORTED + 1)
        stock.files["AXRT1.bin"] = large
        stock.files["AXRJ1.dat"] = bytearray(journal(large, sequence=2, bank=1))
        stock.files["AXRTSTG.bin"] = package(module_version=SUPPORTED + 2)
        before = stock.snapshot()
        self.assertEqual(stock.manage(3), (-4, 0))
        self.assertEqual(stock.snapshot(), before)
        self.assertFalse(stock.writes)
        self.assertEqual(stock.dispatch(), 42)
        self.assertEqual(stock.dispatched[-1]["version"], SUPPORTED)

    def test_stream_validator_rejects_header_crc_and_eof_damage_before_writes(self) -> None:
        valid = package(image=words(0xE12FFF1E, 0), sites=(4,), module_version=SUPPORTED)
        invalid_header = bytearray(valid)
        struct.pack_into("<I", invalid_header, 44, 1)
        invalid_crc = bytearray(valid)
        invalid_crc[64] ^= 1
        cases = (
            (invalid_header, -2),
            (invalid_crc, -6),
            (valid + bytes(1), -2),
            (valid[:63], -5),
            (valid[:-1], -5),
        )
        for blob, expected in cases:
            with self.subTest(expected=expected, bytes=len(blob)):
                stock = Stock(self.image, self.symbols)
                stock.files["AXRTSTG.bin"] = blob
                before = stock.snapshot()
                self.assertEqual(stock.manage(3), (expected, 0))
                self.assertEqual(stock.snapshot(), before)
                self.assertFalse(stock.writes or stock.allocation_requests)

    def test_stream_relocations_use_same_order_range_and_target_rules_as_load(self) -> None:
        cases = (
            package(image=words(0xE12FFF1E, 0), sites=(2,), module_version=SUPPORTED),
            package(image=words(0xE12FFF1E, 0), sites=(8,), module_version=SUPPORTED),
            package(image=words(0xE12FFF1E, 0), sites=(4, 4), module_version=SUPPORTED),
            package(image=words(0xE12FFF1E, 0, 0), sites=(8, 4), module_version=SUPPORTED),
            package(image=words(0xE12FFF1E, 8), sites=(4,), module_version=SUPPORTED),
            package(image=words(0xE12FFF1E, 9), sites=(4,), module_version=SUPPORTED),
        )
        for blob in cases:
            with self.subTest(sha256=hashlib.sha256(blob).hexdigest()):
                stock = Stock(self.image, self.symbols)
                stock.files["AXRTSTG.bin"] = blob
                self.assertEqual(stock.manage(3), (-7, 0))
                self.assertFalse(stock.writes or stock.allocation_requests)
                stock.files["AXRT0.bin"] = bytearray(blob)
                crc = struct.unpack_from("<I", blob, 40)[0]
                prefix = words(0x4A525841, 1, 1, 0, SUPPORTED, crc, len(blob))
                stock.files["AXRJ0.dat"] = bytearray(prefix + words(zlib.crc32(prefix)))
                self.assertEqual(stock.dispatch(), -7)
                self.assertFalse(stock.published or stock.dispatched)

    def test_relocation_batches_keep_order_and_allow_internal_bss_thumb_targets(self) -> None:
        image = words(0xE12FFF1E, 1025) + bytes(1016)
        sites = tuple(range(4, 524, 4))
        stock = self.stock
        stock.files["AXRTSTG.bin"] = package(
            image=image, bss=4, sites=sites, module_version=SUPPORTED
        )
        self.assertEqual(stock.manage(3), (0, SUPPORTED))
        self.assertEqual(stock.invoke("ax_boot_catalog_state"), 1)
        self.assertFalse(stock.allocation_requests)
        self.assertEqual(stock.dispatch(), 42)
        sites = (*sites[:128], sites[127], sites[129])
        stock.files["AXRTSTG.bin"] = package(
            image=image, bss=4, sites=sites, module_version=SUPPORTED + 1
        )
        before = stock.snapshot()
        self.assertEqual(stock.manage(3), (-7, 0))
        self.assertEqual(stock.snapshot(), before)

    def test_streamed_relocations_do_not_enlarge_resident_allocation(self) -> None:
        # The table is larger than BSS and crosses three stream batches. Both
        # aligned and unaligned raw allocations preserve exact output and wipe.
        image = words(0xE12FFF1E, 2049) + bytes(2040)
        sites = tuple(range(4, 1536, 4))
        blob = package(image=image, bss=8, sites=sites, module_version=SUPPORTED)
        expected = 64 + len(image) + 8 + 7
        for alignment in (0, 1, 7):
            with self.subTest(alignment=alignment):
                stock = Stock(self.image, self.symbols)
                stock.next_allocation += alignment
                stock.files["AXRT0.bin"] = bytearray(blob)
                stock.files["AXRJ0.dat"] = bytearray(journal(blob, sequence=1, bank=0))
                self.assertEqual(stock.dispatch(), 42)
                self.assertEqual(stock.allocation_requests, [expected])
                self.assertLess(expected, len(blob) + 7)
                table_reads = [
                    count
                    for name, offset, count in stock.reads
                    if name == "AXRT0.bin" and offset >= 64 + len(image) and count > 1
                ]
                self.assertEqual(table_reads, [512, 512, 508])

    def test_streamed_execution_failure_never_publishes_partial_relocations(self) -> None:
        image = words(0xE12FFF1E, 1025) + bytes(1016)
        blob = package(image=image, bss=4, sites=tuple(range(4, 524, 4)), module_version=SUPPORTED)
        table = 64 + len(image)
        for fault in ("short_image", "short_batch", "short_final", "eof_io", "close", "crc"):
            with self.subTest(fault=fault):
                stock = Stock(self.image, self.symbols)
                stock.files["AXRT0.bin"] = bytearray(blob)
                stock.files["AXRJ0.dat"] = bytearray(journal(blob, sequence=1, bank=0))
                if fault == "short_image":
                    stock.read_limits[("AXRT0.bin", 64)] = len(image) - 1
                elif fault == "short_batch":
                    stock.read_limits[("AXRT0.bin", table)] = 508
                elif fault == "short_final":
                    stock.read_limits[("AXRT0.bin", table + 512)] = 4
                elif fault == "eof_io":
                    stock.read_failures.add(("AXRT0.bin", len(blob)))
                elif fault == "close":
                    stock.close_failures.add("AXRT0.bin")
                else:
                    # This also makes the last site invalid. Integrity failure
                    # must still take precedence over the relocation error.
                    stock.files["AXRT0.bin"][-1] ^= 0x80
                self.assertEqual(stock.dispatch(), -6 if fault == "crc" else -5)
                self.assertFalse(stock.published or stock.dispatched or stock.live)

    def test_pair_is_published_atomically_and_only_core_is_resident(self) -> None:
        child = package(image=words(0xE12FFF1E, 9), bss=8, sites=(4,), module_version=SUPPORTED)
        pair = package(bss=16, module_version=SUPPORTED, shell=child)
        stock = self.stock
        stock.files["AXRTSTG.bin"] = pair
        self.assertEqual(stock.manage(3), (0, SUPPORTED))
        self.assertEqual(stock.files["AXRT0.bin"], pair)
        self.assertEqual(stock.dispatch(), 42)
        self.assertEqual(stock.allocation_requests, [64 + 4 + 16 + 7])
        self.assertEqual(stock.dispatched[0]["capabilities"], 44 | stock.home_capability)

    def test_pair_rejects_invalid_child_before_commit_or_execution(self) -> None:
        valid = package(module_version=SUPPORTED)
        invalid = (
            package(module_version=SUPPORTED + 1),
            package(module_version=SUPPORTED, shell=valid),
            package(image=words(0xE12FFF1E, 8), sites=(4,), module_version=SUPPORTED),
        )
        for child in invalid:
            with self.subTest(child=hashlib.sha256(child).hexdigest()):
                stock = Stock(self.image, self.symbols)
                pair = package(module_version=SUPPORTED, shell=child)
                stock.files["AXRTSTG.bin"] = pair
                self.assertIn(stock.manage(3)[0], (-2, -7))
                self.assertFalse(stock.writes or stock.allocations)
                stock.files["AXRT0.bin"] = pair
                prefix = words(
                    0x4A525841, 1, 1, 0, SUPPORTED, struct.unpack_from("<I", pair, 40)[0], len(pair)
                )
                stock.files["AXRJ0.dat"] = bytearray(prefix + words(zlib.crc32(prefix)))
                self.assertIn(stock.dispatch(), (-2, -7))
                self.assertFalse(stock.published or stock.dispatched)

    def test_module_reader_checks_extent_identity_io_and_closes_each_call(self) -> None:
        child = package(image=words(0xE12FFF1E, 1), sites=(4,), module_version=SUPPORTED)
        pair = package(module_version=SUPPORTED, shell=child)
        stock = self.stock
        stock.files["AXRT1.bin"] = pair
        context, header, output = SCRATCH + 128, SCRATCH + 192, SCRATCH + 512
        stock.uc.mem_write(context, words(1, 68, header))
        stock.uc.mem_write(header, bytes(pair[:64]))
        for offset, count in ((0, 64), (64, 8), (72, 4)):
            self.assertEqual(
                stock.invoke("read_shell_module", context, offset, output, count), count
            )
            self.assertEqual(
                bytes(stock.uc.mem_read(output, count)), child[offset : offset + count]
            )
        for offset, count in ((len(child), 1), (0, 0), (0xFFFFFFFF, 2)):
            self.assertEqual(stock.invoke("read_shell_module", context, offset, output, count), -1)
        stock.close_failures.add("AXRT1.bin")
        self.assertEqual(stock.invoke("read_shell_module", context, 0, output, 8), -5)
        stock.close_failures.clear()
        stock.files["AXRT1.bin"][16] ^= 1
        self.assertEqual(stock.invoke("read_shell_module", context, 0, output, 8), -11)

    def test_short_reads_and_seek_errors_never_publish(self) -> None:
        blob = package(image=words(0xE12FFF1E, 0), sites=(4,), module_version=SUPPORTED)
        for kind, position in (
            ("short", 0),
            ("short", 64),
            ("short", 72),
            ("short", 68),
            ("seek", 72),
            ("seek", 68),
            ("read", len(blob)),
        ):
            with self.subTest(kind=kind, position=position):
                stock = Stock(self.image, self.symbols)
                stock.files["AXRTSTG.bin"] = bytearray(blob)
                key = ("AXRTSTG.bin", position)
                if kind == "short":
                    stock.read_limits[key] = 0
                elif kind == "seek":
                    stock.seek_failures.add(key)
                else:
                    stock.read_failures.add(key)
                self.assertEqual(stock.manage(3), (-5, 0))
                self.assertFalse(stock.writes or stock.allocation_requests)

    def test_bound_callback_rejects_missing_disabled_damaged_or_mismatched_record(self) -> None:
        for fault in ("missing", "disabled", "damage", "mismatch"):
            with self.subTest(fault=fault):
                stock = Stock(self.image, self.symbols)
                stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
                stock.install(SUPPORTED + 1, bank=1, slot=1, sequence=2)
                stock.files["AXRTSTG.bin"] = package(module_version=SUPPORTED + 2)
                if fault == "missing":
                    del stock.files["AXRJ0.dat"]
                elif fault == "disabled":
                    prefix = words(0x4A525841, 1, 1, 0xFFFFFFFF, 0, 0, 0)
                    stock.files["AXRJ0.dat"] = bytearray(prefix + words(zlib.crc32(prefix)))
                elif fault == "damage":
                    stock.files["AXRT0.bin"][-1] ^= 1
                else:
                    record = stock.files["AXRJ0.dat"]
                    record[20] ^= 1
                    struct.pack_into("<I", record, 28, zlib.crc32(record[:28]))
                before = stock.snapshot()
                status = stock.invoke("runtime_seal0", SCRATCH + 16)
                self.assertIn(status, (-6, -11))
                self.assertEqual(stock.word(SCRATCH + 16), 0)
                self.assertEqual(stock.snapshot(), before)
                self.assertFalse(stock.writes or stock.allocation_requests)

    def test_callback_slot_is_independent_of_bank_number(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=1, sequence=1)
        protected = {name: bytes(stock.files[name]) for name in ("AXRT0.bin", "AXRJ1.dat")}
        stock.callback_updates = [package(module_version=SUPPORTED + 1)]
        stock.fail_allocations_during_callback = True
        self.assertEqual(stock.dispatch(), 42)
        self.assertEqual(stock.callback_slots, [1])
        self.assertEqual(stock.callback_results, [(0, SUPPORTED + 1)])
        self.assertEqual(stock.writes, ["AXRT1.bin", "AXRJ0.dat"])
        for name, data in protected.items():
            self.assertEqual(stock.files[name], data)
        self.assertEqual(len(stock.allocation_requests), 1)

    def test_copy_readback_close_and_commit_failures_preserve_recovery(self) -> None:
        for fault in (
            "copy-read",
            "copy-write",
            "readback",
            "corruption",
            "close",
            "barrier",
            "journal",
        ):
            with self.subTest(fault=fault):
                stock = Stock(self.image, self.symbols)
                stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
                protected = {name: bytes(stock.files[name]) for name in ("AXRT0.bin", "AXRJ0.dat")}
                stock.files["AXRTSTG.bin"] = package(module_version=SUPPORTED + 1)
                if fault == "copy-read":
                    stock.read_limits_after_write[("AXRTSTG.bin", 0)] = 0
                elif fault == "copy-write":
                    stock.write_limits["AXRT1.bin"] = 1
                elif fault == "readback":
                    stock.read_limits[("AXRT1.bin", 64)] = 0
                elif fault == "corruption":
                    stock.corrupt_written_bank = True
                elif fault == "close":
                    stock.close_failures.add("AXRT1.bin")
                elif fault == "barrier":
                    stock.fail_sync_on = 1
                else:
                    stock.write_limits["AXRJ1.dat"] = 0
                status = stock.invoke("runtime_seal0", SCRATCH + 16)
                self.assertIn(status, (-5, -6))
                self.assertEqual(stock.word(SCRATCH + 16), 0)
                for name, data in protected.items():
                    self.assertEqual(stock.files[name], data)
                self.assertFalse(stock.allocation_requests)
                self.assertNotIn("AXRT0.bin", stock.writes)
                self.assertNotIn("AXRJ0.dat", stock.writes)
                self.assertEqual(stock.dispatch(), 42)
                self.assertEqual([call["version"] for call in stock.dispatched], [SUPPORTED])

    def test_management_preserves_only_valid_fallback_and_rejects_uncertain_reads(self) -> None:
        for fault in ("missing", "crc", "short"):
            with self.subTest(fault=fault):
                stock = Stock(self.image, self.symbols)
                stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
                stock.install(SUPPORTED + 1, bank=1, slot=1, sequence=2)
                stock.files["AXRTSTG.bin"] = package(module_version=SUPPORTED + 2)
                if fault == "missing":
                    del stock.files["AXRT1.bin"]
                elif fault == "crc":
                    stock.files["AXRT1.bin"][-1] ^= 1
                else:
                    stock.read_limits[("AXRT1.bin", 0)] = 32
                before = stock.snapshot()
                if fault == "short":
                    self.assertEqual(stock.manage(3), (-5, 0))
                    self.assertEqual(stock.snapshot(), before)
                    self.assertFalse(stock.writes or stock.allocation_requests)
                else:
                    self.assertEqual(stock.manage(3), (0, SUPPORTED + 2))
                    self.assertEqual(stock.writes, ["AXRT1.bin", "AXRJ1.dat"])
                    for name in ("AXRT0.bin", "AXRJ0.dat"):
                        self.assertEqual(stock.files[name], before[name])
                    self.assertEqual(len(stock.allocation_requests), 1)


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
    receipt = json.loads((build_dir / "build.json").read_text())
    home_input = "ax_boot_home_capture" in symbols
    expected_abi = {"major": 1, "minor": 6 if home_input else 5, "bytes": 48 if home_input else 44}
    if (
        receipt["binary_sha256"] != hashlib.sha256(image).hexdigest()
        or receipt["abi"] != expected_abi
        or bool(receipt.get("experimental_home_input", False)) != home_input
    ):
        parser.error("Bootstrap binary, build receipt and compiled ABI must agree")
    RuntimeGate.image, RuntimeGate.symbols = image, symbols
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RuntimeGate)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    report = {
        "schema": "aspex.bootstrap.runtime-gate.v1",
        "scope": "production ARM Bootstrap with bounded original-OS boundary fixtures",
        "original_os_acceptance": False,
        "device_acceptance": False,
        "binary_sha256": hashlib.sha256(image).hexdigest(),
        "bootstrap_abi": expected_abi,
        "shell_home_capability": 64 if home_input else 0,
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
