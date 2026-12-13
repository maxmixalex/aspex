#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check read-only variable phases with the matched actual ARM engine and loader."""

from __future__ import annotations

import argparse
import json
import struct
import subprocess
from pathlib import Path
from typing import Any

from check_capacity import SAVED, STACK_BYTES, sha
from check_engine import HERE, verify
from check_phase import ArmMachine, create_arm_machine
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)

FIELDS = (
    "budget",
    "mode",
    "fault",
    "status",
    "peak",
    "api_peak",
    "polls",
    "live",
    "files",
    "returned",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    names = (
        "binding_phase_contract.c",
        "phase_contract.c",
        "supervisor.c",
        "engine.c",
        "phase.h",
        "display_port.inc",
        "check_binding_phase.py",
    )
    verify(HERE, {name: receipt["companion_sources"]["compact/" + name] for name in names})
    verify(build / "resources", receipt["resources"])
    output = build / "binding-phase"
    output.mkdir(exist_ok=False)
    commands = json.loads((build / "commands.json").read_text())
    original_compile = next(c for c in commands if any(x.endswith("/phase_contract.c") for x in c))
    original_link = next(c for c in commands if any(x.endswith("/phase-contract.elf") for x in c))
    obj, elf_path = output / "fixture.o", output / "fixture.elf"
    compile_command = [
        str(HERE / "binding_phase_contract.c")
        if x.endswith("/phase_contract.c")
        else str(obj)
        if x.endswith("/phase_contract.o")
        else x
        for x in original_compile
    ]
    link_command = [
        str(elf_path)
        if x.endswith("/phase-contract.elf")
        else str(obj)
        if x.endswith("/phase_contract.o")
        else x.replace("--entry=cas_contract_entry", "--entry=cas_binding_phase_entry")
        for x in original_link
    ]
    subprocess.run(compile_command, check=True)
    subprocess.run(link_command, check=True)
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    with elf_path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        extent = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(0, (extent + 4095) & ~4095)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
    stack, stop = 0x3000000, 0x4000000
    machine.mem_map(stack, STACK_BYTES)
    machine.mem_write(stack, bytes([0xA5]) * STACK_BYTES)
    machine.mem_map(stop, 4096)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, stack + STACK_BYTES)
    machine.reg_write(UC_ARM_REG_LR, stop)
    for index, register in enumerate(SAVED):
        machine.reg_write(register, 0x12340000 + index)
    rows: list[dict[str, Any]] = []

    def scalar(name: str) -> int:
        return int.from_bytes(machine.mem_read(symbols[name], 4), "little")

    def checkpoint(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        del cpu, address, size, opaque
        count = scalar("binding_cases")
        if count != len(rows) + 1 or count > 38:
            raise ValueError("Binding fixture case order changed")
        raw = struct.unpack(
            "<9Ii", machine.mem_read(symbols["binding_records"] + (count - 1) * 40, 40)
        )
        row = dict(zip(FIELDS, raw, strict=True))
        row["output"] = (
            bytes(machine.mem_read(symbols["binding_outputs"] + (count - 1) * 160, 160))
            .split(b"\0", 1)[0]
            .decode()
        )
        rows.append(row)

    hook = machine.hook_add(
        UC_HOOK_CODE,
        checkpoint,
        begin=symbols["binding_checkpoint"],
        end=symbols["binding_checkpoint"],
    )
    try:
        machine.emu_start(symbols["cas_binding_phase_entry"], stop, count=1_000_000_000)
    finally:
        machine.hook_del(hook)
    result, failure = int(machine.reg_read(UC_ARM_REG_R0)), scalar("binding_failure")
    stack_data = bytes(machine.mem_read(stack, STACK_BYTES))
    first_written = next((i for i, value in enumerate(stack_data) if value != 0xA5), STACK_BYTES)
    evidence = {
        "schema": "aspex.binding-phase.v1",
        "build_sha256": sha(build / "build.json"),
        "resources": receipt["resources"],
        "elf_sha256": sha(elf_path),
        "commands": [compile_command, link_command],
        "result": result,
        "failure": failure,
        "cases": rows,
        "stack_touched_bytes": STACK_BYTES - first_written,
        "original_os_execution": False,
    }
    (output / "report.json").write_text(json.dumps(evidence, indent=2) + "\n")
    if (
        result
        or failure
        or len(rows) != 38
        or machine.reg_read(UC_ARM_REG_PC) != stop
        or machine.reg_read(UC_ARM_REG_SP) != stack + STACK_BYTES
        or any(
            machine.reg_read(register) != 0x12340000 + index for index, register in enumerate(SAVED)
        )
    ):
        raise ValueError(("ARM binding phase failed", result, failure, len(rows)))
    print(
        json.dumps(
            {
                "cases": len(rows),
                "peak32": max(row["peak"] for row in rows if row["budget"] == 32768),
                "peak48": max(row["peak"] for row in rows if row["budget"] == 49152),
                "stack_touched_bytes": evidence["stack_touched_bytes"],
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
