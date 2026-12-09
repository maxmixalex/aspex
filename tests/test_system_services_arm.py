"""Run scoped service and restricted archive queries as ARM/Thumb instructions.

The production resource/text/query code uses the same synthetic boundaries as
the host sanitizer suite. No original firmware, scheduler or device is used.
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

from integration.build_runtime import source_compiler_flags
from tests.test_system_services import compile_command as host_command
from tests.test_text_services_arm import ArmEngine
from tests.test_text_services_arm import build_command as text_command

ROOT = Path(__file__).resolve().parents[1]
STACK, RETURN = 0x3000000, 0x4000000
SAVED = (
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
)
GLUE = """#include <stddef.h>
volatile unsigned ax_system_services_failure;
static union { unsigned long long align; unsigned char bytes[256]; } arena;
static unsigned allocated;
__attribute__((noreturn)) void __assert_func(const char *file, int line,
                                           const char *function, const char *expression) {
  (void)file; (void)function; (void)expression;
  ax_system_services_failure = (unsigned)line;
  for (;;) __asm__ volatile ("" ::: "memory");
}
void *malloc(size_t bytes) {
  if (allocated || bytes > sizeof(arena.bytes)) return 0;
  allocated = 1;
  return arena.bytes;
}
void free(void *pointer) {
  if (pointer != arena.bytes || !allocated)
    __assert_func(__FILE__, __LINE__, "free", "exact synthetic allocation");
  allocated = 0;
}
"""


def build(elf: Path, base: int, instruction_set: str) -> None:
    reference = text_command(elf)
    compiler = reference[0]
    libc = next(value for value in reference if value.endswith("/libc.a"))
    flags = [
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
        "-Wall",
        "-Wextra",
        "-Werror",
        "-DASPEX_EXPERIMENTAL_SERVICES=1",
        "-DASPEX_EXPERIMENTAL_THREADS=1",
        "-isystem" + str(Path(compiler).resolve().parents[1] / "include/newlib"),
        *["-I" + str(ROOT / path) for path in ("services/include", "sdk/include", "integration")],
    ]
    sources = [Path(value) for value in host_command(elf, True) if value.endswith(".c")]
    glue = elf.parent / "freestanding.c"
    glue.write_text(GLUE)
    objects = []
    for index, source in enumerate([*sources, glue]):
        output = elf.parent / f"{instruction_set}-{index}.o"
        relative = str(source.relative_to(ROOT)) if source.is_relative_to(ROOT) else "fixture.c"
        subprocess.run(
            [
                compiler,
                *source_compiler_flags(relative, instruction_set, flags),
                "-c",
                str(source),
                "-o",
                str(output),
            ],
            check=True,
            capture_output=True,
        )
        objects.append(str(output))
    subprocess.run(
        [
            compiler,
            "-mcpu=arm926ej-s",
            "-marm",
            "-mfloat-abi=soft",
            "-nostdlib",
            f"-Wl,--gc-sections,-Ttext={base:#x},-e,main",
            *objects,
            libc,
            "-lgcc",
            "-o",
            str(elf),
        ],
        check=True,
        capture_output=True,
    )


def execute(elf: Path, base: int) -> int:
    engine = cast(Callable[[int, int], ArmEngine], Uc)(UC_ARCH_ARM, UC_MODE_ARM)
    engine.mem_map(base, 0x100000)
    engine.mem_map(STACK, 0x10000)
    engine.mem_map(RETURN, 0x1000)
    with elf.open("rb") as stream:
        image = ELFFile(stream)
        for section in image.iter_sections():
            if section["sh_flags"] & 2 and section["sh_type"] != "SHT_NOBITS":
                engine.mem_write(section["sh_addr"], section.data())
        table = image.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
    stack = STACK + 0xFFF0
    lowest = stack

    def step(uc: ArmEngine, address: int, size: int, user: object) -> None:
        del address, size, user
        nonlocal lowest
        lowest = min(lowest, int(uc.reg_read(UC_ARM_REG_SP)))

    engine.hook_add(UC_HOOK_CODE, step)
    canary = b"archive-scope!!!"
    for address in (stack, stack - 16384):
        engine.mem_write(address, canary)
    for index, register in enumerate(SAVED):
        engine.reg_write(register, 0xAFC00000 + index)
    engine.reg_write(UC_ARM_REG_SP, stack)
    engine.reg_write(UC_ARM_REG_LR, RETURN)
    engine.emu_start(symbols["main"], RETURN, count=2_000_000)
    failure = struct.unpack("<I", engine.mem_read(symbols["ax_system_services_failure"], 4))[0]
    assert not failure, f"Scoped service ARM contract failed at C line {failure}"
    assert engine.reg_read(UC_ARM_REG_PC) == RETURN and engine.reg_read(UC_ARM_REG_R0) == 0
    assert engine.reg_read(UC_ARM_REG_SP) == stack and lowest > stack - 16384
    for address in (stack, stack - 16384):
        assert bytes(engine.mem_read(address, len(canary))) == canary
    for index, register in enumerate(SAVED):
        assert engine.reg_read(register) == 0xAFC00000 + index
    return stack - lowest


class ScopedServicesArm(unittest.TestCase):
    def test_archive_filter_and_scope_contract_on_both_instruction_profiles(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-scoped-services-arm-") as temporary:
            for base, instruction_set in ((0x1000000, "arm"), (0x1800000, "arm-thumb-v5tej")):
                with self.subTest(base=hex(base), instruction_set=instruction_set):
                    elf = Path(temporary) / f"services-{base:x}.elf"
                    try:
                        build(elf, base, instruction_set)
                    except FileNotFoundError as error:
                        self.skipTest(str(error))
                    except subprocess.CalledProcessError as error:
                        self.fail(error.stderr.decode())
                    self.assertLess(execute(elf, base), 16384)


if __name__ == "__main__":
    unittest.main()
