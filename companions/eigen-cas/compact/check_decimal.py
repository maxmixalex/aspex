#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent bit-level decimal rounding and repeated session replay oracle."""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import resource
import struct
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

from check_capacity import SAVED, STACK_BYTES, sha
from check_engine import HERE, verify
from check_paged_math import compile_fixture, execute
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


def bits(value: float) -> int:
    return int(struct.unpack("<Q", struct.pack("<d", value))[0])


def exact_decimal(value: Fraction) -> str:
    numerator, denominator = value.numerator, value.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        raise ValueError("Oracle is not a terminating decimal")
    scale = max(twos, fives)
    return str(numerator * 2 ** (scale - twos) * 5 ** (scale - fives)) + ".0e-" + str(scale)


def cases() -> list[dict[str, Any]]:
    words = [
        0,
        1 << 63,
        1,
        2,
        (1 << 52) - 1,
        1 << 52,
        (1 << 52) + 1,
        0x7FEFFFFFFFFFFFFF,
        0xFFEFFFFFFFFFFFFF,
        0x3FF0000000000000,
        0x3FF0000000000001,
        0x3FE6A09E667F3BCC,
        bits(1e20),
        bits(1e-20),
        bits(-1e20),
        bits(-1e-20),
        (1 << 63) | 1,
        (1 << 63) | (1 << 52),
    ]
    generator = random.Random(340710007)
    while len(words) < 76:
        word = generator.getrandbits(64)
        if ((word >> 52) & 2047) != 2047:
            words.append(word)
    result = []
    for word in words:
        value = struct.unpack("<d", struct.pack("<Q", word))[0]
        text = format(value, ".17g")
        mantissa, marker, exponent = text.partition("e")
        if "." not in mantissa:
            text = mantissa + ".0" + marker + exponent
        result.append({"text": text, "bits": word, "status": 0})
    midpoints = [
        Fraction(1) + Fraction(1, 2**53),
        Fraction(1) + Fraction(3, 2**53),
        Fraction(1, 2**1075),
        Fraction(2**53 - 1, 2**1075),
        Fraction(2**1024) - Fraction(2**970),
    ]
    for midpoint in midpoints:
        for delta in (Fraction(0), Fraction(1, 10**1100), -Fraction(1, 10**1100)):
            value = midpoint + delta
            try:
                number = float(value)
            except OverflowError:
                number = math.inf
            result.append(
                {
                    "text": exact_decimal(value),
                    "bits": bits(number) if math.isfinite(number) else None,
                    "status": 0 if math.isfinite(number) else 1,
                }
            )
    for text in (
        "-" + exact_decimal(Fraction(1, 2**1075)),
        "0." + "123456789" * 440,
        "0." + ("123456789" * 455)[:4093],
        "1.0e" + "9" * 90,
        "-1.0e-" + "9" * 90,
        "0.0e" + "9" * 90,
        "0000000000000000.0000001",
        "1234567890.000000000000000000000000000e-9",
    ):
        number = float(text)
        result.append(
            {
                "text": text,
                "bits": bits(number) if math.isfinite(number) else None,
                "status": 0 if math.isfinite(number) else 1,
            }
        )
    return result


def exported_bits(session: str) -> int:
    text = next(line for line in session.splitlines() if line.startswith("last=quote("))[11:-1]
    return bits(float(text))


def host(build: Path, fixtures: list[dict[str, Any]]) -> dict[str, Any]:
    output = build / "decimal-host"
    binary = compile_fixture(build / "source/eigenmath-port", output)
    records = []
    for case in fixtures:
        row = execute(binary, case["text"], session="last=quote(0.0)\n", heap_budget=131072)
        if row["evaluation_status"] != case["status"] or (
            not case["status"] and exported_bits(row["session"]) != case["bits"]
        ):
            raise ValueError(("Host literal bits", case, row))
        if not case["status"]:
            for _ in range(2):
                replay = execute(binary, "last", session=row["session"], heap_budget=131072)
                if (
                    replay["evaluation_status"]
                    or exported_bits(replay["session"]) != case["bits"]
                    or replay["session"] != row["session"]
                ):
                    raise ValueError(("Host replay bits", case, row, replay))
                row = replay
        records.append(
            {"bits": case["bits"], "status": row["evaluation_status"], "peak": row["engine_peak"]}
        )
    long_text = "0." + "123456789" * 100
    allocation_results = []
    try:
        for cut in range(1000):
            os.environ["ASPEX_TEST_FAIL_AFTER"] = str(cut)
            row = execute(binary, long_text, session="last=quote(1/3)\n", heap_budget=131072)
            allocation_results.append({"cut": cut, "status": row["evaluation_status"]})
            if not row["evaluation_status"]:
                break
            if row["evaluation_status"] != 2 or row["session"] != "last=quote(1/3)\n":
                raise ValueError(("Parser OOM transaction", cut, row))
        else:
            raise ValueError("Parser allocation sweep did not complete")
    finally:
        os.environ.pop("ASPEX_TEST_FAIL_AFTER", None)
    cancel = execute(
        binary,
        long_text,
        fault="cancel-poll",
        after=6,
        session="last=quote(1/3)\n",
        heap_budget=131072,
    )
    if cancel["evaluation_status"] != 6 or cancel["session"] != "last=quote(1/3)\n":
        raise ValueError(("Parser cancellation transaction", cancel))
    return {"cases": records, "allocations": allocation_results, "cancellation": True}


def symbols(path: Path) -> dict[str, int]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        return {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}


def arm(build: Path, fixtures: list[dict[str, Any]]) -> dict[str, Any]:
    output = build / "decimal-phase"
    output.mkdir(exist_ok=False)
    header = (
        "struct decimal_case { const char* text; unsigned status; };\nstatic const struct decimal_case decimal_cases[] = {\n"
        + ",\n".join(
            "{" + json.dumps(case["text"]) + "," + str(case["status"]) + "}" for case in fixtures
        )
        + "};\n#define DECIMAL_CASE_COUNT "
        + str(len(fixtures))
        + "\n"
    )
    (output / "decimal_cases.h").write_text(header)
    commands = json.loads((build / "commands.json").read_text())
    original_compile = next(c for c in commands if any(x.endswith("/phase_contract.c") for x in c))
    original_link = next(c for c in commands if any(x.endswith("/phase-contract.elf") for x in c))
    obj, elf_path = output / "fixture.o", output / "fixture.elf"
    compile_command = [
        str(HERE / "decimal_phase_contract.c")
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
        else x.replace("--entry=cas_contract_entry", "--entry=cas_decimal_phase_entry")
        for x in original_link
    ]
    subprocess.run(compile_command, check=True)
    subprocess.run(link_command, check=True)
    probe = output / "layout.cpp"
    probe.write_text(
        '#include "defs.h"\n#include <stddef.h>\nextern "C" const unsigned decimal_layout[] = {LAST,offsetof(U,u.d),offsetof(U,k),DOUBLE,sizeof(U),offsetof(U,symbol_binding)};\n'
    )
    original_cpp = next(c for c in commands if any(x.endswith("/src/bignum.cpp") for x in c))
    probe_command = [
        str(probe)
        if x.endswith("/src/bignum.cpp")
        else str(output / "layout.o")
        if x.endswith("/bignum.o")
        else x
        for x in original_cpp
    ]
    probe_command.insert(1, "-fno-lto")
    # The existing later -flto would override a leading option.
    probe_command.append("-fno-lto")
    subprocess.run(probe_command, check=True)
    with (output / "layout.o").open("rb") as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        matches = table.get_symbol_by_name("decimal_layout")
        assert matches
        symbol = matches[0]
        data = elf.get_section(symbol["st_shndx"]).data()
        layout = struct.unpack_from("<6I", data, symbol["st_value"])
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    with elf_path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        extent = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(0, (extent + 4095) & ~4095)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
    sy, engine = symbols(elf_path), symbols(build / "engine/engine.elf")
    export = next(
        value for name, value in engine.items() if name.startswith("eigen_export_session")
    )
    base = sy["arena"] + 16  # First 16-byte fixture allocation header; loader aligns to 8.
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
    observed: int | None = None

    def scalar(name: str) -> int:
        return int.from_bytes(machine.mem_read(sy[name], 4), "little")

    def exporting(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        nonlocal observed
        del cpu, address, size, opaque
        pointer = int.from_bytes(
            machine.mem_read(base + engine["symtab"] + layout[4] * layout[0] + layout[5], 4),
            "little",
        )
        if machine.mem_read(pointer + layout[2], 1)[0] != layout[3]:
            raise ValueError("Decimal LAST was not a binary64 atom")
        observed = int.from_bytes(machine.mem_read(pointer + layout[1], 8), "little")

    def checkpoint(cpu: ArmMachine, address: int, size: int, opaque: object) -> None:
        nonlocal observed
        del cpu, address, size, opaque
        index = scalar("decimal_index")
        row = {
            "index": index,
            "replay": scalar("decimal_replay"),
            "budget": scalar("decimal_budget"),
            "status": scalar("decimal_status"),
            "peak": scalar("decimal_peak"),
            "api_peak": scalar("decimal_api_peak"),
            "bits": observed,
        }
        if row["status"] != fixtures[index]["status"] or observed != fixtures[index]["bits"]:
            raise ValueError(("Actual ARM literal/replay bits", fixtures[index], row))
        rows.append(row)
        observed = None
        if len(rows) % 64 == 0:
            print(f"ARM decimal bit checks: {len(rows)}", flush=True)

    machine.hook_add(UC_HOOK_CODE, exporting, begin=(base + export) & ~1, end=(base + export) & ~1)
    machine.hook_add(
        UC_HOOK_CODE, checkpoint, begin=sy["decimal_checkpoint"], end=sy["decimal_checkpoint"]
    )
    machine.emu_start(sy["cas_decimal_phase_entry"], stop, count=5_000_000_000)
    if (
        machine.reg_read(UC_ARM_REG_R0)
        or scalar("decimal_failure")
        or machine.reg_read(UC_ARM_REG_PC) != stop
        or machine.reg_read(UC_ARM_REG_SP) != stack + STACK_BYTES
        or any(
            machine.reg_read(register) != 0x12340000 + index for index, register in enumerate(SAVED)
        )
    ):
        raise ValueError(
            ("Decimal ARM fixture did not finish", machine.reg_read(UC_ARM_REG_R0), len(rows))
        )
    return {
        "cases": rows,
        "layout": layout,
        "commands": [compile_command, link_command, probe_command],
        "fixture_elf_sha256": sha(elf_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--arm-only", action="store_true")
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    names = (
        "decimal.cpp",
        "prepare_decimal.py",
        "decimal_phase_contract.c",
        "phase_contract.c",
    )
    verify(HERE, {name: receipt["companion_sources"]["compact/" + name] for name in names})
    verify(build / "resources", receipt["resources"])
    fixtures = cases()
    result: dict[str, Any] = {
        "schema": "aspex.decimal-bits.v1",
        "build_sha256": sha(build / "build.json"),
        "oracle_sha256": sha(Path(__file__)),
        "inputs": fixtures,
        "original_os_execution": False,
    }
    if not args.arm_only:
        result["host"] = host(build, fixtures)
        print(f"Host decimal bit checks: {len(fixtures)}", flush=True)
    result["arm"] = arm(build, fixtures)
    result["process_peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    (build / "decimal-report.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"inputs": len(fixtures), "arm_cases": len(result["arm"]["cases"])}))


if __name__ == "__main__":
    main()
