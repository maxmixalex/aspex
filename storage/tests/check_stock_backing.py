"""Production ARM backing adapter boundaries, not original-OS acceptance."""

from __future__ import annotations

import json
import struct
import subprocess
import unittest
import zlib
from pathlib import Path
from typing import ClassVar

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

from catalog.tests.check_alias_sync import REGS, create_arm_machine
from integration.build_runtime import source_compiler_flags

ROOT = Path(__file__).resolve().parents[2]
CODE, HEAP, STACK, RETURN = 0x1000000, 0x2000000, 0x300FFF0, 0x4000000
MISSING = 0xF030500C
NAMES = (
    "ax_exchange_close",
    "ax_exchange_copy",
    "ax_exchange_format",
    "ax_exchange_get_status",
    "ax_exchange_open",
    "ax_exchange_resize_commit",
    "ax_exchange_resize_prepare",
    "ax_stock_allocate",
    "ax_stock_file_close",
    "ax_stock_file_open",
    "ax_stock_file_read",
    "ax_stock_file_seek",
    "ax_stock_file_size",
    "ax_stock_file_write",
    "ax_stock_release",
    "ax_stock_storage_sync",
    "ax_exchange_inspection_available",
    "ax_exchange_inspection_reserve",
    "ax_exchange_inspection_release",
    "ax_exchange_open_readonly_reserved",
    "ax_exchange_read_begin",
    "ax_exchange_read_end",
    "ax_exchange_resize_probe",
)
BOUNDARIES = {name: 0x400100 + i * 4 for i, name in enumerate(NAMES)}


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(v & 0xFFFFFFFF for v in values))


class Stock:
    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        self.symbols = symbols
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0, 0x401000),
            (CODE, 0x100000),
            (HEAP, 0x10000),
            (0x3000000, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(CODE, image)
        for address, value in (
            (0x29038, 0x4C06B510),
            (0x29078, 0x4903B500),
            (0x1F884, 0x1A6B4),
            (0x24064, 1),
            (0x1F878, 0x1F84C),
            (0x1A6B4, 2048),
            (0x1A6B4 + 16, 49632),
            (0x1A6B4 + 32, 6000),
        ):
            self.uc.mem_write(address, words(value))
        for address, value in ((0x1A6B4 + 4, 8), (0x1A6B4 + 44, 2), (0x1A6B4 + 68, 1)):
            self.uc.mem_write(address, bytes((value,)))
        self.files: dict[str, int] = {}
        self.contents: dict[str, bytearray] = {}
        self.handles: dict[int, tuple[str, int]] = {}
        self.next_handle = 1
        self.open_error = 0
        self.read_error = False
        self.exchange_error = 0
        self.format_error = 0
        self.write_excess = False
        self.volume_status = [8192, 100, 0, 0, 7, 0, 0]
        self.events: list[tuple[str, object]] = []
        self.live = 0
        self.stopped = False
        self.reserved = 0
        self.external_busy = False
        self.sync_count = 0
        self.fail_sync = 0
        self.close_count = 0
        self.fail_close = 0
        self.close_consumes_on_error = False
        self.mutate_selector_on_sync = False
        self.close_volume_error = 0
        self.read_lease = 0
        self.resize_probe_error = 0
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def string(self, pointer: int, wide: bool = False) -> str:
        data = bytearray()
        width = 2 if wide else 1
        while True:
            unit = bytes(self.uc.mem_read(pointer, width))
            pointer += width
            if not any(unit):
                break
            data.extend(unit)
        return data.decode("utf-16le" if wide else "ascii")

    def hook(self, uc: object, address: int, size: int, user: object) -> None:
        del uc, size, user
        if address == RETURN:
            self.stopped = True
            self.uc.emu_stop()
            return
        if CODE <= address < CODE + 0x100000:
            return
        a, b, c, _ = [self.uc.reg_read(register) for register in REGS]
        result = 0
        if address in (0x29038, 0x29078):
            assert not self.uc.reg_read(UC_ARM_REG_LR) & 1, "original FS lock needs ARM return"
            self.events.append(("lock" if address == 0x29038 else "unlock", 0))
        else:
            name = next((n for n, at in BOUNDARIES.items() if at == address), None)
            assert name, hex(address)
            if name == "ax_stock_file_open":
                path, mode = self.string(a, True), self.string(b)
                self.events.append(("open", (path, mode)))
                if self.open_error and mode in ("r", "r+"):
                    result = self.open_error
                elif path not in self.files and mode in ("r", "r+"):
                    result = MISSING
                else:
                    self.files.setdefault(path, 0)
                    result = self.next_handle
                    self.next_handle += 1
                    self.handles[result] = (path, self.files[path] if mode == "a+" else 0)
            elif name == "ax_stock_file_size":
                result = self.files[self.handles[a][0]]
            elif name == "ax_stock_file_seek":
                path, _ = self.handles[a]
                assert c == 0 and b <= self.files[path]
                self.handles[a] = (path, b)
            elif name == "ax_stock_file_read":
                path, at = self.handles[a]
                if self.read_error:
                    result = -7
                else:
                    result = min(c, self.files[path] - at)
                    data = bytes(self.contents.get(path, bytearray())[at : at + result])
                    self.uc.mem_write(b, data + bytes(result - len(data)))
                    self.handles[a] = (path, at + result)
            elif name == "ax_stock_file_write":
                path, at = self.handles[a]
                assert not any(self.uc.mem_read(b, c)), "allocation writes must be zero"
                self.handles[a] = (path, at + c)
                self.files[path] = max(self.files[path], at + c)
                self.events.append(("write", c))
                result = c
                if self.write_excess:
                    result += 1
            elif name == "ax_stock_file_close":
                self.close_count += 1
                failed = self.close_count == self.fail_close
                if not failed or self.close_consumes_on_error:
                    del self.handles[a]
                self.events.append(("close", a))
                if failed:
                    result = -7
            elif name == "ax_stock_allocate":
                assert a <= 4096 and not self.live
                self.live = 1
                self.events.append(("allocate", a))
                result = HEAP + 4096
            elif name == "ax_stock_release":
                assert a == HEAP + 4096 and self.live
                self.live = 0
            elif name == "ax_stock_storage_sync":
                self.events.append(("sync", 0))
                self.sync_count += 1
                if self.sync_count == self.fail_sync:
                    result = -7
                if self.mutate_selector_on_sync:
                    self.contents["ASPEXUSB.DAT"][1024] ^= 1
            elif name == "ax_exchange_format":
                self.events.append(("format", b))
                result = self.format_error
            elif name == "ax_exchange_open":
                self.events.append(("mount", 0))
                result = self.exchange_error
                if not result:
                    self.uc.mem_write(b, words(HEAP + 8192))
            elif name == "ax_exchange_close":
                self.events.append(("unmount", 0))
                result = -11 if self.read_lease else self.close_volume_error
            elif name == "ax_exchange_read_begin":
                assert a == HEAP + 8192 and not self.read_lease
                self.read_lease = b
            elif name == "ax_exchange_read_end":
                assert a == HEAP + 8192 and self.read_lease == b
                self.read_lease = 0
            elif name == "ax_exchange_resize_probe":
                result = self.resize_probe_error
            elif name == "ax_exchange_get_status":
                assert a == HEAP + 8192
                self.uc.mem_write(b, words(*self.volume_status))
            elif name == "ax_exchange_inspection_available":
                result = int(not self.reserved and not self.external_busy)
            elif name == "ax_exchange_inspection_reserve":
                if self.reserved or self.external_busy:
                    result = -11
                else:
                    self.reserved = a
            elif name == "ax_exchange_inspection_release":
                self.assert_reservation(a)
                self.reserved = 0
            elif name == "ax_exchange_open_readonly_reserved":
                self.assert_reservation(self.uc.reg_read(REGS[3]))
                self.events.append(("readonly-mount", 0))
                result = self.exchange_error
                if not result:
                    self.uc.mem_write(c, words(HEAP + 8192))
            else:
                raise AssertionError(name)
        self.uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        self.uc.reg_write(UC_ARM_REG_PC, self.uc.reg_read(UC_ARM_REG_LR))

    def assert_reservation(self, owner: int) -> None:
        assert self.reserved and self.reserved == owner

    def invoke(self, name: str, *arguments: int) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        for register, value in zip(REGS, (*arguments, 0, 0, 0, 0), strict=False):
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.stopped = False
        self.uc.emu_start(self.symbols[name], 0, count=10000000)
        assert self.stopped and not self.live
        value = self.uc.reg_read(UC_ARM_REG_R0)
        return value - 0x100000000 if value & 0x80000000 else value


class BackingContract(unittest.TestCase):
    image: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def fixture(self) -> Stock:
        return Stock(self.image, self.symbols)

    def test_io_error_never_authorizes_creation(self) -> None:
        for status in (-1, -7, 0xF030500D):
            stock = self.fixture()
            stock.open_error = status
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -7)
            self.assertEqual(stock.events, [("open", ("ASPEXUSB.DAT", "r+"))])
            self.assertFalse(stock.files)

    def test_exact_missing_status_and_real_free_clusters_gate_creation(self) -> None:
        stock = self.fixture()
        stock.uc.mem_write(0x1A6B4 + 32, words(2048))
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -18)
        self.assertFalse(stock.files)  # Headers require the 2049th original cluster.
        self.assertEqual(
            [e for e in stock.events if e[0] == "open"], [("open", ("ASPEXUSB.DAT", "r+"))]
        )

    def test_default_capacity_allocates_exact_bytes_before_format(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), 0)
        self.assertEqual(stock.files["ASPEXUSB.DAT"], 4096 + 32 * 1024 * 1024)
        self.assertEqual([e for e in stock.events if e[0] == "format"], [("format", 65536)])
        self.assertEqual([e for e in stock.events if e[0] == "allocate"], [("allocate", 4096)])
        self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)
        self.assertFalse(stock.handles)

    def test_creation_keeps_explicit_original_space_reserve(self) -> None:
        for clusters, expected in ((2304, -18), (2305, 0)):
            stock = self.fixture()
            stock.uc.mem_write(0x1A6B4 + 32, words(clusters))
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), expected)
            if expected:
                self.assertFalse(stock.files or stock.handles)
                self.assertNotIn("write", [name for name, _ in stock.events])
            else:
                self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)

    def test_usage_counts_outer_clusters_and_retained_bank_once(self) -> None:
        for retained in (0, 8193):
            stock = self.fixture()
            stock.uc.mem_write(0x1A6B4 + 32, words(3000))
            stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512
            if retained:
                stock.files["ASPEXALT.DAT"] = retained
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
            self.assertEqual(stock.invoke("ax_exchange_stock_usage", HEAP + 8192, HEAP + 256), 0)
            total, free, unit, active, backup, other, reserve = struct.unpack(
                "<7I", stock.uc.mem_read(HEAP + 256, 28)
            )
            self.assertEqual((total, free, unit), (49632 * 2048, 3000 * 16384, 16384))
            self.assertEqual(active, 257 * 16384)
            self.assertEqual(backup, 16384 if retained else 0)
            self.assertEqual(active + backup + other + free, total)
            self.assertEqual(reserve, 4 * 1024 * 1024)
            self.assertNotIn("write", [name for name, _ in stock.events])
            self.assertEqual(len(stock.handles), 1)
            self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)

    def test_plan_includes_original_cluster_rounding_and_retained_copy(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_exchange_stock_plan", 0, 65536, 0, HEAP + 256), 0)
        allocated, additional, free_after, reserve = struct.unpack(
            "<4I", stock.uc.mem_read(HEAP + 256, 16)
        )
        self.assertEqual((allocated, additional), (2049 * 16384, 2049 * 16384))
        self.assertEqual(free_after + additional, 6000 * 16384)
        self.assertEqual(reserve, 4 * 1024 * 1024)
        self.assertFalse(stock.files or stock.handles)
        for copy in (False, True):
            stock = self.fixture()
            stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
            stock.resize_probe_error = -6 if copy else 0
            self.assertEqual(
                stock.invoke("ax_exchange_stock_plan", HEAP + 8192, 65536, 1, HEAP + 256), 0
            )
            allocated, additional, free_after, reserve = struct.unpack(
                "<4I", stock.uc.mem_read(HEAP + 256, 16)
            )
            self.assertEqual(allocated, 2049 * 16384)
            self.assertEqual(additional, (2049 if copy else 2049 - 257) * 16384)
            self.assertEqual(free_after + additional, 6000 * 16384)
            self.assertNotIn("write", [name for name, _ in stock.events])
            self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)

    def test_usage_rejects_inconsistent_allocation_counts_and_other_open_error(self) -> None:
        for failure in ("counts", "open"):
            stock = self.fixture()
            stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
            if failure == "open":
                stock.uc.mem_write(0x1A6B4 + 32, words(3000))
                stock.open_error = -1
            self.assertEqual(stock.invoke("ax_exchange_stock_usage", HEAP + 8192, HEAP + 256), -7)
            self.assertFalse(any(stock.uc.mem_read(HEAP + 256, 28)))
            self.assertEqual(len(stock.handles), 1)
            self.assertNotIn("write", [name for name, _ in stock.events])
            self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)

    def test_usage_close_uncertainty_keeps_lease_and_never_retries_descriptor(self) -> None:
        for consumed in (False, True):
            stock = self.fixture()
            stock.uc.mem_write(0x1A6B4 + 32, words(3000))
            stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512
            stock.files["ASPEXALT.DAT"] = 8193
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
            stock.fail_close = stock.close_count + 1
            stock.close_consumes_on_error = consumed
            self.assertEqual(stock.invoke("ax_exchange_stock_usage", HEAP + 8192, HEAP + 256), -7)
            self.assertTrue(stock.read_lease)
            self.assertFalse(any(stock.uc.mem_read(HEAP + 256, 28)))
            self.assertEqual(len(stock.handles), 1 if consumed else 2)
            before = len(stock.events)
            self.assertEqual(stock.invoke("ax_exchange_stock_usage", HEAP + 8192, HEAP + 256), -7)
            self.assertEqual(len(stock.events), before)
            closes = stock.close_count
            self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), -11)
            self.assertEqual(stock.close_count, closes)

    def test_existing_invalid_or_unreadable_container_never_formats(self) -> None:
        for unreadable in (False, True):
            stock = self.fixture()
            stock.files["ASPEXUSB.DAT"] = 4096 + 4 * 1024 * 1024
            stock.read_error = unreadable
            stock.exchange_error = -7
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -7)
            self.assertNotIn("format", [e[0] for e in stock.events])
            self.assertNotIn("write", [e[0] for e in stock.events])
            self.assertFalse(stock.handles)

    def test_impossible_original_write_count_never_publishes_a_volume(self) -> None:
        stock = self.fixture()
        stock.write_excess = True
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -7)
        self.assertNotIn("format", [event for event, _ in stock.events])
        self.assertFalse(stock.handles)

    def test_archive_identity_binds_complete_backing_length_and_no_write(self) -> None:
        stock = self.fixture()
        size = 4096 + 8192 * 512 + 512  # Safe rollback may retain an allocated tail.
        stock.files["ASPEXUSB.DAT"] = size
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
        self.assertEqual(stock.invoke("ax_exchange_stock_identity", HEAP + 8192, HEAP + 128), 0)
        identity = bytes(stock.uc.mem_read(HEAP + 128, 84))
        self.assertEqual(struct.unpack_from("<5I", identity), (size, 8192, 7, 0, 0))
        self.assertEqual(identity[20:44], "ASPEXUSB.DAT".encode("utf-16le"))
        self.assertFalse(any(identity[44:]))
        self.assertNotIn("write", [event for event, _ in stock.events])
        self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)

    def test_archive_identity_refuses_changed_length_foreign_mount_dirty_and_open_handles(
        self,
    ) -> None:
        for field, value, expected in ((2, 1, -11), (3, 1, -11), (5, 1, -12), (6, 1, -12)):
            stock = self.fixture()
            stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
            stock.volume_status[field] = value
            self.assertEqual(
                stock.invoke("ax_exchange_stock_identity", HEAP + 8192, HEAP + 128), expected
            )
            self.assertFalse(any(stock.uc.mem_read(HEAP + 128, 84)))
            self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)
        stock = self.fixture()
        stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
        self.assertEqual(stock.invoke("ax_exchange_stock_identity", HEAP + 1, HEAP + 128), -10)
        stock.files["ASPEXUSB.DAT"] += 512
        self.assertEqual(stock.invoke("ax_exchange_stock_identity", HEAP + 8192, HEAP + 128), -7)
        self.assertFalse(any(stock.uc.mem_read(HEAP + 128, 84)))
        self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)

    def test_archive_identity_rejects_unaligned_or_impossible_geometry(self) -> None:
        for extra, sectors in ((1, 8192), (0, 0), (0, 8193), (0, 0xFFFFFFFF)):
            stock = self.fixture()
            stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512 + extra
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
            stock.volume_status[0] = sectors
            self.assertEqual(
                stock.invoke("ax_exchange_stock_identity", HEAP + 8192, HEAP + 128), -13
            )
            self.assertFalse(any(stock.uc.mem_read(HEAP + 128, 84)))
            self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)

    def readonly_fixture(self, bank: int = 0) -> Stock:
        stock = self.fixture()
        stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512
        stock.contents["ASPEXUSB.DAT"] = bytearray(4096)
        if bank:
            stock.files["ASPEXALT.DAT"] = 4096 + 16384 * 512
            for index, generation in enumerate((12, 11)):
                record = bytearray(512)
                record[:16] = words(0x33534C41, 1, generation, bank)
                record[508:] = words(zlib.crc32(record[:508]))
                offset = 1024 + index * 2048
                stock.contents["ASPEXUSB.DAT"][offset : offset + 512] = record
        return stock

    def test_readonly_zero_and_selected_banks_reopen_without_source_writes(self) -> None:
        for bank in (0, 1):
            stock = self.readonly_fixture(bank)
            self.assertEqual(stock.invoke("ax_exchange_stock_open_readonly", HEAP + 128, HEAP), 0)
            self.assertEqual(struct.unpack("<I", stock.uc.mem_read(HEAP, 4))[0], HEAP + 8192)
            self.assertEqual(struct.unpack("<I", stock.uc.mem_read(HEAP + 148, 4))[0], bank)
            self.assertTrue(stock.reserved)
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -11)
            self.assertEqual(
                stock.invoke("ax_exchange_stock_close_readonly", HEAP + 8192, HEAP + 128), 0
            )
            self.assertFalse(stock.reserved or stock.handles)
            opened = [value for name, value in stock.events if name == "open"]
            self.assertEqual(opened[:2], [("ASPEXUSB.DAT", "r")] * 2)
            if bank:
                self.assertEqual(opened[2:], [("ASPEXALT.DAT", "r")])
            self.assertFalse({"write", "format", "mount"} & {name for name, _ in stock.events})

    def test_readonly_busy_is_rejected_before_open(self) -> None:
        stock = self.readonly_fixture()
        stock.external_busy = True
        self.assertEqual(stock.invoke("ax_exchange_stock_open_readonly", HEAP + 128, HEAP), -11)
        self.assertFalse(stock.events or stock.handles or stock.reserved)

    def test_readonly_missing_and_io_never_create_or_fall_back(self) -> None:
        for error, expected, reason in ((MISSING, -14, 14), (-7, -7, 2)):
            stock = self.readonly_fixture()
            stock.open_error = error
            self.assertEqual(
                stock.invoke("ax_exchange_stock_open_readonly", HEAP + 128, HEAP), expected
            )
            self.assertEqual(struct.unpack("<I", stock.uc.mem_read(HEAP + 128, 4))[0], reason)
            self.assertFalse(stock.reserved or stock.handles)
            self.assertFalse(
                {"write", "format", "readonly-mount"} & {name for name, _ in stock.events}
            )

    def test_readonly_bad_selector_and_change_during_barrier_are_not_repaired(self) -> None:
        for mutation in (False, True):
            stock = self.readonly_fixture()
            if mutation:
                stock.mutate_selector_on_sync = True
            else:
                stock.contents["ASPEXUSB.DAT"][1024] = 1
            self.assertNotEqual(
                stock.invoke("ax_exchange_stock_open_readonly", HEAP + 128, HEAP), 0
            )
            reason = struct.unpack("<I", stock.uc.mem_read(HEAP + 128, 4))[0]
            self.assertEqual(reason, 10 if mutation else 3)
            self.assertFalse(stock.reserved or stock.handles)
            self.assertNotIn("write", [name for name, _ in stock.events])

    def test_readonly_sync_and_core_failure_close_known_handles(self) -> None:
        for sync_failure, core_failure in ((1, 0), (0, -7)):
            stock = self.readonly_fixture()
            stock.fail_sync = sync_failure
            stock.exchange_error = core_failure
            self.assertEqual(stock.invoke("ax_exchange_stock_open_readonly", HEAP + 128, HEAP), -7)
            self.assertFalse(stock.reserved or stock.handles)
            self.assertNotIn("write", [name for name, _ in stock.events])

    def test_readonly_close_uncertainty_retains_responsibility_without_retry(self) -> None:
        for consumed in (False, True):
            for during_open in (False, True):
                stock = self.readonly_fixture()
                stock.close_consumes_on_error = consumed
                if during_open:
                    stock.fail_close = 1
                    self.assertEqual(
                        stock.invoke("ax_exchange_stock_open_readonly", HEAP + 128, HEAP), -7
                    )
                else:
                    self.assertEqual(
                        stock.invoke("ax_exchange_stock_open_readonly", HEAP + 128, HEAP), 0
                    )
                    stock.fail_close = stock.close_count + 1
                    self.assertEqual(
                        stock.invoke("ax_exchange_stock_close_readonly", HEAP + 8192, HEAP + 128),
                        -7,
                    )
                self.assertEqual(struct.unpack("<2I", stock.uc.mem_read(HEAP + 128, 8)), (13, 1))
                self.assertTrue(stock.reserved)
                self.assertEqual(bool(stock.handles), not consumed)
                before = len(stock.events)
                self.assertEqual(
                    stock.invoke("ax_exchange_stock_open_readonly", HEAP + 128, HEAP), -7
                )
                self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -11)
                self.assertEqual(len(stock.events), before)


def check(output: Path, compiler: str, instruction_set: str = "arm") -> None:
    output.mkdir(parents=True, exist_ok=True)
    elf, binary = output / "stock-backing.elf", output / "stock-backing.bin"
    flags = [
        "-std=c11",
        "-Os",
        "-marm",
        "-mcpu=arm926ej-s",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Istorage/include",
        "-Iservices/include",
        "-Iintegration",
    ]
    sources = (
        "storage/src/stock19148.c",
        "storage/src/stock_space19148.c",
        "storage/src/inspect.c",
        "integration/support.c",
    )
    objects = []
    for source in sources:
        obj = output / (Path(source).stem + ".o")
        subprocess.run(
            [
                compiler,
                *source_compiler_flags(source, instruction_set, flags),
                "-c",
                source,
                "-o",
                str(obj),
            ],
            cwd=ROOT,
            check=True,
        )
        objects.append(str(obj))
    command = [
        compiler,
        *flags,
        "-nostdlib",
        *objects,
        "-Wl,-Ttext=0x1000000,-e,ax_exchange_stock_open,-z,noexecstack",
    ]
    command.extend(f"-Wl,--defsym,{name}={address:#x}" for name, address in BOUNDARIES.items())
    command.extend(["-lgcc", "-o", str(elf)])
    subprocess.run(command, cwd=ROOT, check=True)
    prefix = compiler.removesuffix("gcc")
    subprocess.run([prefix + "objcopy", "-O", "binary", str(elf), str(binary)], check=True)
    # ELF function symbols retain the Thumb state bit; nm prints aligned
    # addresses and cannot supply an interworking entry for this fixture.
    with elf.open("rb") as stream:
        symbols = ELFFile(stream).get_section_by_name(".symtab")
        assert isinstance(symbols, SymbolTableSection), "ELF symbol table is missing"
        BackingContract.symbols = {
            symbol.name: int(symbol["st_value"]) for symbol in symbols.iter_symbols()
        }
    BackingContract.image = binary.read_bytes()
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(BackingContract)
    )
    (output / "report.json").write_text(
        json.dumps(
            {
                "scope": __doc__,
                "original_os_acceptance": False,
                "device_acceptance": False,
                "instruction_set": instruction_set,
                "tests": result.testsRun,
                "success": result.wasSuccessful(),
            },
            indent=2,
        )
        + "\n"
    )
    if not result.wasSuccessful():
        raise SystemExit(1)
