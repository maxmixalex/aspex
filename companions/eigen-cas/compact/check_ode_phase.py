#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Matched ARM ode phase, independent exact oracles and failure transactions."""

from __future__ import annotations

import argparse
import gc
import json
import resource
import struct
import subprocess
import time
from pathlib import Path
from typing import Any

from check_capacity import SAVED, STACK_BYTES, sha
from check_engine import HERE, verify
from check_ode import families, oracle, rebound_constant_cases, rebound_positive_cases
from check_phase import ArmMachine, create_arm_machine, phase_view_addresses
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

FIELDS = (
    "budget",
    "status",
    "peak",
    "api_peak",
    "polls",
    "allocations",
    "returned",
    "live",
    "files",
    "kind",
    "index",
    "entries",
    "cancel_poll",
    "work_limit",
)
LAYOUT_FIELDS = ("atom_bytes", "cons_tag", "dsolve_symbol", "kind", "car")


def inputs() -> list[dict[str, Any]]:
    rows = [{"expression": e, "status": 0, "answer": None, "kind": 1} for e, _, _, _ in families()]
    for expression, answer in (
        ("dsolve(derivative(y(x),x,1)-1,y(x),x,K)", "x + K\n"),
        ("dsolve(d(y(x),x)+y(x)^1,y(x),x)", "C exp(-x)\n"),
        ("dsolve(d(y(x),x)-sqrt(0),y(x),x)", "C\n"),
        ("dsolve(d(y(x),x)-exp(-x^2),y(x),x,K)", "K + 1/2 pi^(1/2) erf(x)\n"),
        ("dsolve(d(y(x),x)+2*x/(1+x^2)*y(x),y(x),x,K)", "K / (x^2 + 1)\n"),
        ("dsolve(d(y(x),x)+y(x)/(1+x^2),y(x),x,K)", "K exp(-arctan(x))\n"),
        ("dsolve(d(y(x),x)-1,y(x),x)", "x + C\n"),
        ("dsolve(derivative(y(x),x,1)-1,y(x),x,K)", "x + K\n"),
        ("dsolve(d(y(x),x)+y(x)^1,y(x),x)", "C exp(-x)\n"),
        ("dsolve(d(y(x),x)+sin(x)*y(x),y(x),x)", "C exp(cos(x))\n"),
    ):
        rows.append({"expression": expression, "status": 0, "answer": answer, "kind": 0})
    for expression in (
        "dsolve(d(y(x),x)+y(x)^2,y(x),x)",
        "dsolve(d(y(x),x)/y(x),y(x),x)",
        "dsolve(d(y(x),x,2),y(x),x)",
        "dsolve(x*d(y(x),x)-1,y(x),x)",
        "dsolve(0*d(y(x),x)+y(x),y(x),x)",
        "dsolve(d(y(x),x)-log(x),y(x),x)",
        "dsolve(d(y(x),x)-sqrt(-1),y(x),x)",
        "dsolve(d(y(x),x)-1.0,y(x),x)",
        "dsolve(d(y(x),x)-K,y(x),x,K)",
        "dsolve(d(y(x),x)+y(x)-sin(x),y(x),x)",
        "C=5\ndsolve(d(y(x),x)-1,y(x),x)",
    ):
        rows.append({"expression": "a=99\n" + expression, "status": 1, "answer": None, "kind": 0})
    for expression in rebound_constant_cases():
        rows.append({"expression": "a=99\n" + expression, "status": 1, "answer": None, "kind": 0})
    for expression in rebound_positive_cases():
        rows.append({"expression": expression, "status": 0, "answer": "x + K\n", "kind": 0})
    return rows


def symbols(path: Path) -> dict[str, int]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("ARM fixture/engine symbol table missing")
        return {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}


def layout_probe(
    build: Path, output: Path, commands: list[list[str]]
) -> tuple[dict[str, int], list[str]]:
    probe = output / "layout.cpp"
    probe.write_text(
        '#include "defs.h"\n#include <stddef.h>\nextern "C" const unsigned ode_layout[] = '
        "{sizeof(U),CONS,DSOLVE,offsetof(U,k),offsetof(U,u.cons.car)};\n"
    )
    original = next(c for c in commands if any(x.endswith("/src/bignum.cpp") for x in c))
    command = [
        str(probe)
        if x.endswith("/src/bignum.cpp")
        else str(output / "layout.o")
        if x.endswith("/bignum.o")
        else x
        for x in original
    ]
    command.append("-fno-lto")
    subprocess.run(command, check=True)
    with (output / "layout.o").open("rb") as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("ODE layout symbol table missing")
        matches = table.get_symbol_by_name("ode_layout")
        if not matches or len(matches) != 1:
            raise ValueError("ODE layout declaration missing")
        symbol = matches[0]
        data = elf.get_section(symbol["st_shndx"]).data()
        values = struct.unpack_from("<5I", data, symbol["st_value"])
    return dict(zip(LAYOUT_FIELDS, values, strict=True)), command


def prepare(build: Path, output: Path) -> tuple[Path, dict[str, Any]]:
    receipt = json.loads((build / "build.json").read_text())
    names = (
        "ode_phase_contract.c",
        "check_ode_phase.py",
        "check_ode.py",
        "ode.cpp",
        "prepare_ode.py",
        "phase_contract.c",
        "supervisor.c",
        "phase.h",
    )
    verify(HERE, {name: receipt["companion_sources"]["compact/" + name] for name in names})
    verify(build / "resources", receipt["resources"])
    verify(build / "source/eigenmath-port/src", receipt["generated_engine_sources"])
    verify(build / "source/eigenmath-port", receipt["generated_port_files"])
    if sha(build / "engine/engine.elf") != receipt["modules"]["engine"]["elf_sha256"]:
        raise ValueError("ODE observer engine ELF differs from production receipt")
    output.mkdir(exist_ok=False, parents=True)
    fixtures = inputs()
    header = output / "ode_cases.h"
    header.write_text(
        "/* Generated independent inputs; no production ode outputs. */\n"
        "struct ode_input { const char *expression; ax_u32 status; const char *answer; ax_u32 kind; };\n"
        "static const struct ode_input ode_inputs[] = {\n"
        + "".join(
            "  {"
            + json.dumps(row["expression"])
            + ","
            + str(row["status"])
            + ","
            + (json.dumps(row["answer"]) if row["answer"] is not None else "NULL")
            + ","
            + str(row["kind"])
            + "},\n"
            for row in fixtures
        )
        + "};\n#define ODE_INPUT_COUNT (sizeof(ode_inputs)/sizeof(ode_inputs[0]))\n"
    )
    commands = json.loads((build / "commands.json").read_text())
    original_compile = next(c for c in commands if any(x.endswith("/phase_contract.c") for x in c))
    original_link = next(c for c in commands if any(x.endswith("/phase-contract.elf") for x in c))
    obj, elf_path = output / "fixture.o", output / "fixture.elf"
    compile_command = [
        str(HERE / "ode_phase_contract.c")
        if x.endswith("/phase_contract.c")
        else str(obj)
        if x.endswith("/phase_contract.o")
        else x
        for x in original_compile
    ]
    compile_command.insert(1, "-I" + str(output))
    link_command = [
        str(elf_path)
        if x.endswith("/phase-contract.elf")
        else str(obj)
        if x.endswith("/phase_contract.o")
        else x.replace("--entry=cas_contract_entry", "--entry=cas_ode_phase_entry")
        for x in original_link
    ]
    subprocess.run(compile_command, check=True)
    subprocess.run(link_command, check=True)
    layout, probe_command = layout_probe(build, output, commands)
    evidence = {
        "schema": "aspex.ode-phase.v1",
        "build_sha256": sha(build / "build.json"),
        "resources": receipt["resources"],
        "engine_elf_sha256": sha(build / "engine/engine.elf"),
        "fixture_elf_sha256": sha(elf_path),
        "inputs": fixtures,
        "input_header_sha256": sha(header),
        "commands": [compile_command, link_command, probe_command],
        "layout": layout,
        "layout_source_sha256": sha(output / "layout.cpp"),
        "layout_object_sha256": sha(output / "layout.o"),
        "original_os_execution": False,
    }
    (output / "prepared.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return elf_path, evidence


def execute(build: Path, elf_path: Path, evidence: dict[str, Any]) -> dict[str, Any]:
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    with elf_path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [segment for segment in elf.iter_segments() if segment["p_type"] == "PT_LOAD"]
        extent = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(0, (extent + 4095) & ~4095)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
    sy, engine = symbols(elf_path), symbols(build / "engine/engine.elf")
    if "_Z19eval_compact_dsolvev" not in engine:
        raise ValueError("Matched engine has no observable certified ODE function")
    # The fixture resets its first block at arena+0; its ARM32 block header is
    # 16 bytes. The loader's first allocation is the engine image (8-aligned).
    image_base = sy["arena"] + 16
    entry_address = (image_base + engine["_Z19eval_compact_dsolvev"]) & ~1
    primitive_address = (image_base + engine["_ZL13ode_primitiveP1US0_S0_"]) & ~1
    layout = evidence["layout"]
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
    family_cases = families()
    entry_proof: dict[str, Any] | None = None

    def scalar(name: str) -> int:
        return int.from_bytes(machine.mem_read(sy[name], 4), "little")

    def string_at(name: str, size: int) -> str:
        return bytes(machine.mem_read(sy[name], size)).split(b"\0", 1)[0].decode()

    def entering(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        nonlocal entry_proof
        del cpu, address, size, opaque
        record = struct.unpack("<6Ii7I", machine.mem_read(sy["ode_record"], 56))
        kind, index = record[9], record[10]
        source, capacity, _ = phase_view_addresses(machine, sy["view"])
        raw_source = bytes(machine.mem_read(source, capacity))
        if b"\0" not in raw_source:
            raise ValueError("ODE borrowed source lacks a terminator")
        request = raw_source.split(b"\0", 1)[0].decode()
        if kind in (0, 1):
            if (
                index >= len(evidence["inputs"])
                or request != evidence["inputs"][index]["expression"]
            ):
                raise ValueError("ODE entry differs from the complete selected request")
        elif kind in (4, 5):
            if request != "a=99\nr=dsolve(2*d(y(x),x)+3*y(x)-exp(x),y(x),x,K)":
                raise ValueError("ODE failure request changed")
        elif kind == 6:
            if request != evidence["inputs"][20]["expression"]:
                raise ValueError("ODE allocation-fault request changed")
        else:
            raise ValueError("Unexpected ODE dispatch in recovery")
        root = int.from_bytes(machine.mem_read(image_base + engine["p1"], 4), "little")
        if not sy["arena"] <= root < sy["arena"] + 262144 - layout["atom_bytes"]:
            raise ValueError("ODE raw AST root outside owned arena")
        tag = machine.mem_read(root + layout["kind"], 1)[0]
        head = int.from_bytes(machine.mem_read(root + layout["car"], 4), "little")
        if (
            tag != layout["cons_tag"]
            or head
            != image_base + engine["symtab"] + layout["dsolve_symbol"] * layout["atom_bytes"]
        ):
            raise ValueError("ODE entry is not rooted at the certified DSOLVE dispatch")
        entry_proof = {
            "full_request": request,
            "ast_root": root,
            "dispatch_symbol": head,
            "entry": entry_address,
        }
        machine.mem_write(sy["ode_entries"], struct.pack("<I", scalar("ode_entries") + 1))

    def primitive(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        del cpu, address, size, opaque
        if not scalar("ode_entries"):
            raise ValueError("Primitive began without the proved ODE dispatch")
        machine.mem_write(sy["ode_ready"], struct.pack("<I", scalar("ode_ready") + 1))

    def checkpoint(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        nonlocal entry_proof
        del cpu, address, size, opaque
        count = scalar("ode_cases")
        if count != len(rows) + 1:
            raise ValueError("ODE fixture case sequence changed")
        row = dict(
            zip(
                FIELDS,
                struct.unpack("<6Ii7I", machine.mem_read(sy["ode_record"], 56)),
                strict=True,
            )
        )
        row["session"] = string_at("session", 4096)
        row["prior"] = string_at("ode_prior", 4096)
        # The versioned ARM view carries a bounded source pointer before its answer array.
        row["answer"] = (
            bytes(machine.mem_read(phase_view_addresses(machine, sy["view"])[2], 4096))
            .split(b"\0", 1)[0]
            .decode()
        )
        row["entry_proof"] = entry_proof
        row["primitive_entries"] = scalar("ode_ready")
        entry_proof = None
        rows.append(row)
        if row["peak"] > row["budget"] or row["live"] or row["files"]:
            raise ValueError(("ODE ARM ownership/quota", row))
        if (row["status"] or row["returned"]) and row["session"] != row["prior"]:
            raise ValueError(("ODE ARM changed failed session", row))
        if row["kind"] == 1:
            _, q, p, forcing = family_cases[row["index"]]
            if row["status"] or row["returned"] or row["entries"] != 1:
                raise ValueError(("ODE ARM family failed", row))
            oracle(row, q, p, forcing)
        if row["kind"] == 4 and not row["primitive_entries"]:
            raise ValueError("Cancellation happened before the first primitive")
        if row["kind"] in (4, 5) and row["entries"] != 1:
            raise ValueError("Cancellation/work failure occurred before the ODE algorithm")
        print(
            f"ARM ode {count}: budget={row['budget']} kind={row['kind']} status={row['status']} peak={row['peak']}",
            flush=True,
        )

    handles = [
        machine.hook_add(UC_HOOK_CODE, primitive, begin=primitive_address, end=primitive_address),
        machine.hook_add(UC_HOOK_CODE, entering, begin=entry_address, end=entry_address),
        machine.hook_add(
            UC_HOOK_CODE, checkpoint, begin=sy["ode_checkpoint"], end=sy["ode_checkpoint"]
        ),
    ]
    started = time.monotonic()
    evidence.update(passed=False, cases=rows, result=None, failure=None)
    try:
        machine.emu_start(sy["cas_ode_phase_entry"], stop, count=6_000_000_000)
        result, failure = int(machine.reg_read(UC_ARM_REG_R0)), scalar("ode_failure")
        stack_data = bytes(machine.mem_read(stack, STACK_BYTES))
        first = next((i for i, value in enumerate(stack_data) if value != 0xA5), STACK_BYTES)
        passed = (
            not result
            and not failure
            and machine.reg_read(UC_ARM_REG_PC) == stop
            and machine.reg_read(UC_ARM_REG_SP) == stack + STACK_BYTES
            and first >= 32
            and all(machine.reg_read(reg) == 0x12340000 + i for i, reg in enumerate(SAVED))
            and not scalar("fixture_live")
            and not scalar("fixture_file_open")
            and {row["budget"] for row in rows} == {32768, 49152}
        )
        evidence.update(
            result=result,
            failure=failure,
            passed=passed,
            cases=rows,
            stack_touched_bytes=STACK_BYTES - first,
            ode_entry=entry_address,
            first_primitive_entry=primitive_address,
            host_wall_seconds=time.monotonic() - started,
            process_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )
    except (UcError, ValueError, RuntimeError) as error:
        evidence.update(
            error=str(error),
            result=int(machine.reg_read(UC_ARM_REG_R0)),
            failure=scalar("ode_failure"),
        )
    finally:
        evidence.update(
            pc=int(machine.reg_read(UC_ARM_REG_PC)),
            completed_cases=len(rows),
            fixture_cases=scalar("ode_cases"),
            host_wall_seconds=time.monotonic() - started,
            process_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )
        for handle in handles:
            machine.hook_del(handle)
        # Drop every native callback before returning. No hook/closure keeps
        # this machine alive after its one bounded execution window.
    return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    build = args.build.resolve()
    output = args.output.resolve() if args.output else build / "ode-phase"
    elf_path, evidence = prepare(build, output)
    if args.prepare_only:
        print(json.dumps({"prepared": str(elf_path), "executed": False}))
        return
    evidence = execute(build, elf_path, evidence)
    gc.collect()
    (output / "report.json").write_text(json.dumps(evidence, indent=2) + "\n")
    if not evidence["passed"]:
        raise ValueError(
            {
                "message": "ARM ode phase failed",
                "result": evidence["result"],
                "failure": evidence["failure"],
                "error": evidence.get("error"),
                "pc": hex(evidence["pc"]),
                "completed_cases": evidence["completed_cases"],
                "fixture_cases": evidence["fixture_cases"],
            }
        )
    print(
        json.dumps(
            {
                "cases": len(evidence["cases"]),
                "passed": True,
                "process_peak_rss_kib": evidence["process_peak_rss_kib"],
            }
        )
    )


if __name__ == "__main__":
    main()
