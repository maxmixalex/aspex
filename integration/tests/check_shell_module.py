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
import zlib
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
    resource_tail_omitted: bool
    resident_image_bytes: int
    corruption: str | None


def symbols(path: Path) -> dict[str, int]:
    with path.open("rb") as file:
        table = ELFFile(file).get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection), "ELF symbol table is missing"
        return {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}


def execute(
    folder: Path,
    heap: int,
    *,
    short: bool = False,
    corrupt: bool = False,
    fault: str | None = None,
) -> ExecutionResult:
    receipt = json.loads((folder / "build.json").read_text())
    core_elf, shell_elf = folder / "aspex-runtime.elf", folder / "aspex-shell.elf"
    for path, key in ((core_elf, "elf_sha256"), (shell_elf, "shell_elf_sha256")):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == receipt[key]
    raw = (folder / "dist/aspex-runtime.axrt").read_bytes()
    header = parse(raw)
    assert header["format"] == 2 and header["sha256"] == receipt["sha256"]
    child = raw[64 + header["image_bytes"] + 4 * header["reloc_count"] :]
    shell = header["shell"].copy()
    trimmed = bool(receipt.get("split_maintenance"))
    resident = struct.unpack_from("<I", child, 84)[0] if trimmed else shell["image_bytes"]
    omitted = shell["image_bytes"] - resident
    failure_status = -15 if short else -7
    if fault:
        assert trimmed
        changed = bytearray(child)
        first_site = struct.unpack_from("<I", changed, 64 + shell["image_bytes"])[0]
        if fault == "tail-target":
            struct.pack_into("<I", changed, 64 + first_site, resident)
            failure_status = -9
        elif fault == "bss-end":
            struct.pack_into(
                "<I", changed, 64 + first_site, shell["image_bytes"] + shell["bss_bytes"]
            )
            failure_status = -9
        elif fault == "tail-site":
            struct.pack_into("<I", changed, 64 + shell["image_bytes"], resident)
            failure_status = -9
        elif fault == "old-directory":
            struct.pack_into("<I", changed, 68, 0)
            failure_status = -2
        elif fault == "bad-entry":
            struct.pack_into("<I", changed, 64, 0xEA000000 | ((resident - 8) // 4))
            failure_status = -10
        elif fault == "wrong-resource-abi":
            struct.pack_into("<I", changed, 76, 1)
            failure_status = -2
        elif fault == "wrong-resource-version":
            struct.pack_into("<I", changed, 80, shell["module_version"] - 1)
            failure_status = -2
        elif fault == "resource-overlap":
            struct.pack_into("<I", changed, 84, resident - 8)
            failure_status = -2
        else:
            raise AssertionError(f"unknown corruption {fault}")
        struct.pack_into("<I", changed, 40, 0)
        shell["crc32"] = zlib.crc32(changed)
        struct.pack_into("<I", changed, 40, shell["crc32"])
        child = bytes(changed)
    if corrupt:
        child = child[:64] + bytes([child[64] ^ 1]) + child[65:]
    source = read_arm_image(
        core_elf, entry_symbol="ax_runtime_dispatch", instruction_set=receipt["instruction_set"]
    )
    core_symbols, shell_symbols = symbols(core_elf), symbols(shell_elf)
    assert receipt["migration_in_shell"] and receipt["migration_host_abi"] == 1
    assert "ax_native_environment_prepare" not in core_symbols
    assert "ax_native_environment_prepare" in shell_symbols
    with core_elf.open("rb") as file:
        rodata = ELFFile(file).get_section_by_name(".rodata")
        assert rodata is not None and not int(rodata["sh_flags"]) & 1
        assert int(rodata["sh_addr"]) <= core_symbols["ax_core_migration_host"]
        assert core_symbols["ax_core_migration_host"] + 92 <= int(rodata["sh_addr"]) + int(
            rodata["sh_size"]
        )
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
            assert b == resident + shell["bss_bytes"] + 7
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
            assert a == DATA and b == heap + 8 and c == resident and owned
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

    loader = "ax_module_load_prefix" if trimmed else "ax_module_load"
    status = invoke(CORE + core_symbols[loader], io, descriptor, image)
    if short or corrupt or fault:
        assert status == failure_status, status
        expected_release = 1 if not trimmed or fault in ("tail-target", "bss-end") else 0
        assert not owned and not published and freed == expected_release
        assert bytes(uc.mem_read(image, 20)) == bytes(20)
    else:
        assert status == 0 and published == 1 and owned
        block, base, entry, count, image_bytes = struct.unpack("<5I", uc.mem_read(image, 20))
        assert (block, base, entry, count, image_bytes) == (
            allocation,
            heap + 8,
            heap + 8,
            owned,
            resident,
        )
        expected = bytearray(child[64 : 64 + resident])
        for site in struct.unpack_from(
            f"<{shell['reloc_count']}I", child, 64 + shell["image_bytes"]
        ):
            assert site < resident
            target = struct.unpack_from("<I", expected, site)[0]
            assert target < resident or target >= shell["image_bytes"]
            if target >= shell["image_bytes"]:
                target -= omitted
            struct.pack_into("<I", expected, site, base + target)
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
        # First reject a missing private host before reading it. A valid paired
        # descriptor then reaches the real Shell, which rejects the missing API.
        assert invoke(entry, 0, 0) == -2
        assert len(states) == 1
        states.clear()
        operations, bad_host = DATA + 256, DATA + 512
        host = CORE + core_symbols["ax_core_migration_host"]
        host_bytes = int.from_bytes(uc.mem_read(host, 4), "little")
        assert host_bytes == 92
        # ARM private ax_shell_ops tail: 19 old words followed by host/migrate.
        uc.mem_write(operations, struct.pack("<21I", 84, DATA, *([0] * 17), host, STOP + 80))
        for offset, value in ((0, host_bytes - 4), (4, 2), (88, 0)):
            uc.mem_write(bad_host, bytes(uc.mem_read(host, host_bytes)))
            uc.mem_write(bad_host + offset, struct.pack("<I", value))
            uc.mem_write(operations + 76, struct.pack("<I", bad_host))
            assert invoke(entry, 0, operations) == -2
            assert len(states) == 1 and states[0]["function"] == "ax_runtime_dispatch"
            states.clear()
        uc.mem_write(operations + 76, struct.pack("<I", host))
        assert invoke(base + shell_symbols["ax_migration_bind"], host) == 0
        assert invoke(entry, 0, operations) == -11
        assert len(states) == 1
        states.clear()
        invoke(base + shell_symbols["ax_migration_unbind"])
        assert invoke(entry, 0, operations) == -2
        assert states == [
            {"function": "ax_runtime_dispatch", "address": base, "thumb": False},
            {
                "function": "ax_shell_run",
                "address": base + (shell_symbols["ax_shell_run"] & ~1),
                "thumb": receipt["instruction_set"] == "arm-thumb-v5tej",
            },
        ]
        for name in ("ax_migration_imports", "active_operations"):
            symbol = shell_symbols[name]
            if symbol >= shell["image_bytes"]:
                symbol -= omitted
            assert bytes(uc.mem_read(base + symbol, 4)) == bytes(4)
        # Execute Core's real admission/busy lifecycle up to the opaque original
        # OS adapter. The migration algorithms themselves have a separate full
        # native-file/real-FatFs fault fixture through this same imports table.
        environment, scope = DATA + 1024, DATA + 1536
        phase = base + shell_symbols["ax_native_environment_prepare"]
        gate = CORE + core_symbols["migrate_phase"]
        # Private runtime_session.c environment: fixed header and pending
        # handoff, two inline 32-word snapshots, selector, then Shell range.
        prefix_words = 8 + 2 * 32 + 1
        shell_range_offset = prefix_words * 4
        environment_words = [scope, *([0] * (prefix_words - 1)), base, image_bytes]
        uc.mem_write(environment, struct.pack(f"<{len(environment_words)}I", *environment_words))
        prepared = 0

        def original_adapter(machine: ArmMachine, address: int, size: int, user: object) -> None:
            nonlocal prepared
            del address, size, user
            assert machine.reg_read(REGS[0]) == scope and machine.reg_read(REGS[1]) == phase
            assert int.from_bytes(machine.mem_read(environment + 8, 4), "little") == 1
            assert not machine.reg_read(UC_ARM_REG_CPSR) & 32
            prepared += 1
            machine.reg_write(UC_ARM_REG_R0, (-8) & 0xFFFFFFFF)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        adapter = CORE + core_symbols["ax_stock_environment_prepare_with"]
        uc.hook_add(UC_HOOK_CODE, original_adapter, begin=adapter, end=adapter)
        assert invoke(gate, 0, phase) == -1
        assert invoke(gate, environment, 0) == -1
        assert invoke(gate, environment, CORE) == -10
        assert invoke(gate, environment, base + 2) == -10  # Misaligned ARM entry.
        assert invoke(gate, environment, base + image_bytes) == -10  # BSS, not image.
        assert invoke(gate, environment, base + image_bytes + 1) == -10  # Thumb BSS.
        assert invoke(gate, environment, base + image_bytes - 1) == -10  # Only one Thumb halfword.
        assert invoke(gate, environment, base + count - 7) == -10  # Past the BSS.
        for flag in (8, 12):
            uc.mem_write(environment + flag, struct.pack("<I", 1))
            assert invoke(gate, environment, phase) == -11
            uc.mem_write(environment + flag, bytes(4))
        assert invoke(gate, environment, phase) == -8 and prepared == 1
        assert bytes(uc.mem_read(environment + 8, 4)) == bytes(4)
        uc.mem_write(environment + shell_range_offset, bytes(8))
        assert invoke(gate, environment, phase) == -10 and prepared == 1
        invoke(CORE + core_symbols["ax_module_unload"], io, image)
        assert not owned and freed == 1 and bytes(uc.mem_read(image, 20)) == bytes(20)
    return {
        "heap_base": heap,
        "short_read": short,
        "corrupt_image": corrupt,
        "loader_status": status,
        "reads": reads,
        "publishes": published,
        "releases": freed,
        "entry_states": states,
        "resource_tail_omitted": trimmed,
        "resident_image_bytes": resident,
        "corruption": fault,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    folder = args.build_dir.resolve()
    cases = [execute(folder, heap) for heap in (0x500000, 0x900000)]
    cases += [execute(folder, 0x500000, short=True), execute(folder, 0x900000, corrupt=True)]
    if json.loads((folder / "build.json").read_text()).get("split_maintenance"):
        cases += [
            execute(folder, 0x500000, fault=fault)
            for fault in (
                "tail-target",
                "bss-end",
                "tail-site",
                "old-directory",
                "bad-entry",
                "wrong-resource-abi",
                "wrong-resource-version",
                "resource-overlap",
            )
        ]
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
