"""Real ARM drawing adapters with independent packed-panel decoding.

Normal tests use synthetic original pixel/line stubs. They do not execute a
firmware image, model or physical display. Private callers may explicitly load
their verified original image in DrawingMachine; no firmware is bundled here.
"""

from __future__ import annotations

import struct
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R12,
    UC_ARM_REG_SP,
)
from unicorn.unicorn import Uc

from tests.test_text_services_arm import ArmEngine, words
from tests.test_text_services_arm import build_command as text_build_command

ROOT = Path(__file__).resolve().parents[1]
CODE, DATA, STACK, RETURN = 0x1000000, 0x2000000, 0x3000000, 0x4000000
SURFACE, PIXELS = DATA, DATA + 0x1000
PIXEL, LINE = 0x1A3B26, 0x1A3A48
REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
PIXEL_BYTES = 86 * 127


def build_command(elf: Path) -> list[str]:
    return [
        text_build_command(elf)[0],
        "-mcpu=arm926ej-s",
        "-marm",
        "-mfloat-abi=soft",
        "-Os",
        "-g",
        "-std=c11",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-stack-protector",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-nostdlib",
        f"-Wl,--gc-sections,-Ttext={CODE:#x},-e,ax_fixture_graphics",
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        "-I" + str(ROOT / "integration"),
        str(ROOT / "services/tests/lcd19148_test.c"),
        "-o",
        str(elf),
    ]


def panel_level(packed: int, x: int) -> int:
    """ST7586S Fig. 3 decoder, independent of the adapter's quantizer."""
    if x % 3 == 2:
        return packed & 3
    code = (packed >> (5 if x % 3 == 0 else 2)) & 7
    return {0: 0, 2: 1, 4: 2, 7: 3}[code]  # Reserved encodings fail.


class DrawingMachine:
    def __init__(self, elf: Path, firmware: bytes | None = None) -> None:
        self.uc = cast(Callable[[int, int], ArmEngine], Uc)(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (CODE, 0x100000),
            (DATA, 0x10000),
            (STACK, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.real_stock = firmware is not None
        if firmware is not None:
            self.uc.mem_map(0xE8000, (len(firmware) + 4095) & ~4095)
            self.uc.mem_write(0xE8000, firmware)
        else:
            self.uc.mem_map(PIXEL & ~0xFFF, 0x1000)
            self.uc.mem_write(PIXEL, b"\x70\x47")
            self.uc.mem_write(LINE, b"\x70\x47")
        self.uc.mem_write(RETURN, words(0xE12FFF1E))
        with elf.open("rb") as stream:
            image = ELFFile(stream)
            for section in image.iter_sections():
                if section["sh_flags"] & 2 and section["sh_type"] != "SHT_NOBITS":
                    self.uc.mem_write(section["sh_addr"], section.data())
            symbols = image.get_section_by_name(".symtab")
            assert isinstance(symbols, SymbolTableSection)
            self.entry = next(
                int(symbol["st_value"])
                for symbol in symbols.iter_symbols()
                if symbol.name == "ax_fixture_graphics"
            )
        self.surface = words(0, 0, 256, 127, PIXELS, 0, 0xBEEFBEEF, 0, 4, 86, 64, 0x54BD34)
        self.uc.mem_write(SURFACE, self.surface)
        self.calls = 0
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def hook(self, uc: ArmEngine, address: int, size: int, user: object) -> None:
        del size, user
        if address not in (PIXEL, LINE):
            return
        surface, x, y, last = (int(uc.reg_read(r)) for r in REGS)
        assert surface == SURFACE and uc.mem_read(SURFACE + 24, 4) == bytes(4)
        if address == LINE:
            right = last
            bottom, shade = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
        else:
            right, bottom, shade = x, y, last
        assert shade in (0, 2, 4, 7)
        self.calls += 1
        if self.real_stock:
            return
        while True:
            at, position = PIXELS + y * 86 + x // 3, x % 3
            mask = (0xE0, 0x1C, 0x03)[position]
            bits = (shade << 5, shade << 2, shade >> 1)[position]
            uc.mem_write(at, bytes(((uc.mem_read(at, 1)[0] & ~mask) | bits,)))
            if x == right and y == bottom:
                break
            x += (right > x) - (right < x)
            y += (bottom > y) - (bottom < y)
        for index, register in enumerate((*REGS, UC_ARM_REG_R12)):
            uc.reg_write(register, 0xCA110000 + index)

    def draw(self, x: int, y: int, shade: int, kind: int) -> bytes:
        self.uc.mem_write(PIXELS, bytes(PIXEL_BYTES))
        self.calls = 0
        stack = STACK + 0xFFF0
        self.uc.reg_write(UC_ARM_REG_SP, stack)
        self.uc.mem_write(stack, words(kind, 0xEDCBA987))
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        for register, value in zip(REGS, (SURFACE, x, y, shade), strict=True):
            self.uc.reg_write(register, value)
        self.uc.emu_start(self.entry, RETURN, count=100000)
        assert self.uc.reg_read(UC_ARM_REG_PC) == RETURN
        assert self.uc.reg_read(UC_ARM_REG_SP) == stack
        assert bytes(self.uc.mem_read(stack, 8)) == words(kind, 0xEDCBA987)
        assert bytes(self.uc.mem_read(SURFACE, len(self.surface))) == self.surface
        return bytes(self.uc.mem_read(PIXELS, PIXEL_BYTES))


class LCDArmContracts(unittest.TestCase):
    def test_actual_adapters_all_shades_and_packed_positions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-lcd-arm-") as temporary:
            elf = Path(temporary) / "lcd.elf"
            try:
                command = build_command(elf)
            except FileNotFoundError:
                self.skipTest("ARM GCC is required; this contract is mandatory in the ARM gate")
            subprocess.run(command, check=True, capture_output=True, text=True)
            machine = DrawingMachine(elf)
            for kind in range(3):
                for shade in range(8):
                    for origin in range(3):
                        with self.subTest(kind=kind, shade=shade, origin=origin):
                            packed = machine.draw(origin, 3, shade, kind)
                            self.assertEqual(machine.calls, 1)
                            extent = 1 if kind == 0 else 9
                            for step in range(extent):
                                x = origin + (step if kind == 1 else 0)
                                y = 3 + (step if kind == 2 else 0)
                                self.assertEqual(
                                    panel_level(packed[y * 86 + x // 3], x), shade // 2
                                )
                for invalid in (8, 0xFFFFFFFF):
                    self.assertEqual(machine.draw(0, 0, invalid, kind), bytes(PIXEL_BYTES))
                    self.assertEqual(machine.calls, 0)


if __name__ == "__main__":
    unittest.main()
