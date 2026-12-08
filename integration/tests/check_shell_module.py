#!/usr/bin/env python3
"""Execute the exact paired Core loader and relocated Shell entry on ARM926.

Only allocator, bounded source reads and publication are boundary fixtures.
This does not execute the original OS or provide LCD/USB acceptance.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, TypedDict, cast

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

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from catalog.tests.check_alias_sync import REGS, SAVED, ArmMachine, create_arm_machine
from tools.arm_image import read_arm_image
from tools.axrt import parse

CORE = 0x100000
DATA = 0xC00000
STACK = 0xD00000
STOP = 0xF00000
READ, ALLOCATE, RELEASE, PUBLISH = (STOP + offset for offset in (16, 32, 48, 64))


class ModuleMachine(ArmMachine, Protocol):
    """Additional Unicorn controls used by this bounded module fixture."""

    def ctl_set_cpu_model(self, model: int) -> None: ...
    def hook_add(
        self,
        kind: int,
        callback: Callable[[ArmMachine, int, int, object], None],
        user_data: object = None,
        *,
        begin: int = 1,
        end: int = 0,
    ) -> int: ...


class EntryState(TypedDict):
    function: str
    address: int
    thumb: bool


class ExecutionResult(TypedDict):
    heap_base: int
    short_read: bool
    corrupt_image: bool
    loader_status: int
    reads: list[tuple[int, int]]
    publishes: int
    releases: int
    entry_states: list[EntryState]


def symbols(path: Path) -> dict[str, int]:
    with path.open("rb") as file:
        table = ELFFile(file).get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection), "ELF symbol table is missing"
        return {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}


def execute(
    folder: Path, heap: int, *, short: bool = False, corrupt: bool = False
) -> ExecutionResult:
    receipt = json.loads((folder / "build.json").read_text())
    core_elf, shell_elf = folder / "aspex-runtime.elf", folder / "aspex-shell.elf"
    for path, key in ((core_elf, "elf_sha256"), (shell_elf, "shell_elf_sha256")):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == receipt[key]
    raw = (folder / "dist/aspex-runtime.axrt").read_bytes()
    header = parse(raw)
    assert header["format"] == 2 and header["sha256"] == receipt["sha256"]
    child = raw[64 + header["image_bytes"] + 4 * header["reloc_count"] :]
    shell = header["shell"]
    if corrupt:
        child = child[:64] + bytes([child[64] ^ 1]) + child[65:]
    source = read_arm_image(
        core_elf, entry_symbol="ax_runtime_dispatch", instruction_set=receipt["instruction_set"]
    )
    core_symbols, shell_symbols = symbols(core_elf), symbols(shell_elf)
    payload = bytearray(source["payload"])
    assert payload == raw[64 : 64 + header["image_bytes"]]
    for site in source["relocations"]:
        struct.pack_into("<I", payload, site, CORE + struct.unpack_from("<I", payload, site)[0])
    uc = cast(ModuleMachine, create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM))
    uc.ctl_set_cpu_model(UC_CPU_ARM_926)
    uc.mem_map(CORE, (len(payload) + source["bss"] + 4095) & ~4095)
    uc.mem_write(CORE, bytes(payload))
    uc.mem_map(heap, (shell["image_bytes"] + shell["bss_bytes"] + 4095 + 32) & ~4095)
    for start in (DATA, STACK, STOP):
        uc.mem_map(start, 65536)
    io, descriptor, image = DATA, DATA + 64, DATA + 128
    uc.mem_write(io, struct.pack("<9I", DATA, 0, 0, 0, 0, ALLOCATE, RELEASE, PUBLISH, 0))
    uc.mem_write(
        descriptor,
        struct.pack(
            "<7I", 28, 0x10000, len(child), shell["module_version"], shell["crc32"], DATA, READ
        ),
    )
    allocation = heap + 1
    owned = 0
    reads: list[tuple[int, int]] = []
    published = 0
    freed = 0
    states: list[EntryState] = []

    def hook(machine: ArmMachine, address: int, size: int, user: object) -> None:
        nonlocal owned, published, freed
        del size, user
        a, b, c, d = [machine.reg_read(register) for register in REGS]
        if address == READ:
            assert a == DATA and b <= len(child) and d <= len(child) - b
            reads.append((b, d))
            result = d - 1 if short and b == 64 else d
            machine.mem_write(c, child[b : b + result])
        elif address == ALLOCATE:
            assert a == DATA and not owned
            assert b == shell["image_bytes"] + shell["bss_bytes"] + 7
            owned = b
            machine.mem_write(allocation, b"\xa5" * owned)
            result = allocation
        elif address == RELEASE:
            assert a == DATA and b == allocation and owned
            assert bytes(machine.mem_read(b, owned)) == bytes(owned)
            owned = 0
            freed += 1
            result = 0
        elif address == PUBLISH:
            assert a == DATA and b == heap + 8 and c == shell["image_bytes"] and owned
            published += 1
            result = 0
        else:
            raise AssertionError(f"unexpected fixture boundary {address:#x}")
        machine.reg_write(UC_ARM_REG_R0, result)
        machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook, begin=READ, end=PUBLISH)

    def invoke(address: int, *arguments: int) -> int:
        uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        for register, value in zip(REGS, arguments, strict=False):
            uc.reg_write(register, value)
        expected = [0x54320000 + index for index in range(len(SAVED))]
        for register, value in zip(SAVED, expected, strict=True):
            uc.reg_write(register, value)
        uc.reg_write(UC_ARM_REG_SP, STACK + 65520)
        uc.reg_write(UC_ARM_REG_LR, STOP)
        uc.emu_start(address, STOP, count=20000000)
        assert uc.reg_read(UC_ARM_REG_PC) == STOP, "instruction limit reached"
        assert uc.reg_read(UC_ARM_REG_SP) == STACK + 65520
        assert [uc.reg_read(register) for register in SAVED] == expected
        result = uc.reg_read(UC_ARM_REG_R0)
        return result if result < 0x80000000 else result - 0x100000000

    status = invoke(CORE + core_symbols["ax_module_load"], io, descriptor, image)
    if short or corrupt:
        assert status == (-15 if short else -7), status
        assert not owned and not published and freed == 1
        assert bytes(uc.mem_read(image, 16)) == bytes(16)
    else:
        assert status == 0 and published == 1 and owned
        block, base, entry, count = struct.unpack("<4I", uc.mem_read(image, 16))
        assert (block, base, entry, count) == (allocation, heap + 8, heap + 8, owned)
        expected = bytearray(child[64 : 64 + shell["image_bytes"]])
        for site in struct.unpack_from(f"<{shell['reloc_count']}I", child, 64 + len(expected)):
            struct.pack_into(
                "<I", expected, site, base + struct.unpack_from("<I", expected, site)[0]
            )
        assert bytes(uc.mem_read(base, len(expected))) == expected
        assert bytes(uc.mem_read(base + len(expected), shell["bss_bytes"])) == bytes(
            shell["bss_bytes"]
        )

        def record(machine: ArmMachine, address: int, size: int, user: object) -> None:
            del size
            assert isinstance(user, str)
            states.append(
                {
                    "function": user,
                    "address": address,
                    "thumb": bool(machine.reg_read(UC_ARM_REG_CPSR) & 32),
                }
            )

        for name in ("ax_runtime_dispatch", "ax_shell_run"):
            address = base + (shell_symbols[name] & ~1)
            uc.hook_add(UC_HOOK_CODE, record, name, begin=address, end=address)
        assert invoke(entry, 0, 0) == -2  # The real Shell rejects a missing service API.
        assert states == [
            {"function": "ax_runtime_dispatch", "address": base, "thumb": False},
            {
                "function": "ax_shell_run",
                "address": base + (shell_symbols["ax_shell_run"] & ~1),
                "thumb": receipt["instruction_set"] == "arm-thumb-v5tej",
            },
        ]
        invoke(CORE + core_symbols["ax_module_unload"], io, image)
        assert not owned and freed == 1 and bytes(uc.mem_read(image, 16)) == bytes(16)
    return {
        "heap_base": heap,
        "short_read": short,
        "corrupt_image": corrupt,
        "loader_status": status,
        "reads": reads,
        "publishes": published,
        "releases": freed,
        "entry_states": states,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    folder = args.build_dir.resolve()
    cases = [execute(folder, heap) for heap in (0x500000, 0x900000)]
    cases += [execute(folder, 0x500000, short=True), execute(folder, 0x900000, corrupt=True)]
    report = {
        "schema": "aspex.shell-module.arm-contract.v1",
        "original_os_acceptance": False,
        "scope": "exact ARM926 module loader, relocated Shell entry and unload",
        "build_sha256": hashlib.sha256((folder / "build.json").read_bytes()).hexdigest(),
        "cases": cases,
        "success": True,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"cases": len(cases), "success": True, "output": str(args.out)}))


if __name__ == "__main__":
    main()
