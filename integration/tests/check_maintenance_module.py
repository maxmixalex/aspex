#!/usr/bin/env python3
"""Run the exact relocated maintenance entry/archive lease on ARM926.

Allocator/source boundaries are fixtures. No original USB or OS acceptance
is implied; the production USB DMA/quiet tests and original-model runs remain
separate. Core's lease state machine has an independent ASan/UBSan fixture.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path
from typing import cast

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
from integration.tests.check_shell_module import ModuleMachine, symbols
from tools.arm_image import read_arm_image
from tools.axrt import parse

CORE, DATA, STACK, STOP = 0x100000, 0xC00000, 0xD00000, 0xF00000
READ, ALLOCATE, RELEASE, PUBLISH = (STOP + n for n in (16, 32, 48, 64))
# The format4 ARM writer includes five typed directory/empty scopes, the
# file/locator validators, pending identity, and the 8192-byte empty-chain
# visited bitmap, plus a 1024-byte pending write buffer and its byte count.
# Its exact production allocation is 15972 bytes. The original outer fields
# keep their offsets; the retired parser union still supplies readback space.
# Keep both the exact layout assertion and a separate bounded heap budget.
ARCHIVE_WRITER_BYTES = 15972
ARCHIVE_WRITER_BUDGET = 16 * 1024


def execute(folder: Path, heap: int) -> dict[str, object]:
    receipt = json.loads((folder / "build.json").read_text())
    assert receipt["split_maintenance"]
    core_path, module_path = folder / "aspex-runtime.elf", folder / "aspex-maintenance.elf"
    for path, key in ((core_path, "elf_sha256"), (module_path, "maintenance_elf_sha256")):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == receipt[key]
    child = (folder / "aspex-maintenance.axrt").read_bytes()
    header = parse(child)
    assert header == receipt["maintenance"]
    source = read_arm_image(
        core_path, entry_symbol="ax_runtime_dispatch", instruction_set=receipt["instruction_set"]
    )
    payload = bytearray(source["payload"])
    for site in source["relocations"]:
        struct.pack_into("<I", payload, site, CORE + struct.unpack_from("<I", payload, site)[0])
    core_symbols, module_symbols = symbols(core_path), symbols(module_path)
    uc = cast(ModuleMachine, create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM))
    uc.ctl_set_cpu_model(UC_CPU_ARM_926)
    uc.mem_map(CORE, (len(payload) + source["bss"] + 4095) & ~4095)
    uc.mem_write(CORE, bytes(payload))
    uc.mem_map(heap, (header["image_bytes"] + header["bss_bytes"] + 4127) & ~4095)
    for address in (DATA, STACK, STOP):
        uc.mem_map(address, 65536)
    io, descriptor, image, output = DATA, DATA + 64, DATA + 128, DATA + 160
    scope, context, cold, writer = DATA + 512, DATA + 768, DATA + 1024, DATA + 4096
    uc.mem_write(scope, struct.pack("<I", 0x34534341))
    uc.mem_write(cold + 36, struct.pack("<I", 0x30001))
    uc.mem_write(io, struct.pack("<9I", DATA, 0, 0, 0, 0, ALLOCATE, RELEASE, PUBLISH, 0))
    uc.mem_write(
        descriptor,
        struct.pack(
            "<7I", 28, 0x10000, len(child), header["module_version"], header["crc32"], DATA, READ
        ),
    )
    owned = published = freed = writer_bytes = writer_freed = writer_peak = 0
    allocation = heap + 1
    memory_allocate = CORE + (core_symbols["ax_app_mem_alloc"] & ~1)
    memory_free = CORE + (core_symbols["ax_app_mem_free"] & ~1)

    def boundary(machine: ArmMachine, address: int, size: int, unused: object) -> None:
        nonlocal owned, published, freed, writer_bytes, writer_freed, writer_peak
        del size, unused
        a, b, c, d = [machine.reg_read(r) for r in REGS]
        if address == READ:
            assert a == DATA and b <= len(child) and d <= len(child) - b
            machine.mem_write(c, child[b : b + d])
            result = d
        elif address == ALLOCATE:
            assert a == DATA and not owned
            assert b == header["image_bytes"] + header["bss_bytes"] + 7
            owned = b
            machine.mem_write(allocation, b"\xa5" * owned)
            result = allocation
        elif address == RELEASE:
            assert a == DATA and b == allocation and owned and not writer_bytes
            assert bytes(machine.mem_read(b, owned)) == bytes(owned)
            owned = 0
            freed += 1
            result = 0
        elif address == PUBLISH:
            assert a == DATA and b == heap + 8 and c == header["image_bytes"]
            published += 1
            result = 0
        elif address == memory_allocate:
            assert (
                a == scope
                and b == ARCHIVE_WRITER_BYTES <= ARCHIVE_WRITER_BUDGET
                and not writer_bytes
            ), (
                "archive writer allocation",
                a,
                scope,
                b,
                writer_bytes,
            )
            writer_bytes = b
            writer_peak = max(writer_peak, b)
            machine.mem_write(writer, bytes(b))
            result = writer
        elif address == memory_free:
            assert a == scope and b == writer and writer_bytes
            writer_bytes = 0
            writer_freed += 1
            result = 0
        else:
            raise AssertionError(f"Unexpected fixture boundary {address:#x}")
        machine.reg_write(UC_ARM_REG_R0, result)
        machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, boundary, begin=READ, end=PUBLISH)
    for address in (memory_allocate, memory_free):
        uc.hook_add(UC_HOOK_CODE, boundary, begin=address, end=address)

    def invoke(address: int, *arguments: int) -> int:
        uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        for register, value in zip(REGS, arguments, strict=False):
            uc.reg_write(register, value)
        saved = [0x54320000 + i for i in range(len(SAVED))]
        for register, value in zip(SAVED, saved, strict=True):
            uc.reg_write(register, value)
        uc.reg_write(UC_ARM_REG_SP, STACK + 65520)
        uc.reg_write(UC_ARM_REG_LR, STOP)
        uc.emu_start(address, STOP, count=20000000)
        assert uc.reg_read(UC_ARM_REG_PC) == STOP, "instruction limit reached"
        assert uc.reg_read(UC_ARM_REG_SP) == STACK + 65520
        assert [uc.reg_read(r) for r in SAVED] == saved
        result = uc.reg_read(UC_ARM_REG_R0)
        return result if result < 0x80000000 else result - 0x100000000

    assert invoke(CORE + core_symbols["ax_module_load"], io, descriptor, image) == 0
    allocation_record = struct.unpack("<5I", uc.mem_read(image, 20))
    _, base, entry, count, image_bytes = allocation_record
    assert count == owned and image_bytes == header["image_bytes"]
    host = CORE + core_symbols["ax_core_maintenance_host"]
    host_bytes = int.from_bytes(uc.mem_read(host, 4), "little")
    assert host_bytes == 136
    assert invoke(entry, 0, output) == -2
    assert invoke(entry, host, 0) == -1
    bad_host = DATA + 256
    for offset, value in ((0, host_bytes - 4), (4, 2), (8, 0), (12, 0), (132, 0)):
        uc.mem_write(bad_host, bytes(uc.mem_read(host, host_bytes)))
        uc.mem_write(bad_host + offset, struct.pack("<I", value))
        assert invoke(entry, bad_host, output) == -2
    assert invoke(entry, host, output) == 0
    table = int.from_bytes(uc.mem_read(output, 4), "little")
    assert base <= table <= base + image_bytes - 32 and table % 4 == 0
    size, abi, create, transfer, session, begin, end, retire = struct.unpack(
        "<8I", uc.mem_read(table, 32)
    )
    assert size == 32 and abi == 1
    for function in (create, transfer, session, begin, end, retire):
        assert base <= (function & ~1) <= base + image_bytes - 4
        assert function & 1 or not function & 3
    assert invoke(entry, host, output) == -11
    imports = base + module_symbols["ax_maintenance_imports"]
    quiet = base + module_symbols["quiet"]
    assert int.from_bytes(uc.mem_read(imports, 4), "little") == host
    # A live quiet owner, or the published callback-stack pointer, prevents
    # retirement. These are explicit input-state fixtures, not original I/O.
    for guard in (quiet, base + module_symbols["ax_usb_scsi_stack"]):
        uc.mem_write(guard, struct.pack("<I", 1))
        assert invoke(retire) == -11 and owned and not freed
        assert int.from_bytes(uc.mem_read(imports, 4), "little") == host
        uc.mem_write(guard, bytes(4))
    assert invoke(begin, scope, cold, context) == 0 and writer_bytes
    assert invoke(retire) == -11 and writer_bytes and owned
    assert invoke(begin, scope, cold, context) == -11
    assert invoke(end, context + 4) == -10
    assert invoke(end, context) == 0 and not writer_bytes and writer_freed == 1
    assert bytes(uc.mem_read(context, 44)) == bytes(44)
    assert invoke(retire) == 0
    assert bytes(uc.mem_read(imports, 4)) == bytes(4)
    invoke(CORE + core_symbols["ax_module_unload"], io, image)
    assert not owned and freed == 1 and bytes(uc.mem_read(image, 20)) == bytes(20)
    return {
        "heap_base": heap,
        "module_allocation_bytes": count,
        "exports_bytes": size,
        "host_table_bytes": host_bytes,
        "publishes": published,
        "releases": freed,
        "archive_writers_released": writer_freed,
        "archive_writer_bytes": writer_peak,
        "archive_writer_budget_bytes": ARCHIVE_WRITER_BUDGET,
        "busy_kept_imports_and_image": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = {
        "schema": "aspex.maintenance-module.arm-contract.v1",
        "original_os_acceptance": False,
        "build_sha256": hashlib.sha256((args.build_dir / "build.json").read_bytes()).hexdigest(),
        "cases": [execute(args.build_dir, base) for base in (0x500000, 0x900000)],
        "success": True,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"success": True, "output": str(args.out)}))


if __name__ == "__main__":
    main()
