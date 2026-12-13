"""Run the linked SRAM payload in an ARM926 instruction model with a register fixture.

This is a contract test, not STMP3770 silicon, ROM-policy, USB-wire or NAND-timing
acceptance. The fixture supplies non-FF spare bytes and rejects every NAND
command except RESET, READ_ID and READ.
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)
from unicorn.unicorn import Uc

from hardware.reader.host import Reader, ReaderError
from hardware.reader.image import END, START, load_checked
from tools.json_data import str_value

TIMER = 0x8001C0C0
APBH = 0x80004000
GPMI = 0x8000C000
USB = 0x80080000


class ArmCPU(Protocol):
    """The integer-register and memory-hook subset of untyped Unicorn 2.1.4."""

    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytearray: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def ctl_set_cpu_model(self, model: int) -> None: ...
    def hook_add(
        self, kind: int, callback: Callable[[ArmCPU, int, int, int, int, object], None]
    ) -> int: ...
    def emu_start(self, begin: int, until: int, *, count: int = 0) -> None: ...


create_arm_cpu = cast(Callable[[int, int], ArmCPU], Uc)


class Machine:
    def __init__(self, directory: Path, identity: bytes = bytes.fromhex("ecf1009540000000")):
        binary, record = load_checked(directory / "build.json")
        # The SB is independently validated; execute its exact LOAD bytes.
        from hardware.reader.image import validate

        payload = validate(binary, record)
        elf_path = directory / "aspex-nand-reader.elf"
        if hashlib.sha256(elf_path.read_bytes()).hexdigest() != record["elf_sha256"]:
            raise ValueError("Reader ELF differs from its build manifest")
        with elf_path.open("rb") as stream:
            executable = ELFFile(stream)
            table = executable.get_section_by_name(".symtab")
            if not isinstance(table, SymbolTableSection):
                raise TypeError("Reader ELF has no symbol table")
            self.symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
        self.record = record
        self.uc = create_arm_cpu(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_926)
        self.uc.mem_map(START, END - START)
        self.uc.mem_write(START, payload)
        self.uc.mem_map(0x80000000, 0x90000)
        self.registers: dict[int, int] = {}
        self.tick = 0
        self.identity = identity
        self.mode = 0
        self.page_number = 0
        self.commands: list[int] = []
        self.raw_reads = 0
        self.lowest_stack = END
        self.writes: set[int] = set()
        self.uc.hook_add(UC_HOOK_MEM_READ, self._read)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._write)
        self.uc.emu_start(START, self.symbols["anr_usb_poll"], count=2000000)
        if self.uc.reg_read(UC_ARM_REG_PC) != self.symbols["anr_usb_poll"]:
            raise RuntimeError("Payload did not finish bounded NAND/USB initialization")
        if self.registers.get(USB + 0x140) != 1 or self.commands != [0xFF]:
            raise RuntimeError("Payload startup did not initialize the restricted peripherals")
        self._configure()

    def _word(self, address: int) -> int:
        return int(struct.unpack("<I", self.uc.mem_read(address, 4))[0])

    def _memory(self, address: int, length: int) -> bytes:
        if not START <= address < END or not 0 <= length <= END - address:
            raise AssertionError("DMA escaped the reserved SRAM")
        return bytes(self.uc.mem_read(address, length))

    def _read(
        self, uc: ArmCPU, access: int, address: int, size: int, value: int, context: object
    ) -> None:
        if address < 0x80000000:
            return
        if size != 4:
            raise AssertionError("Non-word peripheral access")
        if address == TIMER:
            self.tick = (self.tick + 1) & 0xFFFFFFFF
            result = self.tick
        elif address == GPMI + 0xC0:
            result = 1 << 28
        else:
            result = self.registers.get(address, 0)
        uc.mem_write(address, struct.pack("<I", result))

    def _write(
        self, uc: ArmCPU, access: int, address: int, size: int, value: int, context: object
    ) -> None:
        if address < 0x80000000:
            if not address >= START or address + size > END:
                raise AssertionError("CPU store escaped SRAM")
            if address >= self.symbols["__stack_bottom"]:
                self.lowest_stack = min(self.lowest_stack, address)
            return
        if size != 4:
            raise AssertionError("Non-word peripheral store")
        self.writes.add(address)
        if address == APBH + 0x240:
            if value != 1:
                raise AssertionError("Unexpected channel semaphore operation")
            self.registers[address] = 0
            self._dma()
            return
        if USB <= address < USB + 0x200:
            usb_allowed = (
                0x140,
                0x144,
                0x148,
                0x154,
                0x158,
                0x184,
                0x1A4,
                0x1A8,
                0x1AC,
                0x1B0,
                0x1B4,
                0x1BC,
                0x1C0,
                0x1C4,
                0x1C8,
                0x1CC,
                0x1D0,
            )
            if address - USB not in usb_allowed:
                raise AssertionError("Unexpected USB register")
            if address in (USB + 0x144, USB + 0x1AC, USB + 0x1BC):
                self.registers[address] = self.registers.get(address, 0) & ~value
            elif address == USB + 0x140:
                self.registers[address] = value & ~2
            elif address == USB + 0x1B4:
                self.registers[address] = 0
                self.registers[USB + 0x1B0] = self.registers.get(USB + 0x1B0, 0) & ~value
            else:
                self.registers[address] = value
            return
        allowed = {
            APBH,
            APBH + 4,
            APBH + 8,
            APBH + 0x18,
            APBH + 0x210,
            GPMI,
            GPMI + 4,
            GPMI + 8,
            GPMI + 0x60,
            GPMI + 0x70,
            GPMI + 0x80,
            0x80018008,
            0x80018104,
            0x80018108,
            0x80018144,
            0x80018148,
            0x80018114,
            0x80018118,
            0x80018204,
            0x80018208,
            0x80018224,
            0x80018228,
            0x80018234,
            0x80018238,
            0x800400E4,
            0x80040080,
            0x80040004,
            0x8001C008,
            0x8007C038,
            0x8007C008,
        }
        if address not in allowed:
            raise AssertionError(f"Unexpected peripheral store {address:#x}")
        base = address & ~15
        if address & 15 == 4:
            self.registers[base] = self.registers.get(base, 0) | value
        elif address & 15 == 8:
            self.registers[base] = self.registers.get(base, 0) & ~value
        else:
            self.registers[address] = value
        if base == APBH:
            self.registers[base] = self.registers.get(base, 0) & ~(1 << 20)
        if address == GPMI + 4 and value & (1 << 31):
            self.registers[base] |= 1 << 30

    def _dma(self) -> None:
        descriptor = self.registers[APBH + 0x210]
        nxt, control, buffer, pio, compare, ecc = struct.unpack("<6I", self._memory(descriptor, 24))
        length = control >> 16
        if nxt or (control >> 12) & 15 != 3 or compare or ecc:
            raise AssertionError("DMA chain/ECC configuration is not raw")
        if control & 0xFFF != 0xC8 | (control & 3) or pio & 0xFFFF != length or not pio & (1 << 23):
            raise AssertionError("Unexpected APBH/GPMI descriptor")
        if control & 3 == 2:
            data = self._memory(buffer, length)
            if (pio >> 24) & 3 or (pio >> 17) & 3 != 1 or not pio & (1 << 16):
                raise AssertionError("Command did not use CLE/ALE")
            opcode = data[0]
            self.commands.append(opcode)
            if opcode == 0xFF and length == 1:
                self.mode = 0
            elif opcode == 0x90 and data == b"\x90\0":
                self.mode = 1
            elif opcode == 0 and length == 5 and data[1:3] == b"\0\0":
                self.page_number = int.from_bytes(data[3:5], "little")
                self.mode = 2
            elif opcode == 0x30 and length == 1 and self.mode == 2:
                self.mode = 3
            else:
                raise AssertionError(f"Forbidden NAND command {data.hex()}")
        elif control & 3 == 1:
            if (pio >> 24) & 3 != 1 or pio & (7 << 16):
                raise AssertionError("Invalid NAND data read mode")
            self._memory(buffer, length)
            if self.mode == 1 and length == 8:
                data = self.identity
            elif self.mode == 3 and length == 2112:
                data = bytes(
                    (self.page_number * 17 + n * 3 + (91 if n >= 2048 else 0)) & 255
                    for n in range(length)
                )
                self.raw_reads += 1
            else:
                raise AssertionError("Raw read must include all main and spare bytes")
            self.uc.mem_write(buffer, data)
        else:
            raise AssertionError("Unexpected APBH direction")

    def _poll(self) -> None:
        self.uc.reg_write(UC_ARM_REG_R0, self.symbols["usb"])
        self.uc.reg_write(UC_ARM_REG_SP, END - 16)
        self.uc.reg_write(UC_ARM_REG_LR, END - 4)
        self.uc.emu_start(self.symbols["anr_usb_poll"], END - 4, count=2000000)
        if self.uc.reg_read(UC_ARM_REG_PC) != END - 4 or self.uc.reg_read(UC_ARM_REG_R0):
            raise RuntimeError("ARM USB poll failed or exceeded its instruction budget")

    def _setup(self, kind: int, request: int, value: int, length: int) -> None:
        qh = self.registers[USB + 0x158]
        self.uc.mem_write(qh + 40, struct.pack("<BBHHH", kind, request, value, 0, length))
        self.registers[USB + 0x1AC] = 1
        self._poll()
        if self.registers[USB + 0x1C0] & 0x10001:
            raise OSError("Payload stalled the control request")

    def _complete(self, direction: int, data: bytes | None = None) -> bytes:
        bit = 1 << (16 if direction else 0)
        if not self.registers.get(USB + 0x1B0, 0) & bit:
            raise AssertionError("Payload did not prime the expected direction")
        qh = self.registers[USB + 0x158]
        td = self._word(qh + 64 * direction + 8)
        token = self._word(td + 4)
        length = token >> 16
        pointer = self._word(td + 8)
        output = self._memory(pointer, length) if length else b""
        if data is not None:
            if len(data) != length:
                raise AssertionError("Fixture length differs from the queued transfer")
            if data:
                self.uc.mem_write(pointer, data)
        self.uc.mem_write(td + 4, bytes(4))
        self.registers[USB + 0x1B0] &= ~bit
        self.registers[USB + 0x1BC] = bit
        self._poll()
        return output

    def _configure(self) -> None:
        self._setup(0, 9, 1, 0)
        self._complete(1)

    def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int:
        if (kind, ident) != (3, 1):
            raise AssertionError("Unexpected report")
        self._setup(0x21, 9, 0x301, len(data))
        self._complete(0, data)
        self._complete(1)
        return len(data)

    def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes:
        if (kind, ident) != (3, 2):
            raise AssertionError("Unexpected report")
        self._setup(0xA1, 1, 0x302, length)
        result = self._complete(1)
        self._complete(0, b"")
        return result

    def interrupt(self, length: int, timeout_ms: int = 2000) -> bytes:
        raise AssertionError("No ROM transfer occurs in this instruction fixture")


def check(directory: Path) -> dict[str, object]:
    machine = Machine(directory)
    reader = Reader(machine)
    reader.info().require_known(str_value(machine.record["build_id"]))
    pages = (0, 1, 63, 64, 32768, 65535)
    for page in pages:
        raw = reader.page(page)
        expected = bytes((page * 17 + n * 3 + (91 if n >= 2048 else 0)) & 255 for n in range(2112))
        if raw != expected:
            raise AssertionError("ARM raw main/OOB differs from fixture")
    reader.stop()
    before = len(machine.commands)
    machine.registers[USB + 0x144] = 1 << 6
    machine._poll()
    machine._configure()
    try:
        reader.page(0)
    except ReaderError as error:
        if error.status != -6:
            raise
    else:
        raise AssertionError("USB reset cleared the STOP latch")
    if len(machine.commands) != before:
        raise AssertionError("STOP reached NAND")
    unknown = Machine(directory, bytes.fromhex("adf1009540000000"))
    other = Reader(unknown)
    other.info()
    try:
        other.page(0)
    except ReaderError as error:
        if error.status != -4:
            raise
    else:
        raise AssertionError("Unknown NAND geometry was accepted")
    if unknown.commands != [0xFF, 0x90]:
        raise AssertionError("Unknown part was read")
    return {
        "status": "pass",
        "scope": "ARM926 instruction and register contract",
        "physical_device_acceptance": False,
        "rom_policy_acceptance": False,
        "binary_sha256": machine.record["binary_sha256"],
        "raw_boundary_pages": list(pages),
        "main_and_spare_bytes": 2112,
        "nand_command_set": sorted(set(machine.commands)),
        "program_commands": 0,
        "erase_commands": 0,
        "unknown_id_refused": True,
        "stop_survives_usb_reset": True,
        "lowest_stack_address": machine.lowest_stack,
        "sram_begin": START,
        "sram_end": END,
    }
