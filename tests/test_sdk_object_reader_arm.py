"""Execute the bounded reader's public synthetic contracts as real ARM code."""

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
from unicorn import UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)
from unicorn.unicorn import Uc

from tests.test_text_services_arm import ArmEngine
from tests.test_text_services_arm import build_command as reference_command

ROOT = Path(__file__).resolve().parents[1]
STACK, RETURN = 0x3000000, 0x4000000


def build_command(elf: Path, base: int = 0x1000000) -> list[str]:
    reference = reference_command(elf)
    return [
        reference[0],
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
        "-ffunction-sections",
        "-fdata-sections",
        "-fstack-usage",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-nostdlib",
        f"-Wl,--gc-sections,-Ttext={base:#x},-e,ax_object_reader_test",
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        str(ROOT / "sdk/src/ax_object_reader.c"),
        str(ROOT / "sdk/tests/object_reader_test.c"),
        next(argument for argument in reference if argument.endswith("/libc.a")),
        "-lgcc",
        "-o",
        str(elf),
    ]


def measure(elf: Path, base: int) -> dict[str, int]:
    engine = cast(Callable[[int, int], ArmEngine], Uc)(UC_ARCH_ARM, UC_MODE_ARM)
    engine.mem_map(base, 0x100000)
    engine.mem_map(STACK, 0x4000)
    engine.mem_map(RETURN, 0x1000)
    with elf.open("rb") as stream:
        image = ELFFile(stream)
        for section in image.iter_sections():
            if section["sh_flags"] & 2 and section["sh_type"] != "SHT_NOBITS":
                engine.mem_write(section["sh_addr"], section.data())
        table = image.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
    stack = STACK + 0x3000
    canary = b"bounded-reader!!"
    engine.mem_write(stack, canary)
    engine.mem_write(stack - 8192, canary)
    saved = (
        UC_ARM_REG_R4,
        UC_ARM_REG_R5,
        UC_ARM_REG_R6,
        UC_ARM_REG_R7,
        UC_ARM_REG_R8,
        UC_ARM_REG_R9,
        UC_ARM_REG_R10,
        UC_ARM_REG_R11,
    )
    for i, register in enumerate(saved):
        engine.reg_write(register, 0xACED0000 + i)
    engine.reg_write(UC_ARM_REG_SP, stack)
    engine.reg_write(UC_ARM_REG_LR, RETURN)
    engine.emu_start(symbols["ax_object_reader_test"], RETURN, count=30_000_000)
    failure = struct.unpack("<I", engine.mem_read(symbols["ax_object_reader_test_failure"], 4))[0]
    assert not failure, f"ARM reader contract failed at line {failure}"
    assert engine.reg_read(UC_ARM_REG_PC) == RETURN
    assert engine.reg_read(UC_ARM_REG_R0) == 0
    assert engine.reg_read(UC_ARM_REG_SP) == stack
    assert bytes(engine.mem_read(stack, len(canary))) == canary
    assert bytes(engine.mem_read(stack - 8192, len(canary))) == canary
    for i, register in enumerate(saved):
        assert engine.reg_read(register) == 0xACED0000 + i
    return {"base": base, "status": 0, "stack_guard_bytes": 8192, "failure": failure}


class ObjectReaderArm(unittest.TestCase):
    def test_two_independent_arm_addresses_and_abi(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-object-reader-arm-") as temporary:
            for base in (0x1000000, 0x1800000):
                with self.subTest(base=hex(base)):
                    elf = Path(temporary) / f"reader-{base:x}.elf"
                    try:
                        command = build_command(elf, base)
                    except FileNotFoundError as error:
                        self.skipTest(str(error))
                    built = subprocess.run(command, capture_output=True, text=True, check=False)
                    self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                    self.assertEqual(measure(elf, base)["status"], 0)


if __name__ == "__main__":
    unittest.main()
