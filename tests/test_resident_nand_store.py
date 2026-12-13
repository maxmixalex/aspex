"""ARMv5 Thumb live-out contract for the single resident NAND metadata store.

This small instruction fixture exercises the documented call-site contract,
not NAND, an operating system, instruction paging, or physical hardware. The
complete original caller is fingerprinted separately by the firmware profile.
"""

from __future__ import annotations

import random
import struct
import unittest

from unicorn import UC_ARCH_ARM, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_R12,
    UC_ARM_REG_SP,
)

from catalog.tests.check_alias_sync import ArmMachine, create_arm_machine
from firmware.compatibility import load_profile

REGS = (
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_R12,
    UC_ARM_REG_SP,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_CPSR,
)
BUFFER, STACK = 0x14000, 0x80080
PREFIX = bytes.fromhex("019a930707d40223134301930822381c0021")
CONTINUATION = bytes.fromhex("18998b69586c02903b1c209a081c311c01b40398844601bce047")
HELPER = bytes.fromhex("10b51c1c8b18c454002010bd")


def machine(call: bytes, include_helper: bool) -> ArmMachine:
    uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x26000, 0x1000)
    uc.mem_write(0x26812, PREFIX + call + CONTINUATION)
    if include_helper:
        uc.mem_map(0xE9000, 0x1000)
        uc.mem_write(0xE9E28, HELPER)
    uc.mem_map(0x10000, 0x10000)
    uc.mem_map(0x80000, 0x1000)
    # Identical synthetic next callback: movs r0,#0; bx lr.
    uc.mem_write(0x16000, bytes.fromhex("00207047"))
    uc.mem_write(0x15018, struct.pack("<I", 0x15100))
    uc.mem_write(0x15144, struct.pack("<I", 0x16001))
    return uc


def run(
    uc: ArmMachine, word: int, registers: list[int], flags: int
) -> tuple[tuple[int, ...], bytes, bytes]:
    for reg, value in zip(REGS[:13], registers, strict=True):
        uc.reg_write(reg, value)
    uc.reg_write(UC_ARM_REG_CPSR, flags | 0x33)
    uc.reg_write(UC_ARM_REG_R7, BUFFER)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, 0x26BC9)
    uc.mem_write(BUFFER, bytes(range(256)))
    stack = bytearray([0xA5] * 256)
    struct.pack_into("<I", stack, 4, word)
    struct.pack_into("<I", stack, 96, 0x15000)
    struct.pack_into("<I", stack, 128, 0x1234)
    uc.mem_write(STACK, bytes(stack))
    uc.emu_start(0x26813, 0x26842, count=128)
    return (
        tuple(uc.reg_read(reg) for reg in REGS),
        bytes(uc.mem_read(BUFFER, 256)),
        bytes(uc.mem_read(STACK, 256)),
    )


class ResidentNandStoreTests(unittest.TestCase):
    def test_live_registers_flags_and_memory_match_without_mapping_the_helper(self) -> None:
        patch = next(
            item
            for item in load_profile()["integration_patches"]
            if item["role"] == "nand_copy_spare_flag_store_remains_resident"
        )
        self.assertEqual((patch["section"], patch["virtual_address"]), ("host", 0x26824))
        self.assertEqual(patch["before_hex"], "c3f000fb")
        self.assertEqual(patch["after_hex"], "0372c046")
        original = machine(bytes.fromhex(patch["before_hex"]), True)
        # An accidental remaining instruction-fetch dependency fails here:
        # the revised machine has no mapping at the original helper address.
        revised = machine(bytes.fromhex(patch["after_hex"]), False)
        rng = random.Random(0x1914826824)
        for low_byte in range(256):
            for flags in range(16):
                word = (rng.getrandbits(24) << 8) | low_byte
                registers = [rng.getrandbits(32) for _ in range(13)]
                with self.subTest(low_byte=low_byte, flags=flags):
                    before = run(original, word, registers, flags << 28)
                    after = run(revised, word, registers, flags << 28)
                    self.assertEqual(after, before)
                    self.assertEqual(after[0][15], 0x26842)
                    expected = bytearray(range(256))
                    if not word & 2:
                        expected[8] = (word | 2) & 255
                    self.assertEqual(after[1], bytes(expected))


if __name__ == "__main__":
    unittest.main()
