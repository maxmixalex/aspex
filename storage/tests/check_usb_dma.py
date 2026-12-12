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
COMPLETION_TABLE, DTD, QUEUES, REQUEST = 0x1FCD4, 0x30280, 0x346A4, 0x346CC
CALLBACK_RETURN, CALLBACK_STACK = 0x400124, 0x300B000
TIMER_BEGIN, TIMER_END = 0x1BD4C, 0x1BDCC
TIMER_HEAD = TIMER_BEGIN + 12 * 4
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
    def __init__(self, image: bytes, symbols: dict[str, int], revision: int = 19148) -> None:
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
        self.uc.mem_write(
            0x1150C,
            words(
                0x4154494D,
                0x13B3E0,
                13,
                100,
                0x13AD11 if revision == 17818 else 0x13AD49,
                0,
                0x11514,
                0x11514,
                TIMER_HEAD,
                0x1150C,
                0x1150C,
            ),
        )
        self.uc.mem_write(0x1BD44, words(TIMER_BEGIN, TIMER_BEGIN))
        self.uc.mem_write(0x1BD20, words(TIMER_END))
        self.uc.mem_write(TIMER_HEAD, words(0x11514))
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
        self.pending_completion = 0
        self.pending_endpoint = 0
        self.pending_callback_count = 0
        self.callback_context: dict[int, int] | None = None
        self.callback_stack_mod8 = 0
        self.callback_thumb_return = True
        self.callback_saved: list[int] = []
        self.callback_records: list[dict[str, int]] = []
        self.dma_events: list[str] = []
        self.generations: list[int] = []
        self.actual_length: int | None = None
        self.token_errors = 0
        self.completion_fault = ""
        self.duplicate_callback = False
        self.retirement_delay = 0
        self.retirement_waits = 0
        self.foreign_retired_head = False
        self.preempt_callback = False
        self.preemption_checked = False
        self.preemption_wait_status = 7
        self.shutdown_keeps_queue = False
        self.shutdown_keeps_endpoint = False
        self.shutdown_slot: int | None = None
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

    def queue_address(self) -> int:
        return QUEUES + (2 * self.pending_endpoint + int(self.pending_in)) * 4

    def endpoint_bit(self) -> int:
        return 1 << (self.pending_endpoint + (16 if self.pending_in else 0))

    def queued(self, endpoint: int, length: int, completion: int, incoming: bool) -> None:
        self.pending_length, self.pending_completion = length, completion
        self.pending_endpoint, self.pending_in = endpoint, incoming
        self.pending_callback_count = self.retirement_waits = 0
        self.callback_context = None
        assert self.word(COMPLETION_TABLE + endpoint * 4) == self.symbols["ax_usb_completion_entry"]
        assert self.word(completion) == 1 << 23 and self.word(completion + 4) == STATE
        assert self.word(completion + 12) != STATE + 0x230
        generation = self.word(completion + 8)
        assert generation and (not self.generations or generation > self.generations[-1])
        self.generations.append(generation)
        assert not self.word(self.word(completion + 12))
        if self.queue_status:
            return
        actual = length if self.actual_length is None else self.actual_length
        residual = max(0, length - actual)
        token = (residual << 16) | 0x8000 | self.token_errors
        self.uc.mem_write(self.queue_address(), words(REQUEST))
        self.uc.mem_write(
            REQUEST,
            words(
                (4 if self.token_errors & 0x68 else 1) << 8, length, completion, self.physical, 0
            ),
        )
        # A controller may update its page fields; only the original software
        # request's physical pointer and callback argument bind this buffer.
        self.uc.mem_write(
            DTD + (2 * endpoint + int(incoming)) * 32,
            words(1, token, self.physical + 127, 0, 0, 0, 0, 0),
        )
        self.uc.mem_write(0x800801B8, words(self.endpoint_bit()))

    def inject_completion(self) -> None:
        uc = self.uc
        if self.callback_context is None:
            registers = [UC_ARM_REG_R0 + i for i in range(13)] + [
                UC_ARM_REG_SP,
                UC_ARM_REG_LR,
                UC_ARM_REG_PC,
                UC_ARM_REG_CPSR,
            ]
            self.callback_context = {reg: uc.reg_read(reg) for reg in registers}
            self.callback_context[UC_ARM_REG_PC] = uc.reg_read(UC_ARM_REG_LR)
            self.callback_context[UC_ARM_REG_R0] = self.sleep_status
        self.pending_callback_count += 1
        completion, physical = self.pending_completion, self.physical
        actual = self.pending_length if self.actual_length is None else self.actual_length
        event, direction = 0, int(self.pending_in)
        if self.completion_fault == "event":
            event = 1
        elif self.completion_fault == "direction":
            direction ^= 1
        elif self.completion_fault == "physical":
            physical += 4096
        elif self.completion_fault == "completion":
            completion = 0x37000
            uc.mem_write(completion, words(1 << 23, STATE, 33, 0x37020))
        elif self.completion_fault == "null-completion":
            completion = 0
        elif self.completion_fault == "unmapped-completion":
            completion = 0xDEADBEEF
        elif self.completion_fault in {"flags", "state", "generation", "done-pointer"}:
            offset = {"flags": 0, "state": 4, "generation": 8, "done-pointer": 12}[
                self.completion_fault
            ]
            value = (
                0x37020
                if self.completion_fault == "done-pointer"
                else self.word(completion + offset) ^ 4
            )
            uc.mem_write(completion + offset, words(value))
        elif self.completion_fault == "actual":
            actual += 1
        elif self.completion_fault == "residual":
            address = DTD + (2 * self.pending_endpoint + int(self.pending_in)) * 32 + 4
            uc.mem_write(address, words(((self.pending_length + 1) << 16) | 0x8000))
        elif self.completion_fault.startswith("request-"):
            field = self.completion_fault.removeprefix("request-")
            if field == "range":
                uc.mem_write(self.queue_address(), words(REQUEST - 20))
            elif field == "upper-bound":
                uc.mem_write(self.queue_address(), words(REQUEST + 48 * 20))
            elif field == "alignment":
                uc.mem_write(self.queue_address(), words(REQUEST + 4))
            else:
                offset = {"length": 4, "completion": 8, "physical": 12, "next": 16, "state": 0}[
                    field
                ]
                uc.mem_write(
                    REQUEST + offset,
                    words(self.word(REQUEST + offset) ^ (0x100 if field == "state" else 4)),
                )
        elif self.completion_fault == "foreign-slot":
            # The dispatcher already fetched our wrapper before the slot was
            # changed. Its eventual completion must not restore a foreign slot.
            uc.mem_write(COMPLETION_TABLE + self.pending_endpoint * 4, words(0x3B4001))
        self.callback_saved = [0xBADC0000 + i for i in range(len(SAVED))]
        for reg, value in zip(SAVED, self.callback_saved, strict=True):
            uc.reg_write(reg, value)
        for reg, value in zip(REGS, (event, direction, physical, actual), strict=True):
            uc.reg_write(reg, value)
        sp = CALLBACK_STACK + self.callback_stack_mod8
        uc.mem_write(sp, words(completion))
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, CALLBACK_RETURN | int(self.callback_thumb_return))
        uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        uc.reg_write(UC_ARM_REG_PC, self.symbols["ax_usb_completion_entry"])
        self.dma_events.append("callback-entry")

    def retire_request(self) -> None:
        self.uc.mem_write(self.queue_address(), words(0))
        self.uc.mem_write(0x800801B8, words(0))
        self.dma_events.append("request-retired")

    def clone_memory(self) -> Stock:
        other = Stock(self.image, self.symbols)
        for base, count in ((0, 0x401000), (CODE, 0x100000), (HEAP, 0x10000)):
            other.uc.mem_write(base, bytes(self.uc.mem_read(base, count)))
        return other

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
        if address in (COMPLETION_TABLE + 12, COMPLETION_TABLE + 16):
            assert self.critical and uc.reg_read(UC_ARM_REG_CPSR) & 0xC0 == 0xC0
            if value == self.symbols["ax_usb_completion_entry"]:
                self.events.append("completion")
                self.dma_events.append("publish-wrapper")
            else:
                self.dma_events.append("restore-original")
        assert address != STATE + 0x230, "the shared original done flag was borrowed"

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.stopped = True
            uc.emu_stop()
            return
        if address == CALLBACK_RETURN:
            assert self.callback_context is not None
            assert uc.reg_read(UC_ARM_REG_SP) == CALLBACK_STACK + self.callback_stack_mod8
            assert [uc.reg_read(reg) for reg in SAVED] == self.callback_saved
            assert bool(uc.reg_read(UC_ARM_REG_CPSR) & 0x20) == self.callback_thumb_return
            self.dma_events.append("callback-returned")
            if self.duplicate_callback and self.pending_callback_count == 1:
                self.inject_completion()
                return
            context = self.callback_context
            for reg, value in context.items():
                if reg not in (UC_ARM_REG_PC, UC_ARM_REG_CPSR):
                    uc.reg_write(reg, value)
            uc.reg_write(
                UC_ARM_REG_CPSR,
                (context[UC_ARM_REG_CPSR] & ~0x20) | ((context[UC_ARM_REG_PC] & 1) << 5),
            )
            uc.reg_write(UC_ARM_REG_PC, context[UC_ARM_REG_PC])
            self.callback_context = None
            if self.foreign_retired_head:
                uc.mem_write(self.queue_address(), words(REQUEST + 20))
            elif not self.retirement_delay:
                self.retire_request()
            return
        if CODE <= address < CODE + 0x100000:
            if address == self.symbols["ax_usb_dma_complete"]:
                assert uc.reg_read(UC_ARM_REG_SP) % 8 == 0
                self.callback_records.append(
                    {
                        "sp": uc.reg_read(UC_ARM_REG_SP),
                        "completion": self.word(uc.reg_read(UC_ARM_REG_SP)),
                        "actual": uc.reg_read(UC_ARM_REG_R0 + 3),
                        "direction": uc.reg_read(UC_ARM_REG_R0 + 1),
                    }
                )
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
                uc.mem_write(a + 32, words(TIMER_HEAD))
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
                if self.word(0x1ABCC) != 0x44AC:
                    uc.mem_write(COMPLETION_TABLE + 12, words(0x3B375D, 0x3B3729))
        elif address == 0x100386:
            self.events.append("shutdown")
            uc.mem_write(0x1ABD0, b"\x00")
            if self.pending_endpoint:
                if not self.shutdown_keeps_queue:
                    uc.mem_write(self.queue_address(), words(0))
                if not self.shutdown_keeps_endpoint:
                    uc.mem_write(0x800801B8, words(0))
                if self.shutdown_slot is not None:
                    uc.mem_write(
                        COMPLETION_TABLE + self.pending_endpoint * 4, words(self.shutdown_slot)
                    )
            if self.shutdown_pending:
                uc.mem_write(0x1ABC1, b"\x01")
            if self.shutdown_resumes_monitor:
                uc.mem_write(0x1152C, words(TIMER_HEAD))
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
            assert (a, b) == (3, self.physical)
            assert c <= 4096 and self.events[-1] == "clean"
            self.events.append("send")
            self.sent.append(bytes(uc.mem_read(self.cpu, c)))
            self.queued(a, c, d, True)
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
            raise AssertionError("the original shared completion factory was borrowed")
        elif address == 0x2C6B0:
            assert (a, b) == (4, self.physical)
            assert c <= 4096 and self.events[-1] == "clean-invalidate"
            self.events.append("receive")
            self.queued(a, c, d, False)
            result = self.queue_status
        elif address == 0x3B6A00:
            assert a == STATE
            self.events.append("wait")
            result = self.wait_status
        elif address == 0x27890:
            assert a == 1
            self.dma_events.append("sleep")
            if not self.sleep_status and self.pending_completion:
                if not self.pending_callback_count:
                    if not self.pending_in:
                        actual = (
                            self.pending_length
                            if self.actual_length is None
                            else self.actual_length
                        )
                        uc.mem_write(self.cpu, self.received[:actual])
                    self.inject_completion()
                    return
                self.retirement_waits += 1
                assert self.word(self.queue_address()) == REQUEST
                if self.retirement_waits >= self.retirement_delay:
                    self.retire_request()
            result = self.sleep_status
        elif address in (0x3B3728, 0x3B375C):
            completion = self.word(uc.reg_read(UC_ARM_REG_SP))
            assert (address == 0x3B375C) == self.pending_in
            self.dma_events.append("original-callback")
            if self.word(completion) == 1 << 23:
                uc.mem_write(self.word(completion + 12), words(1))
            else:
                # The other original branch publishes actual through MSC
                # state and a semaphore; it does not set this owner's flag.
                uc.mem_write(STATE + 0x40, words(d))
            if self.preempt_callback and not self.preemption_checked:
                other = self.clone_memory()
                other.sleep_status = 7
                expected_slot = self.word(COMPLETION_TABLE + self.pending_endpoint * 4)
                assert other.invoke("wait_dma") == self.preemption_wait_status
                assert other.dma_events == (["sleep"] if self.preemption_wait_status == 7 else [])
                assert other.word(COMPLETION_TABLE + self.pending_endpoint * 4) == expected_slot
                assert other.invoke("ax_usb_msc_stop", 1) == -11
                assert "release" not in other.events and other.word(COUNT) == 19
                self.preemption_checked = True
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

    def invoke(
        self, name: str, *arguments: int, thumb_return: bool = False, stack_mod8: int = 0
    ) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        saved = [0x12340000 + i for i in range(len(SAVED))]
        for register, value in zip(SAVED, saved, strict=True):
            self.uc.reg_write(register, value)
        for register, value in zip(REGS, (*arguments, 0, 0, 0, 0), strict=False):
            self.uc.reg_write(register, value)
        if len(arguments) == 5:
            self.uc.mem_write(STACK + stack_mod8, words(arguments[4]))
        self.uc.reg_write(UC_ARM_REG_SP, STACK + stack_mod8)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN | int(thumb_return))
        self.stopped = False
        self.uc.emu_start(self.symbols[name], 0, count=200000)
        assert self.stopped, "bounded adapter invocation did not return"
        assert not self.critical and not self.uc.reg_read(UC_ARM_REG_CPSR) & 0xC0
        assert bool(self.uc.reg_read(UC_ARM_REG_CPSR) & 0x20) == thumb_return
        assert self.uc.reg_read(UC_ARM_REG_SP) == STACK + stack_mod8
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
    revision: ClassVar[int] = 19148

    def fixture(self) -> Stock:
        return Stock(self.image, self.symbols, self.revision)

    def test_monitor_revision_binding_and_shape(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("stock_binding_status"), 0)
        expected = 0x13AD11 if self.revision == 17818 else 0x13AD49
        other = 0x13AD49 if self.revision == 17818 else 0x13AD11
        for offset, value in ((0, 0), (8, 0), (12, 99), (16, other), (16, expected & ~1)):
            with self.subTest(offset=offset, value=value):
                stock = self.fixture()
                stock.uc.mem_write(0x1150C + offset, words(value))
                self.assertEqual(stock.invoke("stock_binding_status"), -3)
                self.assertEqual(stock.timer_events, [])
        stock = self.fixture()
        paused = HEAP + 0x80
        stock.uc.mem_write(paused, words(1))
        stock.uc.mem_write(0x1152C, words(0))
        stock.uc.mem_write(0x1151C, words(other))
        self.assertEqual(stock.invoke("resume_monitor_lease", paused, 1), -3)
        self.assertEqual(stock.word(paused), 1)
        self.assertEqual(stock.timer_events, [])
        stock.uc.mem_write(0x1151C, words(expected))
        self.assertEqual(stock.invoke("resume_monitor_lease", paused, 1), 0)
        self.assertEqual(stock.word(paused), 0)
        self.assertEqual(stock.timer_events, ["resume"])

    def assert_poisoned_buffer_is_not_reused(self, stock: Stock) -> None:
        before = bytes(stock.uc.mem_read(stock.cpu, 4096))
        stock.events.clear()
        for opcode in (0x12, 0x28, 0x2A, 0):
            self.assertEqual(stock.command(opcode), 0)
            self.assertEqual(stock.word(STATE + 88), 1)
        self.assertEqual(stock.events, [])
        self.assertEqual(bytes(stock.uc.mem_read(stock.cpu, 4096)), before)
        self.assertEqual(stock.word(COUNT), 19)
        output = HEAP + 0x8000
        stock.invoke("ax_usb_msc_status", output)
        self.assertEqual(stock.word(output), 1)
        self.assertNotEqual(stock.word(stock.symbols["ax_usb_scsi_stack"]), 0)

    def test_completion_entry_preserves_fifth_argument_and_both_stack_alignments(self) -> None:
        for offset in (0, 4):
            for thumb in (False, True):
                for opcode in (0x28, 0x2A):
                    with self.subTest(offset=offset, thumb=thumb, opcode=opcode):
                        stock = self.fixture()
                        stock.callback_stack_mod8 = offset
                        stock.callback_thumb_return = thumb
                        self.assertEqual(stock.start(), 0)
                        self.assertEqual(stock.command(opcode), 0)
                        self.assertEqual(stock.word(STATE + 88), 0)
                        self.assertEqual(len(stock.callback_records), 1)
                        self.assertEqual(
                            stock.callback_records[0]["completion"], stock.pending_completion
                        )
                        self.assertEqual(stock.callback_records[0]["sp"] % 8, 0)
                        self.assertEqual(stock.callback_records[0]["actual"], 512)
                        self.assertEqual(
                            stock.callback_records[0]["direction"], int(opcode == 0x28)
                        )
                        self.assertEqual(
                            stock.dma_events,
                            [
                                "publish-wrapper",
                                "sleep",
                                "callback-entry",
                                "original-callback",
                                "callback-returned",
                                "request-retired",
                                "restore-original",
                            ],
                        )
                        self.assertEqual(stock.word(STATE + 0x230), 0)
                        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
                        self.assertFalse(stock.owned)

    def test_short_zero_and_error_completions_never_publish_data_or_reuse_dma(self) -> None:
        for opcode in (0x28, 0x2A):
            for count in (1, 8):
                expected = count * 512
                for actual, token_errors in (
                    (expected - 1, 0),
                    (expected // 2, 0),
                    (0, 0),
                    (expected, 8),
                    (expected, 0x20),
                    (expected, 0x40),
                    (expected, 0x68),
                    (expected, 0x80),
                ):
                    with self.subTest(
                        opcode=opcode, expected=expected, actual=actual, errors=token_errors
                    ):
                        stock = self.fixture()
                        stock.actual_length, stock.token_errors = actual, token_errors
                        self.assertEqual(stock.start(), 0)
                        stock.events.clear()
                        self.assertEqual(stock.command(opcode, count), 0)
                        self.assertEqual(stock.word(STATE + 88), 1)
                        self.assertNotIn("write", stock.events)
                        self.assertNotIn("restore-original", stock.dma_events)
                        self.assertEqual(
                            stock.word(COMPLETION_TABLE + stock.pending_endpoint * 4),
                            stock.symbols["ax_usb_completion_entry"],
                        )
                        self.assert_poisoned_buffer_is_not_reused(stock)
                        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
                        self.assertFalse(stock.owned)
                        self.assertEqual(stock.stack_events.count("release"), 1)

    def test_foreign_completion_identity_and_request_metadata_fail_closed(self) -> None:
        for fault in (
            "event",
            "direction",
            "physical",
            "completion",
            "null-completion",
            "unmapped-completion",
            "flags",
            "state",
            "generation",
            "done-pointer",
            "actual",
            "residual",
            "request-range",
            "request-upper-bound",
            "request-alignment",
            "request-length",
            "request-completion",
            "request-physical",
            "request-next",
            "request-state",
            "foreign-slot",
        ):
            with self.subTest(fault=fault):
                stock = self.fixture()
                stock.completion_fault = fault
                self.assertEqual(stock.start(), 0)
                stock.events.clear()
                self.assertEqual(stock.command(0x2A), 0)
                self.assertNotIn("write", stock.events)
                self.assertEqual(stock.word(STATE + 88), 1)
                if fault in {
                    "completion",
                    "null-completion",
                    "unmapped-completion",
                    "flags",
                    "state",
                    "generation",
                    "done-pointer",
                }:
                    self.assertNotIn("original-callback", stock.dma_events)
                    self.assertEqual(stock.word(0x37020), 0)
                self.assert_poisoned_buffer_is_not_reused(stock)
                if fault == "foreign-slot":
                    self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
                    self.assertEqual(stock.word(COMPLETION_TABLE + 16), 0x3B4001)
                    self.assertNotIn("release", stock.events)
                    self.assertEqual(stock.word(COUNT), 19)
                else:
                    self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
                    self.assertFalse(stock.owned)

    def test_done_before_callback_return_and_request_tail_cannot_restore_early(self) -> None:
        stock = self.fixture()
        stock.preempt_callback = True
        stock.retirement_delay = 2
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.command(0x2A), 0)
        self.assertTrue(stock.preemption_checked)
        self.assertEqual(stock.retirement_waits, 2)
        self.assertEqual(
            stock.dma_events,
            [
                "publish-wrapper",
                "sleep",
                "callback-entry",
                "original-callback",
                "callback-returned",
                "sleep",
                "sleep",
                "request-retired",
                "restore-original",
            ],
        )
        self.assertEqual(stock.word(STATE + 88), 0)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)

    def test_duplicate_and_late_callbacks_cannot_authorize_another_transfer(self) -> None:
        stock = self.fixture()
        stock.duplicate_callback = True
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.command(0x2A), 0)
        self.assertEqual(len(stock.callback_records), 2)
        self.assertEqual(stock.word(STATE + 88), 1)
        self.assertNotIn("write", stock.events)
        self.assert_poisoned_buffer_is_not_reused(stock)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.command(0x2A), 0)
        self.assertEqual(stock.word(STATE + 88), 0)
        stock.preempt_callback = True
        stock.preemption_wait_status = -1
        # The owner is still resident, but this generation already retired.
        # This directly executes the entry with a delayed dispatcher argument;
        # the synthetic callback is not a new controller completion.
        stock.invoke(
            "ax_usb_completion_entry",
            0,
            0,
            stock.physical,
            512,
            stock.pending_completion,
            stack_mod8=4,
            thumb_return=True,
        )
        self.assertTrue(stock.preemption_checked)
        self.assert_poisoned_buffer_is_not_reused(stock)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)

    def test_foreign_queue_head_and_slot_replacement_are_never_overwritten(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.uc.mem_write(COMPLETION_TABLE + 16, words(0x3B4001))
        self.assertEqual(stock.command(0x2A), 0)
        self.assertNotIn("receive", stock.events)
        self.assertEqual(stock.word(COMPLETION_TABLE + 16), 0x3B4001)
        self.assert_poisoned_buffer_is_not_reused(stock)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        stock = self.fixture()
        stock.foreign_retired_head = True
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.command(0x2A), 0)
        self.assertEqual(stock.word(stock.queue_address()), REQUEST + 20)
        self.assertNotIn("write", stock.events)
        self.assertNotIn("restore-original", stock.dma_events)
        self.assert_poisoned_buffer_is_not_reused(stock)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)

    def test_shutdown_must_retire_queue_and_endpoint_even_when_initialized_is_zero(self) -> None:
        for condition in ("initialized-zero", "queue-remains", "endpoint-remains"):
            with self.subTest(condition=condition):
                stock = self.fixture()
                self.assertEqual(stock.start(), 0)
                stock.wait_status = 7
                self.assertEqual(stock.command(0x2A), 0)
                if condition == "initialized-zero":
                    stock.uc.mem_write(0x1ABD0, b"\0")
                stock.shutdown_keeps_queue = condition == "queue-remains"
                stock.shutdown_keeps_endpoint = condition == "endpoint-remains"
                stock.events.clear()
                self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
                self.assertNotIn("host-end", stock.events)
                self.assertNotIn("release", stock.events)
                self.assertEqual(stock.word(COUNT), 19)
                self.assertEqual(
                    stock.word(COMPLETION_TABLE + 16), stock.symbols["ax_usb_completion_entry"]
                )
                output = HEAP + 0x8000
                stock.invoke("ax_usb_msc_status", output)
                self.assertEqual(stock.word(output), 1)
                self.assertNotEqual(stock.word(stock.symbols["ax_usb_scsi_stack"]), 0)
                # A subsequent independently observed original retirement,
                # not the initialized byte or the passage of time, permits retry.
                stock.retire_request()
                stock.events.clear()
                self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
                # This session began from initialized HID. Clearing the live
                # flag cannot cancel the retained hot-controller obligation.
                self.assertEqual(stock.events, ["initialize", "host-end", "release"])
                self.assertFalse(stock.owned)

    def test_failed_detach_retry_keeps_hid_restart_and_accepts_only_owned_original_or_zero_slot(
        self,
    ) -> None:
        for restored in ("ours", "original", "zero"):
            with self.subTest(restored=restored):
                stock = self.fixture()
                self.assertEqual(stock.start(), 0)
                stock.wait_status = 7
                self.assertEqual(stock.command(0x2A), 0)
                stock.shutdown_slot = 0x3B4001
                stock.events.clear()
                self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
                self.assertEqual(stock.events, ["shutdown"])
                self.assertEqual(stock.word(COUNT), 19)
                self.assertEqual(stock.word(COMPLETION_TABLE + 16), 0x3B4001)
                value = {
                    "ours": stock.symbols["ax_usb_completion_entry"],
                    "original": 0x3B3729,
                    "zero": 0,
                }[restored]
                stock.uc.mem_write(COMPLETION_TABLE + 16, words(value))
                stock.events.clear()
                self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
                self.assertEqual(stock.events, ["initialize", "host-end", "release"])
                self.assertEqual(stock.word(COUNT), 17)
                self.assertFalse(stock.owned)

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
                self.assertEqual(stock.word(0x1152C), TIMER_HEAD)
                self.assertEqual(stock.events.count("initialize"), int(fault == "shutdown_pending"))

    def test_timer_inflight_or_foreign_inactive_rejects_before_first_pause(self) -> None:
        for head in (0, CALLBACK_STACK, TIMER_BEGIN - 4, TIMER_END, TIMER_BEGIN + 1):
            for quiet in (False, True):
                with self.subTest(head=hex(head), quiet=quiet):
                    stock = self.fixture()
                    stock.uc.mem_write(0x1152C, words(head))
                    before = bytes(stock.uc.mem_read(0x1150C, 44))
                    result = stock.invoke("ax_usb_msc_quiet_begin") if quiet else stock.start()
                    self.assertEqual(result, -11)
                    self.assertEqual(bytes(stock.uc.mem_read(0x1150C, 44)), before)
                    self.assertEqual(stock.timer_events, [])
                    self.assertNotIn("shutdown", stock.events)
                    self.assertNotIn("initialize", stock.events)
                    self.assertEqual(stock.word(0x1ABCC), 0x44AC)
                    self.assertEqual(stock.word(COUNT), 17)
                    self.assertFalse(stock.owned)
                    self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)

    def test_timer_wheel_binding_is_verified_before_any_pause(self) -> None:
        for address, value in (
            (0x1BD44, TIMER_BEGIN + 4),
            (0x1BD20, TIMER_END + 4),
            (0x1BD48, TIMER_BEGIN - 4),
            (0x1BD48, TIMER_END),
            (0x1BD48, TIMER_BEGIN + 1),
        ):
            for quiet in (False, True):
                with self.subTest(address=hex(address), value=hex(value), quiet=quiet):
                    stock = self.fixture()
                    stock.uc.mem_write(address, words(value))
                    result = stock.invoke("ax_usb_msc_quiet_begin") if quiet else stock.start()
                    self.assertEqual(result, -3)
                    self.assertEqual(stock.word(0x1152C), TIMER_HEAD)
                    self.assertEqual(stock.timer_events, [])
                    self.assertFalse(stock.owned)
                    self.assertEqual(stock.word(0x1ABCC), 0x44AC)
                    self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)

    def test_timer_inflight_stop_keeps_published_module_and_dma(self) -> None:
        stock = self.fixture()
        stock.uc.mem_write(0x1ABD0, b"\0")
        stock.uc.mem_write(0x11488, words(0))
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.word(0x1152C), TIMER_HEAD)
        published = stock.word(0x1ABCC)
        stock.uc.mem_write(0x1152C, words(CALLBACK_STACK))
        stock.events.clear()
        stock.timer_events.clear()
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
        self.assertEqual(stock.word(0x1152C), CALLBACK_STACK)
        self.assertEqual(stock.word(0x1ABCC), published)
        self.assertEqual(stock.word(COUNT), 19)
        self.assertEqual(stock.events, [])
        self.assertEqual(stock.timer_events, [])
        # Synthetic callback return: the original dispatcher rearms the timer.
        stock.uc.mem_write(0x1152C, words(TIMER_HEAD))
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.word(COUNT), 17)

    def test_timer_inflight_configuration_cannot_start_backend_io(self) -> None:
        stock = self.fixture()
        stock.uc.mem_write(0x1ABD0, b"\0")
        stock.uc.mem_write(0x11488, words(0))
        self.assertEqual(stock.start(), 0)
        stock.uc.mem_write(0x1152C, words(CALLBACK_STACK))
        stock.events.clear()
        stock.timer_events.clear()
        self.assertEqual(stock.invoke("task_init", 0), -1)
        self.assertEqual(stock.command(0x2A), -1)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), -11)
        self.assertEqual(stock.word(0x1152C), CALLBACK_STACK)
        self.assertEqual(stock.word(COUNT), 19)
        self.assertNotIn("write", stock.events)
        self.assertNotIn("release", stock.events)
        self.assertEqual(stock.timer_events, [])
        stock.uc.mem_write(0x1152C, words(TIMER_HEAD))
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)

    def test_timer_inflight_quiet_release_keeps_lease_until_callback_returns(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_begin"), 0)
        stock.uc.mem_write(0x1152C, words(CALLBACK_STACK))
        stock.events.clear()
        stock.timer_events.clear()
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), -11)
        self.assertEqual(stock.word(0x1152C), CALLBACK_STACK)
        self.assertEqual(stock.timer_events, [])
        self.assertEqual(stock.events, [])
        stock.uc.mem_write(0x1152C, words(TIMER_HEAD))
        self.assertEqual(stock.invoke("ax_usb_msc_quiet_end"), 0)
        self.assertEqual(stock.timer_events, ["pause", "resume"])

    def test_timer_inflight_resume_does_not_clear_our_pause_obligation(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.start(), 0)
        stock.uc.mem_write(0x1152C, words(CALLBACK_STACK))
        stock.timer_events.clear()
        self.assertEqual(stock.invoke("resume_monitor"), -11)
        self.assertEqual(stock.invoke("resume_monitor"), -11)
        self.assertEqual(stock.word(0x1152C), CALLBACK_STACK)
        self.assertEqual(stock.timer_events, [])
        stock.uc.mem_write(0x1152C, words(0))
        self.assertEqual(stock.invoke("resume_monitor"), 0)
        self.assertEqual(stock.timer_events, ["resume"])
        self.assertEqual(stock.word(0x1152C), TIMER_HEAD)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)

    def test_new_start_cannot_overwrite_an_unfinished_timer_restore(self) -> None:
        stock = self.fixture()
        stock.queue_failure = True
        stock.resume_status = 13
        self.assertEqual(stock.start(), -11)
        self.assertEqual(stock.word(0x1152C), 0)
        self.assertFalse(stock.owned)
        self.assertEqual(stock.timer_events, ["pause", "resume"])
        stock.events.clear()
        stock.timer_events.clear()
        for _ in range(2):
            self.assertEqual(stock.start(), -11)
            self.assertEqual(stock.word(0x1152C), 0)
            self.assertEqual(stock.events, [])
            self.assertFalse(stock.owned)
        self.assertEqual(stock.timer_events, ["resume", "resume"])
        stock.queue_failure = False
        stock.resume_status = 0
        self.assertEqual(stock.start(), 0)
        self.assertEqual(stock.timer_events, ["resume", "resume", "resume", "pause"])
        self.assertEqual(stock.word(COUNT), 19)
        self.assertEqual(stock.invoke("ax_usb_msc_stop", 1), 0)
        self.assertEqual(stock.word(0x1152C), TIMER_HEAD)
        self.assertEqual(stock.word(0x1ABCC), 0x44AC)
        self.assertEqual(stock.word(COUNT), 17)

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
                        self.assertEqual(stock.word(0x1152C), TIMER_HEAD)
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
                self.assertEqual(stock.word(0x1152C), TIMER_HEAD)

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
        self.assertEqual(stock.word(0x1152C), TIMER_HEAD)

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
                self.assertEqual(stock.word(0x1152C), TIMER_HEAD)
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
        self.assertEqual(stock.word(0x1150C + 32), TIMER_HEAD)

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


def check(output: Path, compiler: str, revision: int = 19148, monitor_only: bool = False) -> None:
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
    command.append(f"-DASPEX_STOCK_REVISION={revision}")
    if revision == 17818:
        command.extend(
            [
                "-DASPEX_STOCK_MODEL_NATIVE=1",
                "-DASPEX_STOCK_MODEL_ROLE=3",
                "-DAX_UNINSTALL_ARCHIVE_ONLY=1",
            ]
        )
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
    (output / "symbols.txt").write_text(listing)
    DmaContract.symbols = {
        fields[2]: int(fields[0], 16)
        for line in listing.splitlines()
        if len(fields := line.split()) == 3
    }
    DmaContract.image = binary.read_bytes()
    DmaContract.revision = revision
    suite = (
        unittest.TestSuite([DmaContract("test_monitor_revision_binding_and_shape")])
        if monitor_only
        else unittest.defaultTestLoader.loadTestsFromTestCase(DmaContract)
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    report = {
        "schema": "aspex.usb-dma.contract.v1",
        "scope": __doc__,
        "revision": revision,
        "monitor_only": monitor_only,
        "original_os_acceptance": False,
        "device_acceptance": False,
        "original_completion_callbacks_synthetic": True,
        "original_controller_retirement_synthetic": True,
        "assembly_completion_entry_executed": True,
        "maintenance_unload_entry_executed": False,
        "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
        "binary_sha256": hashlib.sha256(DmaContract.image).hexdigest(),
        "symbols_sha256": hashlib.sha256(listing.encode()).hexdigest(),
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
    parser.add_argument("--revision", type=int, choices=(17818, 19148), default=19148)
    parser.add_argument("--monitor-only", action="store_true")
    args = parser.parse_args()
    if args.revision == 17818 and not args.monitor_only:
        parser.error("Rev17818 currently has only the isolated monitor contract here")
    compiler = args.cc or str(ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc")
    check(args.out.resolve(), compiler, args.revision, args.monitor_only)


if __name__ == "__main__":
    main()
