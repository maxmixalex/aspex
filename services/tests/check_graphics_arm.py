#!/usr/bin/env python3
"""Build and execute the batch graphics C contract as ARM926 instructions.

The broker and buffers are owned fixture objects. No firmware, model, device,
LCD registers, original scheduler, or real display acceptance is involved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)
from unicorn.unicorn import Uc

ROOT = Path(__file__).resolve().parents[2]
STACK, STACK_BYTES, STOP = 0x3000000, 65536, 0x4000000


class GraphicsMachine(Protocol):
    """Typed boundary for Unicorn's integer ARM memory-hook subset."""

    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytearray: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def hook_add(
        self,
        kind: int,
        callback: Callable[[GraphicsMachine, int, int, int, int, object], None],
        *,
        begin: int = 1,
        end: int = 0,
    ) -> int: ...
    def emu_start(self, begin: int, until: int, *, count: int = 0) -> None: ...


create_machine = cast(Callable[[int, int], GraphicsMachine], Uc)


def run(command: list[str]) -> None:
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)


def build(output: Path, compiler: str) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    tracked = (
        "services/tests/check_graphics_arm.py",
        "services/include/aspex.h",
        "services/include/stock_services.h",
        "services/include/graphics_services.h",
        "services/include/graphics19148.h",
        "services/include/lcd19148.h",
        "sdk/include/aspex_graphics_service.h",
        "services/src/graphics.c",
        "services/src/graphics19148.c",
        "services/src/resources.c",
        "integration/support.c",
        "services/tests/graphics_test.c",
    )
    source_hashes = {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in tracked
    }
    flags = [
        "-mcpu=arm926ej-s",
        "-marm",
        "-mfloat-abi=soft",
        "-std=c11",
        "-Os",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-pic",
        "-fno-pie",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-fno-stack-protector",
        "-ffunction-sections",
        "-fdata-sections",
        "-fstack-usage",
        "-DAX_GRAPHICS_ARM_FIXTURE",
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
    ]
    sources = [
        ROOT / name
        for name in (
            "services/src/graphics.c",
            "services/src/graphics19148.c",
            "services/src/resources.c",
            "integration/support.c",
            "services/tests/graphics_test.c",
        )
    ]
    objects = []
    commands = []
    for source in sources:
        target = output / (source.stem + ".o")
        command = [compiler, *flags, "-c", str(source), "-o", str(target)]
        run(command)
        commands.append(command)
        objects.append(target)
    linker = output / "fixture.ld"
    linker.write_text(
        "ENTRY(fixture_run)\nSECTIONS { . = 0x01000000; .text : { *(.text*) } .rodata : { *(.rodata*) } .data : { *(.data*) } .bss : { *(.bss*) *(COMMON) } /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) } }\n"
    )
    elf = output / "graphics-contract.elf"
    command = [
        compiler,
        *flags[:3],
        "-nostdlib",
        "-Wl,--gc-sections,--build-id=none",
        "-Wl,-T," + str(linker),
        *map(str, objects),
        "-lgcc",
        "-o",
        str(elf),
    ]
    run(command)
    commands.append(command)
    (output / "commands.json").write_text(json.dumps(commands, indent=2) + "\n")
    if source_hashes != {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in tracked
    }:
        raise RuntimeError("Graphics contract sources changed during build")
    (output / "build.json").write_text(
        json.dumps({"commands": commands, "source_sha256": source_hashes}, indent=2) + "\n"
    )
    return elf


def machine_for(elf_path: Path) -> tuple[GraphicsMachine, dict[str, int]]:
    machine = create_machine(UC_ARCH_ARM, UC_MODE_ARM)
    with elf_path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        low = min(int(s["p_vaddr"]) for s in segments) & ~4095
        high = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(low, (high + 4095) // 4096 * 4096 - low)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), segment.data())
        symbol_section = elf.get_section_by_name(".symtab")
        if not isinstance(symbol_section, SymbolTableSection):
            raise TypeError("ELF symbol table is required")
        symbols = {s.name: int(s["st_value"]) for s in symbol_section.iter_symbols()}
    machine.mem_map(STACK, STACK_BYTES)
    machine.mem_write(STACK, b"\xa5" * STACK_BYTES)
    machine.mem_map(STOP, 4096)
    return machine, symbols


def invoke(
    machine: GraphicsMachine, entry: int, args: tuple[int, ...] = (), limit: int = 300000000
) -> int:
    if len(args) > 4:
        raise ValueError("Fixture calls accept at most four integer register arguments")
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, STACK + STACK_BYTES - 16)
    machine.reg_write(UC_ARM_REG_LR, STOP)
    for register, value in zip(
        (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args, strict=False
    ):
        machine.reg_write(register, value & 0xFFFFFFFF)
    machine.emu_start(entry, STOP, count=limit)
    if machine.reg_read(UC_ARM_REG_PC) != STOP:
        raise RuntimeError("ARM instruction budget exhausted")
    return machine.reg_read(UC_ARM_REG_R0)


def check(elf: Path) -> dict[str, object]:
    machine, symbols = machine_for(elf)
    writes: list[int] = []
    child = symbols["prefix"] + 24

    def written(
        uc: GraphicsMachine, access: int, address: int, size: int, value: int, user: object
    ) -> None:
        if address == child:
            writes.append(value)

    machine.hook_add(UC_HOOK_MEM_WRITE, written, begin=child, end=child + 3)
    result = invoke(machine, symbols["fixture_run"])

    def word(name: str) -> int:
        return int.from_bytes(machine.mem_read(symbols[name], 4), "little")

    assert result == 0, {"result": result, "failure_line": word("fixture_failure")}
    assert writes[0] == 0xDEADBEEF
    assert len(writes) > 1 and len(writes[1:]) % 2 == 0
    assert all(writes[i : i + 2] == [0, 0xDEADBEEF] for i in range(1, len(writes), 2))
    assert word("fixture_gray8_positions") == 256 * 3
    stack = bytes(machine.mem_read(STACK, STACK_BYTES))
    first = next(i for i, value in enumerate(stack) if value != 0xA5)
    return {
        "status": "passed",
        "arm926_instruction_execution": True,
        "checks": word("fixture_checks"),
        "random_clipped_blits": word("fixture_random_cases"),
        "gray8_packed_positions_checked": word("fixture_gray8_positions"),
        "child_clear_restore_pairs": (len(writes) - 1) // 2,
        "stack_written_bytes": STACK_BYTES - 16 - first,
        "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "display_levels_verified": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default=os.environ.get("ARM_CC", "arm-none-eabi-gcc"))
    parser.add_argument("--out", type=Path, default=ROOT / "build/graphics-arm")
    args = parser.parse_args()
    record = check(build(args.out.resolve(), args.compiler))
    (args.out / "result.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record))


if __name__ == "__main__":
    main()
