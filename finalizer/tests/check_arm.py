#!/usr/bin/env python3
"""Execute the diagnostic fence with explicit original-service boundary fixtures.

No original firmware, NAND, model, physical USB or recovery apply is involved.
These checks establish the fence's ARM calling contract and owned surface only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import unittest
from pathlib import Path
from typing import ClassVar, Protocol, cast

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from catalog.tests.check_alias_sync import REGS, ArmMachine, create_arm_machine
from finalizer.profile import ENTRY, EXTERNAL_CALLS
from tools.json_data import int_value, load_object, object_value

STACK = 0x70FF0
ARENA = 0x3000000
ARENA_BYTES = 20480
RETURN = 0x4000000
PIXELS = 0x1168C
PIXEL_BYTES = 86 * 127
QUEUE = 0xA38C


class MemoryUnmapper(Protocol):
    def mem_unmap(self, address: int, size: int) -> None: ...


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *values)


class Fence:
    open_mode: ClassVar[bytes] = b"r\0"

    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for start, length in (
            (0xA000, 0x1000),
            (0x11000, 0x4000),
            (0x26000, 0x1000),
            (0x28000, 0x2000),
            (0x2D000, 0x1000),
            (0xE8000, 0x1000),
            (0xEF000, 0x1000),
            (0x13A000, 0x1000),
            (0x1A3000, 0x1000),
            (0x3B0000, 0x1000),
            (0x6B8000, 0x2000),
            (0x60000, 0x20000),
            (ARENA, ARENA_BYTES),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(start, length)
        # 0x91A8 deliberately remains unmapped: a G0 heap-pointer dereference
        # cannot accidentally pass this fixture, even when a pointer is aligned.
        self.uc.mem_write(ENTRY, image)
        self.uc.mem_write(PIXELS - 4, b"left")
        self.uc.mem_write(PIXELS, bytes([0xA5]) * PIXEL_BYTES)
        self.uc.mem_write(PIXELS + PIXEL_BYTES, b"edge")
        self.symbols = symbols
        self.boundaries = {address & ~1: name for name, address in EXTERNAL_CALLS.items()}
        self.calls: list[str] = []
        self.frames: list[tuple[int, ...]] = []
        self.pixel_count = 0
        self.instructions = 0
        self.queue_status = self.timer_status = self.cwd_status = self.reason_status = 0
        self.timer = 0
        self.corrupt_queue: int | None = None
        self.keys = [0xFFFFFFFF]
        self.allocation_status = self.guard_status = self.close_status = 0
        self.file_open_status = 10
        self.file_close_status = 0
        self.file_closes = 0
        self.file_records: list[tuple[int, ...]] = []
        self.content_records: list[tuple[tuple[int, ...], bytes]] = []
        self.passes: list[int] = []
        self.file_data = b"fixture"
        self.file_offset = 0
        self.file_read_limit = 3072
        self.file_read_error: int | None = None
        self.extra_tail = False
        self.allocation_pointer = ARENA
        self.directory_status = 9
        self.next_status = 0xF030501F
        self.records: list[tuple[tuple[int, ...], bytes | None]] = []
        self.release_stacks: list[int] = []
        self.corrupt_stack_canary = False
        self.paints_execute = False
        self.stopped = ""
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def return_value(self, value: int = 0) -> None:
        self.uc.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        self.uc.reg_write(UC_ARM_REG_PC, self.uc.reg_read(UC_ARM_REG_LR))

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        del size, user
        self.instructions += 1
        if address == RETURN:
            raise AssertionError("The fence returned to the original object restore path")
        if address == self.symbols["ax_fence_park"]:
            self.stopped = "park"
            uc.emu_stop()
            return
        a, b, c, d = [uc.reg_read(register) for register in REGS]
        if address == (self.symbols["paint"] & ~1):
            self.frames.append(struct.unpack("<15I", uc.mem_read(b, 60)))
            assert a == ARENA
            assert bytes(uc.mem_read(a, 48)) == words(0, 0, 256, 127, PIXELS, 0, 0, 0, 0, 86, 0, 0)
            if not self.paints_execute:
                self.return_value()
                return
        if address == (self.symbols["ax_fence_probe_record"] & ~1):
            self.records.append(
                (struct.unpack("<8I", uc.mem_read(a, 32)), bytes(uc.mem_read(b, 40)) if b else None)
            )
        if address == (self.symbols["ax_fence_file_record"] & ~1):
            assert a == ARENA + 180 and b == ARENA + 140
            self.file_records.append(struct.unpack("<8I", uc.mem_read(a, 32)))
        if address == (self.symbols["ax_fence_pass_record"] & ~1):
            self.passes.append(a)
        if address == (self.symbols.get("ax_fence_content_record", 0) & ~1):
            assert a == ARENA + 212 and b == ARENA + 244
            state = struct.unpack("<8I", uc.mem_read(a, 32))
            length = state[5] if 0 < state[5] <= state[4] <= 3072 else 0
            self.content_records.append((state, bytes(uc.mem_read(b, length)) if length else b""))
        if ENTRY <= address < ENTRY + len(self.image):
            return
        name = self.boundaries.get(address)
        assert name is not None, f"Undeclared original boundary 0x{address:x}"
        assert uc.reg_read(UC_ARM_REG_SP) % 8 == 0, "Original service stack must stay aligned"
        if name != "pixel":
            self.calls.append(name)
        if name == "allocate_status":
            assert STACK - 256 <= a <= STACK + 4
            assert (b, c, d) == (ARENA_BYTES, 1, 2)
            uc.mem_write(a, words(self.allocation_pointer))
            result = self.allocation_status
        elif name == "allocation_guard":
            assert (a, b) == (self.allocation_pointer, ARENA_BYTES)
            result = self.guard_status
        elif name == "release_raw":
            assert a == self.allocation_pointer
            self.release_stacks.append(uc.reg_read(UC_ARM_REG_SP))
            assert STACK - 256 <= self.release_stacks[-1] <= STACK + 4
            # Removing the mapping proves that no later instruction needs the
            # arena after the adapter returns from raw free.
            if a == ARENA:
                cast(MemoryUnmapper, uc).mem_unmap(ARENA, ARENA_BYTES)
            result = 0xAABBCCDD  # Release is void; never treat r0 as success.
        elif name == "find_first":
            assert bytes(uc.mem_read(b, 4)) == b"*.*\0"
            assert bytes(uc.mem_read(a, 40)) == bytes(40)
            uc.mem_write(
                a, words(0, len(self.file_data), 0, 1) + b"A.BIN\0" + bytes(10) + words(3, 4)
            )
            result = self.directory_status
        elif name == "find_next":
            assert a == self.directory_status
            assert bytes(uc.mem_read(b, 40)) == bytes(40)
            result = self.next_status
        elif name == "open_readonly":
            assert bytes(uc.mem_read(a, 12)) == "A.BIN\0".encode("utf-16le")
            assert bytes(uc.mem_read(b, len(self.open_mode))) == self.open_mode
            result = self.file_open_status
            self.file_offset = 0
        elif name == "read_original":
            assert a == self.file_open_status >= 0
            assert b == ARENA + 244 and 0 < c <= 3072
            if self.file_read_error is not None:
                result = self.file_read_error
            elif self.extra_tail and self.file_offset == len(self.file_data):
                uc.mem_write(b, b"x")
                result = 1
            else:
                data = self.file_data[
                    self.file_offset : self.file_offset + min(c, self.file_read_limit)
                ]
                if data:
                    uc.mem_write(b, data)
                result = len(data)
                self.file_offset += result
        elif name == "close":
            if a == self.directory_status:
                result = self.close_status
            else:
                assert a == self.file_open_status >= 0
                self.file_closes += 1
                result = self.file_close_status
        elif name == "cwd":
            assert bytes(uc.mem_read(a, 4)) == b"A:/\0"
            result = self.cwd_status
        elif name == "display_setup":
            assert (a, b) == (PIXELS, 100)
            result = 0
        elif name == "timer_allocate":
            assert a == 0xA374
            uc.mem_write(a, words(self.timer))
            result = self.timer_status
        elif name == "queue_create":
            assert (a, c, d) == (QUEUE, 1, 0xA37C)
            assert bytes(uc.mem_read(b, 13)) == b"Aspex F keys\0"
            assert int.from_bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 4), "little") == 16
            queue = [0x51554555, 0, 1, 4, 0, 4, 0xA37C, 0xA38C, 0xA37C, 0xA37C]
            if self.corrupt_queue is not None:
                queue[self.corrupt_queue] ^= 1
            uc.mem_write(a, words(*queue))
            result = self.queue_status
        elif name == "scanner_start":
            assert a == 0
            result = 0
        elif name == "boot_reason":
            assert a == 45
            uc.mem_write(b, words(0xC0FFEE))
            result = self.reason_status
        elif name == "key_wait":
            assert a == 20
            if self.corrupt_stack_canary:
                uc.mem_write(ARENA + 4096, words(0))
            if not self.keys:
                self.stopped = "bounded-wait"
                uc.emu_stop()
                return
            result = self.keys.pop(0)
        elif name == "pixel":
            assert 0 <= b < 256 and 0 <= c < 127 and d == 7
            assert bytes(uc.mem_read(a, 48)) == words(0, 0, 256, 127, PIXELS, 0, 0, 0, 0, 86, 0, 0)
            self.pixel_count += 1
            result = 0
        else:
            raise AssertionError(name)
        self.return_value(result)

    def run(self, image: bytes, *, fs_status: int = 0, stack: int = STACK) -> None:
        self.image = image
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        self.uc.reg_write(UC_ARM_REG_SP, stack)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN | 1)
        self.uc.reg_write(UC_ARM_REG_R0, fs_status & 0xFFFFFFFF)
        self.uc.emu_start(ENTRY, 0, count=2000000)
        assert self.stopped, "The diagnostic loop exceeded its instruction bound"


class ArmFenceContract(unittest.TestCase):
    image: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def fixture(self) -> Fence:
        return Fence(self.image, self.symbols)

    def test_owned_surface_without_g0_and_boundary_diagnostic_keys(self) -> None:
        fixture = self.fixture()
        fixture.paints_execute = True
        fixture.keys = [0xFFFFFFFF, 0, 0xFFFF]
        fixture.run(self.image)
        self.assertEqual(fixture.stopped, "bounded-wait")
        self.assertEqual(len(fixture.frames), 3)
        first, second, last = fixture.frames
        self.assertEqual(first[:4], (0x314E4641, 1, 15, 0))
        self.assertEqual(first[8:11], (7, 0, 0xC0FFEE))
        self.assertEqual(first[11:], (0xFFFFFFFF, 0, STACK, RETURN | 1))
        self.assertEqual(second[11:13], (0, 1))
        self.assertEqual(last[11:13], (0xFFFF, 2))
        self.assertGreater(fixture.pixel_count, 1000)
        self.assertLess(fixture.instructions, 2000000)
        self.assertEqual(bytes(fixture.uc.mem_read(PIXELS, PIXEL_BYTES)), bytes(PIXEL_BYTES))
        self.assertEqual(bytes(fixture.uc.mem_read(PIXELS - 4, 4)), b"left")
        self.assertEqual(bytes(fixture.uc.mem_read(PIXELS + PIXEL_BYTES, 4)), b"edge")

    def test_unaligned_stack_parks_before_original_services(self) -> None:
        for low in (1, 2, 3):
            with self.subTest(low=low):
                fixture = self.fixture()
                fixture.run(self.image, stack=STACK + low)
                self.assertEqual(fixture.stopped, "park")
                self.assertEqual(fixture.calls, [])
                self.assertEqual(fixture.frames, [])

    def test_entry_stack_outside_original_low_ram_is_rejected(self) -> None:
        for stack in (0, 0xFFC, 0x80000, 0x3001000):
            fixture = self.fixture()
            fixture.run(self.image, stack=stack)
            self.assertEqual(fixture.stopped, "park")
            self.assertEqual(fixture.calls, [])

    def test_f6_closes_directory_switches_stack_and_releases_before_park(self) -> None:
        fixture = self.fixture()
        fixture.keys = [5]
        fixture.run(self.image)
        self.assertEqual(fixture.stopped, "park")
        self.assertEqual(len(fixture.records), 4)
        self.assertEqual(fixture.records[-1], ((9, 0xF030501F, 0, 0, 9, 1, 0, 1), None))
        self.assertEqual(fixture.calls.count("close"), 4)
        self.assertEqual(fixture.file_closes, 2)
        self.assertEqual(fixture.file_records[-1], (10, 0, 0, 10, 1, 1, 1, 0))
        self.assertEqual(fixture.calls.count("release_raw"), 1)
        self.assertLess(fixture.calls.index("close"), fixture.calls.index("release_raw"))
        self.assertEqual(fixture.release_stacks, [STACK])
        self.assertEqual(fixture.passes, [1, 2])
        if fixture.open_mode == b"r+\0":
            self.assertNotIn("read_original", fixture.calls)
            self.assertEqual(fixture.content_records, [])
            return
        self.assertEqual([row[0][7] for row in fixture.content_records], [0, 1, 0, 1])
        self.assertEqual(
            [row[1] for row in fixture.content_records], [b"fixture", b"", b"fixture", b""]
        )

    def test_content_short_reads_and_zero_length_keep_separate_eof_calls(self) -> None:
        for data in (b"", bytes(range(251)) * 29):
            fixture = self.fixture()
            fixture.file_data = data
            fixture.file_read_limit = 29
            fixture.keys = [5]
            fixture.run(self.image)
            self.assertEqual(fixture.passes, [1, 2])
            self.assertEqual(fixture.file_closes, 2)
            if fixture.open_mode == b"r+\0":
                self.assertNotIn("read_original", fixture.calls)
                self.assertEqual(fixture.content_records, [])
                continue
            for number in (1, 2):
                rows = [row for row in fixture.content_records if row[0][0] == number]
                self.assertEqual(b"".join(row[1] for row in rows), data)
                self.assertEqual(rows[-1][0][3:], (len(data), 1, 0, 0, 1))

    def test_read_failure_or_extra_tail_still_closes_without_second_pass(self) -> None:
        for failure, extra, limit in ((-37, False, 3072), (None, True, 3072), (None, False, 0)):
            fixture = self.fixture()
            fixture.file_read_error, fixture.extra_tail, fixture.file_read_limit = (
                failure,
                extra,
                limit,
            )
            fixture.keys = [5]
            fixture.run(self.image)
            if fixture.open_mode == b"r+\0":
                self.assertEqual(fixture.passes, [1, 2])
                self.assertEqual(fixture.file_closes, 2)
                self.assertNotIn("read_original", fixture.calls)
                self.assertEqual(fixture.content_records, [])
                continue
            self.assertEqual(fixture.passes, [1])
            self.assertEqual(fixture.file_closes, 1)
            self.assertEqual(fixture.calls.count("close"), 2)
            self.assertEqual(fixture.calls.count("release_raw"), 1)
            self.assertEqual(fixture.file_records[-1][7], 0)
            self.assertEqual(
                fixture.file_records[-1][2], (failure if failure is not None else -2) & 0xFFFFFFFF
            )

    def test_failed_allocator_output_is_never_released_or_used(self) -> None:
        fixture = self.fixture()
        fixture.allocation_status = -123
        fixture.run(self.image)
        self.assertEqual(fixture.calls, ["allocate_status"])
        self.assertEqual(fixture.stopped, "park")

    def test_guard_and_pointer_failures_release_only_on_incoming_stack(self) -> None:
        for owner, guard in ((ARENA, -1), (ARENA + 4, 0), (0xFFFFF000, 0), (STACK - 256, 0)):
            with self.subTest(owner=hex(owner), guard=guard):
                fixture = self.fixture()
                fixture.allocation_pointer, fixture.guard_status = owner, guard
                fixture.run(self.image)
                self.assertEqual(fixture.stopped, "park")
                self.assertEqual(fixture.calls.count("release_raw"), 1)
                self.assertNotIn("cwd", fixture.calls)

    def test_failed_close_retains_arena_even_after_f6(self) -> None:
        fixture = self.fixture()
        fixture.close_status = -31
        fixture.keys = [5]
        fixture.run(self.image)
        self.assertEqual(fixture.stopped, "bounded-wait")
        self.assertEqual(fixture.calls.count("close"), 2)
        self.assertNotIn("release_raw", fixture.calls)
        self.assertEqual(fixture.records[-1][0][2:4], (0xFFFFFFE1, 0xFFFFFFE1))
        self.assertEqual(fixture.records[-1][0][6], 1)

    def test_corrupted_owned_stack_canary_retains_arena(self) -> None:
        fixture = self.fixture()
        fixture.corrupt_stack_canary = True
        fixture.keys = [5]
        fixture.run(self.image)
        self.assertEqual(fixture.stopped, "park")
        self.assertNotIn("release_raw", fixture.calls)
        self.assertTrue(ARENA + 4096 < fixture.uc.reg_read(UC_ARM_REG_SP) <= ARENA + ARENA_BYTES)

    def test_failed_directory_open_never_closes_unowned_handle(self) -> None:
        fixture = self.fixture()
        fixture.directory_status = -1
        fixture.keys = [5]
        fixture.run(self.image)
        self.assertNotIn("close", fixture.calls)
        self.assertEqual(fixture.records[-1][0][6:8], (0, 0))
        self.assertEqual(fixture.calls.count("release_raw"), 1)

    def test_bad_next_status_still_closes_once_and_records_failure(self) -> None:
        fixture = self.fixture()
        fixture.next_status = -8
        fixture.keys = [5]
        fixture.run(self.image)
        self.assertEqual(fixture.calls.count("close"), 2)
        self.assertEqual(fixture.records[-1][0][3], 0xFFFFFFF8)
        self.assertEqual(fixture.records[-1][0][6:8], (0, 0))

    def test_failed_file_open_never_closes_unowned_file_and_still_closes_directory(self) -> None:
        fixture = self.fixture()
        fixture.file_open_status = -9
        fixture.keys = [5]
        fixture.run(self.image)
        self.assertEqual(fixture.calls.count("open_readonly"), 1)
        self.assertEqual(fixture.calls.count("close"), 1)
        self.assertEqual(fixture.file_closes, 0)
        unknown = int(fixture.open_mode == b"r+\0")
        self.assertEqual(fixture.file_records[-1][2:], (0xFFFFFFF7, 0xFFFFFFF7, 1, 0, 0, unknown))
        self.assertEqual(fixture.calls.count("release_raw"), 1 - unknown)
        self.assertEqual(fixture.stopped, "bounded-wait" if unknown else "park")

    def test_failed_file_close_keeps_arena_after_directory_close_and_f6(self) -> None:
        fixture = self.fixture()
        fixture.file_close_status = -31
        fixture.keys = [5]
        fixture.run(self.image)
        self.assertEqual(fixture.stopped, "bounded-wait")
        self.assertEqual(fixture.calls.count("close"), 2)
        self.assertEqual(fixture.file_records[-1][1:], (0xFFFFFFE1, 0xFFFFFFE1, 10, 1, 1, 0, 1))
        self.assertEqual(fixture.records[-1][0][2], 0)
        self.assertNotIn("release_raw", fixture.calls)

    def test_word_aligned_stack_is_aligned_for_original_services(self) -> None:
        fixture = self.fixture()
        fixture.run(self.image, stack=STACK + 4)
        self.assertEqual(fixture.frames[0][13], STACK + 4)
        self.assertEqual(fixture.stopped, "bounded-wait")

    def test_bad_filesystem_does_not_enter_working_directory(self) -> None:
        fixture = self.fixture()
        fixture.run(self.image, fs_status=-123)
        self.assertNotIn("cwd", fixture.calls)
        self.assertEqual(fixture.frames[0][2:5], (12, 0xFFFFFF85, 0xFFFFFFFA))

    def test_bad_or_existing_queue_cannot_start_scanner_or_wait(self) -> None:
        for index in (0, 2, 3, 4, 5, 6, 7, 8, 9):
            with self.subTest(index=index):
                fixture = self.fixture()
                fixture.corrupt_queue = index
                fixture.run(self.image)
                self.assertEqual(fixture.stopped, "park")
                self.assertNotIn("scanner_start", fixture.calls)
                self.assertNotIn("key_wait", fixture.calls)
        fixture = self.fixture()
        fixture.uc.mem_write(QUEUE, words(0x51554555))
        fixture.run(self.image)
        self.assertEqual(fixture.stopped, "park")
        self.assertNotIn("timer_allocate", fixture.calls)
        self.assertNotIn("queue_create", fixture.calls)

    def test_timer_failure_keeps_verified_queue_but_never_starts_scanner(self) -> None:
        for status, timer in ((-1, 0), (0, 4), (0, 0xFFFFFFFF)):
            with self.subTest(status=status, timer=timer):
                fixture = self.fixture()
                fixture.timer_status, fixture.timer = status, timer
                fixture.run(self.image)
                self.assertEqual(fixture.stopped, "bounded-wait")
                self.assertEqual(fixture.frames[0][8], 1)
                self.assertNotIn("scanner_start", fixture.calls)

    def test_original_return_errors_remain_diagnostic(self) -> None:
        fixture = self.fixture()
        fixture.cwd_status, fixture.reason_status, fixture.queue_status = -5, -7, -9
        fixture.run(self.image)
        self.assertEqual(fixture.stopped, "park")
        self.assertEqual(fixture.frames[0][2], 13)
        self.assertEqual(fixture.frames[0][4], 0xFFFFFFFB)
        self.assertEqual(fixture.frames[0][7:10], (0xFFFFFFF7, 0, 0xFFFFFFF9))
        self.assertNotIn("scanner_start", fixture.calls)
        self.assertNotIn("key_wait", fixture.calls)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = load_object(args.build_dir / "build.json")
    image = (args.build_dir / "fence.bin").read_bytes()
    digest = hashlib.sha256(image).hexdigest()
    if digest != report["binary_sha256"]:
        parser.error("The binary does not match its build receipt")
    symbols = {name: int_value(value) for name, value in object_value(report["symbols"]).items()}
    ArmFenceContract.image, ArmFenceContract.symbols = image, symbols
    mode = report.get("file_open_mode", "r")
    if mode not in ("r", "r+"):
        parser.error("Unexpected diagnostic mode")
    assert isinstance(mode, str)
    Fence.open_mode = mode.encode("ascii") + b"\0"
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(ArmFenceContract)
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(
            {
                "schema": "aspex.finalizer.arm-boundary-contract.v1",
                "binary_sha256": digest,
                "tests": result.testsRun,
                "success": result.wasSuccessful(),
                "original_os_acceptance": False,
                "physical_device_acceptance": False,
                "uninstall_apply_available": False,
            },
            indent=2,
        )
        + "\n"
    )
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
