"""Actual ARM text instructions with synthetic fonts and a captured pixel boundary.

No firmware image, original OS, model, controller or device is used by these tests.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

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
    UC_ARM_REG_SP,
)
from unicorn.unicorn import Uc

from integration.build_runtime import source_compiler_flags

ROOT = Path(__file__).resolve().parents[1]
CODE, DATA, STACK, RETURN = 0x1000000, 0x2000000, 0x3000000, 0x4000000
CONTEXT, IMAGE, SURFACE = DATA, DATA + 0x200, DATA + 0x400
STYLE, RECT, OUTPUT, TEXT, FONT = (DATA + n for n in (0x500, 0x600, 0x700, 0x800, 0x1000))
PIXEL = RETURN + 4
REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
METRICS_BYTES = 56


class ArmEngine(Protocol):
    """Only the installed, untyped Unicorn boundary used by this fixture."""

    def mem_map(self, address: int, size: int, perms: int = 7) -> None: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def mem_read(self, address: int, size: int) -> bytes: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def hook_add(self, hook: int, callback: Callable[..., object]) -> object: ...
    def emu_start(self, begin: int, until: int, count: int = 0) -> None: ...


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def build_command(elf: Path) -> list[str]:
    compiler = Path(
        os.environ.get("CROSS_COMPILE", "") + "gcc"
        if os.environ.get("CROSS_COMPILE")
        else shutil.which("arm-none-eabi-gcc")
        or ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
    )
    if not compiler.is_file():
        resolved = shutil.which(str(compiler))
        if not resolved:
            raise FileNotFoundError(f"ARM compiler required: {compiler}")
        compiler = Path(resolved)
    newlib = compiler.resolve().parent.parent / "lib/arm-none-eabi/newlib/libc.a"
    return [
        str(compiler),
        "-mcpu=arm926ej-s",
        "-marm",
        "-mfloat-abi=soft",
        "-Os",
        "-std=c11",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-stack-protector",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-nostdlib",
        f"-Wl,-Ttext={CODE:#x},-e,ax_text_measure",
        "-I",
        str(ROOT / "services/include"),
        "-I",
        str(ROOT / "sdk/include"),
        str(ROOT / "services/src/text.c"),
        str(ROOT / "services/src/text19148.c"),
        str(ROOT / "services/src/text19148_call.c"),
        str(ROOT / "sdk/src/unicode.c"),
        str(newlib),
        "-o",
        str(elf),
    ]


def synthetic_font() -> bytes:
    """Two font headers and independent 3x3 A/中 patterns; no stock assets."""
    result = bytearray(8192)
    for index in range(2):
        font = index * 1040
        result[font : font + 2] = bytes((5 + 2 * index, 3 + 2 * index))
        struct.pack_into("<I", result, font + 8, FONT + 2096)
        struct.pack_into("<I", result, font + 8 + 0x4E * 4, FONT + 2520)
    for page, scalar, offset in ((2096, 0x41, 1), (2520, 0x2D, 9)):
        struct.pack_into("<I", result, page, FONT + 4096)
        result[page + 4] = 8
        result[page + 5 + scalar] = offset
    header = 3 | (3 << 5) | (2 << 10) | (4 << 15) | (4 << 19)
    result[4096:4101] = header.to_bytes(3, "little") + b"\x57\x80"
    result[4104:4109] = header.to_bytes(3, "little") + b"\xeb\x80"
    return bytes(result)


def build_mixed(elf: Path) -> None:
    """Use the production per-source instruction and original-call policy."""
    command = build_command(elf)
    sources = [argument for argument in command if argument.endswith(".c")]
    first, last = command.index(sources[0]), command.index(sources[-1])
    flags = command[1:first]
    objects = []
    for source in sources:
        obj = elf.parent / (Path(source).stem + ".o")
        relative = str(Path(source).relative_to(ROOT))
        subprocess.run(
            [
                command[0],
                *source_compiler_flags(relative, "arm-thumb-v5tej", flags),
                "-c",
                source,
                "-o",
                str(obj),
            ],
            check=True,
            capture_output=True,
        )
        objects.append(str(obj))
    subprocess.run(
        [command[0], *flags, *objects, *command[last + 1 :]], check=True, capture_output=True
    )


class TextMachine:
    def __init__(self, elf: Path) -> None:
        make_engine = cast(Callable[[int, int], ArmEngine], Uc)
        self.uc = make_engine(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.mem_map(CODE, 0x100000)
        self.uc.mem_map(DATA, 0x40000)
        self.uc.mem_map(STACK, 0x10000)
        self.uc.mem_map(RETURN, 0x1000)
        self.uc.mem_write(RETURN, words(0xE12FFF1E, 0xE12FFF1E))
        self.uc.mem_write(PIXEL, b"\x70\x47")  # Thumb BX LR, like the stock boundary.
        self.symbols: dict[str, int] = {}
        with elf.open("rb") as stream:
            image = ELFFile(stream)
            for section in image.iter_sections():
                if section["sh_flags"] & 2 and section["sh_type"] != "SHT_NOBITS":
                    self.uc.mem_write(section["sh_addr"], section.data())
            symbols = image.get_section_by_name(".symtab")
            assert isinstance(symbols, SymbolTableSection)
            self.symbols = {
                symbol.name: int(symbol["st_value"]) for symbol in symbols.iter_symbols()
            }
        self.pixels: list[tuple[int, int, int]] = []
        self.lowest_sp = STACK + 0xFFF0
        self.uc.hook_add(UC_HOOK_CODE, self.hook)
        self.surface = words(0, 0, 256, 127, DATA + 0x10000, 0, 0xBEEFBEEF, 7, 8, 86, 10, 0x54BD34)
        self.uc.mem_write(SURFACE, self.surface)
        self.uc.mem_write(FONT, synthetic_font())
        self.uc.mem_write(IMAGE, words(FONT, FONT, 8192, FONT, FONT + 1040))
        assert self.call("ax_text19148_init", CONTEXT, IMAGE, SURFACE, PIXEL | 1) == 0
        self.uc.mem_write(STYLE, words(20, 1, 7, 0, 0))
        self.uc.mem_write(RECT, words(20, 0, 0, 256, 127))

    def hook(self, uc: ArmEngine, address: int, size: int, user: object) -> None:
        del size, user
        self.lowest_sp = min(self.lowest_sp, int(uc.reg_read(UC_ARM_REG_SP)))
        if address == PIXEL:
            assert not uc.reg_read(UC_ARM_REG_LR) & 1, "stock pixel needs its own ARM return"
            surface, x, y, shade = (int(uc.reg_read(register)) for register in REGS)
            assert surface == SURFACE and struct.unpack("<I", uc.mem_read(SURFACE + 24, 4))[0] == 0
            assert 0 <= x < 256 and 0 <= y < 127 and 0 <= shade < 8
            self.pixels.append((x, y, shade))

    def call(self, symbol: str | int, *args: int) -> int:
        stack = STACK + 0xFFF0
        self.uc.reg_write(UC_ARM_REG_SP, stack)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        for index, register in enumerate(REGS):
            self.uc.reg_write(register, args[index] & 0xFFFFFFFF if index < len(args) else 0)
        if len(args) > 4:
            self.uc.mem_write(stack, words(*args[4:]))
        address = self.symbols[symbol] if isinstance(symbol, str) else symbol
        self.uc.emu_start(address, RETURN, count=5000000)
        if self.uc.reg_read(UC_ARM_REG_PC) != RETURN:
            raise AssertionError("Bounded ARM instruction count exhausted")
        result = int(self.uc.reg_read(UC_ARM_REG_R0))
        return result - 0x100000000 if result & 0x80000000 else result

    def draw(self, text: bytes) -> tuple[int, tuple[int, ...]]:
        self.uc.mem_write(TEXT, text or b"\0")
        self.uc.mem_write(OUTPUT, words(METRICS_BYTES) + bytes([0xA5]) * (METRICS_BYTES - 4))
        status = self.call("ax_text_draw", CONTEXT, TEXT, len(text), STYLE, RECT, OUTPUT)
        metrics = struct.unpack("<14I", self.uc.mem_read(OUTPUT, METRICS_BYTES))
        assert bytes(self.uc.mem_read(SURFACE, len(self.surface))) == self.surface
        return status, metrics


class TextArmContracts(unittest.TestCase):
    mixed = False

    def test_actual_arm_layout_and_state(self) -> None:
        if (
            not os.environ.get("CROSS_COMPILE")
            and shutil.which("arm-none-eabi-gcc") is None
            and not (ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc").is_file()
        ):
            self.skipTest("ARM GCC is required; this contract is mandatory in the ARM gate")
        with tempfile.TemporaryDirectory(prefix="aspex-text-arm-") as temporary:
            elf = Path(temporary) / "text.elf"
            if self.mixed:
                build_mixed(elf)
            else:
                built = subprocess.run(
                    build_command(elf), capture_output=True, text=True, check=False
                )
                self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            machine = TextMachine(elf)
            status, metrics = machine.draw("A中".encode())
            self.assertEqual(status, 0)
            self.assertEqual(metrics[1:5], (2, 2, 0, 8))
            self.assertEqual(metrics[9:14], (2, 4, 8, 8, 0))
            expected = {(1, 0), (0, 1), (2, 1), (0, 2), (1, 2), (2, 2)}
            expected |= {(4, 0), (5, 0), (6, 0), (5, 1), (4, 2), (5, 2), (6, 2)}
            self.assertEqual(set(machine.pixels), {(x, y, 7) for x, y in expected})
            self.assertEqual(len(machine.pixels), 13)
            machine.pixels.clear()
            status, metrics = machine.draw(b"A\xf0\x9f")
            self.assertEqual(status, -1)
            self.assertEqual(metrics, (56,) + (0xA5A5A5A5,) * 13)
            self.assertEqual(machine.pixels, [])
            machine.uc.mem_write(RECT, words(20, -1, -1, 4, 3))
            status, _ = machine.draw(b"A")
            self.assertEqual(status, 0)
            self.assertEqual(set(machine.pixels), {(1, 0, 7), (0, 1, 7), (1, 1, 7)})
            # The real adapter must never send reserved packed codes to the
            # original pixel callback. Exercise every logical shade with ink
            # in each of the three destination positions, not just black.
            codes = (0, 0, 2, 2, 4, 4, 7, 7)
            for shade, code in enumerate(codes):
                machine.uc.mem_write(STYLE, words(20, 1, shade, 0, 0))
                for origin in range(3):
                    machine.pixels.clear()
                    machine.uc.mem_write(RECT, words(20, origin, 0, 256 - origin, 127))
                    status, _ = machine.draw(b"A")
                    self.assertEqual(status, 0)
                    self.assertEqual({p[2] for p in machine.pixels}, {code})
                    self.assertEqual({p[0] % 3 for p in machine.pixels}, {0, 1, 2})
            self.assertGreaterEqual(machine.lowest_sp, STACK + 0xFFF0 - 2048)


class TextMixedContracts(TextArmContracts):
    mixed = True


if __name__ == "__main__":
    unittest.main()
