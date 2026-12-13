#!/usr/bin/env python3
"""Actual ARM provider instructions against authored read-only MMIO fixtures.

This is a scope/ABI/register-access contract, not original-OS or physical proof.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from catalog.tests.check_alias_sync import SAVED, ArmMachine, create_arm_machine

BASE, OUTPUT, STACK, RETURN = 0x1000000, 0x2000000, 0x3004000, 0x4000000
REGISTERS = {
    0x8001C310: 0x37B00000,
    0x8001C0C0: 0xFFFFFFF0,
    0x80040000: 0x00010000,
    0x80040020: 0x00010001,
    0x80040030: 0x00130002,
    0x80040040: 1,
    0x80040050: 0,
    0x800400D0: 27,
    0x800400E0: 0,
    0x8005C000: 0,
    0x8005C010: 0x98000000,
    0x8005C020: 9876543,
    0x8005C030: 123456789,
    0x8005C060: 0x161,
    0x800440D0: 187 << 16,
}


class HardwareMachine(ArmMachine, Protocol):
    def hook_add(self, kind: int, callback: Callable[..., None]) -> int: ...


def word(value: int) -> bytes:
    return struct.pack("<I", value & 0xFFFFFFFF)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Fixture:
    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        self.uc = cast(HardwareMachine, create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM))
        self.symbols = symbols
        for address, size in (
            (BASE, 0x20000),
            (OUTPUT, 0x1000),
            (STACK - 0x4000, 0x4000),
            (RETURN, 0x1000),
            (0x8001C000, 0x1000),
            (0x80040000, 0x1000),
            (0x80044000, 0x1000),
            (0x8005C000, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(BASE, image)
        for address, value in REGISTERS.items():
            self.set(address, value)
        self.reads: list[int] = []
        self.stopped = False
        self.lowest_stack = STACK
        self.uc.hook_add(UC_HOOK_CODE, self.code)
        self.uc.hook_add(UC_HOOK_MEM_READ, self.read)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self.write)

    def set(self, address: int, value: int) -> None:
        self.uc.mem_write(address, word(value))

    def code(self, uc: HardwareMachine, address: int, size: int, user: object) -> None:
        del size, user
        self.lowest_stack = min(self.lowest_stack, uc.reg_read(UC_ARM_REG_SP))
        if address == RETURN:
            self.stopped = True
            uc.emu_stop()

    def read(
        self, uc: HardwareMachine, access: int, address: int, size: int, value: int, user: object
    ) -> None:
        del uc, access, value, user
        if address >= 0x80000000:
            assert address in REGISTERS and size == 4, (hex(address), size)
            self.reads.append(address)

    def write(
        self, uc: HardwareMachine, access: int, address: int, size: int, value: int, user: object
    ) -> None:
        del uc, access, size, value, user
        assert address < 0x80000000, ("provider wrote MMIO", hex(address))

    def call(self, name: str, context: int, output: int = OUTPUT) -> int:
        saved = [0xABCD0000 + i for i in range(len(SAVED))]
        for register, value in zip(SAVED, saved, strict=True):
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.uc.reg_write(UC_ARM_REG_R0, context)
        self.uc.reg_write(UC_ARM_REG_R1, output)
        self.stopped = False
        self.uc.emu_start(self.symbols[name] | 1, 0, count=100000)
        assert self.stopped, "bounded target return failed"
        assert self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert [self.uc.reg_read(r) for r in SAVED] == saved
        assert not (self.uc.reg_read(UC_ARM_REG_CPSR) & 0x20), "ARM return state lost"
        result = self.uc.reg_read(UC_ARM_REG_R0)
        return result if result < 0x80000000 else result - 0x100000000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    if out == ROOT or (ROOT in out.parents and not out.is_relative_to(ROOT / "build")):
        parser.error("output must be outside the repository or under build/")
    out.mkdir(parents=True, exist_ok=True)
    prefix = os.environ.get("CROSS_COMPILE", "arm-none-eabi-")
    gcc = shutil.which(prefix + "gcc")
    if gcc is None:
        raise RuntimeError("ARM GCC required")
    binroot = Path(gcc).resolve().parent
    include = binroot.parent / "include/newlib"
    sources = [
        ROOT / "services/src/hardware.c",
        ROOT / "integration/stock_hardware.c",
        ROOT / "integration/tests/hardware_fixture.c",
    ]
    elf = out / "hardware.elf"
    command = [
        gcc,
        "-std=c11",
        "-Os",
        "-mcpu=arm926ej-s",
        "-mthumb",
        "-mfloat-abi=soft",
        "-ffreestanding",
        "-fno-builtin",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-ffunction-sections",
        "-fdata-sections",
        "-nostdlib",
        "-isystem",
        str(include),
        "-I" + str(ROOT / "sdk/include"),
        "-I" + str(ROOT / "services/include"),
        *map(str, sources),
        "-Wl,-n,-Ttext=0x1000000,-e,ax_hardware_snapshot",
        "-lgcc",
        "-o",
        str(elf),
    ]
    subprocess.run(command, check=True)
    binary = out / "hardware.bin"
    subprocess.run(
        [str(binroot / "arm-none-eabi-objcopy"), "-O", "binary", str(elf), str(binary)], check=True
    )
    nm = subprocess.check_output([str(binroot / "arm-none-eabi-nm"), "-n", str(elf)], text=True)
    (out / "symbols.txt").write_text(nm)
    symbols = {
        line.split()[2]: int(line.split()[0], 16)
        for line in nm.splitlines()
        if len(line.split()) == 3
    }
    f = Fixture(binary.read_bytes(), symbols)
    scope = symbols["fixture_scope"]
    f.uc.mem_write(OUTPUT, word(104) + b"\xa5" * 104)
    assert f.call("ax_hardware_snapshot", scope) == 0
    words = struct.unpack("<26I", bytes(f.uc.mem_read(OUTPUT, 104)))
    assert words[:11] == (
        104,
        1,
        255,
        106,
        0x37B00000,
        320000000,
        160000000,
        20000000,
        24000000,
        0xFFFFFFF0,
        1000000,
    )
    assert bytes(f.uc.mem_read(OUTPUT + 104, 4)) == b"\xa5" * 4
    first_reads = len(f.reads)
    assert first_reads <= 32
    for context, expected in ((0, -10), (scope + 4, -10)):
        assert f.call("ax_hardware_snapshot", context) == expected
        assert len(f.reads) == first_reads
    f.call("fixture_set_child", 1)
    assert f.call("ax_hardware_snapshot", scope) == -11
    assert f.call("ax_hardware_microseconds", scope) == -11
    assert len(f.reads) == first_reads
    f.call("fixture_set_child", 0)
    assert f.call("ax_hardware_snapshot", scope, 0) == -1
    assert len(f.reads) == first_reads
    f.set(OUTPUT, 103)
    assert f.call("ax_hardware_snapshot", scope) == -1
    assert len(f.reads) == first_reads
    f.set(OUTPUT, 0x12345678)
    assert f.call("ax_hardware_microseconds", scope) == 0
    assert bytes(f.uc.mem_read(OUTPUT, 4)) == word(0xFFFFFFF0)
    f.set(0x8001C0C0, 0x20)
    assert f.call("ax_hardware_microseconds", scope) == 0
    assert bytes(f.uc.mem_read(OUTPUT, 4)) == word(0x20)
    f.set(0x80040050, 0x08000000)
    assert f.call("ax_hardware_microseconds", scope) == -6
    assert bytes(f.uc.mem_read(OUTPUT, 4)) == word(0x20)
    # Independent real-OS register observation can be supplied to this decoder
    # later; this case is a transparent authored XTAL/auto-slow configuration.
    f.set(0x800400E0, 0xBA)
    f.set(0x80040020, 0x11004)
    f.set(0x80040030, 0x04F50001)
    f.set(0x80040040, 2)
    f.set(0x80040050, 0x50000001)
    f.set(0x80040000, 0x02000000)
    f.set(0x800400D0, 0x9292009D)
    f.set(OUTPUT, 104)
    assert f.call("ax_hardware_snapshot", scope) == 0
    words = struct.unpack("<26I", bytes(f.uc.mem_read(OUTPUT, 104)))
    assert words[5:9] == (24000000, 24000000, 750000, 12000000)
    report = {
        "schema": "aspex.hardware-arm-contract.v1",
        "status": "PASS",
        "original_os_execution": False,
        "physical_device": False,
        "mmio_writes": 0,
        "approved_mmio_addresses": sorted(REGISTERS),
        "maximum_stack_used": STACK - f.lowest_stack,
        "first_snapshot_mmio_reads": first_reads,
        "callee_registers_and_arm_return": True,
        "image_bytes": binary.stat().st_size,
        "image_sha256": digest(binary),
        "elf_sha256": digest(elf),
        "commands": [command],
        "sources": {str(p.relative_to(ROOT)): digest(p) for p in sources},
    }
    (out / "contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {k: report[k] for k in ("status", "mmio_writes", "image_bytes", "maximum_stack_used")}
        )
    )


if __name__ == "__main__":
    main()
