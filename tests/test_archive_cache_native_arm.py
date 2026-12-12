"""Replay the measured FAT/cache layout through the actual ARM adapter.

Only the original drive lookup and already separately tested scope sampler are
substituted. No original firmware, filesystem, controller or device runs here.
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
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)
from unicorn.unicorn import Uc

from tests.test_archive_binding_arm import ArmEngine
from tests.test_archive_binding_arm import compile_command as binding_command
from tests.test_archive_cache_read import DEFINES, ROOT

RETURN, SCOPE_SAMPLE, DRIVE = 0x2F000, 0x2F100, 0x24F76
OUTPUT, SCOPE, STACK = 0x60000, 0x62000, 0x7F000
CACHE, TABLE, MEDIA, FAT = 0x1FD44, 0x35948, 0x1A514, 0x1A6B4


def compile_command(output: Path, compiler: str, revision: int = 17818) -> list[str]:
    command = binding_command(output, compiler)
    source = str(ROOT / "migration/src/archive_binding_native.c")
    command[command.index(source)] = str(ROOT / "migration/src/archive_cache_read_native.c")
    command.append("-lgcc")
    command[1:1] = [
        str(ROOT / "migration/src/archive_cache_read.c"),
        "-I" + str(ROOT / "bootstrap/include"),
        f"-Wl,--defsym,ax_archive_directory_state_locked={SCOPE_SAMPLE:#x}",
        *(
            "-D"
            + (f"ASPEX_STOCK_REVISION={revision}" if x.startswith("ASPEX_STOCK_REVISION=") else x)
            for x in DEFINES
        ),
    ]
    return [
        x.replace("-e,ax_archive_binding_capture_locked", "-e,ax_archive_cache_geometry_locked")
        for x in command
    ]


class CacheMachine:
    def __init__(self, image: Path, revision: int, fault: str = "") -> None:
        create = cast(Callable[[int, int], ArmEngine], Uc)
        self.uc = create(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_926)
        self.uc.mem_map(0, 0x80000)
        self.code: list[tuple[int, int]] = []
        self.symbols: dict[str, int] = {}
        with image.open("rb") as stream:
            elf = ELFFile(stream)
            for segment in elf.iter_segments():
                if segment["p_type"] == "PT_LOAD":
                    start, size = int(segment["p_vaddr"]), int(segment["p_memsz"])
                    if not 0x20000 <= start < start + size < TABLE:
                        raise AssertionError("Unexpected cache adapter extent")
                    self.uc.mem_write(start, segment.data())
                    self.code.append((start, start + size))
            for section in elf.iter_sections():
                if isinstance(section, SymbolTableSection):
                    self.symbols.update(
                        (s.name, int(s["st_value"])) for s in section.iter_symbols()
                    )
        # Rev17818 live capture: +6 reserved=1, +8 FAT count=2, +10 padding=0.
        # Original 17818/19148 resolver 0x1087fc..108844 is byte-identical and
        # its 0x108834 LDRH reads +6. Neither image is needed by this fixture.
        fat = bytearray.fromhex(
            "00080000080001000200000000040000e0be00001800000000000000e0080000"
            "ee0e0000100000004100000002000000d3170000ff3f00000e0000000b000000"
            "ff070000010000003100000000000000"
        )
        if fault == "padding":
            struct.pack_into("<H", fat, 10, 0xA55A)
        if fault == "zero-base":
            struct.pack_into("<H", fat, 6, 0)
            struct.pack_into("<H", fat, 10, 1)
        if fault == "base-at-data":
            struct.pack_into("<H", fat, 6, 65)
        if fault == "sector-mask":
            struct.pack_into("<I", fat, 64, 511)
        self.uc.mem_write(FAT, bytes(fat))
        self.put(0x1F884, FAT)
        self.put(0x24064, 1)
        cache = bytearray(64)
        cache[0] = 1
        for offset, value in ((4, 0x4D555445), (48, 2048), (52, 2), (56, TABLE)):
            struct.pack_into("<I", cache, offset, value)
        self.uc.mem_write(CACHE, bytes(cache))
        for i in range(2):
            entry = bytearray(44)
            flags = 0x00050001 | (0x100 if fault == "live-reference" and not i else 0)
            struct.pack_into("<III", entry, 32, flags, 2018 + i, 0x19400 + i * 2048)
            self.uc.mem_write(TABLE + i * 44, bytes(entry))
        media = bytearray(68)
        for offset, value in ((0, 0x24094), (12, 49408), (32, 2048), (36, 2048), (64, 32)):
            struct.pack_into("<I", media, offset, value)
        self.uc.mem_write(MEDIA, bytes(media))
        scope = bytearray(396)
        struct.pack_into("<II", scope, 36, 0x1A704, 8)
        self.scope = bytes(scope)
        self.uc.mem_write(SCOPE, self.scope)
        self.uc.mem_write(OUTPUT, b"\xa5" * 1620)
        self.revision, self.finished = revision, False
        self.before = bytes(self.uc.mem_read(0, 0x20000))
        self.table_before = bytes(self.uc.mem_read(TABLE, 88))
        self.uc.hook_add(UC_HOOK_CODE, self.hook)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self.write_hook)

    def put(self, address: int, value: int) -> None:
        self.uc.mem_write(address, struct.pack("<I", value))

    def hook(self, uc: ArmEngine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.finished = True
            uc.emu_stop()
        elif address == DRIVE:
            if uc.reg_read(UC_ARM_REG_R0):
                raise AssertionError("Drive zero binding changed")
            uc.reg_write(UC_ARM_REG_R0, MEDIA)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif address == SCOPE_SAMPLE:
            uc.mem_write(uc.reg_read(UC_ARM_REG_R0), self.scope)
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif not any(start <= address < end for start, end in self.code):
            raise AssertionError(f"Unexpected original function {address:#x}")

    def write_hook(
        self, uc: ArmEngine, access: int, address: int, size: int, value: int, user: object
    ) -> None:
        del uc, access, value, user
        if not (
            OUTPUT <= address < address + size <= OUTPUT + 1620
            or STACK - 8192 <= address < address + size <= STACK
        ):
            raise AssertionError(f"Adapter wrote outside output/private stack: {address:#x}")

    def run(self, function: str = "ax_archive_cache_geometry_locked") -> tuple[int, bytes]:
        native = function == "ax_archive_cache_native_state"
        self.uc.reg_write(UC_ARM_REG_CPSR, 0xD3)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.uc.reg_write(UC_ARM_REG_R0, OUTPUT if native else SCOPE)
        self.uc.reg_write(UC_ARM_REG_R1, OUTPUT)
        self.uc.emu_start(self.symbols[function], RETURN + 4, count=100000)
        if not self.finished or self.uc.reg_read(UC_ARM_REG_SP) != STACK:
            raise AssertionError("Native cache adapter did not return normally")
        if self.uc.reg_read(UC_ARM_REG_CPSR) & 255 != 0xD3:
            raise AssertionError("Native cache adapter changed IRQ/FIQ state")
        if self.before != bytes(self.uc.mem_read(0, 0x20000)) or self.table_before != bytes(
            self.uc.mem_read(TABLE, 88)
        ):
            raise AssertionError("Native cache metadata changed")
        result = self.uc.reg_read(UC_ARM_REG_R0)
        return (result if result < 0x80000000 else result - 0x100000000), bytes(
            self.uc.mem_read(OUTPUT, 1620 if native else 24)
        )


class ArchiveCacheNativeARM(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    images: ClassVar[dict[int, Path]]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        if not compiler:
            raise unittest.SkipTest("ARM compiler required for native cache layout replay")
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-cache-native-")
        cls.images = {}
        for revision in (17818, 19148):
            path = Path(cls.temporary.name) / f"cache-{revision}.elf"
            subprocess.run(compile_command(path, compiler, revision), check=True)
            cls.images[revision] = path

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def test_native_layout_and_padding_are_independent(self) -> None:
        for revision, image in self.images.items():
            for fault in ("", "padding"):
                with self.subTest(revision=revision, fault=fault):
                    status, native = CacheMachine(image, revision, fault).run(
                        "ax_archive_cache_native_state"
                    )
                    self.assertEqual(status, 0)
                    self.assertEqual(struct.unpack_from("<I", native, 17 * 4)[0], 1)
                    status, geometry = CacheMachine(image, revision, fault).run()
                    self.assertEqual(status, 0)
                    self.assertEqual(
                        struct.unpack("<6I", geometry), (revision, 2048, 8, 48864, 65, 2)
                    )

    def test_zero_or_invalid_geometry_and_live_reference_still_reject(self) -> None:
        for revision, image in self.images.items():
            for fault in ("zero-base", "base-at-data", "sector-mask", "live-reference"):
                with self.subTest(revision=revision, fault=fault):
                    status, output = CacheMachine(image, revision, fault).run()
                    self.assertEqual(status, -4)
                    self.assertEqual(output, b"\xa5" * 24)


if __name__ == "__main__":
    unittest.main()
