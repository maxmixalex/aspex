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


LIMIT_CASES = tuple(
    (expression, budget, status, answer)
    for budget in (32768, 49152)
    for expression, status, answer in (
        ("x=7", 0, ""),
        ("limit(sin(x)/x,x,0)", 0, "1\n"),
        ("limit((1-cos(x))/x^2,x,0)", 0, "1/2\n"),
        ("limit((exp(x)-1-x)/x^2,x,0)", 0, "1/2\n"),
        ("limit(log(1+x)/x,x,0)", 0, "1\n"),
        ("limit((sqrt(1+x)-1)/x,x,0)", 0, "1/2\n"),
        ("limit((sin(x)-x)/x^3,x,0)", 0, "-1/6\n"),
        ("limit(1/x,x,0,1)", 0, "infty\n"),
        ("limit(1/x,x,0,-1)", 0, "minfty\n"),
        ("limit(-1/x^2,x,0)", 0, "minfty\n"),
        ("limit(1/x,x,0)", 1, "limit: left and right limits differ"),
        ("limit((3*x^2+2)/(x^2-1),x,infty)", 0, "3\n"),
        ("limit(x,x,-infty)", 0, "minfty\n"),
        ("limit(1/x,x,minfty)", 0, "0\n"),
        ("x", 0, "7\n"),
        ("limit((b*x)/(b*x),x,0)", 1, "limit: coefficient zero/nonzero is not proved"),
        ("limit(sin(1/x),x,0)", 1, "limit: denominator neighborhood is not proved"),
        ("limit(sqrt(x),x,0,1)", 1, "limit: positive real branch is not proved"),
        ("limit(sin(x)/x^33,x,0)", 1, "limit: Taylor order budget exhausted; result undetermined"),
        ("infty=2", 1, "infty and minfty are reserved constants"),
        ("infty-infty", 1, "indeterminate infinity sum"),
        ("1/7", 0, "1/7\n"),
        ("x=99\nlimit(b/x,x,0,1)", 1, "limit: coefficient zero/nonzero is not proved"),
        ("x+last", 0, "50/7\n"),
        ("limit(sin(x)/x,x,0)", 6, "cancelled"),
        ("last", 0, "50/7\n"),
        ("limit(sin(x)/x,x,0)", 2, "allocator exhausted"),
        ("last", 0, "50/7\n"),
    )
)

SPECIAL_CASES = tuple(
    (expression, budget, status, answer)
    for budget in (32768, 49152)
    for expression, status, answer in (
        ("a=7\n1/3", 0, "1/3\n"),
        ("erf(0.000000000001)", 0, "1.128379167e-12\n"),
        ("erfc(8.0)", 0, "1.122429717e-29\n"),
        ("besselj(2.5,-3)", 0, "-0.216600391\n"),
        ("bessely(1.0,2)", 0, "-1.650682607\n"),
        ("Gamma(float(1/3))", 0, "2.678938535\n"),
        ("float(defint(exp(-x^2),x,0,1))", 0, "0.7468241328\n"),
        ("Gamma(-3/2)/sqrt(pi)", 0, "4/3\n"),
        ("d(bessely(x,0),x)+bessely(x,1)", 0, "0\n"),
        ("besselj(1.0,4096)", 0, "0\n"),
        ("besselj(1.0,4097)", 1, "Bessel numeric order exceeds 4096"),
        ("bessely(0.0,0)", 1, "bessely requires a positive real argument"),
        ("Gamma(172.0)", 1, "Gamma pole or nonfinite result"),
        ("1/3", 0, "1/3\n"),
        *(
            (item)
            for _ in range(4)
            for item in (
                ("a=99\nerf(1.0)", 1, "numeric resource unavailable"),
                ("a+last", 0, "22/3\n"),
                ("1/3", 0, "1/3\n"),
            )
        ),
        ("a=99\nGamma(99999/2)", 6, "cancelled"),
        ("a+last", 0, "22/3\n"),
        ("Gamma(1.0)", 2, "allocator exhausted"),
        ("last", 0, "22/3\n"),
    )
)


def prepare(
    build: Path, out: Path, limits: bool = False, special: bool = False
) -> tuple[Path, dict[str, Any]]:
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
    if limits:
        compile_command.insert(1, "-DCAS_LIMIT_CONTRACT")
    if special:
        compile_command.insert(1, "-DCAS_SPECIAL_CONTRACT")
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


def execute(
    build: Path, out: Path, limits: bool = False, special: bool = False
) -> dict[str, object]:
    cases = SPECIAL_CASES if special else LIMIT_CASES if limits else CASES
    elf_path, receipt = prepare(build, out, limits, special)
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
        if count != len(records) + 1 or count > len(cases):
            raise RuntimeError("Capacity checkpoint sequence changed")
        expression, budget, status, expected = cases[count - 1]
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
        if special:
            leaf_opens = struct.unpack(
                "<5I", machine.mem_read(symbols["capacity_special_opens"] + (count - 1) * 20, 20)
            )
            case_index = (count - 1) % 30
            required_leaf = {
                1: 0,
                2: 1,
                3: 2,
                4: 3,
                5: 4,
                6: 0,
                9: 2,
                12: 4,
                14: 0,
                17: 0,
                20: 0,
                23: 0,
            }.get(case_index)
            if required_leaf is not None and not leaf_opens[required_leaf]:
                raise RuntimeError("Expected optional numeric resource was not opened")
            if required_leaf is None and any(leaf_opens):
                raise RuntimeError("Symbolic/domain-only case unexpectedly loaded an optional leaf")
            records[-1]["optional_leaf_opens"] = dict(
                zip(("erf", "erfc", "jn", "yn", "tgamma"), leaf_opens, strict=True)
            )
            records[-1]["publications"] = values[3]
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
        and len(records) == len(cases)
        and first_written >= 32
        and not scalar("fixture_live")
        and not scalar("fixture_file_open")
        and (limits or special or int(cast(int, records[7]["engine_peak"])) > 32768)
    )
    report: dict[str, object] = {
        "status": "PASS" if passed else "FAIL",
        "contract_kind": "optional-special-functions"
        if special
        else "proved-limits"
        if limits
        else "general-capacity",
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
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--limits", action="store_true", help="Run the separate exact limit contract")
    kind.add_argument(
        "--special",
        action="store_true",
        help="Run optional special-function modules and failure cleanup",
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    result = execute(args.build.resolve(), args.out.resolve(), args.limits, args.special)
    print(json.dumps(result, indent=2))
    if result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
