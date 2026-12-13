"""Execute the real ARM FS owner, native sampler and handle capture together.

Only the original no-argument take/give and raw-slot ABI are boundary substitutes.
No original OS, firmware, controller or physical device executes.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

from tests.test_archive_binding_arm import OUTPUT, RETURN, STACK, ArmEngine, CaptureMachine
from tests.test_archive_binding_arm import compile_command as binding_command
from tests.test_catalog_control import ROOT

OWNER, TAKE, GIVE = 0x61000, 0x29038, 0x29078


def compile_command(output: Path, compiler: str) -> list[str]:
    command = binding_command(output, compiler)
    at = command.index(str(ROOT / "integration/support.c"))
    command[at:at] = [
        str(ROOT / "migration/src/archive_fs_owner.c"),
        str(ROOT / "migration/src/archive_fs_owner_native.c"),
    ]
    return [
        part.replace("-e,ax_archive_binding_capture_locked", "-e,ax_archive_fs_acquire")
        for part in command
    ]


class OwnerMachine(CaptureMachine):
    def __init__(self, image: Path, short: int = 32, fault: str = "") -> None:
        super().__init__(image, short=short, fault=fault)
        self.put(0x1F854, 0)
        self.uc.mem_write(0x22050, struct.pack("<4I", 0x4D555445, 0, 0, 0xA3C4))
        self.uc.mem_write(OWNER, bytes(80))
        self.takes = self.gives = 0
        self.symbols: dict[str, int] = {}
        with image.open("rb") as stream:
            elf = ELFFile(stream)
            for section in elf.iter_sections():
                if isinstance(section, SymbolTableSection):
                    for symbol in section.iter_symbols():
                        self.symbols[symbol.name] = int(symbol["st_value"])

    def state(self) -> tuple[int, ...]:
        return struct.unpack("<20I", self.uc.mem_read(OWNER, 80))

    def hook(self, uc: ArmEngine, address: int, size: int, user: object) -> None:
        if address not in (TAKE, GIVE):
            super().hook(uc, address, size, user)
            return
        state = self.state()
        if state[:4] != (1, 1, 1, 1) or state[6]:
            raise AssertionError("Native call lacks published owner responsibility")
        status = 0
        if address == TAKE:
            self.takes += 1
            if self.takes != 1 or state[4]:
                raise AssertionError("Repeated or invalid take")
            self.put(0x1F854, 1)
            if self.fault == "take_error":
                status = 7
            if self.fault == "take_no_depth":
                self.put(0x1F854, 0)
            if self.fault == "take_recursive":
                self.put(0x1F854, 2)
            if self.fault == "take_foreign":
                self.put(0x1F858, 0x18A34)
        else:
            self.gives += 1
            if self.gives != 1 or state[4] != 1:
                raise AssertionError("Repeated or invalid give")
            self.put(0x1F854, 0)
            if self.fault == "give_error":
                status = 5
            if self.fault == "give_keep_depth":
                self.put(0x1F854, 1)
            if self.fault == "give_changed_thread":
                self.put(0x1BB90, 0x18A34)
            if self.fault == "give_nand_active":
                self.put(0x22058, 1)
        uc.reg_write(UC_ARM_REG_R0, status)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def call(self, name: str) -> int:
        self.finished = False
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        arguments = (OWNER, 0, 7, 1) if name == "capture" else (OWNER, 0, 0, 0)
        for register, value in zip(
            (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), arguments, strict=True
        ):
            self.uc.reg_write(register, value)
        self.put(STACK, OUTPUT)
        self.uc.emu_start(self.symbols["ax_archive_fs_" + name], RETURN + 4, count=150000)
        if not self.finished or self.uc.reg_read(UC_ARM_REG_SP) != STACK:
            raise AssertionError("Original owner did not return with its unchanged stack")
        result = self.uc.reg_read(UC_ARM_REG_R0)
        return result if result < 0x80000000 else result - 0x100000000


class ArchiveFSOwnerARM(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    image: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        if not compiler:
            raise unittest.SkipTest("ARM compiler is required for native FS owner execution")
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-archive-fs-arm-")
        cls.image = Path(cls.temporary.name) / "owner.elf"
        built = subprocess.run(
            compile_command(cls.image, compiler), capture_output=True, text=True, check=False
        )
        if built.returncode:
            cls.temporary.cleanup()
            raise AssertionError(built.stdout + built.stderr)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def assert_blocked(self, machine: OwnerMachine) -> None:
        state = machine.state()
        self.assertEqual((state[3], state[5], state[6]), (1, 0, 1))
        before = machine.takes, machine.gives, machine.calls, state[8]
        for action in ("acquire", "capture", "release"):
            self.assertLess(machine.call(action), 0)
        self.assertEqual(before, (machine.takes, machine.gives, machine.calls, machine.state()[8]))

    def test_actual_acquire_capture_release_and_original_stale_owner(self) -> None:
        machine = OwnerMachine(self.image)
        self.assertEqual(machine.call("acquire"), 0)
        self.assertEqual(machine.call("capture"), 0)
        self.assertEqual(machine.calls, 2)
        self.assertEqual(machine.uc.mem_read(OUTPUT + 100, 32), machine.raw)
        self.assertEqual(machine.call("release"), 0)
        state = machine.state()
        self.assertEqual(state[:7], (1, 0, 1, 0, 1, 1, 0))
        self.assertEqual(machine.uc.mem_read(0x1F854, 8), struct.pack("<II", 0, 0xA3C4))
        self.assertEqual((machine.takes, machine.gives), (1, 1))

    def test_short_native_raw_result_can_release_but_never_publish(self) -> None:
        for count in (0, 1, 16, 31):
            with self.subTest(written=count):
                machine = OwnerMachine(self.image, short=count)
                self.assertEqual(machine.call("acquire"), 0)
                self.assertLess(machine.call("capture"), 0)
                self.assertFalse(machine.state()[6])
                self.assertEqual(machine.uc.mem_read(OUTPUT, 132), b"\xa7" * 132)
                self.assertEqual(machine.call("release"), 0)
                self.assertEqual((machine.takes, machine.gives), (1, 1))

    def test_native_owner_loss_during_raw_capture_retains_responsibility(self) -> None:
        machine = OwnerMachine(self.image, fault="lost_owner")
        self.assertEqual(machine.call("acquire"), 0)
        self.assertLess(machine.call("capture"), 0)
        self.assertEqual(machine.uc.mem_read(OUTPUT, 132), b"\xa7" * 132)
        self.assert_blocked(machine)
        self.assertEqual((machine.takes, machine.gives), (1, 0))

    def test_actual_native_take_and_give_failures_are_not_retried(self) -> None:
        for fault in (
            "take_error",
            "take_no_depth",
            "take_recursive",
            "take_foreign",
            "give_error",
            "give_keep_depth",
            "give_changed_thread",
            "give_nand_active",
        ):
            with self.subTest(fault=fault):
                machine = OwnerMachine(self.image, fault=fault)
                status = machine.call("acquire")
                if fault.startswith("give"):
                    self.assertEqual(status, 0)
                    status = machine.call("release")
                self.assertLess(status, 0)
                self.assert_blocked(machine)
                self.assertEqual((machine.takes, machine.gives), (1, int(fault.startswith("give"))))


if __name__ == "__main__":
    unittest.main()
