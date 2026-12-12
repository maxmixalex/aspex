"""Run the real borrower/journal fault fixture as ARM926 instructions."""

import os
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import cast

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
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
from tests.test_stock_fs_borrow import compile_command as host_command

RETURN, FAILED, PUTS, STACK = 0x2F000, 0x2F100, 0x2F200, 0x7F000


def compile_command(output: Path, compiler: str) -> list[str]:
    host = host_command(output)
    sources = [part for part in host if part.endswith(".c")]
    includes = [part for index, part in enumerate(host) if index and host[index - 1] == "-I"]
    newlib = Path(compiler).resolve().parents[1] / "include/newlib"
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
        "-Wall",
        "-Wextra",
        "-Werror",
        *["-I" + path for path in includes],
        "-I" + str(newlib),
        *sources,
        str(ROOT / "finalizer/transaction/memory.c"),
        "-nostdlib",
        "-Wl,-Ttext=0x30000,-e,main,--build-id=none",
        f"-Wl,--defsym,__assert_func={FAILED:#x},--defsym,puts={PUTS:#x}",
        "-o",
        str(output),
    ]


class StockFsBorrowARM(unittest.TestCase):
    compile_command = staticmethod(compile_command)
    instruction_limit = 5_000_000

    def test_compiled_fault_fixture_on_arm926(self) -> None:
        compiler = shutil.which(os.environ.get("ARM_CC", "arm-none-eabi-gcc"))
        if compiler is None:
            candidate = ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
            if candidate.is_file():
                compiler = str(candidate)
        if compiler is None:
            self.skipTest("Pinned ARM GCC is unavailable")
        with tempfile.TemporaryDirectory(prefix="aspex-borrow-arm-") as directory:
            image = Path(directory) / "borrow.elf"
            built = subprocess.run(
                self.compile_command(image, compiler), capture_output=True, text=True, check=False
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            create = cast(Callable[[int, int], ArmEngine], Uc)
            machine = create(UC_ARCH_ARM, UC_MODE_ARM)
            machine.ctl_set_cpu_model(UC_CPU_ARM_926)
            machine.mem_map(0, 0x100000)
            code: list[tuple[int, int]] = []
            with image.open("rb") as stream:
                elf = ELFFile(stream)
                entry = int(elf.header["e_entry"])
                for segment in elf.iter_segments():
                    if segment["p_type"] != "PT_LOAD":
                        continue
                    address, size = int(segment["p_vaddr"]), int(segment["p_memsz"])
                    self.assertTrue(0x20000 <= address < address + size < 0x60000)
                    machine.mem_write(address, segment.data())
                    if int(segment["p_flags"]) & 1:
                        code.append((address, address + size))
            markers = 0

            def hook(cpu: ArmEngine, address: int, size: int, user: object) -> None:
                nonlocal markers
                del size, user
                if address == FAILED:
                    raise AssertionError(
                        f"ARM fixture assertion at line {cpu.reg_read(UC_ARM_REG_R1)}"
                    )
                if address == PUTS:
                    markers += 1
                    cpu.reg_write(UC_ARM_REG_R0, 0)
                    cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
                elif not any(start <= address < end for start, end in code):
                    raise AssertionError(f"Unexpected ARM call {address:#x}")

            machine.hook_add(UC_HOOK_CODE, hook)
            machine.reg_write(UC_ARM_REG_CPSR, 0x93)
            machine.reg_write(UC_ARM_REG_SP, STACK)
            machine.reg_write(UC_ARM_REG_LR, RETURN)
            machine.emu_start(entry, RETURN, count=self.instruction_limit)
            self.assertEqual(machine.reg_read(UC_ARM_REG_PC), RETURN)
            self.assertEqual(machine.reg_read(UC_ARM_REG_R0), 0)
            self.assertEqual(machine.reg_read(UC_ARM_REG_SP), STACK)
            self.assertEqual(machine.reg_read(UC_ARM_REG_CPSR) & 255, 0x93)
            self.assertEqual(markers, 1)


if __name__ == "__main__":
    unittest.main()
