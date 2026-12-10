#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Execute copied-object serialization and rollback contracts on ARM926."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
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

HERE = Path(__file__).resolve().parent
ROOT = Path(
    os.environ.get(
        "ASPEX_SOURCE",
        HERE.parent / "aspex-sdk-snapshot"
        if (HERE.parent / "aspex-sdk-snapshot").is_dir()
        else HERE.parents[2],
    )
).resolve()
STACK, STACK_BYTES, RETURN = 0x3000000, 16384, 0x4000000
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


def compile_command(
    output: Path, compiler: Path, *, thumb: bool = False, ui: bool = False
) -> list[str]:
    sysroot = compiler.resolve().parents[1]
    sources = [
        HERE / "objects.c",
        ROOT / "sdk/src/ax_object_reader.c",
        HERE / ("objects_ui_fixture.c" if ui else "objects_test.c"),
    ]
    if not ui:
        sources.append(HERE / "objects_backing_test.c")
    if ui:
        sources += [
            HERE / "ui.c",
            HERE / "notebook.c",
            HERE / "format.c",
            HERE.parent / "eigenmath-port/history.c",
        ]
        sources += [
            ROOT / "sdk/src" / name
            for name in (
                "ax_softgfx.c",
                "ax_font.c",
                "ax_ui.c",
                "ax_mathui.c",
                "ax_mathdoc.c",
                "ax_mathedit.c",
                "ax_mathlayout.c",
                "paged.c",
                "paged_api.c",
            )
        ]
    entry = "cas_objects_ui_test" if ui else "cas_objects_test"
    return [
        str(compiler),
        "-mcpu=arm926ej-s",
        "-mthumb" if thumb else "-marm",
        "-mfloat-abi=soft",
        "-Os",
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-ffreestanding",
        "-fno-builtin",
        "-ffunction-sections",
        "-fdata-sections",
        "-nostdlib",
        "-isystem",
        str(sysroot / "include/newlib"),
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        "-I" + str(HERE.parent / "eigenmath-port"),
        *map(str, sources),
        "-Wl,--gc-sections,-Ttext=0x1000000,-e," + entry + ",--build-id=none,-z,max-page-size=4",
        "-L" + str(sysroot / "lib/arm-none-eabi/newlib"),
        "-Wl,--start-group",
        "-lc",
        "-lgcc",
        "-Wl,--end-group",
        "-o",
        str(output),
    ]


def check(path: Path, *, thumb: bool, ui: bool = False) -> dict[str, object]:
    machine = cast(Callable[[int, int], Machine], Uc)(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        low = min(int(s["p_vaddr"]) for s in segments) & ~4095
        high = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(low, ((high + 4095) & ~4095) - low)
        writable = []
        for segment in segments:
            start = int(segment["p_vaddr"])
            machine.mem_write(start, bytes(segment.data()))
            if int(segment["p_flags"]) & 2:
                writable.append((start, start + int(segment["p_memsz"])))
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {str(s.name): int(s["st_value"]) for s in table.iter_symbols()}
    machine.mem_map(STACK, STACK_BYTES)
    machine.mem_write(STACK, b"\xa5" * STACK_BYTES)
    machine.mem_map(RETURN, 4096)

    def write(uc: Machine, access: int, address: int, size: int, value: int, user: object) -> None:
        del uc, access, value, user
        assert STACK <= address <= STACK + STACK_BYTES - size or any(
            a <= address <= b - size for a, b in writable
        ), (hex(address), size)

    machine.hook_add(UC_HOOK_MEM_WRITE, write, begin=low, end=((high + 4095) & ~4095) - 1)
    machine.hook_add(UC_HOOK_MEM_WRITE, write, begin=RETURN, end=RETURN + 4095)
    preserved = [0xABC00000 + i for i in range(len(SAVED))]
    for register, value in zip(SAVED, preserved, strict=True):
        machine.reg_write(register, value)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, STACK + STACK_BYTES)
    machine.reg_write(UC_ARM_REG_LR, RETURN)
    entry = "cas_objects_ui_test" if ui else "cas_objects_test"
    # Each import now traverses an additional real Tools row. A bounded Thumb
    # trace at 100M reached check 21 with zero faults; it completed check 26
    # below 120M. Keep a finite allowance for those added complete redraws.
    machine.emu_start(symbols[entry] | int(thumb), RETURN, count=140000000 if ui else 5000000)
    assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "Object contract instruction budget exhausted"
    assert machine.reg_read(UC_ARM_REG_R0) == 0, (
        f"Object contract failed at C line {machine.reg_read(UC_ARM_REG_R0)} "
        f"(ui={ui}, thumb={thumb}, elf={path.name})"
    )
    assert machine.reg_read(UC_ARM_REG_SP) == STACK + STACK_BYTES
    assert not machine.reg_read(UC_ARM_REG_CPSR) & 0x20
    assert [machine.reg_read(r) for r in SAVED] == preserved
    checks = int.from_bytes(machine.mem_read(symbols["cas_objects_checks"], 4), "little")
    assert checks >= (28 if ui else 328)
    stack = machine.mem_read(STACK, STACK_BYTES)
    first = next(i for i, value in enumerate(stack) if value != 0xA5)
    assert first >= 32
    return {
        "status": "PASS",
        "isa": "thumb" if thumb else "arm",
        "ui": ui,
        "checks": checks,
        "elf_sha256": digest(path),
        "stack_reserved_bytes": STACK_BYTES,
        "maximum_stack_written_bytes": STACK_BYTES - first,
        "stack_balanced": True,
        "callee_registers_preserved": True,
        "hardware_io": False,
        "original_os_execution": False,
        "provider": "synthetic ID9 v1/v2; production UI/serializer and bounded SDK reader executed",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--toolchain-prefix",
        default=os.environ.get(
            "CROSS_COMPILE", str(ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-")
        ),
    )
    args = parser.parse_args()
    output = args.out.resolve()
    if output == ROOT or (ROOT in output.parents and not output.is_relative_to(ROOT / "build")):
        parser.error("output must be outside the repository or under build/")
    compiler = shutil.which(args.toolchain_prefix + "gcc")
    if not compiler:
        raise RuntimeError("The pinned ARM compiler is required")
    output.mkdir(parents=True, exist_ok=True)
    commands, records = [], []
    for ui in (False, True):
        for thumb in (False, True):
            elf = output / (
                "objects-" + ("ui-" if ui else "") + ("thumb.elf" if thumb else "arm.elf")
            )
            command = compile_command(elf, Path(compiler), thumb=thumb, ui=ui)
            subprocess.run(command, check=True)
            commands.append(command)
            records.append(check(elf, thumb=thumb, ui=ui))
    inputs = [
        HERE / name
        for name in (
            "objects.c",
            "objects.h",
            "objects_test.c",
            "objects_backing_test.c",
            "check_objects.py",
            "objects_ui_fixture.c",
            "ui.c",
            "format.c",
            "format.h",
            "phase.h",
        )
    ]
    inputs += [
        ROOT / name
        for name in (
            "services/include/aspex.h",
            "sdk/include/aspex_objects.h",
            "sdk/include/aspex_services.h",
            "sdk/src/ax_softgfx.c",
            "sdk/src/ax_font.c",
            "sdk/src/ax_ui.c",
            "sdk/src/ax_object_reader.c",
            "sdk/src/ax_mathui.c",
            "sdk/src/ax_mathdoc.c",
            "sdk/src/ax_mathedit.c",
            "sdk/src/ax_mathlayout.c",
        )
    ]
    inputs += list((ROOT / "sdk/include").glob("*.h"))
    inputs += [HERE.parent / "eigenmath-port" / name for name in ("history.c", "history.h")]
    receipt = {
        "schema": "aspex.cas.original-object-contract.v1",
        "status": "PASS",
        "cases": records,
        "commands": commands,
        "compiler_sha256": digest(Path(compiler)),
        "sources": {str(p): digest(p) for p in sorted(set(inputs))},
    }
    (output / "contract.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
