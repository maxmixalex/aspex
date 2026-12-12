#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Execute actual ARM926 phase modules with a strict 16 KiB guarded stack."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from native_phase_sampler import NativePhaseSampler
from unicorn import UC_ARCH_ARM, UC_HOOK_BLOCK, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)
from unicorn.unicorn import Uc, UcError

CASE_COUNT = 48
STACK_BYTES = 16384


class ArmMachine(Protocol):
    """Integer ARM subset at the untyped Unicorn dependency boundary."""

    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytearray: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def hook_add(
        self,
        kind: int,
        callback: Callable[[ArmMachine, int, int, object], None],
        *,
        begin: int = 1,
        end: int = 0,
    ) -> int: ...
    def hook_del(self, handle: int) -> None: ...
    def emu_start(self, begin: int, until: int, *, count: int = 0) -> None: ...


create_arm_machine = cast(Callable[[int, int], ArmMachine], Uc)


def phase_view_addresses(machine: ArmMachine, address: int) -> tuple[int, int, int]:
    """Decode the explicitly versioned ARM phase view, including its source borrow."""
    magic, version, size, _, source, capacity = struct.unpack("<6I", machine.mem_read(address, 24))
    if (
        (magic, version, size) != (0x31504345, 0x1000A, 6360)
        or not source
        or not 1 <= capacity <= 4096
    ):
        raise ValueError("ARM phase view layout or borrowed source extent differs")
    return source, capacity, address + 24


def execute(output: Path, offset: int, *, python_sampler: bool = False) -> dict[str, object]:
    if offset < 0 or offset > 4096 or offset % 16:
        raise ValueError("Arena offset must be a multiple of 16 in [0, 4096]")
    path = output / "contract/phase-contract.elf"
    elf_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    decoded: object = json.loads((output / "build.json").read_text())
    if not isinstance(decoded, dict) or decoded.get("contract_elf_sha256") != elf_hash:
        raise ValueError("ARM contract ELF differs from the matched build receipt")
    u = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    u.ctl_set_cpu_model(UC_CPU_ARM_926)
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [segment for segment in elf.iter_segments() if segment["p_type"] == "PT_LOAD"]
        extent = max(int(segment["p_vaddr"]) + int(segment["p_memsz"]) for segment in segments)
        u.mem_map(0, (extent + 4095) & ~4095)
        for segment in segments:
            u.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("ARM contract symbol table is missing")
        symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
        symbol_sizes = {symbol.name: int(symbol["st_size"]) for symbol in table.iter_symbols()}
    record_bytes, io_record_bytes = (
        symbol_sizes["fixture_records"],
        symbol_sizes["fixture_io_records"],
    )
    if record_bytes % 28 or io_record_bytes % 48:
        raise ValueError("ARM contract record layout differs")
    record_capacity = min(record_bytes // 28, io_record_bytes // 48)
    if record_capacity < CASE_COUNT:
        raise ValueError("ARM contract record storage cannot hold all required cases")
    stack, stop = 0x3000000, 0x4000000
    u.mem_map(stack, STACK_BYTES)
    u.mem_write(stack, b"\xa5" * STACK_BYTES)
    u.mem_map(stop, 4096)
    initial_sp = stack + STACK_BYTES
    u.reg_write(UC_ARM_REG_CPSR, 0x10)
    u.reg_write(UC_ARM_REG_SP, initial_sp)
    u.reg_write(UC_ARM_REG_LR, stop)
    u.mem_write(symbols["fixture_arena_offset"], struct.pack("<I", offset))
    metrics = {"min_sp": initial_sp, "blocks": 0}
    active_phase: dict[str, int] | None = None
    phase_metrics: list[dict[str, int]] = []

    def block(machine: ArmMachine, address: int, size: int, opaque: object) -> None:
        nonlocal active_phase
        del size, opaque
        metrics["blocks"] += 1
        sp = machine.reg_read(UC_ARM_REG_SP)
        metrics["min_sp"] = min(metrics["min_sp"], sp)
        if active_phase is not None:
            active_phase["min_sp"] = min(active_phase["min_sp"], sp)
            if address == active_phase["return_pc"]:
                phase_metrics.append(
                    {
                        "basic_blocks": metrics["blocks"] - active_phase["start_block"],
                        "stack_observed_bytes": initial_sp - active_phase["min_sp"],
                        "return": machine.reg_read(UC_ARM_REG_R0),
                    }
                )
                active_phase = None
        if address == symbols["cas_evaluate_phase"]:
            active_phase = {
                "start_block": metrics["blocks"],
                "min_sp": sp,
                "return_pc": machine.reg_read(UC_ARM_REG_LR) & ~1,
            }

    native = None
    if python_sampler or os.name != "posix":
        u.hook_add(UC_HOOK_BLOCK, block)
    else:
        native = NativePhaseSampler(u, initial_sp, symbols["cas_evaluate_phase"], CASE_COUNT + 12)
    sampler_error = 0
    started = time.monotonic()
    error = None
    try:
        u.emu_start(symbols["cas_contract_entry"], stop, count=900000000)
    except UcError as exception:
        error = str(exception)
    finally:
        if native is not None:
            try:
                metrics, phase_metrics, sampler_error = native.snapshot()
            finally:
                native.close()

    def scalar(name: str) -> int:
        return int.from_bytes(u.mem_read(symbols[name], 4), "little")

    cases = scalar("fixture_cases")
    if cases > record_capacity:
        raise ValueError("ARM contract case table overflow")
    rows = [
        dict(
            zip(
                (
                    "api_peak",
                    "engine_peak",
                    "polls",
                    "publications",
                    "file_reads",
                    "status",
                    "api_allocations",
                ),
                struct.unpack("<7I", u.mem_read(symbols["fixture_records"] + index * 28, 28)),
                strict=True,
            )
        )
        for index in range(cases)
    ]
    io_rows = [
        dict(
            zip(
                (
                    "opens",
                    "seeks",
                    "reads",
                    "bytes",
                    "closes",
                    "sizes",
                    "rule_opens",
                    "rule_seeks",
                    "rule_reads",
                    "rule_bytes",
                    "rule_closes",
                    "rule_sizes",
                ),
                struct.unpack("<12I", u.mem_read(symbols["fixture_io_records"] + index * 48, 48)),
                strict=True,
            )
        )
        for index in range(cases)
    ]
    result = u.reg_read(UC_ARM_REG_R0)
    live, files = scalar("fixture_live"), scalar("fixture_file_open")
    heap_budget = scalar("fixture_heap_budget")
    engine_peak = max((row["engine_peak"] for row in rows), default=0)
    passed = (
        result == 0
        and u.reg_read(UC_ARM_REG_PC) == stop
        and u.reg_read(UC_ARM_REG_SP) == initial_sp
        and error is None
        and sampler_error == 0
        and cases == CASE_COUNT
        and live == 0
        and files == 0
        and heap_budget == 32768
        and engine_peak <= heap_budget
        and scalar("fixture_io_checks") == 9
        and len(phase_metrics) == CASE_COUNT + 12
        and stack <= metrics["min_sp"] <= initial_sp
    )
    report: dict[str, object] = {
        "status": "PASS" if passed else "FAIL",
        "return": result,
        "error": error,
        "pc": u.reg_read(UC_ARM_REG_PC),
        "arena_offset": offset,
        "block_sampler": "native" if native is not None else "python",
        "block_sampler_error": sampler_error,
        "elf_sha256": elf_hash,
        "arm926_instructions": True,
        "actual_axrt_loader": True,
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "cache_publication": "modeled ownership and closed-file checks; no physical cache",
        "stack_reserved_bytes": STACK_BYTES,
        "stack_observed_bytes": initial_sp - metrics["min_sp"],
        "stack_balanced_at_return": u.reg_read(UC_ARM_REG_SP) == initial_sp,
        "app_allocator_peak_bytes": scalar("fixture_peak"),
        "app_allocator_calls": scalar("fixture_calls"),
        "engine_heap_budget_bytes": heap_budget,
        "engine_allocator_peak_bytes": engine_peak,
        "app_allocator_live_at_return": live,
        "file_handles_live_at_return": files,
        "file_handles_peak": scalar("fixture_file_peak"),
        "publications": scalar("fixture_publish"),
        "cases": rows,
        "io_cases": io_rows,
        "io_failure_checks": scalar("fixture_io_checks"),
        "phase_execution": phase_metrics,
        "basic_blocks": metrics["blocks"],
        "host_seconds": round(time.monotonic() - started, 3),
    }
    if not passed:
        report["answer"] = (
            bytes(u.mem_read(phase_view_addresses(u, symbols["view"])[2], 4096))
            .split(b"\0")[0]
            .decode(errors="replace")
        )
        report["session"] = (
            bytes(u.mem_read(symbols["session"], 4096)).split(b"\0")[0].decode(errors="replace")
        )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    report = execute(args.output, args.offset)
    (args.output / f"phase-contract-{args.offset}.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print(json.dumps(report), flush=True)
    if report["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
