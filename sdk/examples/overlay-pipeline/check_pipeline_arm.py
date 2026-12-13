#!/usr/bin/env python3
"""Execute the built supervisor and both real AXRT phases at public API boundaries."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)
from unicorn.unicorn import Uc

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from runtime.tools.axf import parse as parse_app
from tools.axrt import parse as parse_phase

STACK, DATA, TRAPS, HEAP = 0x3000000, 0x4000000, 0x5000000, 0x6000000
RETURN, PATHS, PUBLICATION, INPUT = TRAPS + 0xFFC, DATA + 256, DATA + 512, DATA + 768
CASES = ("normal", "invalid_input", "corrupt_report", "no_service", "publish_error", "free_retry")


class Machine(Protocol):
    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytes: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def emu_start(self, begin: int, until: int, *, count: int) -> None: ...
    def hook_add(self, kind: int, callback: Callable[[Machine, int, int, object], None]) -> int: ...


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def check(output: Path, scenario: str, base: int) -> dict[str, object]:
    axf = output / "dist/overlay-pipeline-0.1.0.axf"
    app = parse_app(axf.read_bytes())
    phases = {
        name: (output / "dist/Resources/Overlays" / (name + ".axrt")).read_bytes()
        for name in ("analyze", "report")
    }
    metadata = {name: parse_phase(blob) for name, blob in phases.items()}
    revision = metadata["analyze"]["firmware_revision"]
    assert all(item["firmware_revision"] == revision for item in metadata.values())
    with (output / "supervisor/overlay-pipeline-0.1.0.elf").open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {symbol.name: base + int(symbol["st_value"]) for symbol in table.iter_symbols()}
        sizes = {symbol.name: int(symbol["st_size"]) for symbol in table.iter_symbols()}
    # This exact ARM build's private example layout; public ABI offsets below
    # are also compile-time asserted by services/include/aspex.h.
    assert sizes["pipeline"] == 28 + 152
    owner, data = symbols["pipeline"], symbols["pipeline"] + 28
    create_machine = cast(Callable[[int, int], Machine], Uc)
    machine = create_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    extent = app.metadata["image_bytes"] + app.metadata["bss_bytes"]
    stack_bytes = app.metadata["stack_bytes"]
    for address, count in (
        (base, (extent + 4095) & ~4095),
        (STACK, stack_bytes),
        (DATA, 4096),
        (TRAPS, 4096),
        (HEAP, 65536),
    ):
        machine.mem_map(address, count)
    payload = bytearray(app.payload)
    for offset in app.relocations:
        struct.pack_into("<I", payload, offset, struct.unpack_from("<I", payload, offset)[0] + base)
    machine.mem_write(base, bytes(payload))
    machine.mem_write(STACK, b"\xa5" * stack_bytes)
    api = bytearray(136)
    api[:20] = words(0x31505841, 1 | (8 << 16), len(api), revision, 131072)
    for offset in (76, 84, 88, 92, 120, 132):
        struct.pack_into("<I", api, offset, TRAPS + offset)
    struct.pack_into("<I", api, 68, DATA)
    struct.pack_into("<I", api, 124, PATHS)
    machine.mem_write(DATA, bytes(api))
    machine.mem_write(PATHS, words(36, TRAPS + 0x200))
    machine.mem_write(PUBLICATION, words(12, 1, TRAPS + 0x204))
    machine.mem_write(INPUT, b"/Documents/overlay-input.csv\0")
    source = (output / "dist/Documents/overlay-input.csv").read_bytes()
    if scenario == "invalid_input":
        source = b"32768\n"
    if scenario == "corrupt_report":
        corrupted = bytearray(phases["report"])
        corrupted[68] ^= 0x80
        phases["report"] = bytes(corrupted)
    files = {"/Documents/overlay-input.csv": source} | {
        "/Resources/Overlays/" + name + ".axrt": blob for name, blob in phases.items()
    }
    handles: dict[int, tuple[str, int]] = {}
    next_handle = 1
    allocation = peak = allocations = releases = publications = 0
    entered: list[str] = []
    current = ""
    published = False
    events: list[str] = []

    def u32(address: int) -> int:
        return int(struct.unpack("<I", machine.mem_read(address, 4))[0])

    def hook(uc: Machine, address: int, size: int, user: object) -> None:
        nonlocal next_handle, allocation, peak, allocations, releases, publications
        nonlocal current, published
        del size, user
        if HEAP <= address < HEAP + 65536:
            assert allocation and published and u32(owner + 24) == 1
            if address == HEAP + 8 + metadata[current]["entry_offset"]:
                assert not any(path.endswith(".axrt") for path, _ in handles.values())
                if current == "report":
                    assert not handles
                entered.append(current)
                events.append("enter:" + current)
            return
        if not TRAPS <= address < RETURN:
            return
        a, b, c, d = (
            uc.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        )
        assert a == DATA
        offset, result = address - TRAPS, 0
        if offset == 0x200:
            path = bytes(uc.mem_read(b, 128)).split(b"\0", 1)[0].decode("ascii")
            assert path in files and c == 1
            result, next_handle = next_handle, next_handle + 1
            handles[result] = (path, 0)
            if path.endswith(".axrt"):
                current = Path(path).stem
            events.append("open:" + path)
        elif offset == 76:
            path, position = handles[b]
            blob = files[path]
            result = min(d, len(blob) - position, 3 if path.endswith(".csv") else 11)
            uc.mem_write(c, blob[position : position + result])
            handles[b] = (path, position + result)
        elif offset == 120:
            result = len(files[handles[b][0]])
        elif offset == 84:
            events.append("close:" + handles[b][0])
            del handles[b]
        elif offset == 88:
            assert not allocation, "a second phase must never overlap the first owner"
            allocation = b
            peak = max(peak, b)
            allocations += 1
            published = False
            # Deliberately unaligned original allocation; publication must align.
            uc.mem_write(HEAP + 1, b"\xa5" * b)
            result = HEAP + 1
        elif offset == 92:
            assert b == HEAP + 1 and allocation and not u32(owner + 8) and not u32(owner + 24)
            assert bytes(uc.mem_read(b, allocation)) == bytes(allocation)
            releases += 1
            events.append("release:" + current)
            if scenario == "free_retry" and releases == 1:
                result = -7
            else:
                allocation, published = 0, False
        elif offset == 132:
            assert (b, c, u32(d)) == (8, 1, 28)
            if scenario == "no_service":
                result = -6
            else:
                uc.mem_write(d, words(28, 8, 1, 0, 12, PUBLICATION, DATA))
        elif offset == 0x204:
            assert b == HEAP + 8 and c == metadata[current]["image_bytes"]
            assert not any(path.endswith(".axrt") for path, _ in handles.values())
            bss = metadata[current]["bss_bytes"]
            assert bytes(uc.mem_read(b + c, bss)) == bytes(bss)
            publications += 1
            if scenario == "publish_error":
                result = -7
            else:
                published = True
        else:
            raise AssertionError(f"unexpected public API offset {offset}")
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    machine.hook_add(UC_HOOK_CODE, hook)

    def invoke(name: str, *args: int) -> int:
        machine.reg_write(UC_ARM_REG_CPSR, 0xD3)
        machine.reg_write(UC_ARM_REG_SP, STACK + stack_bytes - 16)
        machine.reg_write(UC_ARM_REG_LR, RETURN)
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), args, strict=False):
            machine.reg_write(reg, value)
        machine.emu_start(symbols[name], RETURN, count=2_000_000)
        assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "bounded execution must return"
        raw = machine.reg_read(UC_ARM_REG_R0)
        return raw - 0x100000000 if raw & 0x80000000 else raw

    result = invoke("overlay_pipeline_run", DATA, INPUT, owner)
    expected = {
        "normal": 0,
        "invalid_input": -13,
        "corrupt_report": -5,
        "no_service": -6,
        "publish_error": -7,
        "free_retry": -7,
    }[scenario]
    assert result == expected, (scenario, result, expected)
    assert not handles
    expected_entries = (
        ["analyze", "report"]
        if scenario == "normal"
        else ["analyze"]
        if scenario in ("invalid_input", "corrupt_report", "free_retry")
        else []
    )
    assert entered == expected_entries
    if scenario == "free_retry":
        assert allocation and u32(owner) == HEAP + 1 and u32(owner + 8) == 0
        assert invoke("overlay_pipeline_run", DATA, INPUT, owner) == -11
    assert invoke("overlay_pipeline_end", DATA, owner) == 0
    assert not allocation and bytes(machine.mem_read(owner, 28)) == bytes(28)
    lines = [
        bytes(machine.mem_read(data + 24 + i * 32, 32)).split(b"\0", 1)[0].decode("ascii")
        for i in range(4)
    ]
    if scenario == "normal":
        assert struct.unpack("<IIIiii", machine.mem_read(data, 24)) == (152, 1, 6, -9, 28, 42)
        assert lines == ["Count: 6", "Minimum: -9", "Maximum: 28", "Sum: 42"]
        assert allocations == releases == publications == 2
        assert peak == max(
            item["image_bytes"] + item["bss_bytes"] + 7 for item in metadata.values()
        )
    return {
        "scenario": scenario,
        "firmware_revision": revision,
        "base": base,
        "status": result,
        "entered": entered,
        "allocations": allocations,
        "release_attempts": releases,
        "peak_phase_allocation_bytes": peak,
        "lines": lines,
        "events": events,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    cases = [
        check(args.build, scenario, base) for base in (0x1000000, 0x1800000) for scenario in CASES
    ]
    report = {
        "schema": "aspex.sdk.overlay-pipeline-arm.v1",
        "status": "passed",
        "cases": cases,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "artifact_sha256": {
            str(path.relative_to(args.build)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in args.build.glob("dist/**/*")
            if path.is_file()
        },
    }
    (args.build / "arm-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"status": "passed", "cases": len(cases)}))


if __name__ == "__main__":
    main()
