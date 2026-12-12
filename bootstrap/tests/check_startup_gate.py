#!/usr/bin/env python3
"""Run the production startup/intent code and exact Thumb veneer on ARM926.

Original file, surface and final Runtime-call services are bounded fixtures.
This does not certify an independent cold boot, stock SAVE or physical media.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import unittest
import zlib
from pathlib import Path
from typing import ClassVar

from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bootstrap.tests.check_runtime_gate import HEAP, RETURN, SCRATCH, STACK, SUPPORTED, Stock, words
from catalog.tests.check_alias_sync import REGS, SAVED, ArmMachine
from catalog.tools.build_hooks import catalog_build_hooks

SOURCE = RETURN + 32
QUEUE = HEAP + 0x300000
MANAGER = QUEUE + 256
SURFACE = MANAGER + 4096
APP_ID = 0x41584447
VERSION = 0x30000


def helper(*, app_id: int = APP_ID, tail: int = 1024) -> bytes:
    """Identity fixture; real AXF execution validation is the Runtime's gate."""
    data = bytearray(128 + tail)
    data[:8] = b"AXF5APP\0"
    for offset, value in {
        8: 0x800002,
        12: 0x50926,
        16: 0x10007,
        20: 0x36435841,
        24: 0x10007,
        28: app_id,
        32: VERSION,
        40: tail,
        124: 1,
    }.items():
        struct.pack_into("<I", data, offset, value)
    data[128:] = bytes(index & 255 for index in range(tail))
    return bytes(data)


def record(*, sequence: int = 1, phase: int = 1, bank: int = 0, blob: bytes | None = None) -> bytes:
    image = helper() if blob is None else blob
    prefix = words(
        0x31494D41, 1, 160, sequence, phase, 1, 19148, len(image), VERSION, bank, SUPPORTED, 0
    )
    prefix += bytes(range(1, 17)) + hashlib.sha256(image).digest() + bytes(32 + 28)
    assert len(prefix) == 156
    return prefix + words(zlib.crc32(prefix))


class StartupStock(Stock):
    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        super().__init__(image, symbols)
        self.uc.mem_map(0x10000, 0x10000)
        self.uc.mem_map(0xF3000, 0x3000)
        self.uc.mem_map(0x13A000, 0x2000)
        self.uc.mem_map(0x1A7000, 0x2000)
        self.uc.mem_write(0x91A4, words(MANAGER, SURFACE, QUEUE, SURFACE + 256))
        self.uc.mem_write(MANAGER + 32, words(0x109F19))
        self.uc.mem_write(0x13B216, bytes.fromhex("684a"))
        self.uc.mem_write(0x13B3B8, words(0x91B0))
        self.usb_ready()
        self.source = helper()
        self.source_limit: int | None = None
        self.source_requests: list[tuple[int, int]] = []
        self.messages: list[tuple[str, int]] = []
        self.queue_calls: list[tuple[int, int]] = []
        self.contexts: list[bytes] = []
        self.helper_result = 0
        self.continued = False
        self.run_scheduler_loop = False
        self.full_startup = False
        self.startup_mode = 0
        self.key_result = 46
        self.timer_error = 0
        self.continuation_address = 0
        self.events: list[str] = []
        self.scheduler_entries = 0
        self.scheduler_calls: list[int] = []
        self.scheduler_delays: list[tuple[int, int]] = []
        self.allow_unclaimed_owner = False
        self.stop_in_runtime = False
        self.cancel_in_source = False
        self.gate_stack_alignments: list[int] = []
        self.persistent_sync_failure = False
        self.corrupt_on_sync: tuple[int, str, int] | None = None
        self.boundaries = {
            symbols[name]
            for name in (
                "ax_catalog_message",
                "ax_boot_call",
                "ax_boot_read_u31",
                "ax_stock_allocate",
                "ax_stock_release",
                "ax_stock_storage_sync",
                "ax_stock_publish_code",
            )
        }

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        if address == 0x13B216:
            self.scheduler_entries += 1
            return
        if (
            0x13B20C <= address < 0x13B216
            or (self.run_scheduler_loop and 0x13B218 <= address < 0x13B230)
            or (self.full_startup and 0x13B218 <= address < 0x13B268)
        ):
            return
        if address in (
            self.symbols["ax_boot_startup_prepare"],
            self.symbols["ax_boot_startup_enter"],
        ):
            self.gate_stack_alignments.append(uc.reg_read(UC_ARM_REG_SP) & 7)
            return
        if 0x600000 <= address < 0x700000 and address not in self.boundaries:
            return
        a, b, c, d = [uc.reg_read(reg) for reg in REGS]
        if address == SOURCE:
            assert a == 0x12345678 and d <= 512
            self.source_requests.append((b, d))
            count = d if self.source_limit is None else min(d, self.source_limit)
            data = self.source[b : b + count]
            uc.mem_write(c, data)
            result = len(data)
            if self.cancel_in_source and b:
                # A later durable cancellation cannot be overwritten by an
                # older synchronous source transaction's final publication.
                self.files["AXMI1.dat"] = bytearray(record(sequence=50, phase=2))
        elif address == self.symbols["ax_catalog_message"]:
            message = bytearray()
            for index in range(128):
                unit = bytes(uc.mem_read(a + index, 1))
                if unit == b"\0":
                    break
                message.extend(unit)
            self.messages.append((message.decode("ascii"), b))
            result = 0
        elif address == self.symbols["ax_stock_storage_sync"]:
            self.syncs += 1
            if self.corrupt_on_sync is not None and self.syncs == self.corrupt_on_sync[0]:
                _, name, offset = self.corrupt_on_sync
                self.files[name][offset] ^= 1
            result = -1 if self.persistent_sync_failure or self.syncs == self.fail_sync_on else 0
        elif address == 0x1A79AE:
            assert not self.handles and (not self.live or self.allow_unclaimed_owner)
            self.queue_calls.append((a, b))
            self.events.append("dispatch")
            result = 1
        elif address == 0x1A85AC:
            self.events.append("scheduler")
            self.scheduler_calls.append(a)
            result = 0
        elif address == 0x1A8606:
            self.events.append("delay")
            self.scheduler_delays.append((a, b))
            uc.mem_write(a + 80, words(0))
            # The original back edge must reload the scheduler global after
            # a call clobbers R2; a jump into the old patch literal cannot.
            uc.reg_write(REGS[2], 0xA5A5A5A5)
            result = 0
        elif address == 0xF3F1A:
            self.events.append("mode")
            result = self.startup_mode
        elif address == 0x27788:
            self.events.append("timer")
            assert (a, b, c, d) == (0x1150C, 0x13B3E0, 0x13AD49, 0)
            assert bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 12)) == words(13, 100, 1)
            if not self.timer_error:
                self.usb_ready()
            result = self.timer_error
        elif address == 0xF5EDA:
            result = 0
        elif address == 0x13A7BE:
            assert a == 0
            self.events.append("key")
            result = self.key_result
        elif address in (0x13B218, 0x13B230, 0x13B268, 0x13B26E):
            self.continued = True
            self.continuation_address = address
            uc.emu_stop()
            return
        elif address == self.symbols["ax_boot_call"] and self.word(c) == 7:
            api = struct.unpack(
                "<" + "I" * (self.bootstrap_bytes // 4), uc.mem_read(b, self.bootstrap_bytes)
            )
            assert api[:4] == (0x31544241, self.bootstrap_abi, self.bootstrap_bytes, 19148)
            assert api[5] == 28 and api[7] == 0
            # The optional v1.6 Bootstrap still withholds the exit-only Home
            # capability and provider from the cold maintenance entry. Select
            # the exact compiled ABI, not a permissive version/size range.
            assert api[10] == 0
            if self.home_input:
                assert api[11] == 0
            request = struct.unpack("<8I", uc.mem_read(c, 32))
            assert request[:6] == (7, 1, 0, APP_ID, 0, 0) and request[7] == 0
            context = bytes(uc.mem_read(request[6], 96))
            values = struct.unpack("<24I", context)
            assert values[:5] == (0x314D4341, 96, 1, 1, 1)
            assert values[22:] == (3, 0)
            assert not self.handles, "all intent/helper files must close before invocation"
            newest = self.newest()
            assert newest[3] == values[6] and newest[4] == 3
            self.contexts.append(context)
            self.events.append("helper")
            if self.stop_in_runtime:
                self.stopped = True
                uc.emu_stop()
                return
            result = self.helper_result
        else:
            super().hook(uc, address, size, user)
            return
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def arm(self, blob: bytes | None = None) -> int:
        self.source = helper() if blob is None else blob
        source = words(len(self.source), VERSION) + bytes(range(1, 17))
        source += hashlib.sha256(self.source).digest() + words(0x12345678, SOURCE | 1)
        self.uc.mem_write(SCRATCH + 256, source)
        return self.invoke("ax_boot_maintenance_arm", SCRATCH + 256)

    def newest(self) -> tuple[int, ...]:
        records = []
        for name in ("AXMI0.dat", "AXMI1.dat"):
            item = self.files.get(name, bytearray())
            if (
                len(item) == 160
                and zlib.crc32(item[:156]) == struct.unpack_from("<I", item, 156)[0]
            ):
                records.append(struct.unpack("<40I", item))
        return max(records, key=lambda row: row[3])

    def usb_ready(self) -> None:
        self.uc.mem_write(0x1C3AC, words(1, 0x189FC, 0, 0))
        self.uc.mem_write(0x1ABCC, words(0x44AC, 0))
        self.uc.mem_write(0x1150C, words(0x4154494D, 0, 13, 100, 0x13AD49, 0, 0, 0, 0x1C000))

    def invoke_owned(self, name: str, *args: int) -> int:
        """Only prepare may transfer one bounded allocation between A and B."""
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        saved = [0x12340000 + index for index in range(len(SAVED))]
        for register, value in zip(SAVED, saved, strict=True):
            self.uc.reg_write(register, value)
        for register, value in zip(REGS, args, strict=False):
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.stopped = False
        self.uc.emu_start(self.symbols[name] | 1, 0, count=20000000)
        assert self.stopped and not self.handles
        assert self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert [self.uc.reg_read(register) for register in SAVED] == saved
        value = self.uc.reg_read(UC_ARM_REG_R0)
        if name == "ax_boot_startup_prepare" and value:
            assert self.live == {value: 196}
        elif not self.allow_unclaimed_owner:
            assert not self.live
        return value

    def prepare(self, reason: int = 1, manager: int = MANAGER, saved_r4: int = 0x1A000) -> int:
        self.uc.mem_write(SCRATCH + 768, words(STACK, saved_r4, manager, QUEUE, 0x109F19, reason))
        owner = self.invoke_owned("ax_boot_startup_prepare", SCRATCH + 768)
        if owner:
            self.uc.mem_write(STACK + 12, words(owner))
        return owner

    def enter(self, reason: int = 1, manager: int = MANAGER) -> None:
        owner = self.prepare(reason, manager)
        if owner:
            self.invoke_owned("ax_boot_startup_enter", owner | 0x80000000, STACK)


class StartupGate(unittest.TestCase):
    image: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def setUp(self) -> None:
        self.stock = StartupStock(self.image, self.symbols)

    def test_no_intent_is_read_only_and_dispatches_stock_once(self) -> None:
        self.stock.enter()
        self.assertEqual(self.stock.queue_calls, [(QUEUE, 0x109F19)])
        self.assertFalse(self.stock.writes or self.stock.contexts or self.stock.messages)

    def test_sha256_streaming_padding_and_length_boundaries(self) -> None:
        stock = self.stock
        for length in (0, 3, 55, 56, 63, 64, 65, 127, 128, 1024):
            with self.subTest(length=length):
                data = bytes(index & 255 for index in range(length))
                state, source, output = SCRATCH + 512, SCRATCH + 1024, SCRATCH + 256
                stock.invoke("ax_sha256_begin", state)
                for at in range(0, length, 13):
                    chunk = data[at : at + 13]
                    stock.uc.mem_write(source, chunk)
                    stock.invoke("ax_sha256_update", state, source, len(chunk))
                stock.invoke("ax_sha256_end", state, output)
                self.assertEqual(
                    bytes(stock.uc.mem_read(output, 32)), hashlib.sha256(data).digest()
                )

    def test_arm_is_bounded_preserves_prior_bank_and_does_not_launch(self) -> None:
        stock = self.stock
        self.assertEqual(stock.arm(), 0)
        self.assertEqual(stock.newest()[3:5], (2, 1))
        first = bytes(stock.files["AXMH0.axf"])
        self.assertFalse(stock.contexts or stock.queue_calls)
        self.assertTrue(all(count <= 512 for _, count in stock.source_requests))
        self.assertEqual(stock.arm(helper(tail=2048)), 0)
        self.assertEqual(stock.newest()[3:5], (4, 1))
        self.assertEqual(stock.newest()[9], 1)
        self.assertEqual(stock.files["AXMH0.axf"], first)

    def test_foreign_or_legacy_helper_does_not_publish(self) -> None:
        self.assertEqual(self.stock.arm(helper(app_id=0x4158554E)), -2)
        self.assertFalse(self.stock.writes)
        self.stock.files["AXMH0.axf"] = bytearray(b"unrelated original file")
        before = self.stock.snapshot()
        self.assertEqual(self.stock.arm(), -11)
        self.assertEqual(self.stock.snapshot(), before)

    def test_partial_helper_copy_never_arms_and_preparing_can_retry(self) -> None:
        stock = self.stock
        stock.write_limits["AXMH0.axf"] = 17
        self.assertEqual(stock.arm(), -5)
        self.assertEqual(stock.newest()[4], 6)
        stock.enter()
        self.assertFalse(stock.contexts)
        stock.write_limits.clear()
        self.assertEqual(stock.arm(), 0)
        self.assertEqual(stock.newest()[4], 1)

    def test_helper_and_journal_close_sync_readback_failures_refuse_launch(self) -> None:
        for fault in ("source", "helper_close", "record_short", "record_close", "sync", "hash"):
            with self.subTest(fault=fault):
                stock = StartupStock(self.image, self.symbols)
                if fault == "source":
                    stock.source_limit = 1
                elif fault == "helper_close":
                    stock.close_failures.add("AXMH0.axf")
                elif fault == "record_short":
                    stock.write_limits["AXMI0.dat"] = 17
                elif fault == "record_close":
                    stock.close_failures.add("AXMI0.dat")
                elif fault == "sync":
                    stock.fail_sync_on = 2
                else:
                    stock.read_limits_after_write[("AXMH0.axf", 512)] = 1
                self.assertNotEqual(stock.arm(), 0)
                stock.close_failures.clear()
                stock.enter()
                self.assertFalse(stock.contexts)

    def test_newer_cancel_from_source_cannot_be_rearmed_by_stale_copy(self) -> None:
        self.stock.cancel_in_source = True
        self.assertEqual(self.stock.arm(), -11)
        self.assertEqual(self.stock.newest()[3:5], (50, 2))

    def test_valid_intent_consumes_before_runtime_and_runs_once(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
        self.assertEqual(stock.arm(), 0)
        stock.enter(reason=4)
        self.assertEqual(len(stock.contexts), 1)
        context = struct.unpack("<24I", stock.contexts[0])
        self.assertEqual(context[5:10], (4, 3, 0, len(helper()), VERSION))
        self.assertEqual(stock.contexts[0][56:88], hashlib.sha256(helper()).digest())
        self.assertEqual(stock.newest()[4], 4)
        stock.enter()
        self.assertEqual(len(stock.contexts), 1)
        self.assertEqual(len(stock.queue_calls), 2)

    def test_missing_corrupt_helper_and_damaged_intent_never_execute(self) -> None:
        for fault in ("missing", "hash", "record", "same_sequence", "foreign_mode"):
            with self.subTest(fault=fault):
                stock = StartupStock(self.image, self.symbols)
                stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
                self.assertEqual(stock.arm(), 0)
                if fault == "missing":
                    del stock.files["AXMH0.axf"]
                elif fault == "hash":
                    stock.files["AXMH0.axf"][-1] ^= 1
                elif fault == "record":
                    stock.files["AXMI0.dat"][-1] ^= 1
                elif fault == "same_sequence":
                    stock.files["AXMI0.dat"] = bytearray(record(sequence=2, phase=2))
                else:
                    item = stock.files["AXMI1.dat"]
                    struct.pack_into("<I", item, 20, 2)
                    struct.pack_into("<I", item, 156, zlib.crc32(item[:156]))
                stock.enter()
                self.assertFalse(stock.contexts)
                self.assertTrue(stock.messages)
                self.assertEqual(len(stock.queue_calls), 1)

    def test_entered_after_interruption_does_not_retry_automatically(self) -> None:
        self.stock.files["AXMI0.dat"] = bytearray(record(phase=3))
        self.stock.files["AXMH0.axf"] = bytearray(helper())
        self.stock.enter()
        self.assertFalse(self.stock.contexts or self.stock.writes)
        self.assertTrue(self.stock.messages)

    def test_cancel_and_runtime_failure_are_distinct_from_bootstrap_version_error(self) -> None:
        for version, result, phase in ((SUPPORTED, -8, 2), (SUPPORTED, -99, 5), (0x20205, 0, 5)):
            with self.subTest(version=version, result=result):
                stock = StartupStock(self.image, self.symbols)
                stock.install(version, bank=0, slot=0, sequence=1)
                stock.helper_result = result
                self.assertEqual(stock.arm(), 0)
                stock.enter()
                self.assertEqual(stock.newest()[4], phase)
        self.assertEqual(self.stock.arm(), 0)
        self.assertEqual(self.stock.invoke("ax_boot_maintenance_cancel"), 0)
        self.stock.enter()
        self.assertFalse(self.stock.contexts)

    def test_ordinary_dispatch_cannot_obtain_startup_capability(self) -> None:
        stock = self.stock
        stock.uc.mem_write(SCRATCH + 32, words(7, 1, 0, APP_ID, 0, 0, 0, 0))
        self.assertEqual(stock.invoke("ax_boot_dispatch", SCRATCH + 32), -1)
        self.assertFalse(stock.allocations or stock.contexts or stock.writes)

    def test_sequence_exhaustion_and_invalid_nonce_do_not_change_files(self) -> None:
        stock = self.stock
        stock.files["AXMI0.dat"] = bytearray(record(sequence=0xFFFFFFFF))
        stock.files["AXMH0.axf"] = bytearray(helper())
        before = stock.snapshot()
        self.assertEqual(stock.arm(), -11)
        self.assertEqual(stock.invoke("ax_boot_maintenance_cancel"), -11)
        stock.enter()
        self.assertFalse(stock.contexts or stock.writes)
        self.assertEqual(stock.snapshot(), before)
        stock.uc.mem_write(SCRATCH + 256 + 8, bytes(16))
        self.assertEqual(stock.invoke("ax_boot_maintenance_arm", SCRATCH + 256), -1)
        self.assertEqual(stock.snapshot(), before)

    def test_readable_cache_with_failed_barrier_never_grants_copy_cancel_or_execution(self) -> None:
        for phase in (1, 2, 3, 6):
            with self.subTest(cached_phase=phase):
                stock = StartupStock(self.image, self.symbols)
                stock.files["AXMI0.dat"] = bytearray(record(phase=phase))
                stock.files["AXMH0.axf"] = bytearray(helper())
                stock.persistent_sync_failure = True
                before = stock.snapshot()
                self.assertEqual(stock.arm(), -5)
                self.assertEqual(stock.invoke("ax_boot_maintenance_cancel"), -5)
                stock.enter()
                self.assertFalse(stock.contexts or stock.writes)
                self.assertEqual(stock.snapshot(), before)

    def test_reopened_read_after_barrier_checks_records_and_helper_bytes(self) -> None:
        for at, name, offset in ((1, "AXMI0.dat", 156), (2, "AXMH0.axf", 200)):
            with self.subTest(name=name):
                stock = StartupStock(self.image, self.symbols)
                stock.corrupt_on_sync = (at, name, offset)
                self.assertNotEqual(stock.arm(), 0)
                self.assertFalse(stock.contexts)
                if name == "AXMI0.dat":
                    self.assertNotIn("AXMH0.axf", stock.writes)

    def test_failed_final_arm_sync_cannot_be_accepted_from_cache_on_retry(self) -> None:
        stock = self.stock
        stock.fail_sync_on = 4
        self.assertEqual(stock.arm(), -5)
        self.assertEqual(stock.newest()[4], 1)  # Readable, but the write barrier failed.
        before = stock.snapshot()
        stock.persistent_sync_failure = True
        self.assertEqual(stock.arm(), -5)
        self.assertEqual(stock.invoke("ax_boot_maintenance_cancel"), -5)
        stock.enter()
        self.assertFalse(stock.contexts)
        self.assertEqual(stock.snapshot(), before)

    def test_foreign_startup_frame_cannot_trigger_maintenance(self) -> None:
        stock = self.stock
        self.assertEqual(stock.arm(), 0)
        before = stock.snapshot()
        stock.enter(manager=MANAGER + 4)
        self.assertFalse(stock.contexts or stock.messages)
        self.assertEqual(stock.snapshot(), before)
        self.assertEqual(stock.queue_calls, [(QUEUE, 0x109F19)])

    def test_fixed_bank_reader_checks_bounds_and_closes_every_handle(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
        self.assertEqual(stock.arm(), 0)
        stock.enter()
        stock.uc.mem_write(SCRATCH + 512, stock.contexts[0])
        self.assertEqual(
            stock.invoke("ax_boot_maintenance_read", SCRATCH + 512, 100, SCRATCH, 12), 12
        )
        self.assertEqual(bytes(stock.uc.mem_read(SCRATCH, 12)), helper()[100:112])
        self.assertEqual(
            stock.invoke("ax_boot_maintenance_read", SCRATCH + 512, len(helper()), SCRATCH, 1), -1
        )

    def test_exact_thumb_veneer_preserves_stack_saved_registers_and_scheduler_continuation(
        self,
    ) -> None:
        patch = next(
            row for row in catalog_build_hooks(self.symbols) if row["virtual_address"] == 0x13B20C
        )
        for stack in (STACK, STACK - 4):
            with self.subTest(incoming_alignment=stack & 7):
                stock = StartupStock(self.image, self.symbols)
                stock.uc.mem_write(0x13B20C, bytes.fromhex(str(patch["after_hex"])))
                stock.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
                expected = [0x12340000 + index for index in range(len(SAVED))]
                expected[1] = MANAGER  # Saved starts at r4; original startup holds manager in r5.
                for register, value in zip(SAVED, expected, strict=True):
                    stock.uc.reg_write(register, value)
                stock.uc.reg_write(REGS[1], 0xBAD00001)
                stock.uc.reg_write(UC_ARM_REG_SP, stack)
                stock.uc.reg_write(UC_ARM_REG_LR, RETURN)
                stock.uc.mem_write(stack + 12, words(1))
                stock.uc.emu_start(0x13B20D, 0, count=1000000)
                self.assertTrue(stock.continued)
                self.assertEqual(stock.uc.reg_read(UC_ARM_REG_SP), stack)
                self.assertEqual([stock.uc.reg_read(register) for register in SAVED], expected)
                self.assertEqual(stock.uc.reg_read(REGS[2]), 0x91B0)
                self.assertEqual(stock.queue_calls, [(QUEUE, 0x109F19)])
                self.assertEqual(stock.gate_stack_alignments, [0])
                self.assertFalse(stock.handles or stock.live)

    def test_original_negative_scheduler_deadline_reenters_unpatched_load(self) -> None:
        patch = next(
            row for row in catalog_build_hooks(self.symbols) if row["virtual_address"] == 0x13B20C
        )
        for stack in (STACK, STACK - 4):
            with self.subTest(incoming_alignment=stack & 7):
                stock = StartupStock(self.image, self.symbols)
                stock.run_scheduler_loop = True
                # Execute the exact original LDR/BL/deadline-test/NEG/BL/back
                # edge at 0x13B216..0x13B22E; only scheduler services are mocks.
                stock.uc.mem_write(
                    0x13B216,
                    bytes.fromhex("684a10686df0c7f9664a1068016d002903da49426df0ecf9f2e7"),
                )
                stock.uc.mem_write(0x13B20C, bytes.fromhex(str(patch["after_hex"])))
                scheduler = SURFACE + 256
                stock.uc.mem_write(scheduler + 80, words(0xFFFFFFF9))
                stock.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
                stock.uc.reg_write(SAVED[1], MANAGER)
                stock.uc.reg_write(UC_ARM_REG_SP, stack)
                stock.uc.reg_write(UC_ARM_REG_LR, RETURN)
                stock.uc.mem_write(stack + 12, words(1))
                stock.uc.emu_start(0x13B20D, 0, count=1000000)
                self.assertTrue(stock.continued)
                self.assertEqual(stock.scheduler_entries, 2)
                self.assertEqual(stock.scheduler_calls, [scheduler, scheduler])
                self.assertEqual(stock.scheduler_delays, [(scheduler, 7)])
                self.assertEqual(stock.queue_calls, [(QUEUE, 0x109F19)])
                self.assertEqual(stock.uc.reg_read(UC_ARM_REG_SP), stack)
                self.assertFalse(stock.handles or stock.live or stock.contexts)

    def test_prepare_defers_dispatch_until_usb_ready_and_restores_frame(self) -> None:
        stock = self.stock
        stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
        self.assertEqual(stock.arm(), 0)
        stock.uc.mem_write(0x1150C, bytes(40))
        owner = stock.prepare(reason=4)
        self.assertTrue(owner)
        self.assertEqual(stock.newest()[4], 1)
        self.assertFalse(stock.queue_calls or stock.contexts)
        stock.usb_ready()
        stock.uc.mem_write(SURFACE + 256 + 80, words(0xFFFFFFF9))
        restored = stock.invoke_owned("ax_boot_startup_enter", owner | 0x80000000, STACK)
        self.assertEqual(restored, 0x1A000)
        self.assertEqual(stock.word(STACK + 12), 4)
        self.assertEqual(stock.events, ["helper", "dispatch", "scheduler", "delay", "scheduler"])
        self.assertEqual(stock.scheduler_delays, [(SURFACE + 256, 7)])
        self.assertFalse(stock.live or stock.handles)

    def test_stage_gap_revalidates_cancel_helper_and_durable_record(self) -> None:
        for fault in ("cancel", "helper", "barrier"):
            with self.subTest(fault=fault):
                stock = StartupStock(self.image, self.symbols)
                stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
                self.assertEqual(stock.arm(), 0)
                owner = stock.prepare()
                if fault == "cancel":
                    stock.files["AXMI0.dat"] = bytearray(record(sequence=50, phase=2))
                elif fault == "helper":
                    stock.files["AXMH0.axf"][-1] ^= 1
                else:
                    stock.persistent_sync_failure = True
                before = stock.snapshot()
                self.assertEqual(
                    stock.invoke_owned("ax_boot_startup_enter", owner | 0x80000000, STACK),
                    0x1A000,
                )
                self.assertEqual(stock.snapshot(), before)
                self.assertFalse(stock.contexts or stock.live or stock.handles)
                self.assertEqual(stock.events, ["dispatch", "scheduler"])

    def test_missing_usb_prerequisites_never_consume_or_bypass_monitor_guard(self) -> None:
        for address, value in (
            (0x1150C, 0),
            (0x11514, 0),
            (0x11518, 99),
            (0x1151C, 0x13AD4B),
            (0x1152C, 0),
            (0x1C3AC, 0),
            (0x1C3B0, 0),
            (0x1ABCC, 0x11460),
            (0x1ABC0, 0x100),
        ):
            with self.subTest(address=hex(address)):
                stock = StartupStock(self.image, self.symbols)
                self.assertEqual(stock.arm(), 0)
                owner = stock.prepare()
                stock.uc.mem_write(address, words(value))
                before = stock.snapshot()
                stock.invoke_owned("ax_boot_startup_enter", owner | 0x80000000, STACK)
                self.assertEqual(stock.snapshot(), before)
                self.assertEqual(stock.newest()[4], 1)
                self.assertFalse(stock.contexts or stock.live or stock.handles)

    def test_prepare_oom_and_runtime_oom_have_distinct_consumption_boundaries(self) -> None:
        for stage in ("prepare", "runtime"):
            with self.subTest(stage=stage):
                stock = StartupStock(self.image, self.symbols)
                stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
                self.assertEqual(stock.arm(), 0)
                if stage == "prepare":
                    stock.fail_allocations = True
                    stock.enter()
                    self.assertEqual(stock.newest()[4], 1)
                else:
                    owner = stock.prepare()
                    stock.fail_allocations = True
                    stock.invoke_owned("ax_boot_startup_enter", owner | 0x80000000, STACK)
                    self.assertEqual(stock.newest()[4], 5)
                self.assertFalse(stock.contexts or stock.live or stock.handles)
                self.assertEqual(stock.queue_calls, [(QUEUE, 0x109F19)])

    def test_corrupt_owned_context_is_freed_without_leaking_tag_to_stock(self) -> None:
        stock = self.stock
        self.assertEqual(stock.arm(), 0)
        owner = stock.prepare()
        stock.uc.mem_write(owner + 12, words(0xBAD00000))
        self.assertEqual(stock.invoke_owned("ax_boot_startup_enter", owner | 0x80000000, STACK), 0)
        self.assertEqual(stock.word(STACK + 12), 0)
        self.assertFalse(stock.contexts or stock.live or stock.handles)
        self.assertEqual(stock.newest()[4], 1)

    def test_mismatched_register_owner_is_not_dereferenced_or_freed(self) -> None:
        stock = self.stock
        self.assertEqual(stock.arm(), 0)
        owner = stock.prepare()
        stock.allow_unclaimed_owner = True
        self.assertEqual(stock.invoke_owned("ax_boot_startup_enter", 0xFFFFFFFC, STACK), 0)
        self.assertEqual(stock.live, {owner: 196})
        self.assertEqual(stock.word(STACK + 12), 0)
        self.assertFalse(stock.contexts or stock.handles)
        self.assertEqual(stock.newest()[4], 1)

    def test_two_real_veneers_preserve_no_intent_order_and_hold_pending_events(self) -> None:
        patches = [
            row
            for row in catalog_build_hooks(self.symbols)
            if row.get("replacement_symbol")
            in ("ax_boot_startup_entry", "ax_boot_startup_ready_entry")
        ]
        for pending in (False, True):
            for stack in (STACK, STACK - 4):
                for key in (46, -1):
                    for mode, timer_error in ((0, 0), (5, 0), (0, 1)):
                        with self.subTest(
                            pending=pending,
                            alignment=stack & 7,
                            key=key,
                            mode=mode,
                            timer_error=timer_error,
                        ):
                            stock = StartupStock(self.image, self.symbols)
                            stock.full_startup = True
                            stock.key_result = key
                            stock.startup_mode, stock.timer_error = mode, timer_error
                            stock.uc.mem_write(0x1150C, bytes(40))
                            stock.uc.mem_write(
                                0x13B216,
                                bytes.fromhex(
                                    "684a10686df0c7f9664a1068016d002903da49426df0ecf9f2e7"
                                ),
                            )
                            stock.uc.mem_write(
                                0x13B230,
                                bytes.fromhex(
                                    "b8f773fe052812d001230293642001900d200090654a66a167480023"
                                    "ecf69cfa002804d065a13e20ff30baf73efe"
                                ),
                            )
                            stock.uc.mem_write(0x13B3DC, words(0x13AD49))
                            stock.uc.mem_write(0x13B3E8, words(0x1150C))
                            for patch in patches:
                                stock.uc.mem_write(
                                    int(str(patch["virtual_address"])),
                                    bytes.fromhex(str(patch["after_hex"])),
                                )
                            if pending:
                                stock.install(SUPPORTED, bank=0, slot=0, sequence=1)
                                self.assertEqual(stock.arm(), 0)
                            saved = [0x12340000 + index for index in range(len(SAVED))]
                            saved[0], saved[1] = 0x3DC60, MANAGER
                            stock.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
                            for register, value in zip(SAVED, saved, strict=True):
                                stock.uc.reg_write(register, value)
                            stock.uc.reg_write(UC_ARM_REG_SP, stack)
                            stock.uc.reg_write(UC_ARM_REG_LR, RETURN)
                            stock.uc.mem_write(stack + 12, words(4))
                            stock.uc.emu_start(0x13B20D, 0, count=20000000)
                            self.assertTrue(stock.continued)
                            self.assertEqual(
                                stock.continuation_address, 0x13B26E if key == 46 else 0x13B268
                            )
                            self.assertEqual(stock.uc.reg_read(UC_ARM_REG_SP), stack)
                            self.assertEqual([stock.uc.reg_read(r) for r in SAVED], saved)
                            self.assertEqual(stock.word(stack + 12), 4)
                            usb_events = ["mode"] + (["timer"] if mode != 5 else [])
                            run_helper = pending and mode != 5 and not timer_error
                            self.assertEqual(
                                stock.events,
                                usb_events
                                + (["helper"] if run_helper else [])
                                + ["dispatch", "scheduler", "key"]
                                if pending
                                else ["dispatch", "scheduler", *usb_events, "key"],
                            )
                            self.assertEqual(bool(stock.contexts), run_helper)
                            if pending:
                                self.assertEqual(stock.newest()[4], 4 if run_helper else 1)
                            self.assertEqual(
                                stock.gate_stack_alignments, [0, 0] if pending else [0]
                            )
                            self.assertFalse(stock.handles or stock.live)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    image = (args.build_dir / "addon.bin").read_bytes()
    symbols = {}
    for line in (args.build_dir / "symbols.txt").read_text().splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    StartupGate.image, StartupGate.symbols = image, symbols
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(StartupGate)
    )
    report = {
        "schema": "aspex.bootstrap.startup-gate.v1",
        "binary_sha256": hashlib.sha256(image).hexdigest(),
        "bootstrap_abi": 0x10006 if "ax_boot_home_capture" in symbols else 0x10005,
        "maintenance_home_provider": False,
        "tests": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "success": result.wasSuccessful(),
        "original_os_acceptance": False,
        "device_acceptance": False,
        "save_durability_verified": False,
        "hardware_cold_boot_verified": False,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
