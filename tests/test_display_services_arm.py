"""Execute the real display adapter with synthetic state at the stock boundary.

No firmware bytes, original OS execution or LCD/device proof are involved. The
Thumb request stub captures the original call and returns; it does not display.
"""

from __future__ import annotations

import os
import shutil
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
from unicorn.unicorn import Uc

from tests.test_text_services_arm import ArmEngine, words
from tests.test_text_services_arm import build_command as text_build_command

ROOT = Path(__file__).resolve().parents[1]
CODE, DATA, STACK, RETURN = 0x1000000, 0x2000000, 0x3000000, 0x4000000
SCOPE, SURFACE = DATA, DATA + 0x200
G0_POINTER, G0_PIXELS, G0_VTABLE = 0x91A8, 0x1168C, 0x54BD34
PERIOD, DISPLAY_PIXELS, REQUEST, REDRAW = 0xA360, 0xA364, 0x13A4B0, 0x1A7162
SURFACE_BYTES, PIXEL_BYTES = 144, 86 * 127
CALLER_REGISTERS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12)
SAVED_REGISTERS = (
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
)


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
        f"-Wl,--gc-sections,-Ttext={CODE:#x},-e,ax_services_display_present",
        "-I",
        str(ROOT / "services/include"),
        "-I",
        str(ROOT / "sdk/include"),
        "-I",
        str(ROOT / "integration"),
        str(ROOT / "services/src/stock19148.c"),
        str(ROOT / "services/src/resources.c"),
        "-o",
        str(elf),
    ]


def scope_layout(image: ELFFile) -> tuple[int, dict[str, int]]:
    """Use this build's actual ARM structure layout, not a stale fixture offset."""
    for unit in image.get_dwarf_info().iter_CUs():
        for die in unit.iter_DIEs():
            name = die.attributes.get("DW_AT_name")
            if die.tag != "DW_TAG_structure_type" or not name or name.value != b"ax_service_scope":
                continue
            size = die.attributes.get("DW_AT_byte_size")
            if size is None:
                continue
            fields = {
                member.attributes["DW_AT_name"].value.decode(): int(
                    member.attributes["DW_AT_data_member_location"].value
                )
                for member in die.iter_children()
                if member.tag == "DW_TAG_member"
            }
            return int(size.value), fields
    raise AssertionError("Compiled scope layout is missing from ARM DWARF")


class DisplayMachine:
    def __init__(self, elf: Path) -> None:
        make_engine = cast(Callable[[int, int], ArmEngine], Uc)
        self.uc = make_engine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0x8000, 0x10000),
            (REQUEST & ~0xFFF, 0x1000),
            (REDRAW & ~0xFFF, 0x1000),
            (CODE, 0x100000),
            (DATA, 0x10000),
            (STACK, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(RETURN, words(0xE12FFF1E))  # Synthetic ARM bx lr.
        self.uc.mem_write(REQUEST, b"\x70\x47")  # Synthetic Thumb bx lr.
        self.uc.mem_write(REDRAW, b"\x70\x47")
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
                if symbol.name == "ax_services_display_present"
            )
            self.scope_bytes, self.fields = scope_layout(image)
        self.uc.mem_write(SCOPE, bytes((i * 17 + 3) & 255 for i in range(self.scope_bytes)))
        self.scope_field("magic", 0x34534341)
        self.scope_field("surface", SURFACE)
        self.scope_field("child_scopes", 0)
        surface = [0xA5000000 + i for i in range(SURFACE_BYTES // 4)]
        surface[2], surface[3], surface[4] = 256, 127, G0_PIXELS
        surface[9], surface[11] = 86, G0_VTABLE
        self.uc.mem_write(SURFACE, words(*surface))
        self.uc.mem_write(G0_POINTER, words(SURFACE))
        self.uc.mem_write(PERIOD, words(100, G0_PIXELS))
        self.uc.mem_write(G0_PIXELS, bytes((i * 11 + 7) & 255 for i in range(PIXEL_BYTES)))
        self.calls: list[tuple[int, int]] = []
        self.lowest_sp = STACK + 0xFFF0
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def scope_field(self, name: str, value: int) -> None:
        self.uc.mem_write(SCOPE + self.fields[name], words(value))

    def snapshot(self) -> tuple[bytes, ...]:
        return tuple(
            bytes(self.uc.mem_read(address, size))
            for address, size in (
                (SCOPE, self.scope_bytes),
                (SURFACE, SURFACE_BYTES),
                (G0_POINTER, 4),
                (PERIOD, 8),
                (G0_PIXELS, PIXEL_BYTES),
            )
        )

    def hook(self, uc: ArmEngine, address: int, size: int, user: object) -> None:
        del size, user
        self.lowest_sp = min(self.lowest_sp, int(uc.reg_read(UC_ARM_REG_SP)))
        if address == REDRAW:
            raise AssertionError("Display present must not restore the original UI")
        if address == REQUEST:
            assert self.snapshot() == self.before, "Display lease/state changed before request"
            self.calls.append((int(uc.reg_read(UC_ARM_REG_R0)), int(uc.reg_read(UC_ARM_REG_R1))))
            # A real void callee may clobber every caller-saved register.
            for index, register in enumerate(CALLER_REGISTERS):
                uc.reg_write(register, 0xC0110000 + index)

    def call(self, context: int = SCOPE) -> int:
        self.before = self.snapshot()
        stack = STACK + 0xFFF0
        self.uc.mem_write(stack, bytes([0xED]) * 16)
        saved = {register: 0xCA110000 + i for i, register in enumerate(SAVED_REGISTERS)}
        for register, value in saved.items():
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_SP, stack)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.uc.reg_write(UC_ARM_REG_R0, context)
        self.uc.emu_start(self.entry, RETURN, count=10000)
        assert self.uc.reg_read(UC_ARM_REG_PC) == RETURN, "Bounded ARM instructions exhausted"
        assert self.uc.reg_read(UC_ARM_REG_SP) == stack, "Caller stack pointer changed"
        assert bytes(self.uc.mem_read(stack, 16)) == bytes([0xED]) * 16
        assert all(self.uc.reg_read(register) == value for register, value in saved.items())
        assert self.snapshot() == self.before, "Display lease/state changed on return"
        assert self.lowest_sp >= stack - 256, "Unexpected adapter stack consumption"
        value = int(self.uc.reg_read(UC_ARM_REG_R0))
        return value - 0x100000000 if value & 0x80000000 else value


class DisplayArmContracts(unittest.TestCase):
    def test_actual_arm_display_boundary_and_lease(self) -> None:
        try:
            command = build_command(Path("unused.elf"))
        except FileNotFoundError:
            if os.environ.get("CROSS_COMPILE") or shutil.which("arm-none-eabi-gcc"):
                raise
            self.skipTest("ARM GCC is required; this contract is mandatory in the ARM gate")
        with tempfile.TemporaryDirectory(prefix="aspex-display-arm-") as temporary:
            elf = Path(temporary) / "display.elf"
            command[-1] = str(elf)
            built = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            rejected = [
                ("null scope", 0, None, 0, -10),
                ("invalid scope", SCOPE, "magic", 0, -10),
                ("live child", SCOPE, "child_scopes", 1, -11),
                ("child counter full", SCOPE, "child_scopes", 0xFFFFFFFF, -11),
                ("no borrowed surface", SCOPE, "surface", 0, -6),
                ("different borrowed surface", SCOPE, "surface", SURFACE + 256, -6),
                ("no G0", SCOPE, G0_POINTER, 0, -6),
                ("width", SCOPE, SURFACE + 8, 255, -6),
                ("height", SCOPE, SURFACE + 12, 128, -6),
                ("stride", SCOPE, SURFACE + 36, 85, -6),
                ("vtable", SCOPE, SURFACE + 44, G0_VTABLE + 4, -6),
                ("null backing", SCOPE, SURFACE + 16, 0, -6),
                ("alternate backing", SCOPE, SURFACE + 16, G0_PIXELS + 4, -6),
                ("disabled interval", SCOPE, PERIOD, 0, -6),
                ("negative interval", SCOPE, PERIOD, -1, -6),
                ("large interval", SCOPE, PERIOD, 65536, -6),
                ("maximum signed interval", SCOPE, PERIOD, 0x7FFFFFFF, -6),
                ("null display backing", SCOPE, DISPLAY_PIXELS, 0, -6),
                ("alternate display backing", SCOPE, DISPLAY_PIXELS, G0_PIXELS + 4, -6),
            ]
            for name, context, field, value, expected in rejected:
                with self.subTest(rejected=name):
                    machine = DisplayMachine(elf)
                    if isinstance(field, str):
                        machine.scope_field(field, value)
                    elif field is not None:
                        machine.uc.mem_write(field, words(value))
                    self.assertEqual(machine.call(context), expected)
                    self.assertEqual(machine.calls, [])
            for interval in (1, 100, 65535):
                with self.subTest(interval=interval):
                    machine = DisplayMachine(elf)
                    machine.uc.mem_write(PERIOD, words(interval))
                    self.assertEqual(machine.call(), 0)
                    self.assertEqual(machine.calls, [(G0_PIXELS, interval)])
                    # A second request uses the same retained lease and exact cadence.
                    self.assertEqual(machine.call(), 0)
                    self.assertEqual(machine.calls, [(G0_PIXELS, interval)] * 2)


if __name__ == "__main__":
    unittest.main()
