#!/usr/bin/env python3
"""Production ARM USB adapter boundary checks; not original-OS or device proof."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import ClassVar, cast

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from catalog.tests.check_alias_sync import REGS, SAVED, ArmMachine, create_arm_machine

CODE, HEAP, STACK, RETURN = 0x1000000, 0x2000000, 0x300FFF0, 0x4000000
STATE, COMMAND, CDB, VOLUME = 0x34250, 0x34500, 0x35000, 0x36000
PA = 0x500000
COUNT = 0x1939C
BOUNDARIES = {
    "ax_exchange_get_status": 0x400100,
    "ax_exchange_host_begin": 0x400104,
    "ax_exchange_host_end": 0x400108,
    "ax_exchange_host_eject": 0x40010C,
    "ax_exchange_sync": 0x400110,
    "ax_exchange_host_read": 0x400114,
    "ax_exchange_host_write": 0x400118,
}


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *[v & 0xFFFFFFFF for v in values])


class Stock:
    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        self.image, self.symbols = image, symbols
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for base, size in (
            (0, 0x401000),
            (CODE, 0x100000),
            (HEAP, 0x10000),
            (0x3000000, 0x10000),
            (RETURN, 0x1000),
            (0x80080000, 0x1000),
            (0x80044000, 0x1000),
        ):
            self.uc.mem_map(base, size)
        self.uc.mem_write(CODE, image)
        self.uc.mem_write(0x1ABCC, words(0x44AC))
        self.uc.mem_write(0x1ABD0, b"\x01")
        self.uc.mem_write(0x1C3AC, words(1, 0x189FC, 0, 0))
        self.uc.mem_write(0x11488, words(2))
        self.uc.mem_write(0x800440B0, words(2))
        self.uc.mem_write(0x44AC + 28, words(0x4500))
        self.uc.mem_write(0x5CF8, bytes(self.uc.mem_read(symbols["expected_table"], 152)))
        self.uc.mem_write(COUNT, words(17))
        self.uc.mem_write(0x1150C, words(0x4154494D, 0, 13, 100, 0x13AD49, 0, 0, 0, 0x1C000))
        self.uc.mem_write(STATE + 8, words(3, 4))
        self.uc.mem_write(STATE + 20, words(COMMAND))
        self.owner = HEAP + 0x123
        self.cpu = HEAP + 0x1000
        self.stack_owner = HEAP + 0x3003
        self.stack_allocate_status = 0
        self.stack_null = False
        self.stack_guard_status = 0
        self.owned: dict[int, int] = {}
        self.stack_events: list[str] = []
        self.dispatch_stack_pointers: list[int] = []
        self.allocate_status = 0
        self.translate_failure: int | None = None
        self.translation_skew: int | None = None
        self.physical = PA
        self.begin_status = 0
        self.late_pending = False
        self.late_platform = False
        self.shutdown_pending = False
        self.shutdown_resumes_monitor = False
        self.check_shutdown_dispatch = False
        self.shutdown_dispatch_checked = False
        self.critical: list[int] = []
        self.timer_events: list[str] = []
        self.queue_status = 0
        self.wait_status = 0
        self.end_status = 0
        self.events: list[str] = []
        self.translations: list[int] = []
        self.sent: list[bytes] = []
        self.received = bytes((i * 29 + 7) & 255 for i in range(4096))
        self.pending_length = 0
        self.pending_in = False
        self.sleep_status = 0
        self.queue_failure = False
        self.queue_deferred = False
        self.resume_status = 0
        self.resume_incomplete = False
        self.pause_status = 0
        self.initialize_incomplete = False
        self.worker_return = 0
        self.worker_callback = 0
        self.stopped = False
        self.check_busy_stop = False
        self.busy_stop_checked = False
        self.uc.hook_add(UC_HOOK_CODE, self.hook)
        cast(Callable[..., int], self.uc.hook_add)(UC_HOOK_MEM_WRITE, self.write_hook)

    def word(self, address: int) -> int:
        return int.from_bytes(self.uc.mem_read(address, 4), "little")

    def write_hook(
        self, uc: ArmMachine, access: int, address: int, size: int, value: int, user: object
    ) -> None:
        del access, size, user
        if 0x5CF8 <= address < 0x5CF8 + 152 or address in (0x1ABCC, 0x1ABD0, 0x1ABC0, 0x1ABC1):
            assert self.critical and uc.reg_read(UC_ARM_REG_CPSR) & 0xC0 == 0xC0
        if 0x5CF8 <= address < 0x5CF8 + 152 and value == self.symbols["ax_usb_scsi_entry"]:
            stack = self.word(self.symbols["ax_usb_scsi_stack"])
            assert self.stack_owner in self.owned and stack == (self.stack_owner + 7) & ~7
            assert self.word(stack) == self.word(stack + 4099 * 4) == 0x41585553

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.stopped = True
            uc.emu_stop()
            return
        if CODE <= address < CODE + 0x100000:
            if address == self.symbols["ax_usb_scsi_dispatch"]:
                pointer = self.word(self.symbols["ax_usb_scsi_stack"])
                assert pointer and uc.reg_read(UC_ARM_REG_SP) == pointer + 16384
                assert not uc.reg_read(UC_ARM_REG_SP) & 7
                self.dispatch_stack_pointers.append(uc.reg_read(UC_ARM_REG_SP))
            return
        a, b, c, d = [uc.reg_read(register) for register in REGS]
        result = 0
        if address not in (0x27DB0, 0x27DC0, 0x276E8, 0x2776C):
            assert not self.critical, (
                f"blocking/service boundary inside critical section: {address:x}"
            )
        if address == 0x26EEE:
            assert (a, c, d) == (0, 0, 0)
            if self.queue_failure:
                result = 13
            elif self.queue_deferred:
                self.worker_callback = b
            else:
                self.worker_return = uc.reg_read(UC_ARM_REG_LR)
                uc.reg_write(UC_ARM_REG_LR, 0x400120)
                uc.reg_write(UC_ARM_REG_R0, 0)
                uc.reg_write(UC_ARM_REG_PC, b)
                return
        elif address == 0x28974:
            assert self.worker_callback
            self.worker_return = uc.reg_read(UC_ARM_REG_LR)
            uc.reg_write(UC_ARM_REG_LR, 0x400120)
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, self.worker_callback)
            self.worker_callback = 0
            return
        elif address == 0x400120:
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, self.worker_return)
            self.worker_return = 0
            return
        elif address == 0x27DB0:
            result = uc.reg_read(UC_ARM_REG_CPSR)
            self.critical.append(result)
            uc.reg_write(UC_ARM_REG_CPSR, result | 0xC0)
        elif address == 0x27DC0:
            assert self.critical.pop() == a
            uc.reg_write(UC_ARM_REG_CPSR, a)
        elif address == 0x276E8:
            assert a == 0x1150C and self.critical
            self.timer_events.append("pause")
            if not self.pause_status:
                uc.mem_write(a + 32, words(0))
            result = self.pause_status
        elif address == 0x2776C:
            assert a == 0x1150C and self.critical
            assert self.word(a + 32) == 0 and self.word(a + 8) > 0
            self.timer_events.append("resume")
            if not self.resume_status and not self.resume_incomplete:
                uc.mem_write(a + 32, words(0x1C000))
            result = self.resume_status
        elif address == 0xEF4C0:
            assert b in (8192, 16407) and (c, d) == (1, 2)
            stack = b == 16407
            (self.stack_events if stack else self.events).append("allocate")
            owner = self.stack_owner if stack else self.owner
            if stack and self.stack_null:
                owner = 0
            result = self.stack_allocate_status if stack else self.allocate_status
            uc.mem_write(a, words(owner))
            if not result and owner:
                assert owner not in self.owned
                self.owned[owner] = b
        elif address == 0xEF3D0:
            assert self.owned[a] == b
            (self.stack_events if a == self.stack_owner else self.events).append("guard")
            result = self.stack_guard_status if a == self.stack_owner else 0
        elif address == 0xEF50E:
            assert a == self.stack_owner and self.stack_guard_status
            assert self.word(COUNT) == 17 + len(self.owned) - 1
            del self.owned[a]
            self.stack_events.append("raw-release")
        elif address == 0xEF3FA:
            assert a in self.owned and self.word(COUNT) == 17 + len(self.owned)
            if a == self.stack_owner:
                assert not self.worker_return and not self.worker_callback
                assert self.word(self.symbols["ax_usb_scsi_stack"]) == 0
                assert self.symbols["ax_usb_scsi_entry"] not in struct.unpack(
                    "<38I", uc.mem_read(0x5CF8, 152)
                )
                assert not a <= uc.reg_read(UC_ARM_REG_SP) < a + self.owned[a]
                self.stack_events.append("release")
            else:
                assert a == self.owner
                self.events.append("release")
            del self.owned[a]
            uc.mem_write(COUNT, words(17 + len(self.owned)))
        elif address == 0x29F9A:
            offset = a - self.cpu
            self.translations.append(offset)
            result = 1 if offset == self.translate_failure else 0
            physical = self.physical + offset + (1024 if offset == self.translation_skew else 0)
            uc.mem_write(b, words(physical))
        elif address == BOUNDARIES["ax_exchange_get_status"]:
            assert a == VOLUME
            uc.mem_write(b, words(8192, 8000, 0, 0, 2, 0, 0))
        elif address == BOUNDARIES["ax_exchange_host_begin"]:
            self.events.append("host-begin")
            result = self.begin_status
            if self.late_pending:
                uc.mem_write(0x1ABC1, b"\x01")
            if self.late_platform:
                uc.mem_write(0x1ABCC, words(0x4400))
        elif address == BOUNDARIES["ax_exchange_host_end"]:
            self.events.append("host-end")
            result = self.end_status
        elif address == BOUNDARIES["ax_exchange_host_eject"]:
            self.events.append("host-eject")
        elif address == BOUNDARIES["ax_exchange_sync"]:
            self.events.append("sync")
        elif address == 0x3AB8DC:
            self.events.append("initialize")
            if not self.initialize_incomplete:
                uc.mem_write(0x1ABD0, b"\x01")
        elif address == 0x100386:
            self.events.append("shutdown")
            uc.mem_write(0x1ABD0, b"\x00")
            if self.shutdown_pending:
                uc.mem_write(0x1ABC1, b"\x01")
            if self.shutdown_resumes_monitor:
                uc.mem_write(0x1152C, words(0x1C000))
            if self.check_shutdown_dispatch:
                other = Stock(self.image, self.symbols)
                for base, count in ((0, 0x401000), (CODE, 0x100000), (HEAP, 0x10000)):
                    other.uc.mem_write(base, bytes(uc.mem_read(base, count)))
                assert other.command(0x2A) == -1
                assert not other.events
                self.shutdown_dispatch_checked = True
        elif address == 0x243EC:
            assert a == self.cpu and b <= 4096
            self.events.append("clean")
        elif address == 0x24348:
            assert a == self.cpu and b <= 4096
            self.events.append("clean-invalidate")
        elif address == 0x2C6A8:
            assert (a, b, d) == (3, self.physical, 0x37000)
            assert c <= 4096 and self.events[-1] == "clean"
            self.events.append("send")
            self.sent.append(bytes(uc.mem_read(self.cpu, c)))
            self.pending_length = c
            self.pending_in = True
            result = self.queue_status
            if self.check_busy_stop:
                other = Stock(self.image, self.symbols)
                for base, size in ((0, 0x401000), (CODE, 0x100000), (HEAP, 0x10000)):
                    other.uc.mem_write(base, bytes(uc.mem_read(base, size)))
                assert other.invoke("ax_usb_msc_stop", 1) == -11
                assert not other.events and other.word(COUNT) == 19
                assert bytes(other.uc.mem_read(STATE + 28, 1)) == b"\x01"
                self.busy_stop_checked = True
        elif address == 0x1007F8:
            assert (a, b, c) == (0, 1 << 23, STATE)
            self.events.append("completion")
            result = 0x37000
        elif address == 0x2C6B0:
            assert (a, b, d) == (4, self.physical, 0x37000)
            assert c <= 4096 and self.events[-1] == "clean-invalidate"
            self.events.append("receive")
            self.pending_length = c
            self.pending_in = False
            result = self.queue_status
        elif address == 0x3B6A00:
            assert a == STATE
            self.events.append("wait")
            result = self.wait_status
        elif address == 0x27890:
            assert a == 1
            if not self.pending_in:
                uc.mem_write(self.cpu, self.received[: self.pending_length])
            uc.mem_write(STATE + 0x230, words(1))
            result = self.sleep_status
        elif address == 0x2E0FC:
            assert a == STATE + 80
            uc.mem_write(a, bytes(40))
            uc.mem_write(a + 12, words(0x80))
        elif address == BOUNDARIES["ax_exchange_host_read"]:
            assert a == VOLUME and d <= 8 and c == self.cpu
            self.events.append("read")
            uc.mem_write(c, self.received[: d * 512])
        elif address == BOUNDARIES["ax_exchange_host_write"]:
            assert a == VOLUME and d <= 8 and c == self.cpu
            assert self.events[-1] == "clean-invalidate"
            assert bytes(uc.mem_read(c, d * 512)) == self.received[: d * 512]
            self.events.append("write")
        else:
            raise AssertionError(f"unexpected original-service boundary 0x{address:x}")
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def invoke(self, name: str, *arguments: int, thumb_return: bool = False) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        saved = [0x12340000 + i for i in range(len(SAVED))]
        for register, value in zip(SAVED, saved, strict=True):
            self.uc.reg_write(register, value)
        for register, value in zip(REGS, (*arguments, 0, 0, 0, 0), strict=False):
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN | int(thumb_return))
        self.stopped = False
        self.uc.emu_start(self.symbols[name], 0, count=200000)
        assert self.stopped, "bounded adapter invocation did not return"
        assert not self.critical and not self.uc.reg_read(UC_ARM_REG_CPSR) & 0xC0
        assert bool(self.uc.reg_read(UC_ARM_REG_CPSR) & 0x20) == thumb_return
        assert self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert [self.uc.reg_read(reg) for reg in SAVED] == saved
        value = self.uc.reg_read(UC_ARM_REG_R0)
        return value - 0x100000000 if value & 0x80000000 else value

    def start(self) -> int:
        return self.invoke("ax_usb_msc_start", VOLUME)

    def command(self, opcode: int, count: int = 1) -> int:
        cdb = bytearray(16)
        cdb[0] = opcode
        if opcode == 0x12:
            cdb[4] = 36
            length, incoming = 36, True
        elif opcode == 0x1B:
            cdb[4] = 2
            length, incoming = 0, False
        else:
            cdb[7:9] = count.to_bytes(2, "big")
            length, incoming = count * 512, opcode == 0x28
        self.uc.mem_write(CDB, bytes(cdb))
        self.uc.mem_write(COMMAND + 14, b"\x10")
        self.uc.mem_write(STATE + 40, words(length, 0x80 if incoming else 0, 0))
        return self.invoke("ax_usb_scsi_entry", 0, CDB)


class DmaContract(unittest.TestCase):
    image: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def fixture(self) -> Stock:
        return Stock(self.image, self.symbols)

    def test_null_stack_entry_returns_on_original_stack_before_start_and_after_stop(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.word(stock.symbols["ax_usb_scsi_stack"]), 0)
        self.assertEqual(stock.invoke("ax_usb_scsi_entry", 0, CDB), -1)
        self.assertEqual(stock.dispatch_stack_pointers, [])
        self.assertEqual(stock.events, [])
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.command(0x12), 0)
        dispatched = list(stock.dispatch_stack_pointers)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.word(stock.symbols["ax_usb_scsi_stack"]), 0)
        self.assertFalse(stock.owned)
        # Poison the retired allocation; a stale entry must not switch to it
        # or call the dispatcher. invoke checks original SP and r4-r11/LR flow.
        stock.uc.mem_write(stock.stack_owner, b"\xcc" * 16407)
        self.assertEqual(stock.invoke("ax_usb_scsi_entry", 0, CDB), -1)
        self.assertEqual(stock.dispatch_stack_pointers, dispatched)

    def test_stack_entry_restores_thumb_caller_state_for_null_and_live_stack(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_usb_scsi_entry", 0, CDB, thumb_return=True), -1)
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.invoke("ax_usb_scsi_entry", 1, CDB, thumb_return=True), -1)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.invoke("ax_usb_scsi_entry", 0, CDB, thumb_return=True), -1)

    def test_session_stack_alignment_guards_and_original_sp_for_every_owner_alignment(self) -> None:
        for misalignment in range(8):
            with self.subTest(misalignment=misalignment):
                stock = self.fixture()
                stock.stack_owner = HEAP + 0x3000 + misalignment
                stock.uc.mem_write(stock.stack_owner, b"\xa5" * 16407)
                self.assertEqual(stock.start(), 0)
                stack = (stock.stack_owner + 7) & ~7
                self.assertEqual(stock.word(stock.symbols["ax_usb_scsi_stack"]), stack)
                self.assertEqual(bytes(stock.uc.mem_read(stack, 16400)), words(0x41585553) * 4100)
                padding = stack - stock.stack_owner
                self.assertEqual(
                    bytes(stock.uc.mem_read(stock.stack_owner, padding)), b"\xa5" * padding
                )
                suffix = 7 - padding
                self.assertEqual(bytes(stock.uc.mem_read(stack + 16400, suffix)), b"\xa5" * suffix)
                self.assertEqual(stock.command(0x12), 0)
                self.assertEqual(stock.dispatch_stack_pointers, [stack + 16384])
                self.assertEqual(stock.invoke("ax_usb_scsi_entry", 1, CDB), -1)
                self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
                self.assertEqual(stock.stack_events, ["allocate", "guard", "release"])
                self.assertEqual(stock.word(COUNT), 17)
                self.assertFalse(stock.owned)

    def test_stack_oom_null_and_allocator_guard_failure_roll_back_dma_without_publication(
        self,
    ) -> None:
        for fault, value, events in (
            ("stack_allocate_status", 7, ["allocate"]),
            ("stack_allocate_status", 0xF0303001, ["allocate"]),
            ("stack_null", True, ["allocate"]),
            ("stack_guard_status", 1, ["allocate", "guard", "raw-release"]),
        ):
            with self.subTest(fault=fault, value=value):
                stock = self.fixture()
                setattr(stock, fault, value)
                self.assertEqual(stock.start(), -9)
                self.assertEqual(stock.events, ["allocate", "guard", "release"])
                self.assertEqual(stock.stack_events, events)
                self.assertEqual(stock.word(stock.symbols["ax_usb_scsi_stack"]), 0)
                self.assertEqual(stock.word(0x1ABCC), 0x44AC)
                self.assertEqual(stock.word(COUNT), 17)
                self.assertFalse(stock.owned or stock.timer_events)

    def test_stack_rollback_before_publication_and_retention_until_deferred_stop_returns(
        self,
    ) -> None:
        for fault in (
            "begin_status",
            "late_pending",
            "late_platform",
            "queue_failure",
            "pause_status",
        ):
            with self.subTest(fault=fault):
                stock = self.fixture()
                setattr(stock, fault, 7)
                self.assertNotEqual(stock.start(), 0)
                self.assertEqual(stock.stack_events, ["allocate", "guard", "release"])
                self.assertFalse(stock.owned)
                self.assertEqual(stock.word(stock.symbols["ax_usb_scsi_stack"]), 0)
        stock = self.fixture()
        stock.queue_deferred = True
        self.assertEqual(stock.start(), 0)
        pointer = stock.word(stock.symbols["ax_usb_scsi_stack"])
        stock.queue_failure = True
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
        self.assertEqual(stock.stack_events, ["allocate", "guard"])
        self.assertEqual(stock.word(stock.symbols["ax_usb_scsi_stack"]), pointer)
        self.assertEqual(stock.word(COUNT), 19)
        self.assertEqual(stock.command(0x2A), -1)
        stock.queue_failure = False
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.stack_events, ["allocate", "guard", "release"])
        self.assertFalse(stock.worker_callback or stock.worker_return or stock.owned)
        self.assertEqual(stock.word(COUNT), 17)

    def test_both_stack_guards_report_failure_and_detach_without_double_release(self) -> None:
        for word in (0, 4099):
            stock = self.fixture()
            self.assertEqual(stock.start(), 0)
            pointer = stock.word(stock.symbols["ax_usb_scsi_stack"])
            stock.uc.mem_write(pointer + word * 4, words(0))
            self.assertEqual(stock.command(0), 0)
            self.assertEqual(stock.word(STATE + 88), 1)
            output = HEAP + 0x8000
            stock.invoke("ax_usb_msc_status", output)
            self.assertEqual(stock.word(output + 28), (-9) & 0xFFFFFFFF)
            self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
            self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -10)
            self.assertEqual(stock.stack_events.count("release"), 1)
            self.assertFalse(stock.owned)

    def test_quiet_hot_cold_and_unplugged_leases_allocate_nothing_and_restore_once(self) -> None:
        for initialized, mode, vbus in ((0, 0, 0), (1, 2, 2), (1, 2, 0)):
            with self.subTest(initialized=initialized, mode=mode, vbus=vbus):
                stock = self.fixture()
                stock.queue_deferred = True
                stock.uc.mem_write(0x1ABD0, bytes([initialized]))
                stock.uc.mem_write(0x11488, words(mode))
                stock.uc.mem_write(0x800440B0, words(vbus))
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
                self.assertEqual(stock.word(0x1152C), 0)
                self.assertEqual(bytes(stock.uc.mem_read(0x1ABD0, 1)), b"\0")
                self.assertEqual(stock.events, ["shutdown"] if initialized else [])
                self.assertEqual(stock.word(0x1ABCC), 0x44AC)
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
                self.assertEqual(stock.timer_events, ["pause", "resume"])
                self.assertEqual(stock.events, ["shutdown", "initialize"] if initialized else [])
                self.assertEqual(stock.word(COUNT), 17)

    def test_quiet_foreign_binding_never_takes_ownership_and_end_is_safe(self) -> None:
        for address, value in (
            (0x1ABCC, 0x4400),
            (0x5CF8, 0),
            (0x1150C, 0),
            (0x1152C, 0),
            (0x1ABC0, 0x100),
            (0x1C3AC, 0),
            (0x1C3B0, 0),
            (0x11488, 1),
        ):
            with self.subTest(address=hex(address)):
                stock = self.fixture()
                stock.uc.mem_write(address, words(value))
                self.assertNotEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
                self.assertFalse(stock.events or stock.timer_events)
                self.assertEqual(stock.word(address), value)

    def test_quiet_partial_acquisition_keeps_ownership_until_original_restore(self) -> None:
        for fault in ("queue_failure", "pause_status", "shutdown_pending"):
            with self.subTest(fault=fault):
                stock = self.fixture()
                setattr(stock, fault, 1)
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), -11)
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
                self.assertNotIn("allocate", stock.events)
                setattr(stock, fault, 0)
                stock.uc.mem_write(0x1ABC1, b"\0")
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
                self.assertEqual(stock.word(0x1152C), 0x1C000)
                self.assertEqual(stock.events.count("initialize"), int(fault == "shutdown_pending"))

    def test_quiet_msc_returns_to_quiet_for_two_host_cycles_then_restores_hid(self) -> None:
        for cold in (False, True):
            with self.subTest(cold=cold):
                stock = self.fixture()
                if cold:
                    stock.uc.mem_write(0x1ABD0, b"\0")
                    stock.uc.mem_write(0x11488, words(0))
                    stock.uc.mem_write(0x800440B0, words(0))
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
                for cycle in range(2):
                    self.assertEqual(stock.start(), 0)
                    self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
                    if cold and cycle == 0:
                        # The original monitor observes the new VBUS edge and
                        # initializes our platform before SET_CONFIGURATION.
                        self.assertEqual(stock.word(0x1152C), 0x1C000)
                        stock.uc.mem_write(0x1ABD0, b"\x01")
                        stock.uc.mem_write(0x11488, words(2))
                        stock.uc.mem_write(0x800440B0, words(2))
                        self.assertEqual(stock.invoke("task_init", 0), 0)
                    self.assertEqual(stock.command(0x1B), 0)
                    stock.uc.mem_write(0x800801B8, words(1 << 4))
                    stock.uc.mem_write(STATE + 30, b"\x01")
                    self.assertEqual(stock.invoke("ax_usb_msc_stop", 0), -11)
                    self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
                    stock.uc.mem_write(STATE + 30, b"\0")
                    before = stock.events.count("initialize")
                    self.assertEqual(stock.invoke("ax_usb_msc_stop", 0), 0)
                    self.assertEqual(stock.events.count("initialize"), before)
                    self.assertEqual(stock.word(0x1ABCC), 0x44AC)
                    self.assertEqual(stock.word(0x1152C), 0)
                    self.assertEqual(bytes(stock.uc.mem_read(0x1ABD0, 1)), b"\0")
                    self.assertEqual(stock.word(COUNT), 17)
                before = stock.events.count("initialize")
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
                self.assertEqual(stock.events.count("initialize"), before + 1)
                self.assertEqual(stock.word(0x1152C), 0x1C000)

    def test_quiet_failed_msc_start_does_not_reenable_hid(self) -> None:
        for fault in ("allocate_status", "begin_status", "queue_failure", "late_pending"):
            with self.subTest(fault=fault):
                stock = self.fixture()
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
                setattr(stock, fault, 7)
                self.assertNotEqual(stock.start(), 0)
                self.assertNotIn("initialize", stock.events)
                self.assertEqual(stock.word(0x1152C), 0)
                self.assertEqual(stock.word(COUNT), 17)
                setattr(stock, fault, 0)
                stock.uc.mem_write(0x1ABC1, b"\0")
                self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
                self.assertEqual(stock.events.count("initialize"), 1)

    def test_quiet_unknown_restore_binding_and_resume_failure_retain_lease(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
        stock.uc.mem_write(0x1ABCC, words(0x4400))
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.word(0x1ABCC), 0x4400)
        self.assertEqual(stock.events, ["shutdown"])
        stock.uc.mem_write(0x1ABCC, words(0x44AC))
        stock.resume_status = 13
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.events, ["shutdown", "initialize"])
        self.assertEqual(stock.start(), -11)
        stock.resume_status = 0
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
        self.assertEqual(stock.events, ["shutdown", "initialize"])

    def test_quiet_uncertain_hid_initialization_is_not_restarted_or_released(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
        stock.initialize_incomplete = True
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.events, ["shutdown", "initialize"])
        self.assertEqual(stock.word(0x1152C), 0)
        stock.uc.mem_write(0x1ABD0, b"\x01")
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
        self.assertEqual(stock.events, ["shutdown", "initialize"])

    def test_quiet_successful_timer_return_without_active_timer_cannot_release(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
        stock.resume_incomplete = True
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.events, ["shutdown", "initialize"])
        stock.resume_incomplete = False
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
        self.assertEqual(stock.events, ["shutdown", "initialize"])

    def test_quiet_msc_unknown_binding_and_worker_failure_retain_dma_until_detached(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
        self.assertEqual(stock.start(), 0)
        published = stock.word(0x1ABCC)
        stock.uc.mem_write(0x1ABCC, words(0x4400))
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.word(COUNT), 19)
        self.assertNotIn("release", stock.events)
        stock.uc.mem_write(0x1ABCC, words(published))
        stock.queue_failure = True
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.word(COUNT), 19)
        stock.queue_failure = False
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.word(COUNT), 17)
        self.assertEqual(stock.word(0x1152C), 0)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
        self.assertEqual(stock.word(0x1152C), 0x1C000)

    def test_quiet_cold_configuration_and_stop_require_monitor_actually_paused(self) -> None:
        stock = self.fixture()
        stock.uc.mem_write(0x1ABD0, b"\0")
        stock.uc.mem_write(0x11488, words(0))
        stock.uc.mem_write(0x800440B0, words(0))
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
        self.assertEqual(stock.start(), 0)
        stock.uc.mem_write(0x1ABD0, b"\x01")
        stock.uc.mem_write(0x11488, words(2))
        stock.uc.mem_write(0x800440B0, words(2))
        stock.pause_status = 13
        self.assertEqual(stock.invoke("task_init", 0), -1)
        self.assertEqual(stock.command(0x2A), -1)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.word(COUNT), 19)
        self.assertNotIn("write", stock.events)
        self.assertNotIn("release", stock.events)
        stock.pause_status = 0
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.word(0x1152C), 0)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)

    def test_monitor_reactivated_during_shutdown_cannot_publish_or_release(self) -> None:
        stock = self.fixture()
        stock.shutdown_resumes_monitor = True
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), -11)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
        self.assertEqual(stock.start(), 0)
        published = stock.word(0x1ABCC)
        stock.shutdown_resumes_monitor = True
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
        self.assertEqual(stock.word(0x1ABCC), published)
        self.assertEqual(stock.word(COUNT), 19)
        self.assertNotIn("release", stock.events)
        stock.shutdown_resumes_monitor = False
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)

    def test_failed_allocation_does_not_unwind_or_start_host(self) -> None:
        for status in (7, 0xF0303001, 0xFFFFFFFF):
            stock = self.fixture()
            stock.allocate_status = status
            self.assertEqual(stock.start(), -9)
            self.assertEqual(stock.events, ["allocate"])
            self.assertEqual(stock.word(COUNT), 17)

    def test_translation_failure_and_noncontiguous_tiny_page_release_owner_once(self) -> None:
        for offset in (0, 1024, 2048, 3072, 4095):
            for kind in ("translate_failure", "translation_skew"):
                stock = self.fixture()
                setattr(stock, kind, offset)
                self.assertEqual(stock.start(), -3)
                self.assertEqual(stock.events, ["allocate", "guard", "release"])
                self.assertEqual(stock.word(COUNT), 17)
                self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -10)
                self.assertEqual(stock.events.count("release"), 1)

    def test_misaligned_physical_page_fails_before_host_ownership(self) -> None:
        stock = self.fixture()
        stock.physical += 32
        self.assertEqual(stock.start(), -3)
        self.assertEqual(stock.events, ["allocate", "guard", "release"])

    def test_host_begin_failure_releases_original_owner_once(self) -> None:
        stock = self.fixture()
        stock.begin_status = -11
        self.assertEqual(stock.start(), -11)
        self.assertEqual(stock.translations, [0, 1024, 2048, 3072, 4095])
        self.assertEqual(stock.events, ["allocate", "guard", "host-begin", "release"])
        self.assertEqual(stock.word(COUNT), 17)

    def test_inquiry_uses_physical_queue_and_cleans_cpu_address(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.events.clear()
        stock.check_busy_stop = True
        self.assertEqual(stock.command(0x12), 0)
        self.assertEqual(stock.events, ["completion", "clean", "send", "wait"])
        self.assertTrue(stock.busy_stop_checked)
        self.assertEqual(stock.sent[0][:8], bytes.fromhex("008004021f000000"))
        self.assertEqual(stock.sent[0][8:16], b"Aspex   ")
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.events[-4:], ["shutdown", "initialize", "host-end", "release"])
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -10)
        self.assertEqual(stock.events.count("release"), 1)

    def test_read_and_write_are_bounded_to_one_validated_dma_page(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.events.clear()
        self.assertEqual(stock.command(0x28, 9), 0)
        self.assertEqual(stock.events, ["read", "completion", "clean", "send", "wait"] * 2)
        self.assertEqual([len(value) for value in stock.sent], [4096, 512])
        stock.events.clear()
        self.assertEqual(stock.command(0x2A, 9), 0)
        self.assertEqual(
            stock.events,
            ["completion", "clean-invalidate", "receive", "wait", "clean-invalidate", "write"] * 2
            + ["sync"],
        )

    def test_failed_out_queue_or_wait_never_publishes_unreceived_bytes(self) -> None:
        for kind in ("queue_status", "wait_status"):
            stock = self.fixture()
            self.assertEqual(stock.start(), 0)
            stock.events.clear()
            setattr(stock, kind, 7)
            self.assertEqual(stock.command(0x2A), 0)
            self.assertNotIn("write", stock.events)
            self.assertNotIn("release", stock.events)
            self.assertEqual(stock.word(STATE + 88), 1)
            self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
            self.assertEqual(stock.events[-4:], ["shutdown", "initialize", "host-end", "release"])

    def test_cold_and_inflight_connections_defer_to_original_vbus_owner(self) -> None:
        for mode, vbus in ((0, 0), (0, 2), (2, 2)):
            stock = self.fixture()
            stock.uc.mem_write(0x1ABD0, b"\x00")
            stock.uc.mem_write(0x11488, words(mode))
            stock.uc.mem_write(0x800440B0, words(vbus))
            self.assertEqual(stock.start(), 0)
            self.assertNotIn("initialize", stock.events)
            self.assertNotIn("shutdown", stock.events)
            self.assertNotEqual(stock.word(0x1ABCC), 0x44AC)
            self.assertEqual(stock.word(0x5CFC), stock.symbols["ax_usb_scsi_entry"])
            stock.events.clear()
            stock.uc.mem_write(0x800440B0, words(0))
            self.assertEqual(stock.invoke("ax_usb_msc_stop", 0), 0)
            self.assertEqual(stock.events, ["host-eject", "host-end", "release"])
            self.assertEqual(stock.word(0x1ABCC), 0x44AC)

    def test_unplugged_initialized_stop_rebuilds_hid_before_monitor_resumes(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.events.clear()
        stock.uc.mem_write(0x800440B0, words(0))
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.events, ["shutdown", "initialize", "host-end", "release"])

    def test_unplugged_initialized_start_preserves_the_hot_handoff_and_otg_state(self) -> None:
        for quiet in (False, True):
            with self.subTest(quiet=quiet):
                stock = self.fixture()
                stock.queue_deferred = True
                # A completed HID connection can be unplugged before OTG_DET
                # consumes the falling edge. A later rise then matches its
                # cached VBUS value and cannot initialize a cold backend.
                stock.uc.mem_write(0x11488 + 5, b"\x01")
                stock.uc.mem_write(0x11488 + 72, words(1, 1))
                stock.uc.mem_write(0x800440B0, words(0))
                otg = bytes(stock.uc.mem_read(0x11488, 84))
                if quiet:
                    self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
                    self.assertEqual(stock.events, ["shutdown"])
                self.assertEqual(stock.start(), 0)
                self.assertEqual(stock.events.count("shutdown"), 1)
                self.assertEqual(stock.events.count("initialize"), 1)
                self.assertEqual(bytes(stock.uc.mem_read(0x1ABD0, 1)), b"\x01")
                self.assertEqual(stock.word(0x1152C), 0)
                self.assertEqual(bytes(stock.uc.mem_read(0x11488, 84)), otg)
                # Replug needs no synthetic original-state write or timer
                # edge: the existing hot controller has already been rebuilt.
                stock.uc.mem_write(0x800440B0, words(2))
                self.assertEqual(stock.invoke("task_init", 0), 0)
                self.assertEqual(stock.command(0x12), 0)
                self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
                if quiet:
                    self.assertEqual(stock.events.count("initialize"), 1)
                    self.assertEqual(stock.word(0x1152C), 0)
                    self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
                self.assertEqual(stock.events.count("initialize"), 2)
                self.assertEqual(stock.word(0x1ABCC), 0x44AC)
                self.assertEqual(stock.word(0x1152C), 0x1C000)
                self.assertEqual(stock.word(COUNT), 17)
                self.assertEqual(bytes(stock.uc.mem_read(0x11488, 84)), otg)

    def test_unplugged_hot_start_failure_restores_hid_or_defers_to_original_stop(self) -> None:
        for fault in ("shutdown_resumes_monitor", "shutdown_pending"):
            with self.subTest(fault=fault):
                stock = self.fixture()
                stock.uc.mem_write(0x800440B0, words(0))
                otg = bytes(stock.uc.mem_read(0x11488, 84))
                setattr(stock, fault, True)
                self.assertEqual(stock.start(), -11)
                self.assertEqual(stock.events.count("shutdown"), 1)
                self.assertEqual(stock.events.count("initialize"), int(fault != "shutdown_pending"))
                self.assertEqual(stock.word(0x1ABCC), 0x44AC)
                self.assertEqual(stock.word(COUNT), 17)
                self.assertEqual(stock.events[-3:], ["host-eject", "host-end", "release"])
                self.assertEqual(bytes(stock.uc.mem_read(0x11488, 84)), otg)
                self.assertEqual(
                    bytes(stock.uc.mem_read(0x1ABC1, 1)),
                    b"\x01" if fault == "shutdown_pending" else b"\0",
                )

    def test_normal_stop_waits_for_original_bot_csw_after_callback_return(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.command(0x1B), 0)
        stock.events.clear()
        # The original worker owns this phase byte from before dispatch until
        # its CSW wait returns. Neither endpoint-idle nor callback-idle suffices.
        stock.uc.mem_write(STATE + 30, b"\x01")
        stock.uc.mem_write(0x800801B8, words(1 << 4))
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 0), -11)
        self.assertEqual(stock.events, [])
        self.assertEqual(stock.word(COUNT), 19)
        stock.uc.mem_write(STATE + 30, b"\x00")
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 0), 0)
        self.assertEqual(stock.events, ["shutdown", "initialize", "host-end", "release"])

    def test_cable_status_uses_original_vbus_input_not_attachment_state(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        output = HEAP + 0x8000
        for vbus in (0, 2):
            for attached in (0, 1):
                stock.uc.mem_write(0x800440B0, words(vbus))
                stock.uc.mem_write(0x80080184, words(attached))
                stock.invoke("ax_usb_msc_status", output)
                self.assertEqual(stock.word(output), 1)
                self.assertEqual(stock.word(output + 4), int(bool(vbus)))
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)

    def test_connected_unused_stop_requires_confirmation_until_vbus_falls(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.events.clear()
        # A powered cable still exists before CCS reports an attachment.
        stock.uc.mem_write(0x80080184, words(0))
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 0), -11)
        self.assertEqual(stock.events, [])
        # Device-mode CCS may remain set after physical disconnection.
        stock.uc.mem_write(0x80080184, words(1))
        stock.uc.mem_write(0x800440B0, words(0))
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 0), 0)
        self.assertEqual(
            stock.events, ["shutdown", "initialize", "host-eject", "host-end", "release"]
        )

    def test_yielding_host_begin_cannot_erase_a_new_original_stop_or_binding(self) -> None:
        for field, expected in (("late_pending", -11), ("late_platform", -3)):
            stock = self.fixture()
            setattr(stock, field, True)
            self.assertEqual(stock.start(), expected)
            self.assertNotIn("shutdown", stock.events)
            self.assertNotIn("initialize", stock.events)
            self.assertEqual(stock.events[-3:], ["host-eject", "host-end", "release"])
            self.assertEqual(stock.timer_events, [])
            if field == "late_pending":
                self.assertEqual(bytes(stock.uc.mem_read(0x1ABC1, 1)), b"\x01")
            else:
                self.assertEqual(stock.word(0x1ABCC), 0x4400)

    def test_cold_configuration_pauses_original_monitor_before_commands(self) -> None:
        stock = self.fixture()
        stock.uc.mem_write(0x1ABD0, b"\x00")
        stock.uc.mem_write(0x11488, words(0))
        stock.uc.mem_write(0x800440B0, words(0))
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.timer_events, ["pause", "resume"])
        self.assertEqual(stock.invoke("task_init", 0), 0)
        self.assertEqual(stock.timer_events, ["pause", "resume", "pause"])
        self.assertEqual(stock.word(0x1150C + 32), 0)
        stock.uc.mem_write(0x1ABD0, b"\x01")
        stock.check_shutdown_dispatch = True
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertTrue(stock.shutdown_dispatch_checked)
        self.assertEqual(stock.timer_events, ["pause", "resume", "pause", "resume"])
        self.assertEqual(stock.word(0x1ABCC), 0x44AC)

    def test_pending_stop_after_shutdown_retains_owner_until_callback_finishes(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.events.clear()
        stock.shutdown_pending = True
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
        self.assertNotIn("release", stock.events)
        self.assertEqual(stock.word(COUNT), 19)
        stock.uc.mem_write(0x1ABC1, b"\x00")
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.events.count("release"), 1)
        self.assertEqual(stock.word(0x1150C + 32), 0x1C000)

    def test_queue_full_before_start_rolls_back_but_stop_retains_dma_for_retry(self) -> None:
        stock = self.fixture()
        stock.queue_failure = True
        self.assertEqual(stock.start(), -11)
        self.assertNotIn("shutdown", stock.events)
        self.assertEqual(stock.events[-3:], ["host-eject", "host-end", "release"])
        self.assertEqual(stock.timer_events, ["pause", "resume"])
        stock = self.fixture()
        stock.queue_deferred = True
        self.assertEqual(stock.start(), 0)
        stock.events.clear()
        stock.queue_failure = True
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
        self.assertNotIn("release", stock.events)
        self.assertEqual(stock.word(COUNT), 19)
        stock.queue_failure = False
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.events.count("release"), 1)

    def test_in_wait_failure_returns_and_zero_length_skips_dma(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.events.clear()
        stock.wait_status = 11
        self.assertEqual(stock.command(0x12), 11)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.events.count("release"), 1)
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.events.clear()
        self.assertEqual(stock.invoke("send_bytes", 0, 0), 0)
        self.assertEqual(stock.events, [])
        self.assertEqual(stock.word(STATE + 80), 0)
        self.assertEqual(stock.word(STATE + 92), 0x80)

    def test_dma_sleep_context_error_and_physical_disconnect_return_without_write(self) -> None:
        for kind in ("sleep-error", "unplug"):
            stock = self.fixture()
            self.assertEqual(stock.start(), 0)
            stock.events.clear()
            if kind == "sleep-error":
                stock.sleep_status = 19
            else:
                stock.uc.mem_write(0x800440B0, words(0))
            self.assertEqual(stock.command(0x2A), 0)
            self.assertNotIn("write", stock.events)
            self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
            self.assertEqual(stock.events.count("release"), 1)

    def test_host_end_error_still_releases_after_shutdown_exactly_once(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.events.clear()
        stock.end_status = -8
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -8)
        self.assertEqual(stock.events, ["shutdown", "initialize", "host-end", "release"])
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -10)
        self.assertEqual(stock.events.count("release"), 1)


def check(output: Path, compiler: str) -> None:
    output.mkdir(parents=True, exist_ok=True)
    sources = [
        ROOT / name
        for name in (
            "storage/src/usb_msc19148.c",
            "storage/src/msc_entry.S",
            "integration/stock_memory.c",
            "integration/support.c",
        )
    ]
    elf, binary = output / "usb-dma.elf", output / "usb-dma.bin"
    command = [
        compiler,
        "-std=c11",
        "-Os",
        "-marm",
        "-mcpu=arm926ej-s",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-nostdlib",
        "-Wall",
        "-Wextra",
        "-Werror",
    ]
    for directory in ("storage/include", "services/include", "integration"):
        command.extend(["-I", str(ROOT / directory)])
    command.extend(map(str, sources))
    command.append("-Wl,-Ttext=0x1000000,-e,ax_usb_msc_start,-z,noexecstack")
    command.extend(f"-Wl,--defsym,{name}={address:#x}" for name, address in BOUNDARIES.items())
    command.extend(["-o", str(elf)])
    subprocess.run(command, check=True)
    prefix = compiler.removesuffix("gcc")
    subprocess.run([prefix + "objcopy", "-O", "binary", str(elf), str(binary)], check=True)
    listing = subprocess.check_output([prefix + "nm", "-n", str(elf)], text=True)
    DmaContract.symbols = {
        fields[2]: int(fields[0], 16)
        for line in listing.splitlines()
        if len(fields := line.split()) == 3
    }
    DmaContract.image = binary.read_bytes()
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(DmaContract)
    )
    report = {
        "schema": "aspex.usb-dma.contract.v1",
        "scope": __doc__,
        "original_os_acceptance": False,
        "device_acceptance": False,
        "binary_sha256": hashlib.sha256(DmaContract.image).hexdigest(),
        "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [*sources, ROOT / "storage/src/msc_stack.h", Path(__file__)]
        },
        "tests": result.testsRun,
        "errors": len(result.errors),
        "failures": len(result.failures),
        "success": result.wasSuccessful(),
    }
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    if not result.wasSuccessful():
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/storage-usb-checks")
    parser.add_argument("--cc", default=shutil.which("arm-none-eabi-gcc"))
    args = parser.parse_args()
    compiler = args.cc or str(ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc")
    check(args.out.resolve(), compiler)


if __name__ == "__main__":
    main()
