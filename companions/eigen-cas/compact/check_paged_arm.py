#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise paged mathematical data in the exact production ARM engine module."""

from __future__ import annotations

import argparse
import json
import struct
import subprocess
import time
from pathlib import Path
from typing import Any, cast

from check_capacity import SAVED, STACK_BYTES, save, sha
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
from unicorn.unicorn import UcError

HERE = Path(__file__).resolve().parent
FIELDS = (
    "entry_result",
    "status",
    "budget",
    "engine_peak",
    "api_peak",
    "reads",
    "writes",
    "closes",
    "frees",
    "retained_ram",
    "retained_file",
)
CASES = (
    (0, "4096\n", 32768, False),
    (0, "4096\n", 32768, True),
    (0, "-6144\n", 32768, True),
    (0, "4096\n", 32768, False),
    (0, "0\n", 32768, True),
    (1, "stack overflow", 32768, False),
    (0, "16777216\n", 32768, True),
    (0, "16777216\n", 49152, True),
    (2, "paged matrix allocation failed", 21000, False),
    (0, "8\n", 32768, False),
    (1, "paged matrix write failed", 32768, False),
    (0, "8\n", 32768, False),
    (1, "paged matrix read failed", 32768, False),
    (0, "8\n", 32768, False),
    (6, "cancelled", 32768, False),
    (0, "8\n", 32768, False),
    (0, "4096\n", 32768, True),
    (1, "paged matrix cleanup failed", 32768, True),
    (1, "paged matrix cleanup failed", 32768, True),
    (0, "16777216\n", 32768, False),
    (0, "16777216\n", 49152, False),
    (6, "cancelled", 32768, False),
    (0, "8\n", 32768, False),
    (1, "paged matrix cleanup failed", 32768, False),
    (0, "16777216\n", 21500, False),
    (0, "16777216\n", 32768, True),
)


def prepare(build: Path, output: Path, comparison: bool = False) -> tuple[Path, dict[str, Any]]:
    receipt = cast(dict[str, Any], json.loads((build / "build.json").read_text()))
    for name in (
        "paged_math_contract.c",
        "phase_contract.c",
        "supervisor.c",
        "phase.h",
        "check_paged_arm.py",
    ):
        if sha(HERE / name) != receipt["companion_sources"]["compact/" + name]:
            raise ValueError("Pager ARM fixture differs from production source: " + name)
    for name, digest in receipt["resources"].items():
        if sha(build / "resources" / name) != digest:
            raise ValueError("Production resource changed: " + name)
    commands = cast(list[list[str]], json.loads((build / "commands.json").read_text()))
    original_compile = next(c for c in commands if any(x.endswith("/phase_contract.c") for x in c))
    original_link = next(c for c in commands if any(x.endswith("/phase-contract.elf") for x in c))
    obj, elf = output / "paged.o", output / "paged.elf"
    compile_command = [
        str(HERE / "paged_math_contract.c")
        if x.endswith("/phase_contract.c")
        else str(obj)
        if x.endswith("/phase_contract.o")
        else x
        for x in original_compile
    ]
    if comparison:
        compile_command.insert(1, "-DCAS_MATRIX_COMPARISON")
    link_command = [
        str(elf)
        if x.endswith("/phase-contract.elf")
        else str(obj)
        if x.endswith("/phase_contract.o")
        else x.replace("--entry=cas_contract_entry", "--entry=cas_paged_entry")
        for x in original_link
    ]
    subprocess.run(compile_command, check=True)
    subprocess.run(link_command, check=True)
    save(
        output / "build.json",
        {
            "compile": compile_command,
            "link": link_command,
            "production_build_sha256": sha(build / "build.json"),
            "elf_sha256": sha(elf),
        },
    )
    return elf, receipt


def execute(build: Path, output: Path, comparison: bool = False) -> dict[str, Any]:
    elf_path, receipt = prepare(build, output, comparison)
    policy = receipt["profile"].get("matrix_policy", "auto")
    cases = (
        tuple((0, "16777216\n", budget, policy != "auto") for budget in (32768, 49152))
        if comparison
        else CASES
    )
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    with elf_path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [segment for segment in elf.iter_segments() if segment["p_type"] == "PT_LOAD"]
        extent = max(int(segment["p_vaddr"]) + int(segment["p_memsz"]) for segment in segments)
        machine.mem_map(0, (extent + 4095) & ~4095)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("Pager ARM fixture has no symbol table")
        symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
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
    records: list[dict[str, Any]] = []

    def scalar(name: str) -> int:
        return int.from_bytes(machine.mem_read(symbols[name], 4), "little")

    def record(index: int) -> dict[str, Any]:
        values = struct.unpack("<ii9I", machine.mem_read(symbols["paged_records"] + index * 44, 44))
        answer = (
            bytes(machine.mem_read(symbols["paged_answers"] + index * 64, 64))
            .split(b"\0", 1)[0]
            .decode()
        )
        return dict(zip(FIELDS, values, strict=True), answer=answer)

    def checkpoint(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        del cpu, address, size, opaque
        count = scalar("paged_cases")
        if count != len(records) + 1 or count > len(cases):
            raise RuntimeError("Pager case sequence changed")
        row = record(count - 1)
        status, answer, budget, paging = cases[count - 1]
        if (
            row["status"] != status
            or row["answer"] != answer
            or row["budget"] != budget
            or row["engine_peak"] > budget
        ):
            raise RuntimeError("Pager result differs from independent oracle")
        if paging and not (row["reads"] and row["writes"]):
            raise RuntimeError("Mathematical matrix did not use backing I/O")
        if scalar("fixture_live") or scalar("fixture_file_open"):
            raise RuntimeError("Completed invocation retained a Core fixture owner")
        if not comparison and count in (18, 19, 24):
            if not row["entry_result"] or not row["retained_ram"]:
                raise RuntimeError("Terminal owner was erased before scope cleanup")
        elif row["entry_result"] or row["retained_ram"] or row["retained_file"]:
            raise RuntimeError("Ordinary evaluation failed to release its owner")
        if (
            not comparison
            and count in (20, 21, 22, 24, 25)
            and (row["reads"] or row["writes"] or row["closes"])
        ):
            raise RuntimeError("Resident matrix unexpectedly used a transient file")
        if comparison:
            expected = {"auto": (0, 0), "paged": (888, 72), "legacy-paged": (2160, 1232)}[policy]
            if (row["reads"], row["writes"]) != expected:
                raise RuntimeError("Compiled matrix policy did not take its declared I/O sequence")
        records.append(row)
        save(
            output / "progress.json",
            {"completed_cases": count, "cases": records, "original_os_execution": False},
        )
        print(json.dumps({"case": count, **row}), flush=True)

    point = symbols["paged_checkpoint"]
    machine.hook_add(UC_HOOK_CODE, checkpoint, begin=point, end=point)
    started = time.monotonic()
    error = None
    try:
        machine.emu_start(symbols["cas_paged_entry"], stop, count=2000000000)
    except UcError as failure:
        error = str(failure)
    image = machine.mem_read(stack, STACK_BYTES)
    first = next((i for i, value in enumerate(image) if value != 0xA5), STACK_BYTES)
    passed = (
        not error
        and machine.reg_read(UC_ARM_REG_PC) == stop
        and machine.reg_read(UC_ARM_REG_R0) == 0
        and machine.reg_read(UC_ARM_REG_SP) == stack + STACK_BYTES
        and [machine.reg_read(r) for r in SAVED] == preserved
        and len(records) == len(cases)
        and first >= 32
        and not scalar("fixture_live")
        and not scalar("fixture_file_open")
        and scalar("paged_allocation_refusals") == (0 if comparison else 2)
    )
    report = {
        "status": "PASS" if passed else "FAIL",
        "error": error,
        "return_value": machine.reg_read(UC_ARM_REG_R0),
        "pc": machine.reg_read(UC_ARM_REG_PC),
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "actual_production_engine_module": True,
        "allocator_and_files": "synthetic public API provider",
        "terminal_scope_cleanup": "fixture owns tokens and RAM independently; no engine callback",
        "source_build_sha256": sha(build / "build.json"),
        "engine_sha256": receipt["modules"]["engine"]["sha256"],
        "resource_hashes": receipt["resources"],
        "elf_sha256": sha(elf_path),
        "stack_reserved_bytes": STACK_BYTES,
        "stack_written_high_water_bytes": STACK_BYTES - first,
        "stack_balanced_at_return": machine.reg_read(UC_ARM_REG_SP) == stack + STACK_BYTES,
        "callee_saved_preserved": [machine.reg_read(r) for r in SAVED] == preserved,
        "app_allocator_live_at_return": scalar("fixture_live"),
        "file_handles_live_at_return": scalar("fixture_file_open"),
        "runner_sha256": sha(Path(__file__)),
        "completed_cases": len(records),
        "allocation_failure_injections": scalar("paged_allocation_refusals"),
        "matrix_policy": policy,
        "matrix_comparison": comparison,
        "cases": records,
        "pending_case": record(len(records)) if len(records) < len(cases) else None,
        "host_seconds": round(time.monotonic() - started, 3),
    }
    save(output / "contract.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--comparison", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    report = execute(args.build.resolve(), args.out.resolve(), args.comparison)
    print(json.dumps(report, indent=2))
    if report["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
