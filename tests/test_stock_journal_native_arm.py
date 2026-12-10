"""Execute the native fixed-pool handle sampler on synthetic ARM memory."""

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import cast

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)
from unicorn.unicorn import Uc

from tests.test_archive_binding_arm import ArmEngine
from tests.test_catalog_control import ROOT

TABLE, OUTPUT, STACK, RETURN = 0x1A704, 0x60000, 0x7F000, 0x2F000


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
        "-fno-pic",
        "-fno-pie",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-ffunction-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I" + str(ROOT / "finalizer/include"),
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "finalizer/transaction"),
        str(ROOT / "finalizer/transaction/stock_journal_native.c"),
        "-nostdlib",
        "-Wl,-Ttext=0x30000,-e,ax_sj_handle,--build-id=none,--gc-sections",
        "-o",
        str(output),
    ]


class StockJournalNativeARM(unittest.TestCase):
    def test_only_exact_eight_record_pool_can_be_read(self) -> None:
        compiler = shutil.which(os.environ.get("ARM_CC", "arm-none-eabi-gcc"))
        if compiler is None:
            candidate = ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
            if candidate.is_file():
                compiler = str(candidate)
        if compiler is None:
            self.skipTest("Pinned ARM GCC is unavailable")
        with tempfile.TemporaryDirectory(prefix="aspex-native-pool-") as directory:
            image = Path(directory) / "pool.elf"
            built = subprocess.run(
                compile_command(image, compiler), capture_output=True, text=True, check=False
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            create = cast(Callable[[int, int], ArmEngine], Uc)
            machine = create(UC_ARCH_ARM, UC_MODE_ARM)
            machine.ctl_set_cpu_model(UC_CPU_ARM_926)
            machine.mem_map(0, 0x80000)
            with image.open("rb") as stream:
                elf = ELFFile(stream)
                entry = int(elf.header["e_entry"])
                for segment in elf.iter_segments():
                    if segment["p_type"] == "PT_LOAD":
                        address, size = int(segment["p_vaddr"]), int(segment["p_memsz"])
                        self.assertTrue(0x20000 <= address < address + size < 0x50000)
                        machine.mem_write(address, segment.data())
            pool = bytes((index * 19 + 3) & 255 for index in range(44 * 8))
            machine.mem_write(TABLE, pool)
            cases = [(TABLE, 8, index, True) for index in range(8)]
            cases += [(TABLE, count, 0, False) for count in (0, 1, 7, 9, 4096, 0xFFFFFFFF)]
            cases += [(TABLE, 8, index, False) for index in (-1, 8, 0x7FFFFFFF)]
            cases += [(table, 8, 0, False) for table in (0, TABLE + 4, 0xE8000, 0xFFFFFFFC)]
            for table, count, index, valid in cases:
                with self.subTest(table=table, count=count, descriptor=index):
                    machine.mem_write(0x1F87C, struct.pack("<I", table))
                    machine.mem_write(0x24068, struct.pack("<I", count))
                    machine.mem_write(OUTPUT, b"\xa5" * 46)
                    machine.reg_write(UC_ARM_REG_CPSR, 0x93)
                    machine.reg_write(UC_ARM_REG_SP, STACK)
                    machine.reg_write(UC_ARM_REG_LR, RETURN)
                    machine.reg_write(UC_ARM_REG_R0, index & 0xFFFFFFFF)
                    machine.reg_write(UC_ARM_REG_R1, OUTPUT + 1)
                    machine.emu_start(entry, RETURN, count=5_000)
                    self.assertEqual(machine.reg_read(UC_ARM_REG_PC), RETURN)
                    self.assertEqual(machine.reg_read(UC_ARM_REG_SP), STACK)
                    self.assertEqual(machine.reg_read(UC_ARM_REG_R0), 0 if valid else 0xFFFFFFFF)
                    expected = pool[index * 44 : (index + 1) * 44] if valid else b"\xa5" * 44
                    self.assertEqual(
                        bytes(machine.mem_read(OUTPUT, 46)), b"\xa5" + expected + b"\xa5"
                    )


if __name__ == "__main__":
    unittest.main()
