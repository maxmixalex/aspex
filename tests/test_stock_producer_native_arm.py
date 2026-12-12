"""Execute the resident producer sampler against controlled RAM/MMIO boundaries.

The already separately tested continuity sampler and the original IRQ-enable
entry are substitutes. No original firmware, OS, controller or device runs.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import ClassVar, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CP_REG,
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
from tests.test_archive_binding_arm import compile_command as binding_command
from tests.test_catalog_control import ROOT

OUTPUT, STACK, RETURN, CONTINUITY, ENABLE = 0x60000, 0x7F000, 0x2F000, 0x2F100, 0x2E8F4


def compile_command(output: Path, compiler: str) -> list[str]:
    command = binding_command(output, compiler)
    command[1:1] = [
        "-g",
        "-I",
        str(ROOT / "finalizer/include"),
        "-I",
        str(ROOT / "finalizer/transaction"),
        f"-Wl,--defsym,ax_swc_capture={CONTINUITY:#x}",
    ]
    source = str(ROOT / "migration/src/archive_binding_native.c")
    return [
        str(ROOT / "finalizer/transaction/stock_producer_native.c")
        if part == source
        else part.replace("-e,ax_archive_binding_capture_locked", "-e,ax_spf_capture")
        for part in command
    ]


def layout(image: ELFFile) -> tuple[int, dict[str, int]]:
    for unit in image.get_dwarf_info().iter_CUs():
        for die in unit.iter_DIEs():
            name = die.attributes.get("DW_AT_name")
            if (
                die.tag != "DW_TAG_structure_type"
                or not name
                or name.value != b"ax_stock_producer_snapshot"
            ):
                continue
            size = die.attributes.get("DW_AT_byte_size")
            if size is not None:
                return int(size.value), {
                    member.attributes["DW_AT_name"].value.decode(): int(
                        member.attributes["DW_AT_data_member_location"].value
                    )
                    for member in die.iter_children()
                    if member.tag == "DW_TAG_member"
                }
    raise AssertionError("Actual ARM producer snapshot layout is absent")


def capture_addresses() -> dict[str, list[int]]:
    fields = {
        "control": [0x80000020],
        "debug": [0x80000170],
        "vector": [0x80000030],
        "raw": [0x80000040, 0x80000050],
        "priority": [0x80000060 + 16 * i for i in range(16)],
        "irq_flags": [0x1C3BC + 4 * i for i in range(16)],
        "irq_handlers": [0x1C3FC + 4 * i for i in range(128)],
        "lcd_callbacks": [0x2248C, 0x22490],
        "timer_globals": [0x1BD20 + 4 * i for i in range(43)],
        "timers": [base + 4 * i for base in (0x20044, 0x1F0E0, 0x1A688) for i in range(11)],
        "dma": [
            base + 0x70 * channel + offset
            for base in (0x80004000, 0x80024000)
            for channel in range(8)
            for offset in (0x50, 0x80, 0x90, 0xA0)
        ],
        "dma_config": [0x80004000, 0x80024000],
        "dma_control": [0x80004010, 0x80024010],
        "usb": [
            0x80080140,
            0x80080148,
            0x80080154,
            0x80080158,
            0x800801A8,
            0x800801AC,
            0x800801B0,
            0x800801B8,
            0x800801BC,
            0x800801C0,
            0x800801C4,
            0x800801C8,
            0x800801CC,
            0x80080144,
            0x80080184,
            0x800801B4,
            0x800801D0,
            0x800801A4,
        ],
        "gpmi": [0x8000C000],
        "gpmi_debug": [0x8000C0C0],
        "ecc": [0x80008000],
        "lcd": [0x80030000, 0x800300C0],
        "dcp_sema": [0x80028110 + 64 * i for i in range(4)],
        "dcp_csc": [0x80028300],
        "protection_vectors": [0xFFFF0000 + 4 * i for i in range(20)],
        "protection_events": [0x1F6F0 + 4 * i for i in range(61)],
        "protection_mutexes": [0x1F7E4 + 4 * i for i in range(22)],
        "protection_power": [0x80044000, 0x800440B0, 0x800440E0],
    }
    return fields


class ProducerMachine:
    def __init__(self, image: Path, continuity_error: bool = False) -> None:
        make = cast(Callable[[int, int], ArmEngine], Uc)
        self.uc = make(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_926)
        self.uc.mem_map(0, 0x80000)
        self.uc.mem_map(0x80000000, 0x90000)
        self.uc.mem_map(0xFFFF0000, 0x10000)
        self.uc.reg_write(UC_ARM_REG_CPSR, 0xD1)
        self.uc.reg_write(UC_ARM_REG_SP, 0x7FC)
        self.uc.reg_write(UC_ARM_REG_CPSR, 0xD3)
        cp_read = cast(Callable[[int, tuple[int, ...]], int], self.uc.reg_read)
        self.initial_cpu = tuple(
            cp_read(UC_ARM_REG_CP_REG, (15, 0, 0, n, 0, 0, 0)) for n in (1, 2, 3)
        )
        self.code: list[tuple[int, int]] = []
        self.symbols: dict[str, int] = {}
        with image.open("rb") as stream:
            elf = ELFFile(stream)
            self.size, self.fields = layout(elf)
            for segment in elf.iter_segments():
                if segment["p_type"] == "PT_LOAD":
                    address, size = int(segment["p_vaddr"]), int(segment["p_memsz"])
                    if not (0x20000 <= address < address + size <= 0x50000):
                        raise AssertionError("Unexpected native sampler image extent")
                    self.uc.mem_write(address, segment.data())
                    self.code.append((address, address + size))
            for section in elf.iter_sections():
                if isinstance(section, SymbolTableSection):
                    for symbol in section.iter_symbols():
                        self.symbols[symbol.name] = int(symbol["st_value"])
        if self.fields["workers"] or not 0 < self.size < 0x10000:
            raise AssertionError("Unexpected producer snapshot geometry")
        self.expected: dict[str, bytes] = {}
        self.reads: Counter[int] = Counter()
        self.before_read: Callable[[ArmEngine, int, int], None] | None = None
        self.addresses = capture_addresses()
        self.allowed = {address for values in self.addresses.values() for address in values}
        for name, values in self.addresses.items():
            data = bytearray()
            for address in values:
                word = struct.pack("<I", address ^ 0xDEADBEEF)
                self.uc.mem_write(address, word)
                data.extend(word)
            self.expected[name] = bytes(data)
        self.uc.mem_write(OUTPUT, b"\xa7" * self.size)
        self.continuity = b"\x5a" * self.fields["control"]
        self.continuity_error = continuity_error
        self.finished = False
        self.continuity_calls = 0
        self.enable_calls: list[tuple[int, int]] = []
        self.uc.hook_add(UC_HOOK_CODE, self.code_hook)
        self.uc.hook_add(UC_HOOK_MEM_READ, self.read_hook)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self.write_hook)

    def code_hook(self, uc: ArmEngine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.finished = True
            uc.emu_stop()
        elif address == CONTINUITY:
            self.continuity_calls += 1
            if uc.reg_read(UC_ARM_REG_R0) != OUTPUT:
                raise AssertionError("Continuity output was redirected")
            if not self.continuity_error:
                uc.mem_write(OUTPUT, self.continuity)
            uc.reg_write(UC_ARM_REG_R0, int(self.continuity_error))
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif address == ENABLE:
            self.enable_calls.append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif not any(start <= address < end for start, end in self.code):
            raise AssertionError(f"Unexpected original call {address:#x}")

    def read_hook(
        self, uc: ArmEngine, access: int, address: int, size: int, value: int, user: object
    ) -> None:
        del access, value, user
        if address in self.allowed:
            if size != 4:
                raise AssertionError("Original producer word was not read completely")
            self.reads[address] += 1
            if self.before_read is not None:
                self.before_read(uc, address, self.reads[address])
        elif address < 0x30000 or address >= 0x80000000:
            raise AssertionError(f"Unapproved resident/MMIO read {address:#x}")

    def write_hook(
        self, uc: ArmEngine, access: int, address: int, size: int, value: int, user: object
    ) -> None:
        del uc, access, value, user
        if not (
            OUTPUT <= address < address + size <= OUTPUT + self.size
            or STACK - 4096 <= address < address + size <= STACK
        ):
            raise AssertionError(f"Sampler wrote outside its output/private stack: {address:#x}")

    def call(self, name: str, first: int = OUTPUT, second: int = 0, cpsr: int = 0xD3) -> int:
        self.finished = False
        self.uc.reg_write(UC_ARM_REG_CPSR, cpsr)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.uc.reg_write(UC_ARM_REG_R0, first)
        self.uc.reg_write(UC_ARM_REG_R1, second)
        self.uc.emu_start(self.symbols[name], RETURN + 4, count=150000)
        if not self.finished or self.uc.reg_read(UC_ARM_REG_SP) != STACK:
            raise AssertionError("Native producer boundary did not return with its original stack")
        if self.uc.reg_read(UC_ARM_REG_CPSR) & 255 != cpsr:
            raise AssertionError("Native sampler altered IRQ mode/ownership")
        result = self.uc.reg_read(UC_ARM_REG_R0)
        return result if result < 0x80000000 else result - 0x100000000


class StockProducerNativeARM(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    image: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        if not compiler:
            raise unittest.SkipTest("ARM compiler required for native producer sampler execution")
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-producer-native-arm-")
        cls.image = Path(cls.temporary.name) / "producer.elf"
        build = subprocess.run(
            compile_command(cls.image, compiler), capture_output=True, text=True, check=False
        )
        if build.returncode:
            cls.temporary.cleanup()
            raise AssertionError(build.stdout + build.stderr)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def test_all_sources_all_wheel_slots_all_dma_channels_without_acknowledgement(self) -> None:
        machine = ProducerMachine(self.image)
        self.assertEqual(machine.call("ax_spf_capture"), 0)
        self.assertEqual(machine.continuity_calls, 1)
        self.assertEqual(machine.uc.mem_read(OUTPUT, len(machine.continuity)), machine.continuity)
        for name, expected in machine.expected.items():
            self.assertEqual(
                machine.uc.mem_read(OUTPUT + machine.fields[name], len(expected)), expected, name
            )
        expected_reads = Counter(dict.fromkeys(machine.allowed, 1))
        expected_reads.update((0x80000020, 0x80000170, 0x80000030, 0x80000040, 0x80000050))
        self.assertEqual(machine.reads, expected_reads)
        self.assertIn(0x1BDC8, machine.reads)
        self.assertNotIn(0x80000000, machine.reads)
        self.assertNotIn(0x800300B0, machine.reads)
        self.assertFalse(machine.enable_calls)
        cpu = struct.unpack(
            "<4I", machine.uc.mem_read(OUTPUT + machine.fields["protection_cpu"], 16)
        )
        self.assertEqual(cpu[3], 0x7FC)
        # CP15 values are observed, never configured to obtain a passing fence.
        self.assertEqual(cpu[:3], machine.initial_cpu)
        cp_read = cast(Callable[[int, tuple[int, ...]], int], machine.uc.reg_read)
        self.assertEqual(
            tuple(cp_read(UC_ARM_REG_CP_REG, (15, 0, 0, n, 0, 0, 0)) for n in (1, 2, 3)),
            machine.initial_cpu,
        )

    def test_partial_mask_or_wrong_mode_refuses_before_native_reads(self) -> None:
        for cpsr in (0x13, 0x93, 0x53, 0xD2, 0xDF):
            with self.subTest(cpsr=cpsr):
                machine = ProducerMachine(self.image)
                self.assertLess(machine.call("ax_spf_capture", cpsr=cpsr), 0)
                self.assertEqual(machine.continuity_calls, 0)
                self.assertFalse(machine.reads)
                self.assertFalse(machine.enable_calls)
                self.assertEqual(machine.uc.mem_read(OUTPUT, machine.size), b"\xa7" * machine.size)

    def test_tick_arriving_between_debug_and_stat_requires_a_fresh_equal_pair(self) -> None:
        machine = ProducerMachine(self.image)
        for address, value in ((0x80000170, 0), (0x80000030, 0), (0x80000040, 0x40000000)):
            machine.uc.mem_write(address, struct.pack("<I", value))

        def arrive(uc: ArmEngine, address: int, count: int) -> None:
            if address == 0x80000030 and count == 1:
                for target, value in (
                    (0x80000170, 0x08810004),
                    (0x80000030, 28),
                    (0x80000040, 0x50000000),
                ):
                    uc.mem_write(target, struct.pack("<I", value))

        machine.before_read = arrive
        self.assertEqual(machine.call("ax_spf_capture"), 0)
        for name, value in (("debug", 0x08810004), ("vector", 28), ("raw", 0x50000000)):
            self.assertEqual(
                struct.unpack("<I", machine.uc.mem_read(OUTPUT + machine.fields[name], 4))[0],
                value,
            )
        for address in (0x80000020, 0x80000170, 0x80000030, 0x80000040, 0x80000050):
            self.assertEqual(machine.reads[address], 4)
        self.assertFalse(machine.enable_calls)
        self.assertNotIn(0x80000000, machine.reads)

    def test_continuously_changing_controller_refuses_with_bounded_reads(self) -> None:
        machine = ProducerMachine(self.image)

        def change(uc: ArmEngine, address: int, count: int) -> None:
            if address == 0x80000170:
                uc.mem_write(address, struct.pack("<I", 0 if count & 1 else 0x08810004))

        machine.before_read = change
        self.assertLess(machine.call("ax_spf_capture"), 0)
        self.assertEqual(
            machine.reads,
            Counter(
                dict.fromkeys((0x80000020, 0x80000170, 0x80000030, 0x80000040, 0x80000050), 16)
            ),
        )
        self.assertEqual(machine.uc.mem_read(OUTPUT + machine.fields["control"], 20), b"\xa7" * 20)
        self.assertFalse(machine.enable_calls)

    def test_banked_fiq_stack_is_observed_without_changing_either_stack(self) -> None:
        machine = ProducerMachine(self.image)
        machine.uc.reg_write(UC_ARM_REG_CPSR, 0xD1)
        machine.uc.reg_write(UC_ARM_REG_SP, 0x72C)
        machine.uc.reg_write(UC_ARM_REG_LR, 0x12345678)
        machine.uc.reg_write(UC_ARM_REG_CPSR, 0xD3)
        self.assertEqual(machine.call("ax_spf_capture"), 0)
        cpu = struct.unpack(
            "<4I", machine.uc.mem_read(OUTPUT + machine.fields["protection_cpu"], 16)
        )
        self.assertEqual(cpu[3], 0x72C)
        machine.uc.reg_write(UC_ARM_REG_CPSR, 0xD1)
        self.assertEqual(machine.uc.reg_read(UC_ARM_REG_SP), 0x72C)
        self.assertEqual(machine.uc.reg_read(UC_ARM_REG_LR), 0x12345678)

    def test_continuity_failure_prevents_controller_access(self) -> None:
        machine = ProducerMachine(self.image, continuity_error=True)
        self.assertLess(machine.call("ax_spf_capture"), 0)
        self.assertEqual(machine.continuity_calls, 1)
        self.assertFalse(machine.reads)
        self.assertEqual(machine.uc.mem_read(OUTPUT, machine.size), b"\xa7" * machine.size)

    def test_original_enable_boundary_is_bounded_and_is_the_only_mutation(self) -> None:
        machine = ProducerMachine(self.image)
        for source, enabled in ((0, 0), (63, 1)):
            self.assertEqual(machine.call("ax_spf_enable", source, enabled), 0)
        self.assertEqual(machine.enable_calls, [(0, 0), (63, 1)])
        for source, enabled in ((64, 0), (0xFFFFFFFF, 1), (0, 2)):
            self.assertLess(machine.call("ax_spf_enable", source, enabled), 0)
        self.assertEqual(machine.enable_calls, [(0, 0), (63, 1)])
        self.assertFalse(machine.reads)
        self.assertFalse(machine.continuity_calls)


if __name__ == "__main__":
    unittest.main()
