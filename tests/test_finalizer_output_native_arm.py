"""Actual ARM DMA/cache boundary; original ABI and controller calls substituted.

This executes no original firmware, hardware controller or physical device.
The production EP0 driver has its separate CPU/DMA-memory fixture.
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
from typing import ClassVar, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_ARM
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

from tests.test_archive_binding_arm import ArmEngine
from tests.test_catalog_control import ROOT

RETURN, ADMISSION, PRODUCER, REPORT, PROOF, STACK = (
    0x2F000,
    0x60000,
    0x62000,
    0x6E000,
    0x6F000,
    0x7F000,
)
STUBS = {
    name: 0x2F100 + index * 4
    for index, name in enumerate(
        (
            "ax_stock_producer_check",
            "ax_finalizer_output_init",
            "ax_finalizer_admission_overlap",
            "ax_stock_producer_output_check",
            "anr_usb_init",
            "anr_usb_poll",
            "anr_usb_stop",
            "ax_sbq_wait_one_tick",
            "ax_finalizer_output_stop_complete",
        )
    )
}


class NativeOutputMachine:
    def __init__(self, image: Path, fault: str = "") -> None:
        create = cast(Callable[[int, int], ArmEngine], Uc)
        self.uc = create(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_926)
        self.uc.mem_map(0, 0x80000)
        self.uc.mem_map(0x80000000, 0x90000)
        self.symbols: dict[str, int] = {}
        with image.open("rb") as stream:
            elf = ELFFile(stream)
            for segment in elf.iter_segments():
                if segment["p_type"] == "PT_LOAD":
                    address, size = int(segment["p_vaddr"]), int(segment["p_memsz"])
                    assert 0x20000 <= address < address + size < 0x50000
                    self.uc.mem_write(address, segment.data())
            for section in elf.iter_sections():
                if isinstance(section, SymbolTableSection):
                    for symbol in section.iter_symbols():
                        self.symbols[symbol.name] = int(symbol["st_value"])
        self.fault = fault
        self.page = (self.symbols["dma_storage"] + 4095) & ~4095
        self.translations: list[int] = []
        self.mmio: list[tuple[int, int]] = []
        self.finished = False
        self.put(ADMISSION, 0, 1024, 0x30000, 0x20000, 4096)
        self.put(PRODUCER + 72, 0x68000)
        self.uc.hook_add(UC_HOOK_CODE, self.code)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self.write)

    def put(self, address: int, *values: int) -> None:
        self.uc.mem_write(address, struct.pack(f"<{len(values)}I", *values))

    def value(self, name: str) -> int:
        return int.from_bytes(self.uc.mem_read(self.symbols[name], 4), "little")

    def code(self, uc: ArmEngine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.finished = True
            uc.emu_stop()
        elif address == 0x29F9A:
            offset = uc.reg_read(UC_ARM_REG_R0) - self.page
            self.translations.append(offset)
            actual = 0x50000 + offset
            if self.fault == "discontinuous" and offset == 1024:
                actual += 4096
            if self.fault == "unaligned":
                actual += 4
            if self.fault == "outside-pool":
                actual += 0x40000000
            self.put(uc.reg_read(UC_ARM_REG_R1), actual)
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif address in STUBS.values():
            if address == STUBS["ax_finalizer_output_init"]:
                self.put(uc.reg_read(UC_ARM_REG_R0) + 8, REPORT, PROOF)
            result = int(address == STUBS["anr_usb_init"])
            if (
                self.fault == "unadmitted-producer" and address == STUBS["ax_stock_producer_check"]
            ) or (
                self.fault == "unadmitted-terminal" and address == STUBS["ax_finalizer_output_init"]
            ):
                result = 1
            uc.reg_write(UC_ARM_REG_R0, result)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def write(
        self, uc: ArmEngine, access: int, address: int, size: int, value: int, user: object
    ) -> None:
        del uc, access, user
        if address >= 0x80000000:
            assert size == 4
            self.mmio.append((address, value))

    def call(self, name: str, *arguments: int) -> int:
        self.finished = False
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        for register, value in zip(
            (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), arguments, strict=False
        ):
            self.uc.reg_write(register, value)
        self.uc.emu_start(self.symbols[name], RETURN + 4, count=200000)
        assert self.finished and self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert self.uc.reg_read(UC_ARM_REG_CPSR) & 255 == 0x13
        result = self.uc.reg_read(UC_ARM_REG_R0)
        return result if result < 0x80000000 else result - 0x100000000


class FinalizerOutputNativeArm(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    image: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        if not compiler:
            raise unittest.SkipTest("Pinned ARM compiler unavailable")
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-output-native-arm-")
        cls.image = Path(cls.temporary.name) / "output.elf"
        command = [
            compiler,
            "-mcpu=arm926ej-s",
            "-marm",
            "-mthumb-interwork",
            "-Os",
            "-ffreestanding",
            "-fno-builtin",
            "-fno-pic",
            "-fno-pie",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-DASPEX_FINALIZER_OUTPUT=1",
            "-DANR_WINDOWS_FEATURE_V2=1",
            "-Ifinalizer/include",
            "-Ifinalizer/transaction",
            "-Ihardware/reader",
            "-Imigration/include",
            "finalizer/transaction/finalizer_output_native.c",
            "integration/support.c",
            "-nostdlib",
            "-Wl,-Ttext=0x30000,-e,ax_finalizer_output_native,--build-id=none",
            *(f"-Wl,--defsym,{name}={address:#x}" for name, address in STUBS.items()),
            "-o",
            str(cls.image),
        ]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        if result.returncode:
            cls.temporary.cleanup()
            raise AssertionError(result.stdout + result.stderr)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def test_actual_relocated_page_checks_every_tiny_page_boundary(self) -> None:
        machine = NativeOutputMachine(self.image)
        machine.call("ax_finalizer_output_native", ADMISSION, PRODUCER, REPORT, PROOF)
        self.assertEqual(machine.translations, [0, 1024, 2048, 3072, 4095])
        self.assertEqual(machine.value("dma_physical"), 0x50000)
        self.assertFalse(machine.mmio)
        for fault in ("discontinuous", "unaligned", "outside-pool"):
            machine = NativeOutputMachine(self.image, fault)
            machine.call("ax_finalizer_output_native", ADMISSION, PRODUCER, REPORT, PROOF)
            self.assertEqual(machine.value("ax_finalizer_output_state"), 0x80000001)
            self.assertEqual(machine.value("hardware_owned"), 0)
            self.assertFalse(machine.mmio)

    def test_cache_owned_lines_and_physical_range_reject_aliases(self) -> None:
        machine = NativeOutputMachine(self.image)
        machine.call("ax_finalizer_output_native", ADMISSION, PRODUCER, REPORT, PROOF)
        self.assertEqual(machine.call("cache", 0, machine.page, 32, 1), 0)
        self.assertEqual(machine.call("cache", 0, machine.page + 32, 32, 2), 0)
        for address, count, operation in (
            (machine.page + 32, 32, 1),
            (machine.page, 64, 1),
            (machine.page + 1, 32, 2),
            (machine.page, 31, 2),
            (machine.page + 4096, 32, 2),
        ):
            self.assertLess(machine.call("cache", 0, address, count, operation), 0)
        self.assertEqual(machine.call("physical", 0, machine.page + 1024, 1024), 0x50400)
        self.assertEqual(machine.call("physical", 0, machine.page + 4095, 2), 0)

    def test_failed_preterminal_owner_never_grants_park_yield(self) -> None:
        for fault in ("unadmitted-producer", "unadmitted-terminal"):
            machine = NativeOutputMachine(self.image, fault)
            machine.call("ax_finalizer_output_native", ADMISSION, PRODUCER, REPORT, PROOF)
            self.assertEqual(machine.value("ax_finalizer_output_admitted"), 0)
            self.assertEqual(machine.value("hardware_owned"), 0)
            self.assertFalse(machine.translations)
            self.assertFalse(machine.mmio)

    def test_mmio_boundary_rejects_nand_power_irq_and_foreign_dma(self) -> None:
        machine = NativeOutputMachine(self.image)
        machine.call("ax_finalizer_output_native", ADMISSION, PRODUCER, REPORT, PROOF)
        for address, value in (
            (0x80044000, 1),
            (0x80000020, 0),
            (0x8000C000, 1),
            (0x80080158, 0x51000),
            (0x80080148, 1),
            (0x800801B0, 2),
            (0x80040004, 1),
        ):
            machine.call("write_register", 0, address, value)
        self.assertFalse(machine.mmio)
        machine.call("write_register", 0, 0x80080158, 0x50000)
        machine.call("write_register", 0, 0x80080148, 0)
        self.assertEqual(machine.mmio, [(0x80080158, 0x50000), (0x80080148, 0)])


if __name__ == "__main__":
    unittest.main()
