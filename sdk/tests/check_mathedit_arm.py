#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the optional natural math editor on ARM926 and Thumb with guarded stacks."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)
from unicorn.unicorn import Uc

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from sdk.build_libraries import FLAGS

STACK, STACK_BYTES, RETURN = 0x3000000, 16384, 0x4000000
SOURCES = (
    "sdk/src/ax_mathui.c",
    "sdk/src/ax_mathdoc.c",
    "sdk/src/ax_mathedit.c",
    "sdk/src/ax_mathlayout.c",
    "sdk/tests/mathedit_arm_fixture.c",
)
INPUTS = (
    *SOURCES,
    "sdk/include/ax_mathui.h",
    "sdk/include/ax_mathdoc.h",
    "sdk/include/ax_mathedit.h",
    "sdk/build_libraries.py",
    "sdk/tests/check_mathedit_arm.py",
)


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


class Machine(Protocol):
    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytes: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def emu_start(self, begin: int, until: int, *, count: int) -> None: ...
    def hook_add(
        self, kind: int, callback: Callable[..., None], *, begin: int = 1, end: int = 0
    ) -> int: ...


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compile_command(output: Path, compiler: Path, *, thumb: bool = False) -> list[str]:
    """Exact maintained compiler command, also consumed by the quality database."""
    toolroot = compiler.resolve().parents[1]
    flags = ["-mthumb" if thumb and flag == "-marm" else flag for flag in FLAGS]
    return [
        str(compiler),
        *flags,
        "-nostdlib",
        "-isystem",
        str(toolroot / "include/newlib"),
        *[str(ROOT / source) for source in SOURCES],
        "-Wl,--gc-sections,-Ttext=0x1000000,-e,axme_contract_entry,--build-id=none,-z,max-page-size=4",
        "-L" + str(toolroot / "lib/arm-none-eabi/newlib"),
        "-Wl,--start-group",
        "-lc",
        "-lgcc",
        "-Wl,--end-group",
        "-o",
        str(output),
    ]


def check(elf_path: Path, *, thumb: bool) -> dict[str, object]:
    create = cast(Callable[[int, int], Machine], Uc)
    machine = create(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    with elf_path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        low = min(int(s["p_vaddr"]) for s in segments) & ~4095
        high = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(low, ((high + 4095) & ~4095) - low)
        writable = []
        for segment in segments:
            address = int(segment["p_vaddr"])
            machine.mem_write(address, bytes(segment.data()))
            if int(segment["p_flags"]) & 2:
                writable.append((address, address + int(segment["p_memsz"])))
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {str(s.name): int(s["st_value"]) for s in table.iter_symbols()}
        image_bytes = sum(
            int(s["sh_size"])
            for s in elf.iter_sections()
            if int(s["sh_flags"]) & 2 and s["sh_type"] != "SHT_NOBITS"
        )
        bss_bytes = sum(
            int(s["sh_size"])
            for s in elf.iter_sections()
            if int(s["sh_flags"]) & 2 and s["sh_type"] == "SHT_NOBITS"
        )
    machine.mem_map(STACK, STACK_BYTES)
    machine.mem_write(STACK, b"\xa5" * STACK_BYTES)
    machine.mem_map(RETURN, 4096)
    writes = 0

    def failed(uc: Machine, address: int, size: int, user: object) -> None:
        del address, size, user
        raise AssertionError(
            f"Production ARM oracle assertion failed at C line {uc.reg_read(UC_ARM_REG_R1)}"
        )

    def write(uc: Machine, access: int, address: int, size: int, value: int, user: object) -> None:
        del uc, access, value, user
        nonlocal writes
        assert (address >= STACK and address + size <= STACK + STACK_BYTES) or any(
            a <= address and address + size <= b for a, b in writable
        ), (hex(address), size)
        writes += 1

    machine.hook_add(
        UC_HOOK_CODE,
        failed,
        begin=symbols["__assert_func"] & ~1,
        end=(symbols["__assert_func"] & ~1) + 1,
    )
    # The stack has unmapped guard pages. Check the complete mapped image
    # (including trailing page padding) and return page; all other addresses
    # are unmapped. Avoid a Python callback for every valid stack spill.
    machine.hook_add(UC_HOOK_MEM_WRITE, write, begin=low, end=((high + 4095) & ~4095) - 1)
    machine.hook_add(UC_HOOK_MEM_WRITE, write, begin=RETURN, end=RETURN + 4095)
    preserved = [0xABC00000 + i for i in range(len(SAVED))]
    for register, value in zip(SAVED, preserved, strict=True):
        machine.reg_write(register, value)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, STACK + STACK_BYTES)
    machine.reg_write(UC_ARM_REG_LR, RETURN)
    machine.emu_start(symbols["axme_contract_entry"] | int(thumb), RETURN, count=600000000)
    assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "Bounded instruction budget exhausted"
    assert machine.reg_read(UC_ARM_REG_R0) == 0
    assert not machine.reg_read(UC_ARM_REG_CPSR) & 0x20, "ARM return state changed"
    assert machine.reg_read(UC_ARM_REG_SP) == STACK + STACK_BYTES
    assert [machine.reg_read(r) for r in SAVED] == preserved
    result = struct.unpack("<6I", bytes(machine.mem_read(symbols["axme_contract_result"], 24)))
    assert result[0] == 0x41584D45 and result[1] == 24 and result[3:] == (0, 42, 44), result
    stack = bytes(machine.mem_read(STACK, STACK_BYTES))
    first = next(i for i, value in enumerate(stack) if value != 0xA5)
    return {
        "status": "PASS",
        "isa": "thumb" if thumb else "arm",
        "elf_sha256": digest(elf_path),
        "image_bytes": image_bytes,
        "bss_bytes": bss_bytes,
        "stack_budget_bytes": STACK_BYTES,
        "maximum_stack_written_bytes": STACK_BYTES - first,
        "checked_image_write_operations": writes,
        "mathematical_structures": result[1],
        "peak_allocator_bytes": result[2],
        "outstanding_allocations": result[3],
        "node_bytes": result[4],
        "box_bytes": result[5],
        "long_exact_digits": 375,
        "placeholder_checkpoint": True,
        "undo_redo": True,
        "fixture_arena_bytes": 98304,
        "hardware_io": False,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "callee_registers_and_arm_return": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--toolchain-prefix", default=os.environ.get("CROSS_COMPILE", "arm-none-eabi-")
    )
    args = parser.parse_args()
    output = args.out.resolve()
    if output == ROOT or (ROOT in output.parents and not output.is_relative_to(ROOT / "build")):
        parser.error("output must be outside the repository or under build/")
    output.mkdir(parents=True, exist_ok=True)
    located = shutil.which(args.toolchain_prefix + "gcc")
    if not located:
        raise RuntimeError("The pinned ARM GCC toolchain is required")
    compiler = Path(located)
    commands, records = [], []
    for thumb in (False, True):
        elf = output / ("mathedit-thumb.elf" if thumb else "mathedit-arm.elf")
        command = compile_command(elf, compiler, thumb=thumb)
        subprocess.run(command, check=True, cwd=ROOT)
        commands.append(command)
        record = check(elf, thumb=thumb)
        records.append(record)
        print(json.dumps(record), flush=True)
    report = {
        "schema": "aspex.mathedit-arm-contract.v1",
        "status": "PASS",
        "directory": str(ROOT),
        "commands": commands,
        "source_sha256": {p: digest(ROOT / p) for p in INPUTS},
        "compiler_sha256": digest(compiler),
        "libc_sha256": digest(compiler.resolve().parents[1] / "lib/arm-none-eabi/newlib/libc.a"),
        "records": records,
        "runtime_linked": False,
    }
    (output / "contract.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
