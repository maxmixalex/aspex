#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the actual isolated engine ELF through the opt-in reader on ARM926."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path
from typing import Protocol, cast

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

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

from catalog.tests.check_alias_sync import create_arm_machine
from tools.arm_image import read_arm_image


class Machine(Protocol):
    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def mem_read(self, address: int, size: int) -> bytes: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def emu_start(self, begin: int, until: int, *, count: int) -> None: ...


def check(path: Path, base: int) -> dict[str, object]:
    image = read_arm_image(path, instruction_set="arm-thumb-v5tej")
    with path.open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {item.name: base + int(item["st_value"]) for item in table.iter_symbols()}
    machine = cast(Machine, create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM))
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    payload = bytearray(image["payload"])
    for offset in image["relocations"]:
        value = struct.unpack_from("<I", payload, offset)[0]
        struct.pack_into("<I", payload, offset, base + value)
    machine.mem_map(base, (len(payload) + image["bss"] + 4095) & ~4095)
    machine.mem_write(base, bytes(payload))
    stack, stop = 0x3000000, 0x4000000
    machine.mem_map(stack, 16384)
    machine.mem_write(stack, b"\xa5" * 16384)
    machine.mem_map(stop, 4096)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, stack + 16384 - 16)
    machine.reg_write(UC_ARM_REG_LR, stop)
    machine.emu_start(symbols["cas_contract_entry"], stop, count=250000000)
    fields = {
        name: struct.unpack("<I", machine.mem_read(symbols[name], 4))[0]
        for name in (
            "fixture_cases",
            "fixture_peak",
            "fixture_live",
            "fixture_engine_live",
            "fixture_typed_session_replay",
        )
    }
    if (
        machine.reg_read(UC_ARM_REG_PC) != stop
        or machine.reg_read(UC_ARM_REG_R0) != 0
        or fields["fixture_cases"] != 19
        or fields["fixture_live"]
        or fields["fixture_engine_live"]
    ):
        raise ValueError(f"Mixed engine fixture failed: {fields}")
    memory = bytes(machine.mem_read(stack, 16384))
    first = next(i for i, value in enumerate(memory) if value != 0xA5)
    return {
        "status": "passed",
        "cpu_model": "ARM926",
        "base": base,
        "elf_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "reader_sha256": hashlib.sha256((ROOT / "tools/arm_image.py").read_bytes()).hexdigest(),
        "relocations": len(image["relocations"]),
        "veneer_literals": image["veneer_relocations"],
        "fixture_results": fields,
        "stack_written_bytes": 16384 - 16 - first,
        "original_os_execution": False,
        "axf_produced": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = [check(args.elf, base) for base in (0x1000000, 0x1800000)]
    args.out.write_text(json.dumps(rows, indent=2) + "\n")
    print(json.dumps(rows))


if __name__ == "__main__":
    main()
