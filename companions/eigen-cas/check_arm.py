#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Execute compiled ARM/newlib CAS with a simulated Runtime allocation API."""

import hashlib
import json
import struct
import time
from pathlib import Path

from arm_fixture import ArmMachine, create_machine
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_BLOCK, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

root = Path(__file__).resolve().parent
path = root / "eigenmath-port/build-arm/cas-contract.elf"
u = create_machine(UC_ARCH_ARM, UC_MODE_ARM)
with path.open("rb") as stream:
    elf = ELFFile(stream)
    segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
    extent = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
    u.mem_map(0, (extent + 4095) & ~4095)
    for segment in segments:
        u.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
    table = elf.get_section_by_name(".symtab")
    assert isinstance(table, SymbolTableSection)
    symbols = {str(s.name): int(s["st_value"]) for s in table.iter_symbols()}
stack, stop = 0x3000000, 0x4000000
u.mem_map(stack, 0x10000)
u.mem_write(stack, b"\xa5" * 0x10000)
u.mem_map(stop, 4096)
initial_sp = stack + 0xFFF0
u.reg_write(UC_ARM_REG_CPSR, 0x10)
u.reg_write(UC_ARM_REG_SP, initial_sp)
u.reg_write(UC_ARM_REG_LR, stop)
metrics = {"blocks": 0, "min_sp": initial_sp}


def block(machine: ArmMachine, address: int, size: int, unused: object) -> None:
    metrics["blocks"] += 1
    metrics["min_sp"] = min(metrics["min_sp"], machine.reg_read(UC_ARM_REG_SP))


u.hook_add(UC_HOOK_BLOCK, block)
t = time.monotonic()
u.emu_start(symbols["cas_contract_entry"], stop, count=250000000)
result = u.reg_read(UC_ARM_REG_R0)


def scalar(name: str) -> int:
    return int(struct.unpack("<I", u.mem_read(symbols[name], 4))[0])


rows = [
    dict(
        zip(
            ("live", "peak", "allocations", "polls"),
            struct.unpack("<IIII", u.mem_read(symbols["fixture_measurements"] + i * 16, 16)),
            strict=False,
        )
    )
    for i in range(scalar("fixture_cases"))
]
report = {
    "status": "passed" if result == 0 and u.reg_read(UC_ARM_REG_PC) == stop else "failed",
    "result": result,
    "pc": u.reg_read(UC_ARM_REG_PC),
    "elf_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    "arm_newlib_execution": True,
    "original_os_execution": False,
    "physical_hardware_execution": False,
    "feature_cases": scalar("fixture_cases"),
    "typed_session_replay": scalar("fixture_typed_session_replay") == 1,
    "injected_failure_positions": 64,
    "runtime_allocator_peak_bytes": scalar("fixture_peak"),
    "engine_live_after_reset": scalar("fixture_engine_live"),
    "newlib_retained_until_scope_cleanup": scalar("fixture_newlib_retained"),
    "scope_released_bytes": scalar("fixture_scope_released"),
    "runtime_allocator_live_after_scope_cleanup": scalar("fixture_live"),
    "runtime_allocator_calls": scalar("fixture_calls"),
    "stack_observed_bytes": initial_sp - metrics["min_sp"],
    "stack_reserved_bytes": 65536,
    "basic_blocks": metrics["blocks"],
    "host_emulation_seconds": round(time.monotonic() - t, 3),
    "cases": rows,
}
(root / "arm-cas-contract.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report))
assert report["status"] == "passed", bytes(u.mem_read(symbols["output"], 1000)).split(b"\0")[0]
