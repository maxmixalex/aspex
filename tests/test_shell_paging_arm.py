"""Count public Shell Thumb instructions over a synthetic 44-entry directory.

This fixture never loads firmware, a device model, USB or real storage. Counts
separate synthetic directory/allocation callbacks from Shell and loop-driver
instructions. Rendering, AXF preview and real filesystem backend cost are absent;
these are operation counts, not calculator latency measurements.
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
from tests.test_text_services_arm import build_command as text_build_command

ROOT = Path(__file__).resolve().parents[1]
CODE, STACK, RETURN = 0x1000000, 0x3000000, 0x4000000
COUNT_FIELDS = (
    "opens",
    "reads",
    "closes",
    "allocated",
    "live",
    "released",
    "shell_bytes",
    "entry_bytes",
    "first",
    "selected_row",
    "rows",
    "count",
    "status",
)


def build_command(elf: Path, source: Path | None = None) -> list[str]:
    reference = text_build_command(elf)
    return [
        reference[0],
        "-mcpu=arm926ej-s",
        "-mthumb",
        "-mthumb-interwork",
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
        f"-Wl,--gc-sections,-Ttext={CODE:#x},-e,ax_fixture_shell_paging",
        *([f'-DAX_SHELL_SOURCE="{source}"'] if source else []),
        *(
            "-I" + str(ROOT / path)
            for path in ("services/include", "runtime/include", "sdk/include")
        ),
        str(ROOT / "runtime/tests/shell_paging_fixture.c"),
        *(
            str(ROOT / "runtime/src" / name)
            for name in ("shell_locale.c", "shell_strings_en.c", "shell_strings_zh_cn.c")
        ),
        next(argument for argument in reference if argument.endswith("/libc.a")),
        "-lgcc",
        "-o",
        str(elf),
    ]


def measure(elf: Path, flags: int) -> dict[str, int]:
    engine = cast(Callable[[int, int], ArmEngine], Uc)(UC_ARCH_ARM, UC_MODE_ARM)
    for address, size in ((CODE, 0x100000), (STACK, 0x10000), (RETURN, 0x1000)):
        engine.mem_map(address, size)
    with elf.open("rb") as stream:
        image = ELFFile(stream)
        for section in image.iter_sections():
            if section["sh_flags"] & 2 and section["sh_type"] != "SHT_NOBITS":
                engine.mem_write(section["sh_addr"], section.data())
        symbols = image.get_section_by_name(".symtab")
        assert isinstance(symbols, SymbolTableSection)
        addresses = {symbol.name: int(symbol["st_value"]) for symbol in symbols.iter_symbols()}
    instructions = 0
    callback_instructions = 0
    callback_return = 0
    callbacks = {
        addresses[name] & ~1
        for name in ("paging_open", "paging_read", "paging_close", "paging_alloc", "paging_free")
    }

    def count(uc: ArmEngine, address: int, size: int, user: object) -> None:
        del size, user
        nonlocal instructions, callback_instructions, callback_return
        instructions += 1
        if callback_return == address:
            callback_return = 0
        if address in callbacks:
            callback_return = int(uc.reg_read(UC_ARM_REG_LR)) & ~1
        if callback_return:
            callback_instructions += 1

    engine.hook_add(UC_HOOK_CODE, count)
    stack = STACK + 0xFFF0
    canary = bytes.fromhex("f03a6c95" * 4)
    engine.mem_write(stack, canary)
    engine.mem_write(stack - 0x1000, canary)
    preserved = (
        UC_ARM_REG_R4,
        UC_ARM_REG_R5,
        UC_ARM_REG_R6,
        UC_ARM_REG_R7,
        UC_ARM_REG_R8,
        UC_ARM_REG_R9,
        UC_ARM_REG_R10,
        UC_ARM_REG_R11,
    )
    for index, register in enumerate(preserved):
        engine.reg_write(register, 0xC0DE0000 + index)
    engine.reg_write(UC_ARM_REG_SP, stack)
    engine.reg_write(UC_ARM_REG_LR, RETURN)
    engine.reg_write(UC_ARM_REG_R0, flags)
    engine.emu_start(addresses["ax_fixture_shell_paging"], RETURN, count=10_000_000)
    assert engine.reg_read(UC_ARM_REG_PC) == RETURN
    assert engine.reg_read(UC_ARM_REG_SP) == stack
    assert bytes(engine.mem_read(stack, len(canary))) == canary
    assert bytes(engine.mem_read(stack - 0x1000, len(canary))) == canary
    for index, register in enumerate(preserved):
        assert engine.reg_read(register) == 0xC0DE0000 + index
    values = struct.unpack("<13I", engine.mem_read(addresses["ax_paging_counts"], 52))
    return dict(
        zip(COUNT_FIELDS, values, strict=True),
        instructions=instructions,
        synthetic_callback_instructions=callback_instructions,
        shell_and_driver_instructions=instructions - callback_instructions,
        selected=int(engine.reg_read(UC_ARM_REG_R0)),
    )


class ShellPagingArm(unittest.TestCase):
    def test_adjacent_page_reuse_and_optional_allocation_failure(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-shell-paging-") as temporary:
            elf = Path(temporary) / "paging.elf"
            try:
                command = build_command(elf)
            except FileNotFoundError as error:
                self.skipTest(str(error))
            compiled = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            for order in range(3):
                with self.subTest(enumeration_order=order):
                    cached, fallback = measure(elf, order), measure(elf, order | 4)
                    for counts, scans in ((cached, 5), (fallback, 9)):
                        self.assertEqual(counts["opens"], scans)
                        self.assertEqual(counts["closes"], scans)
                        self.assertEqual(counts["reads"], scans * 45)
                        self.assertEqual(counts["status"], 0)
                        self.assertEqual(counts["selected"], 41)
                        self.assertEqual(counts["first"], 40)
                        self.assertEqual(counts["selected_row"], 1)
                        self.assertEqual(counts["rows"], 4)
                        self.assertEqual(counts["count"], 44)
                        self.assertEqual(counts["live"], 0)
                        self.assertEqual(counts["allocated"], counts["released"])
                    self.assertEqual(cached["allocated"], 7 * cached["entry_bytes"] + 12)
                    self.assertEqual(fallback["allocated"], 0)
                    self.assertLess(cached["instructions"], fallback["instructions"])


if __name__ == "__main__":
    unittest.main()
