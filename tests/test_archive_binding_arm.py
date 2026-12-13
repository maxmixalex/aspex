"""Execute the actual native sampler with controlled original ABI boundaries.

No original OS, firmware, USB controller or device runs in this test. Distinct
fills reject an unwritten result or matching short writes; they do not prove
that every possible asymmetric short fill can be recognized.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import ClassVar, Protocol, cast

from elftools.elf.elffile import ELFFile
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

from tests.test_catalog_control import ROOT

RAW, RETURN, TABLE, OUTPUT, STACK = 0x108D34, 0x2F000, 0x1A704, 0x60000, 0x7F000


class ArmEngine(Protocol):
    """The installed Unicorn instruction and memory boundary used here."""

    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def mem_read(self, address: int, size: int) -> bytes: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def hook_add(self, hook: int, callback: Callable[..., object]) -> object: ...
    def emu_start(self, begin: int, until: int, *, count: int) -> None: ...
    def emu_stop(self) -> None: ...


def compile_command(output: Path, compiler: str) -> list[str]:
    return [
        compiler,
        "-mcpu=arm926ej-s",
        "-marm",
        "-mfloat-abi=soft",
        "-std=c11",
        "-Os",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-common",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-fno-stack-protector",
        "-fno-pic",
        "-fno-pie",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        str(ROOT / "migration/include"),
        "-I",
        str(ROOT / "services/include"),
        str(ROOT / "migration/src/archive_binding_native.c"),
        str(ROOT / "integration/support.c"),
        "-nostdlib",
        "-Wl,-Ttext=0x30000,-e,ax_archive_binding_capture_locked,--build-id=none",
        "-o",
        str(output),
    ]


class CaptureMachine:
    def __init__(self, image: Path, short: int = 32, fault: str = "") -> None:
        create = cast(Callable[[int, int], ArmEngine], Uc)
        self.uc = create(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_926)
        self.uc.mem_map(0, 0x80000)
        self.uc.mem_map(0x100000, 0x20000)
        with image.open("rb") as stream:
            elf = ELFFile(stream)
            self.entry = int(elf.header["e_entry"])
            self.code: list[tuple[int, int]] = []
            for segment in elf.iter_segments():
                if segment["p_type"] == "PT_LOAD":
                    at, size = int(segment["p_vaddr"]), int(segment["p_memsz"])
                    if not (0x20000 <= at <= at + size <= 0x50000):
                        raise ValueError("Unexpected native test image extent")
                    self.uc.mem_write(at, segment.data())
                    self.code.append((at, at + size))
        self.short, self.fault, self.calls = short, fault, 0
        self.fills: list[bytes] = []
        self.finished = False
        self.raw = b"EXAMPLE DAT\x20" + bytes(14) + b"\x02\0" + struct.pack("<I", 30)
        self.put(0x1BB90, 0xA3C4)
        self.put(0xA3C4, 0x54485244)
        self.put(0x1F878, 0x1F84C)
        self.uc.mem_write(0x1F84C, struct.pack("<4I", 0x4D555445, 0, 1, 0xA3C4))
        self.put(0x1F87C, TABLE)
        self.put(0x24068, 8)
        self.uc.mem_write(TABLE, b"\x01" + bytes(43))
        record = bytearray(44)
        record[0] = record[2] = 1
        struct.pack_into("<I", record, 4, 2)
        struct.pack_into("<I", record, 12, 2)
        struct.pack_into("<I", record, 28, 0x1234)
        struct.pack_into("<I", record, 40, 30)
        self.uc.mem_write(TABLE + 44, bytes(record))
        self.uc.mem_write(OUTPUT, b"\xa7" * 132)
        if fault == "foreign_owner":
            self.put(0x1F858, 0x18A34)
        if fault == "bad_table":
            self.put(0x1F87C, 0x3FFFFFC)
        if fault == "pageable_table":
            self.put(0x1F87C, 0xE8000)
        if fault == "moved_resident_table":
            self.put(0x1F87C, TABLE + 4)
        if fault == "changed_count":
            self.put(0x24068, 7)
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def put(self, address: int, value: int) -> None:
        self.uc.mem_write(address, struct.pack("<I", value))

    def hook(self, uc: ArmEngine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.finished = True
            uc.emu_stop()
        elif address == RAW:
            self.calls += 1
            if (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)) != (0, 7):
                raise AssertionError("Original raw call arguments changed")
            target = uc.reg_read(UC_ARM_REG_R2)
            self.fills.append(bytes(uc.mem_read(target, 32)))
            uc.mem_write(target, self.raw[: self.short])
            if self.fault == "lost_owner" and self.calls == 1:
                self.put(0x1F854, 0)
            if self.fault == "changed_record" and self.calls == 1:
                self.put(TABLE + 44 + 40, 31)
            uc.reg_write(UC_ARM_REG_R0, 0x1234)
            uc.reg_write(UC_ARM_REG_R1, 0xFFFFFFFF if self.fault == "raw_error" else 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif not any(start <= address < end for start, end in self.code):
            raise AssertionError(f"Unexpected original call {address:#x}")

    def run(self) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        for register, value in (
            (UC_ARM_REG_R0, 0),
            (UC_ARM_REG_R1, 7),
            (UC_ARM_REG_R2, 1),
            (UC_ARM_REG_R3, OUTPUT),
        ):
            self.uc.reg_write(register, value)
        self.uc.emu_start(self.entry, RETURN + 4, count=100000)
        if not self.finished:
            raise AssertionError("Sampler did not return within its instruction bound")
        value = self.uc.reg_read(UC_ARM_REG_R0)
        return value if value < 0x80000000 else value - 0x100000000


class ArchiveBindingARM(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    image: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        if not compiler:
            raise unittest.SkipTest("ARM toolchain required for native instruction boundary test")
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-binding-arm-")
        cls.image = Path(cls.temporary.name) / "capture.elf"
        result = subprocess.run(
            compile_command(cls.image, compiler), capture_output=True, text=True, check=False
        )
        if result.returncode:
            cls.temporary.cleanup()
            raise AssertionError(result.stdout + result.stderr)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def test_full_raw_capture_preserves_actual_handle_and_owner(self) -> None:
        machine = CaptureMachine(self.image)
        self.assertEqual(machine.run(), 0)
        self.assertEqual(machine.calls, 2)
        self.assertEqual(machine.fills, [b"\xa5" * 32, b"\x5a" * 32])
        result = bytes(machine.uc.mem_read(OUTPUT, 132))
        self.assertEqual(result[40:84], machine.uc.mem_read(TABLE + 44, 44))
        self.assertEqual(result[100:132], machine.raw)
        self.assertEqual(machine.uc.mem_read(0x1F854, 8), struct.pack("<II", 1, 0xA3C4))

    def test_unwritten_and_equal_short_results_fail_without_publishing(self) -> None:
        for count in (0, 1, 11, 16, 26, 28, 31):
            with self.subTest(bytes=count):
                machine = CaptureMachine(self.image, short=count)
                self.assertLess(machine.run(), 0)
                self.assertEqual(machine.calls, 2)
                self.assertEqual(machine.uc.mem_read(OUTPUT, 132), b"\xa7" * 132)
                self.assertEqual(machine.uc.mem_read(0x1F854, 8), struct.pack("<II", 1, 0xA3C4))

    def test_lost_owner_changed_table_and_raw_error_remain_failures(self) -> None:
        for fault, calls in (
            ("foreign_owner", 0),
            ("bad_table", 0),
            ("pageable_table", 0),
            ("moved_resident_table", 0),
            ("changed_count", 0),
            ("lost_owner", 1),
            ("raw_error", 1),
            ("changed_record", 2),
        ):
            with self.subTest(fault=fault):
                machine = CaptureMachine(self.image, fault=fault)
                self.assertLess(machine.run(), 0)
                self.assertEqual(machine.calls, calls)
                self.assertEqual(machine.uc.mem_read(OUTPUT, 132), b"\xa7" * 132)


if __name__ == "__main__":
    unittest.main()
