#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Matched ARM inverse phase, independent exact oracles and failure transactions."""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import resource
import struct
import subprocess
import time
from pathlib import Path
from typing import Any

from check_capacity import SAVED, STACK_BYTES, sha
from check_engine import HERE, verify
from check_inverse import binding, cases, literal, oracle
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
LAYOUT_FIELDS = (
    "tensor_tag",
    "double_tag",
    "kind",
    "tensor",
    "number",
    "rank",
    "shape",
    "count",
    "elements",
)


def inputs() -> list[dict[str, Any]]:
    result = [
        {
            "expression": "m=" + literal(matrix) + "\nr=" + operation + "(m)\nr",
            "status": 0,
            "answer": None,
            "kind": 1,
            "name": name,
            "operation": operation,
        }
        for operation in ("inv", "invg")
        for name, matrix, _ in cases()
    ]
    for expression, answer in (
        ("inv(((1,2),(3,4)))", "((-2,1),(3/2,-1/2))\n"),
        ("invg(((1,2),(3,4)))", "((-2,1),(3/2,-1/2))\n"),
        ("invg(((1/3,1/2),(1/5,1/7)))", "((-30/11,105/11),(42/11,-70/11))\n"),
        ("invg(((0,2),(3,4)))", "((-2/3,1/3),(1/2,0))\n"),
        ("inv(((x,1),(1,0)))", "((0,1),(1,-x))\n"),
        ("inv(z)", "inv(z)\n"),
    ):
        result.append({"expression": expression, "status": 0, "answer": answer, "kind": 0})
    for expression in (
        "inv()",
        "inv(((1,2),(3,4)),9)",
        "inv(((1.0,2.0),(2.0,4.0)))",
        "inv(((0.0,0.0),(0.0,0.0)))",
        "inv(((1.0,1.0),(1.0,1.0000000000000002)))",
        "inv(((1.0e-309,0.0),(0.0,1.0e-309)))",
        "inv(((1.0e308,0.0),(0.0,1.0e-308)))",
        "inv(((1.0e308*1.0e308,0.0),(0.0,1.0)))",
        "inv(((exp(1000.0)-exp(1000.0),1.0),(0.0,1.0)))",
        "invg()",
        "invg(((1,2),(3,4)),9)",
        "invg(((x,1),(1,0)))",
        "invg(((sqrt(-1),1),(1,0)))",
        "invg(z)",
        "invg((1,2))",
        "invg(((1,2,3),(4,5,6)))",
        "invg(((1,2),(2,4)))",
        "invg(((1.0,2.0),(2.0,4.0)))",
    ):
        result.append({"expression": "a=99\n" + expression, "status": 1, "answer": None, "kind": 0})
    return result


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
        '#include "defs.h"\n#include <stddef.h>\nextern "C" const unsigned inverse_layout[] = '
        "{TENSOR,DOUBLE,offsetof(U,k),offsetof(U,u.tensor),offsetof(U,u.d),"
        "offsetof(T,ndim),offsetof(T,dim),offsetof(T,nelem),offsetof(T,elem)};\n"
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
            raise TypeError("Inverse layout symbol table missing")
        matches = table.get_symbol_by_name("inverse_layout")
        if not matches or len(matches) != 1:
            raise ValueError("Inverse layout declaration missing")
        symbol = matches[0]
        data = elf.get_section(symbol["st_shndx"]).data()
        values = struct.unpack_from("<9I", data, symbol["st_value"])
    return dict(zip(LAYOUT_FIELDS, values, strict=True)), command


def prepare(build: Path, output: Path) -> tuple[Path, dict[str, Any]]:
    receipt = json.loads((build / "build.json").read_text())
    names = (
        "inverse_phase_contract.c",
        "check_inverse_phase.py",
        "check_inverse.py",
        "inverse.cpp",
        "prepare_inverse.py",
        "phase_contract.c",
        "supervisor.c",
        "phase.h",
    )
    verify(HERE, {name: receipt["companion_sources"]["compact/" + name] for name in names})
    verify(build / "resources", receipt["resources"])
    verify(build / "source/eigenmath-port/src", receipt["generated_engine_sources"])
    verify(build / "source/eigenmath-port", receipt["generated_port_files"])
    if sha(build / "engine/engine.elf") != receipt["modules"]["engine"]["elf_sha256"]:
        raise ValueError("Inverse observer engine ELF differs from production receipt")
    output.mkdir(exist_ok=False, parents=True)
    fixtures = inputs()
    header = output / "inverse_cases.h"
    header.write_text(
        "/* Generated independent inputs; no production inverse outputs. */\n"
        "struct inverse_input { const char *expression; ax_u32 status; const char *answer; ax_u32 kind; };\n"
        "static const struct inverse_input inverse_inputs[] = {\n"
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
        + "};\n#define INVERSE_INPUT_COUNT (sizeof(inverse_inputs)/sizeof(inverse_inputs[0]))\n"
    )
    commands = json.loads((build / "commands.json").read_text())
    original_compile = next(c for c in commands if any(x.endswith("/phase_contract.c") for x in c))
    original_link = next(c for c in commands if any(x.endswith("/phase-contract.elf") for x in c))
    obj, elf_path = output / "fixture.o", output / "fixture.elf"
    compile_command = [
        str(HERE / "inverse_phase_contract.c")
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
        else x.replace("--entry=cas_contract_entry", "--entry=cas_inverse_phase_entry")
        for x in original_link
    ]
    subprocess.run(compile_command, check=True)
    subprocess.run(link_command, check=True)
    layout, probe_command = layout_probe(build, output, commands)
    evidence = {
        "schema": "aspex.inverse-phase.v1",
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
    if "_Z3invv" not in engine or "_Z12eigen_mallocj" not in engine:
        raise ValueError("Matched engine has no observable matrix inverse allocation")
    # The fixture resets its first block at arena+0; its ARM32 block header is
    # 16 bytes. The loader's first allocation is the engine image (8-aligned).
    image_base = sy["arena"] + 16
    inverse_extents = []
    with (build / "engine/engine.elf").open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("Inverse engine symbol table missing")
        # LTO may share the implementation or inline it into either public
        # dispatch. Bind only actual inverse functions in this exact ELF;
        # full rooted input bits and allocation extent remain mandatory below.
        for name in ("_Z3invv", "_Z4invgv", "_Z6yyinvgv", "_Z23compact_numeric_inversev"):
            matched = table.get_symbol_by_name(name)
            if matched:
                if len(matched) != 1 or matched[0]["st_info"]["type"] != "STT_FUNC":
                    raise ValueError("Matrix inverse function extent is ambiguous")
                begin = (image_base + int(matched[0]["st_value"])) & ~1
                inverse_extents.append((begin, begin + int(matched[0]["st_size"])))
    allocation_address = (image_base + engine["_Z12eigen_mallocj"]) & ~1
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
    matrices = cases() * 2
    entry_proof: dict[str, Any] | None = None

    def scalar(name: str) -> int:
        return int.from_bytes(machine.mem_read(sy[name], 4), "little")

    def string_at(name: str, size: int) -> str:
        return bytes(machine.mem_read(sy[name], size)).split(b"\0", 1)[0].decode()

    def entering(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        nonlocal entry_proof
        del cpu, address, size, opaque
        caller = int(machine.reg_read(UC_ARM_REG_LR)) & ~1
        if not any(begin <= caller < end for begin, end in inverse_extents):
            return
        record = struct.unpack("<6Ii7I", machine.mem_read(sy["inverse_record"], 56))
        kind, index = record[9], record[10]
        if kind not in (1, 3, 4, 5, 6):
            return
        if kind == 1 and not 0 <= index < len(matrices):
            raise ValueError("Inverse fixture matrix case index is out of bounds")
        matrix = matrices[index if kind == 1 else 0][1]
        if kind in (3, 4, 5):
            order = 32 if kind == 3 else 12
            matrix = [[float(i == j) for j in range(order)] for i in range(order)]
        n = len(matrix)

        def owned_read(pointer: int, count: int) -> bytes:
            if pointer < sy["arena"] or pointer + count > sy["arena"] + 256 * 1024:
                raise ValueError("Matrix entry proof points outside the fixture owner arena")
            return bytes(machine.mem_read(pointer, count))

        def word(pointer: int) -> int:
            return int.from_bytes(owned_read(pointer, 4), "little")

        p1 = word(image_base + engine["p1"])
        p9 = word(image_base + engine["p9"])
        if p1 != p9 or owned_read(p1 + layout["kind"], 1)[0] != layout["tensor_tag"]:
            raise ValueError("Inverse workspace call lacks its two rooted tensor aliases")
        tensor = word(p1 + layout["tensor"])
        if (
            word(tensor + layout["rank"]) != 2
            or word(tensor + layout["shape"]) != n
            or word(tensor + layout["shape"] + 4) != n
            or word(tensor + layout["count"]) != n * n
            or machine.reg_read(UC_ARM_REG_R0) != 24 * n * n
        ):
            raise ValueError("Inverse workspace call has wrong matrix or allocation extent")
        actual = bytearray()
        for i in range(n * n):
            atom = word(tensor + layout["elements"] + 4 * i)
            if owned_read(atom + layout["kind"], 1)[0] != layout["double_tag"]:
                raise ValueError("Inverse entry matrix is not completely binary64")
            actual.extend(owned_read(atom + layout["number"], 8))
        expected = b"".join(struct.pack("<d", value) for row in matrix for value in row)
        if actual != expected:
            raise ValueError("Inverse entry matrix differs from this case's complete input bits")
        entry_proof = {
            "matrix_order": n,
            "matrix_binary64_sha256": hashlib.sha256(actual).hexdigest(),
            "workspace_bytes": 24 * n * n,
            "caller": caller,
            "p1": p1,
            "p9": p9,
            "tensor": tensor,
        }
        machine.mem_write(sy["inverse_entries"], struct.pack("<I", scalar("inverse_entries") + 1))

    def checkpoint(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        nonlocal entry_proof
        del cpu, address, size, opaque
        count = scalar("inverse_cases")
        if count != len(rows) + 1:
            raise ValueError("Inverse fixture case sequence changed")
        row = dict(
            zip(
                FIELDS,
                struct.unpack("<6Ii7I", machine.mem_read(sy["inverse_record"], 56)),
                strict=True,
            )
        )
        row["session"] = string_at("session", 4096)
        row["prior"] = string_at("inverse_prior", 4096)
        # The versioned ARM view carries a bounded source pointer before its answer array.
        row["answer"] = (
            bytes(machine.mem_read(phase_view_addresses(machine, sy["view"])[2], 4096))
            .split(b"\0", 1)[0]
            .decode()
        )
        row["entry_proof"] = entry_proof
        entry_proof = None
        rows.append(row)
        if row["peak"] > row["budget"] or row["live"] or row["files"]:
            raise ValueError(("Inverse ARM ownership/quota", row))
        if (row["status"] or row["returned"]) and row["session"] != row["prior"]:
            raise ValueError(("Inverse ARM changed failed session", row))
        if row["kind"] == 1:
            name, matrix, expected = matrices[row["index"]]
            if row["status"] or row["returned"] or row["entries"] != 1:
                raise ValueError(("Inverse ARM numerical case failed", name, row))
            if binding(row["session"], "m") != matrix:
                raise ValueError("Inverse ARM changed its input matrix")
            row.update(oracle(matrix, binding(row["session"], "r"), expected))
            row["oracle"] = name
        if row["kind"] in (3, 4, 5) and row["entries"] != 1:
            raise ValueError("OOM/cancel/work failure occurred before the inverse algorithm")
        print(
            f"ARM inverse {count}: budget={row['budget']} kind={row['kind']} status={row['status']} peak={row['peak']}",
            flush=True,
        )

    handles = [
        machine.hook_add(UC_HOOK_CODE, entering, begin=allocation_address, end=allocation_address),
        machine.hook_add(
            UC_HOOK_CODE, checkpoint, begin=sy["inverse_checkpoint"], end=sy["inverse_checkpoint"]
        ),
    ]
    started = time.monotonic()
    evidence.update(passed=False, cases=rows, result=None, failure=None)
    try:
        machine.emu_start(sy["cas_inverse_phase_entry"], stop, count=2_000_000_000)
        result, failure = int(machine.reg_read(UC_ARM_REG_R0)), scalar("inverse_failure")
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
            inverse_ranges=inverse_extents,
            allocation_entry=allocation_address,
            host_wall_seconds=time.monotonic() - started,
            process_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )
    except (UcError, ValueError, RuntimeError) as error:
        evidence.update(
            error=str(error),
            result=int(machine.reg_read(UC_ARM_REG_R0)),
            failure=scalar("inverse_failure"),
        )
    finally:
        evidence.update(
            pc=int(machine.reg_read(UC_ARM_REG_PC)),
            completed_cases=len(rows),
            fixture_cases=scalar("inverse_cases"),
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
    output = args.output.resolve() if args.output else build / "inverse-phase"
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
                "message": "ARM inverse phase failed",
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
