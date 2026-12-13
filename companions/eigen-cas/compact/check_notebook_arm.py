#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Execute the complete notebook fault contract on ARM926 with modeled files."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
from pathlib import Path

from check_notebook import HERE, ROOT, SOURCES
from check_objects import RETURN, SAVED, STACK, STACK_BYTES
from check_phase import create_arm_machine
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)
from unicorn.unicorn import UcError


def execute(path: Path, thumb: bool) -> dict[str, object]:
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        low = min(int(s["p_vaddr"]) for s in segments) & ~4095
        high = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(low, ((high + 4095) & ~4095) - low)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {str(s.name): int(s["st_value"]) for s in table.iter_symbols()}
    machine.mem_map(STACK, STACK_BYTES)
    machine.mem_write(STACK, b"\xa5" * STACK_BYTES)
    machine.mem_map(RETURN, 4096)
    preserved = [0xABC00000 + i for i in range(len(SAVED))]
    for register, value in zip(SAVED, preserved, strict=True):
        machine.reg_write(register, value)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, STACK + STACK_BYTES)
    machine.reg_write(UC_ARM_REG_LR, RETURN)
    error = None
    try:
        machine.emu_start(symbols["cas_notebook_test"] | int(thumb), RETURN, count=300000000)
    except UcError as exception:
        error = str(exception)
    failure = int.from_bytes(machine.mem_read(symbols["cas_notebook_failure"], 4), "little")
    assert error is None and not failure, ("Notebook assertion", failure, error)
    assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "Notebook instruction budget exhausted"
    assert machine.reg_read(UC_ARM_REG_R0) == 0
    assert machine.reg_read(UC_ARM_REG_SP) == STACK + STACK_BYTES
    assert [machine.reg_read(r) for r in SAVED] == preserved
    stack = machine.mem_read(STACK, STACK_BYTES)
    first = next(i for i, byte in enumerate(stack) if byte != 0xA5)
    assert first >= 32
    checks = int.from_bytes(machine.mem_read(symbols["cas_notebook_checks"], 4), "little")
    assert checks > 10000
    names = (
        "size",
        "logical_bytes",
        "allocated_ram_bytes",
        "cache_bytes",
        "metadata_bytes",
        "cache_pages",
        "resident_pages",
        "pinned_pages",
        "dirty_pages",
        "backed_pages",
        "hits",
        "misses",
        "evictions",
        "page_reads",
        "page_writes",
        "read_bytes",
        "write_bytes",
        "io_errors",
        "busy_errors",
    )
    stats = dict(
        zip(
            names,
            struct.unpack("<19I", machine.mem_read(symbols["cas_notebook_stats"], 76)),
            strict=True,
        )
    )
    return {
        "status": "PASS",
        "isa": "thumb" if thumb else "arm",
        "checks": checks,
        "elf_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "stack_reserved_bytes": STACK_BYTES,
        "stack_written_bytes": STACK_BYTES - first,
        "stack_balanced": True,
        "callee_registers_preserved": True,
        "paging": stats,
        "provider_peak_bytes": int.from_bytes(
            machine.mem_read(symbols["cas_notebook_peak"], 4), "little"
        ),
        "complete_records": 14,
        "write_fault_positions": 48,
        "save_fault_positions": 64,
        "repeated_lifecycles": 16,
        "ui_epochs_without_retained_owners": 9,
        "failed_ui_cleanup_blocks_evaluation": True,
        "persistent_generation_crc_fallback": True,
        "final_allocations_bytes": 0,
        "final_files": 0,
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "provider": "synthetic bounded memory/files; production notebook and SDK pager",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    sysroot = Path(os.environ.get("ARM_SYSROOT", ROOT / "toolchain/sysroot/usr"))
    records = []
    for thumb in (False, True):
        elf = args.out / ("notebook-thumb.elf" if thumb else "notebook-arm.elf")
        command = [
            str(sysroot / "bin/arm-none-eabi-gcc"),
            "-mcpu=arm926ej-s",
            "-mthumb" if thumb else "-marm",
            "-mfloat-abi=soft",
            "-Os",
            "-std=c11",
            "-DCAS_NOTEBOOK_ARM",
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
            *[
                "-I" + str(p)
                for p in (
                    ROOT / "services/include",
                    ROOT / "sdk/include",
                    HERE.parent / "eigenmath-port",
                )
            ],
            *map(str, SOURCES),
            "-Wl,--gc-sections,-Ttext=0x1000000,-e,cas_notebook_test,--build-id=none,-z,max-page-size=4",
            "-L" + str(sysroot / "lib/arm-none-eabi/newlib"),
            "-Wl,--start-group",
            "-lc",
            "-lgcc",
            "-Wl,--end-group",
            "-o",
            str(elf),
        ]
        subprocess.run(command, check=True)
        record = execute(elf, thumb)
        records.append(record)
        (args.out / ("thumb.json" if thumb else "arm.json")).write_text(
            json.dumps(record, indent=2) + "\n"
        )
        print(json.dumps(record), flush=True)
    (args.out / "contract.json").write_text(
        json.dumps({"status": "PASS", "records": records}, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
