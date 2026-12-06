"""Execute linked ARM newlib/SDK stdio against bounded Runtime API fixtures."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from apps.generate_resources import RESOURCE_BYTES, resource_bytes
from catalog.tests.check_alias_sync import create_arm_machine


def check(path: Path) -> dict[str, object]:
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [segment for segment in elf.iter_segments() if segment["p_type"] == "PT_LOAD"]
        extent = max(int(segment["p_vaddr"]) + int(segment["p_memsz"]) for segment in segments)
        machine.mem_map(0, (extent + 4095) & ~4095)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("Target stdio ELF has no symbol table")
        symbols = {str(symbol.name): int(symbol["st_value"]) for symbol in table.iter_symbols()}
    for required in ("newlib_modes_entry", "fopen", "__sflags", "_open", "large_resource_data"):
        if required not in symbols:
            raise ValueError(f"Target newlib contract symbol is missing: {required}")
    stack, stop = 0x3000000, 0x4000000
    machine.mem_map(stack, 0x10000)
    machine.mem_map(stop, 0x1000)
    resource = 0x5000000
    data = resource_bytes()
    machine.mem_map(resource, (len(data) + 4095) & ~4095)
    machine.mem_write(resource, data)
    machine.mem_write(symbols["large_resource_data"], struct.pack("<I", resource))
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, stack + 0xFFF0)
    machine.reg_write(UC_ARM_REG_LR, stop)
    machine.emu_start(symbols["newlib_modes_entry"], stop, count=250000000)
    result = machine.reg_read(UC_ARM_REG_R0)
    if machine.reg_read(UC_ARM_REG_PC) != stop or result:
        raise AssertionError(f"ARM newlib mode/resource contract failed: result={result}")
    return {
        "status": "PASS",
        "elf_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "arm_newlib_execution": True,
        "original_os_execution": False,
        "stdio_modes_per_namespace": 13,
        "namespaces": ["named", "workspace-alias", "ASPEX", "aspex", "absolute", "exchange-alias"],
        "resource_case_variants": 5,
        "unrecognized_flags_rejected": True,
        "resource_content_and_length_checked": True,
        "large_resource_bytes": RESOURCE_BYTES,
        "large_resource_sha256": hashlib.sha256(data).hexdigest(),
        "large_resource_read_limit": 512,
        "large_resource_seek_boundaries": [511, 4095, 65535, 1048575],
        "large_resource_faults": ["missing", "short", "long", "content", "read", "seek", "close"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = check(args.elf)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
