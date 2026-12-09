#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check real 32/48 KiB engine capacity, rollback and allocator failures on ARM."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, cast

from check_phase import ArmMachine, create_arm_machine
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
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
from unicorn.unicorn import UcError

HERE = Path(__file__).resolve().parent
STACK_BYTES = 16384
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
CASES = (
    ("a=7", 32768, 0, ""),
    ("mod(2^100000,97)", 32768, 0, str(pow(2, 100000, 97)) + "\n"),
    ("a+1", 32768, 0, "8\n"),
    ("mod(2^150000,97)", 32768, 2, "memory budget exhausted"),
    ("a=99\nmod(2^150000,97)", 32768, 2, "memory budget exhausted"),
    ("a+1", 32768, 0, "8\n"),
    ("mod(2^100000,97)", 49152, 0, str(pow(2, 100000, 97)) + "\n"),
    ("mod(2^150000,97)", 49152, 0, str(pow(2, 150000, 97)) + "\n"),
    ("a+1", 49152, 0, "8\n"),
    ("mod(2^100000,97)", 49152, 6, "cancelled"),
    ("a+1", 32768, 0, "8\n"),
    ("a=99", 49152, 2, "allocator exhausted"),
    ("a+1", 32768, 0, "8\n"),
    *(
        (expression, budget, 0, "0\n")
        for budget in (32768, 49152)
        for expression in (
            "hermite(x,4)-(16*x^4-48*x^2+12)",
            "laguerre(x,3,2)-(-x^3/6+5*x^2/2-10*x+10)",
            "legendre(x,3,2)-15*x*(1-x^2)",
        )
    ),
    *(
        (expression, budget, status, answer)
        for budget in (32768, 49152)
        for expression, status, answer in (
            ("solve(x^2=1,x)", 0, "(-1,1)\n"),
            ("solve((2*x+y+z-2,x-2*y+z-15/2,3*x+y-z+7/2),(x,y,z))", 0, "(1/2,-2,3)\n"),
            ("nsolve(cos(x)-x,x,0,1)", 0, "0.7390851332\n"),
            ("solve((x+y-3,2*x+2*y-6),(x,y))", 1, "solve: underdetermined system"),
            ("solve((x*y-1,x+y-2),(x,y))", 1, "solve: nonlinear system is not supported"),
            ("x=7\nsolve((x+y-3,2*x-y),(x,y))\nx", 0, "(1,2)\n7\n"),
        )
    ),
    *(
        (expression, budget, status, answer)
        for budget in (32768, 49152)
        for expression, status, answer in (
            ("2+3", 0, "5\n"),
            ("last+1", 0, "6\n"),
            ("a=11", 0, ""),
            ("last", 0, "6\n"),
            ("last=99", 1, "last is reserved for Ans"),
            ("last", 0, "6\n"),
            ("1/0", 1, "divide by zero"),
            ("last", 0, "6\n"),
            ("nsolve(cos(x)-x,x,0,1)", 6, "cancelled"),
            ("last", 0, "6\n"),
            ("x=quote(x)", 0, ""),
            ("x", 0, "x\n"),
            ("x=9", 0, ""),
            ("last", 0, "x\n"),
        )
    ),
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path: Path, value: object) -> None:
    """Publish a complete case prefix even if the instruction budget is hit."""
    data = (json.dumps(value, indent=2) + "\n").encode()
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        Path(temporary).replace(path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def prepare(build: Path, out: Path) -> tuple[Path, dict[str, Any]]:
    receipt = cast(dict[str, Any], json.loads((build / "build.json").read_text()))
    for name in ("capacity_contract.c", "phase_contract.c", "supervisor.c", "phase.h"):
        if sha(HERE / name) != receipt["companion_sources"]["compact/" + name]:
            raise ValueError("Capacity source differs from production build: " + name)
    for name, digest in receipt["resources"].items():
        if sha(build / "resources" / name) != digest:
            raise ValueError("Production resource changed: " + name)
    commands = cast(list[list[str]], json.loads((build / "commands.json").read_text()))
    compile_command = next(c for c in commands if any(x.endswith("/phase_contract.c") for x in c))
    link_command = next(c for c in commands if any(x.endswith("/phase-contract.elf") for x in c))
    obj, elf = out / "capacity.o", out / "capacity.elf"
    compile_command = [
        str(HERE / "capacity_contract.c")
        if x.endswith("/phase_contract.c")
        else str(obj)
        if x.endswith("/phase_contract.o")
        else x
        for x in compile_command
    ]
    link_command = [
        str(elf)
        if x.endswith("/phase-contract.elf")
        else str(obj)
        if x.endswith("/phase_contract.o")
        else x.replace("--entry=cas_contract_entry", "--entry=cas_capacity_entry")
        for x in link_command
    ]
    subprocess.run(compile_command, check=True)
    subprocess.run(link_command, check=True)
    save(
        out / "build.json",
        {
            "compile": compile_command,
            "link": link_command,
            "production_build_sha256": sha(build / "build.json"),
            "elf_sha256": sha(elf),
            "sources": {
                name: sha(HERE / name)
                for name in ("capacity_contract.c", "phase_contract.c", "check_capacity.py")
            },
        },
    )
    return elf, receipt


def execute(build: Path, out: Path) -> dict[str, object]:
    elf_path, receipt = prepare(build, out)
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    with elf_path.open("rb") as source:
        elf = ELFFile(source)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        extent = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(0, (extent + 4095) & ~4095)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("Capacity ELF has no exact symbol table")
        symbols = {s.name: int(s["st_value"]) for s in table.iter_symbols()}
    stack, stop = 0x3000000, 0x4000000
    machine.mem_map(stack, STACK_BYTES)
    machine.mem_write(stack, b"\xa5" * STACK_BYTES)
    machine.mem_map(stop, 4096)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, stack + STACK_BYTES)
    machine.reg_write(UC_ARM_REG_LR, stop)
    preserved = [0x12340000 + i * 0x101 for i in range(len(SAVED))]
    for register, value in zip(SAVED, preserved, strict=True):
        machine.reg_write(register, value)
    records: list[dict[str, object]] = []

    def scalar(name: str) -> int:
        return int.from_bytes(machine.mem_read(symbols[name], 4), "little")

    def checkpoint(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        del cpu, address, size, opaque
        count = scalar("fixture_cases")
        if count != len(records) + 1 or count > len(CASES):
            raise RuntimeError("Capacity checkpoint sequence changed")
        expression, budget, status, expected = CASES[count - 1]
        values = struct.unpack(
            "<7I", machine.mem_read(symbols["fixture_records"] + (count - 1) * 28, 28)
        )
        actual_budget = int.from_bytes(
            machine.mem_read(symbols["capacity_budgets"] + (count - 1) * 4, 4), "little"
        )
        answer = (
            bytes(machine.mem_read(symbols["capacity_answers"] + (count - 1) * 64, 64))
            .split(b"\0", 1)[0]
            .decode()
        )
        if (
            values[5] != status
            or actual_budget != budget
            or answer != expected
            or values[1] > budget
        ):
            raise RuntimeError(
                "Capacity result differs from independent mathematical/status oracle"
            )
        if scalar("fixture_live") or scalar("fixture_file_open"):
            raise RuntimeError("Capacity case retained an allocation or file")
        records.append(
            {
                "expression": expression,
                "heap_budget": budget,
                "status": status,
                "answer": answer,
                "engine_peak": values[1],
                "api_peak": values[0],
                "polls": values[2],
                "allocations": values[6],
                "live_bytes": 0,
                "live_files": 0,
            }
        )
        save(
            out / "progress.json",
            {"completed_cases": count, "cases": records, "original_os_execution": False},
        )
        print(
            json.dumps(
                {
                    "case": count,
                    "expression": expression,
                    "status": status,
                    "engine_peak": values[1],
                }
            ),
            flush=True,
        )

    point = symbols["capacity_checkpoint"]
    machine.hook_add(UC_HOOK_CODE, checkpoint, begin=point, end=point)
    started = time.monotonic()
    error = None
    try:
        machine.emu_start(symbols["cas_capacity_entry"], stop, count=2000000000)
    except UcError as failure:
        error = str(failure)
    stack_image = machine.mem_read(stack, STACK_BYTES)
    first_written = next((i for i, b in enumerate(stack_image) if b != 0xA5), STACK_BYTES)
    passed = (
        not error
        and machine.reg_read(UC_ARM_REG_PC) == stop
        and machine.reg_read(UC_ARM_REG_R0) == 0
        and machine.reg_read(UC_ARM_REG_SP) == stack + STACK_BYTES
        and [machine.reg_read(r) for r in SAVED] == preserved
        and len(records) == len(CASES)
        and first_written >= 32
        and not scalar("fixture_live")
        and not scalar("fixture_file_open")
        and int(cast(int, records[7]["engine_peak"])) > 32768
    )
    report: dict[str, object] = {
        "status": "PASS" if passed else "FAIL",
        "error": error,
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "actual_production_engine_modules": True,
        "allocator_and_files": "synthetic public API provider",
        "original_allocator_failure": "injected after actual engine module allocation",
        "source_build_sha256": sha(build / "build.json"),
        "engine_sha256": receipt["modules"]["engine"]["sha256"],
        "resource_hashes": receipt["resources"],
        "elf_sha256": sha(elf_path),
        "return_value": machine.reg_read(UC_ARM_REG_R0),
        "pc": machine.reg_read(UC_ARM_REG_PC),
        "stack_reserved_bytes": STACK_BYTES,
        "stack_written_high_water_bytes": STACK_BYTES - first_written,
        "callee_saved_preserved": [machine.reg_read(r) for r in SAVED] == preserved,
        "completed_cases": len(records),
        "cases": records,
        "host_seconds": round(time.monotonic() - started, 3),
    }
    save(out / "contract.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    result = execute(args.build.resolve(), args.out.resolve())
    print(json.dumps(result, indent=2))
    if result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
