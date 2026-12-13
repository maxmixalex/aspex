"""Public ARM ownership/allocator instructions with synthetic native tasks.

No firmware or device model is loaded. This measures requested application RAM,
including actual Runtime descriptors and declared native control extents; it
does not measure the original allocator's own overhead or physical free RAM.
"""

from __future__ import annotations

import struct
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)
from unicorn.unicorn import Uc

from tests.test_text_services_arm import ArmEngine
from tests.test_text_services_arm import build_command as text_build_command

ROOT = Path(__file__).resolve().parents[1]
CODE, STACK, RETURN = 0x1000000, 0x3000000, 0x4000000
FIELDS = (
    "status",
    "cleanup",
    "attempts",
    "allocated",
    "released",
    "peak",
    "live",
    "peak_tasks",
    "peak_mutexes",
    "work_bytes",
    "task_bytes",
    "mutex_bytes",
    "retained_blocks",
    "retained_threads",
    "restored",
    "error",
)


def build_command(elf: Path, *, baseline: bool = False) -> list[str]:
    reference = text_build_command(elf)
    return [
        reference[0],
        "-mcpu=arm926ej-s",
        "-mthumb",
        "-mthumb-interwork",
        "-mfloat-abi=soft",
        "-Os",
        "-g",
        "-std=c11",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-stack-protector",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-DASPEX_EXPERIMENTAL_THREADS=1",
        *(["-DAX_SYNC_BASELINE=1"] if baseline else []),
        "-nostdlib",
        f"-Wl,--gc-sections,-Ttext={CODE:#x},-e,ax_fixture_sync_ownership",
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        str(ROOT / "sdk/tests/sync_ownership_fixture.c"),
        str(ROOT / "services/src/resources.c"),
        str(ROOT / "services/src/threads.c"),
        str(ROOT / "sdk/src/ax_sync.c"),
        str(ROOT / "sdk/src/ax_ui.c"),
        next(argument for argument in reference if argument.endswith("/libc.a")),
        "-lgcc",
        "-o",
        str(elf),
    ]


def measure(elf: Path, mode: int) -> dict[str, int]:
    engine = cast(Callable[[int, int], ArmEngine], Uc)(UC_ARCH_ARM, UC_MODE_ARM)
    for address, size in ((CODE, 0x100000), (STACK, 0x10000), (RETURN, 0x1000)):
        engine.mem_map(address, size)
    with elf.open("rb") as stream:
        image = ELFFile(stream)
        for section in image.iter_sections():
            if section["sh_flags"] & 2 and section["sh_type"] != "SHT_NOBITS":
                engine.mem_write(section["sh_addr"], section.data())
        table = image.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
    stack = STACK + 0xFFF0
    canary = bytes.fromhex("af3e6c91" * 4)
    engine.mem_write(stack, canary)
    engine.mem_write(stack - 0x4000, canary)
    registers = (
        UC_ARM_REG_R4,
        UC_ARM_REG_R5,
        UC_ARM_REG_R6,
        UC_ARM_REG_R7,
        UC_ARM_REG_R8,
        UC_ARM_REG_R9,
        UC_ARM_REG_R10,
        UC_ARM_REG_R11,
    )
    for index, register in enumerate(registers):
        engine.reg_write(register, 0xC0DE0000 + index)
    engine.reg_write(UC_ARM_REG_SP, stack)
    engine.reg_write(UC_ARM_REG_LR, RETURN)
    engine.reg_write(UC_ARM_REG_R0, mode)
    try:
        engine.emu_start(symbols["ax_fixture_sync_ownership"], RETURN, count=5_000_000)
    except Exception as error:
        values = struct.unpack("<16I", engine.mem_read(symbols["ax_sync_counts"], 64))
        raise AssertionError(dict(zip(FIELDS, values, strict=True))) from error
    assert engine.reg_read(UC_ARM_REG_PC) == RETURN
    assert engine.reg_read(UC_ARM_REG_SP) == stack
    assert bytes(engine.mem_read(stack, 16)) == canary
    assert bytes(engine.mem_read(stack - 0x4000, 16)) == canary
    for index, register in enumerate(registers):
        assert engine.reg_read(register) == 0xC0DE0000 + index
    values = struct.unpack("<16I", engine.mem_read(symbols["ax_sync_counts"], 64))
    result = dict(zip(FIELDS, values, strict=True))
    assert engine.reg_read(UC_ARM_REG_R0) == result["status"]
    return result


class SynchronizationOwnershipArm(unittest.TestCase):
    def test_exact_requested_peak_failure_and_retained_return(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-sync-arm-") as temporary:
            reports = []
            for baseline in (True, False):
                elf = Path(temporary) / ("baseline.elf" if baseline else "sync.elf")
                try:
                    command = build_command(elf, baseline=baseline)
                except FileNotFoundError as error:
                    self.skipTest(str(error))
                compiled = subprocess.run(command, capture_output=True, text=True, check=False)
                self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
                expected_tasks, expected_mutexes = (2, 1) if baseline else (3, 4)
                normal = measure(elf, 0)
                self.assertEqual(normal["status"], 0)
                self.assertEqual(normal["peak_tasks"], expected_tasks)
                self.assertEqual(normal["peak_mutexes"], expected_mutexes)
                self.assertEqual(
                    normal["peak"],
                    normal["work_bytes"]
                    + 16
                    + normal["task_bytes"] * expected_tasks
                    + normal["mutex_bytes"] * expected_mutexes,
                )
                self.assertEqual(normal["restored"], 1)
                reports.append(normal)
                for failure in range(1, normal["attempts"] + 1):
                    with self.subTest(baseline=baseline, failing_allocation=failure):
                        counts = measure(elf, failure)
                        self.assertNotEqual(counts["status"], 0)
                        self.assertEqual(counts["cleanup"], 0)
                        self.assertEqual(counts["live"], 0)
                        self.assertEqual(counts["allocated"], counts["released"])
                        self.assertEqual(counts["error"], 0)
                if not baseline:
                    retained = measure(elf, 256)
                    self.assertNotEqual(retained["status"], 0)
                    self.assertEqual(retained["retained_blocks"], 1)
                    self.assertEqual(retained["retained_threads"], 3)
                    self.assertEqual(retained["live"], 0)
                    self.assertEqual(retained["allocated"], retained["released"])
                    self.assertEqual(retained["restored"], 1)
            self.assertGreater(reports[1]["peak"], reports[0]["peak"])


if __name__ == "__main__":
    unittest.main()
