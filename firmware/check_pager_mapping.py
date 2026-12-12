#!/usr/bin/env python3
"""Audit pinned pager entry fingerprints and its pure VA-to-sector arithmetic.

Accepts the separately acquired original SB. Never emits firmware bytes, boots
the model, installs a file mapping, or writes a device/MMU/exception register.
Only a bounded leaf of original ARM instructions runs in an isolated CPU fixture.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R4,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)
from unicorn.unicorn import Uc

from firmware.host_load import find_host_load
from firmware.sb_gate import GateReport, inspect

SB_SHA = "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5"
KERNEL_SHA = "ab82f41ddb963389621fbd77154101fbaf9fb93707fbaf6b37fe4f6b7c6b688b"
HVMI_SHA = "7ffc5ddfa8990b8e282c660f5dd42f14eb00a956493e29a99a7d8493e0d0d602"


class Machine(Protocol):
    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def hook_add(self, kind: int, callback: Callable[[Machine, int, int, object], None]) -> int: ...
    def emu_start(self, begin: int, until: int, *, count: int) -> None: ...


create_machine = cast(Callable[[int, int], Machine], Uc)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check(image: bytes) -> dict[str, object]:
    if digest(image) != SB_SHA:
        raise ValueError("Exact separately acquired Rev19148 original SB required")
    gate: GateReport = {}
    parts = inspect(image, gate)
    load = find_host_load(gate, 0x240C0, 0xAE90)
    offset = load.offset(0x240C0, 0xAE90)
    kernel = parts["host"][offset : offset + 0xAE90]
    hvmi = parts["hvmi"]
    if digest(kernel) != KERNEL_SHA or digest(hvmi) != HVMI_SHA:
        raise ValueError("Pinned resident kernel/HVMI identities changed")
    windows = (
        ("translation_table_lookup", "kernel", 0x2A014, 0x2A06E),
        ("two_fixed_region_lookup", "kernel", 0x2A15C, 0x2A1E2),
        ("cache_entry_discard", "kernel", 0x2A212, 0x2A24C),
        ("startup_resident_release", "kernel", 0x2A388, 0x2A418),
        ("relative_sector", "kernel", 0x2A418, 0x2A472),
        ("request_address_recorder", "kernel", 0x2AD52, 0x2AD9A),
        ("record_buffer_registration", "hvmi", 0xEE832, 0xEE83E),
        ("global_backing_bind", "hvmi", 0xEE83E, 0xEE864),
        ("backing_section_lookup", "hvmi", 0xEE864, 0xEE8E0),
        ("fixed_startup_page_bounds", "hvmi", 0xEE918, 0xEE962),
        ("startup_bind_caller", "hvmi", 0xF4AAE, 0xF4AD2),
    )
    fingerprints = []
    for name, part, begin, end in windows:
        data, base = (kernel, 0x240C0) if part == "kernel" else (hvmi, 0xE8000)
        fingerprints.append(
            {
                "role": name,
                "begin": hex(begin),
                "end_exclusive": hex(end),
                "sha256": digest(data[begin - base : end - base]),
            }
        )
    # No peripherals, page-fault machinery, filesystem or original OS tasks
    # exist in this fixture. The only executable path is this arithmetic leaf.
    cpu = create_machine(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_926)
    cpu.mem_map(0x10000, 0x20000)
    cpu.mem_write(0x240C0, kernel)
    cpu.mem_write(0x1C7F0, struct.pack("<I", 0xE8000))
    stack, stop = 0x3000000, 0x4000000
    cpu.mem_map(stack, 4096)
    cpu.mem_map(stop, 4096)

    def bounded(machine: Machine, address: int, size: int, opaque: object) -> None:
        del machine, size, opaque
        if not 0x2A418 <= address < 0x2A472:
            raise ValueError("Arithmetic fixture left its verified instruction window")

    cpu.hook_add(UC_HOOK_CODE, bounded)
    cases = []
    for sector_bytes in (512, 1024, 2048, 4096):
        for address in (0xE8000, 0xE8001, 0xE8FFF, 0xE9000, 0xF4000, 0x11007F, 0x6B8FFF):
            cpu.reg_write(UC_ARM_REG_SP, stack + 4096)
            cpu.reg_write(UC_ARM_REG_LR, stop)
            cpu.reg_write(UC_ARM_REG_R4, 0x12345678)
            cpu.reg_write(UC_ARM_REG_R0, address)
            cpu.reg_write(UC_ARM_REG_R1, sector_bytes)
            cpu.emu_start(0x2A419, stop, count=1000)
            expected = ((address - 0xE8000) // 4096) * (4096 // sector_bytes)
            if (
                cpu.reg_read(UC_ARM_REG_PC) != stop
                or cpu.reg_read(UC_ARM_REG_R0) != expected
                or cpu.reg_read(UC_ARM_REG_SP) != stack + 4096
                or cpu.reg_read(UC_ARM_REG_R4) != 0x12345678
            ):
                raise ValueError("Original arithmetic disagrees with independent integer formula")
            cases.append(
                {"address": hex(address), "sector_bytes": sector_bytes, "relative_sector": expected}
            )
    return {
        "status": "PASS",
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "mmu_or_exception_modification": False,
        "isolated_instruction_leaf_only": True,
        "original_sb_sha256": SB_SHA,
        "kernel_sha256": KERNEL_SHA,
        "hvmi_sha256": HVMI_SHA,
        "function_fingerprints": fingerprints,
        "arithmetic_cases": cases,
        "case_count": len(cases),
        "scope": "Fixed firmware-base relative-sector calculation; no per-file mapping, backing ownership, teardown, dirty eviction, or original-OS timing is established.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("firmware", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = check(args.firmware.read_bytes())
    report["checker_sha256"] = digest(Path(__file__).read_bytes())
    with args.out.open("x") as stream:
        stream.write(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                "status": report["status"],
                "case_count": report["case_count"],
                "original_os_execution": False,
            }
        )
    )


if __name__ == "__main__":
    main()
