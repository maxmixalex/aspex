#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Probe experimental mixed ARM/Thumb ELF relocation; never emit an AXF."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from collections import Counter
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection


def probe(root: Path, fix_veneers: bool) -> dict[str, object]:
    sys.path.insert(0, str(root))
    from arm_fixture import create_machine
    from unicorn import UC_ARCH_ARM, UC_MODE_ARM
    from unicorn.arm_const import (
        UC_ARM_REG_CPSR,
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_SP,
    )
    from unicorn.unicorn_py3.unicorn import UcError

    path = root / "eigenmath-port/build-arm/cas-contract.elf"
    base, stack, stop = 0x1000000, 0x3000000, 0x4000000
    machine = create_machine(UC_ARCH_ARM, UC_MODE_ARM)
    absolute: set[int] = set()
    kinds: Counter[int] = Counter()
    veneers = []
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        allocated = {i for i, section in enumerate(elf.iter_sections()) if section["sh_flags"] & 2}
        segments = [segment for segment in elf.iter_segments() if segment["p_type"] == "PT_LOAD"]
        extent = max(int(segment["p_vaddr"]) + int(segment["p_memsz"]) for segment in segments)
        machine.mem_map(base, (extent + 4095) & ~4095)
        for segment in segments:
            machine.mem_write(base + int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        items = list(table.iter_symbols())
        symbols = {item.name: base + int(item["st_value"]) for item in items}
        functions = {
            int(item["st_value"]) for item in items if item["st_info"]["type"] == "STT_FUNC"
        }
        for section in elf.iter_sections():
            if not isinstance(section, RelocationSection) or section["sh_info"] not in allocated:
                continue
            for relocation in section.iter_relocations():
                kind, offset = int(relocation["r_info_type"]), int(relocation["r_offset"])
                if kind not in (1, 2, 3, 10, 28, 29, 38, 40):
                    raise ValueError(f"Unexamined relocation kind {kind}")
                kinds[kind] += 1
                if kind in (2, 38):
                    if offset % 4 or offset in absolute:
                        raise ValueError("Misaligned or repeated absolute relocation")
                    value = struct.unpack("<I", machine.mem_read(base + offset, 4))[0]
                    if value >= extent:
                        raise ValueError("External absolute target")
                    absolute.add(offset)
                    machine.mem_write(base + offset, struct.pack("<I", base + value))
        for item in items:
            if not item.name.endswith("_from_arm"):
                continue
            address = int(item["st_value"])
            words = struct.unpack("<III", machine.mem_read(base + address, 12))
            if (
                words[:2] != (0xE59FC000, 0xE12FFF1C)
                or not words[2] & 1
                or words[2] not in functions
            ):
                raise ValueError(f"Unrecognized interworking veneer {item.name}")
            if address + 8 in absolute:
                raise ValueError("Veneer is already covered by ordinary relocation metadata")
            veneers.append({"symbol": item.name, "literal_offset": address + 8, "target": words[2]})
            if fix_veneers:
                machine.mem_write(base + address + 8, struct.pack("<I", base + words[2]))
    machine.mem_map(stack, 16384)
    machine.mem_write(stack, b"\xa5" * 16384)
    machine.mem_map(stop, 4096)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, stack + 16384 - 16)
    machine.reg_write(UC_ARM_REG_LR, stop)
    failure = ""
    try:
        machine.emu_start(symbols["cas_contract_entry"], stop, count=250000000)
    except UcError as exc:
        failure = str(exc)
    pc, result = machine.reg_read(UC_ARM_REG_PC), machine.reg_read(UC_ARM_REG_R0)
    completed = pc == stop and result == 0
    count = struct.unpack("<I", machine.mem_read(symbols["fixture_cases"], 4))[0]
    expected = completed and count == 19 if fix_veneers else bool(failure) and pc < extent
    if not expected:
        raise ValueError(f"Unexpected relocation result: {pc=:x}, {result=}, {failure=}")
    return {
        "status": "passed" if completed else "expected-unmapped-branch",
        "elf_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "base": base,
        "experimental_veneer_fixups": fix_veneers,
        "relocation_kinds": dict(kinds),
        "ordinary_absolute_fixups": len(absolute),
        "unrecorded_veneer_literals": veneers,
        "pc": pc,
        "return_value": result,
        "feature_cases": count,
        "failure": failure,
        "axf_produced": False,
        "production_validator_changed": False,
        "original_os_execution": False,
        "proof_scope": "Exact linked ELF fixture at this base; not a general mixed-code validator",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    results = [probe(args.root.resolve(), False), probe(args.root.resolve(), True)]
    args.out.write_text(json.dumps(results, indent=2) + "\n")
    print(
        json.dumps(
            [{k: r[k] for k in ("status", "pc", "feature_cases", "failure")} for r in results]
        )
    )


if __name__ == "__main__":
    main()
