"""Three actual ARM archive-view ABI cases using a synthetic transfer provider.

No firmware, original OS, USB controller or LCD is used. The helper must close
all original handles before drawing and leave final UI restoration to its
resident caller; this fixture does not execute the Core teardown implementation.
"""

from __future__ import annotations

import gc
import hashlib
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import ClassVar, Protocol, cast
from unittest import mock

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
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

from catalog.tests.check_alias_sync import ArmMachine, create_arm_machine
from migration.build_helper import ROOT, build_helper
from migration.tests import check_helper as original
from migration.tests.check_helper import API, CODE, CONTEXT, LINE, OUTPUT, STACK, words
from tests.test_archive_producer_arm import ProducerMachine
from tools.arm_image import read_arm_image

SHIM, PIXEL = 0x520000, 0x500124
SAVED = (
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
)


def compile_command(output: Path, compiler: str) -> list[str]:
    """Exact ARM provider command, shared with compile-database/static checks."""
    return [
        compiler,
        "-mcpu=arm926ej-s",
        "-marm",
        "-mfloat-abi=soft",
        "-Os",
        "-std=c11",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-fno-pic",
        "-fno-pie",
        "-nostdlib",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Iruntime/include",
        "-Iservices/include",
        "-Imigration/include",
        "-Isdk/include",
        str(ROOT / "migration/tests/archive_ui_provider.c"),
        "-Wl,--emit-relocs,--build-id=none,--no-undefined,-z,max-page-size=4",
        "-Wl,-T," + str(ROOT / "apps/app.ld"),
        "-Wl,--entry=fixture_transfer",
        "-o",
        str(output),
    ]


def symbols(path: Path, base: int) -> dict[str, int]:
    with path.open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        return {s.name: int(s["st_value"]) + base for s in table.iter_symbols()}


def image(path: Path, base: int, entry: str = "axf_app_entry") -> bytes:
    data = read_arm_image(path, entry_symbol=entry)
    payload = bytearray(data["payload"])
    for offset in data["relocations"]:
        struct.pack_into("<I", payload, offset, struct.unpack_from("<I", payload, offset)[0] + base)
    return bytes(payload)


class RetirableMachine(ArmMachine, Protocol):
    def hook_del(self, handle: int) -> None: ...


class OwnedMachine:
    """Retire hook closures explicitly instead of retaining a bound-method cycle."""

    def __init__(self, machine: ArmMachine) -> None:
        self.actual: RetirableMachine | None = cast(RetirableMachine, machine)
        self.hooks: list[int] = []

    def engine(self) -> RetirableMachine:
        assert self.actual is not None
        return self.actual

    def mem_map(self, address: int, size: int) -> None:
        self.engine().mem_map(address, size)

    def mem_read(self, address: int, size: int) -> bytearray:
        return self.engine().mem_read(address, size)

    def mem_write(self, address: int, data: bytes) -> None:
        self.engine().mem_write(address, data)

    def reg_read(self, register: int) -> int:
        return self.engine().reg_read(register)

    def reg_write(self, register: int, value: int) -> None:
        self.engine().reg_write(register, value)

    def hook_add(self, kind: int, callback: Callable[[ArmMachine, int, int, object], None]) -> int:
        handle = self.engine().hook_add(kind, callback)
        self.hooks.append(handle)
        return handle

    def emu_start(self, begin: int, until: int, *, count: int = 0) -> None:
        self.engine().emu_start(begin, until, count=count)

    def emu_stop(self) -> None:
        self.engine().emu_stop()

    def close(self) -> None:
        if self.actual is not None:
            for handle in self.hooks:
                self.actual.hook_del(handle)
            self.hooks.clear()
            self.actual = None
        gc.collect()


class UiMachine(ProducerMachine):
    def __init__(
        self,
        payload: bytes,
        sy: dict[str, int],
        provider: bytes,
        provider_symbols: dict[str, int],
        context_bytes: int,
        tail: bool,
        artifact: bytes,
    ) -> None:
        self.provider_symbols = provider_symbols
        self.active = False
        self.draws: list[tuple[int, ...]] = []
        self.completed: list[int] = []
        self.drawing_calls = 0
        self.pending: tuple[int, list[int], int, int] | None = None
        super().__init__(payload, sy)
        self.uc.mem_write(SHIM, provider)
        header = bytearray(self.header)
        struct.pack_into("<II", header, 64 + 32, len(artifact), 0x30002)
        header[64 + 56 : 64 + 88] = hashlib.sha256(artifact).digest()
        struct.pack_into("<I", header, 252, zlib.crc32(header[:252]))
        self.header = bytes(header)
        self.uc.mem_write(OUTPUT + 0x8500, self.header[64:160])
        self.uc.mem_write(OUTPUT + 0x8600, self.header)
        self.uc.mem_write(
            CONTEXT,
            words(
                0x31474441,
                context_bytes,
                2,
                0,
                OUTPUT + 0x8500,
                OUTPUT + 0x8700,
                original.SINK_BEGIN,
                original.SINK_EMIT,
                original.SINK_FINISH,
                original.SINK_TRANSFER,
                provider_symbols["fixture_transfer"] if tail else 0,
            ),
        )
        self.uc.mem_write(API + 56, words(PIXEL))
        self.keys = [1, 0, 5]

    def hook(self, uc: object, address: int, size: int, user: object) -> None:
        if self.pending and address == self.pending[0]:
            _, registers, stack, mode = self.pending
            assert [self.uc.reg_read(r) for r in SAVED] == registers
            assert self.uc.reg_read(UC_ARM_REG_SP) == stack
            assert self.uc.reg_read(UC_ARM_REG_CPSR) & 0x20 == mode
            self.completed.append(self.draws[-1][1])
            self.pending = None
        if address == self.provider_symbols["fixture_transfer"]:
            a, b = self.uc.reg_read(UC_ARM_REG_R0), self.uc.reg_read(UC_ARM_REG_R1)
            assert a == OUTPUT + 0x8700 and STACK - 16384 <= b <= STACK - 12
            table = struct.unpack("<3I", self.uc.mem_read(b, 12))
            assert table == (12, self.symbols["usb_ui"], self.symbols["ax_archive_usb_draw"])
            assert not self.handles and not self.directory_live and self.quiet
            assert ("archive.finish-result", 0) in self.events
            self.active = True
            self.events.append(("archive.transfer-view", b))
        if address == self.symbols["ax_archive_usb_draw"]:
            assert self.active and self.pending is None
            assert self.uc.reg_read(UC_ARM_REG_R0) == self.symbols["usb_ui"]
            view = struct.unpack("<5I", self.uc.mem_read(self.uc.reg_read(UC_ARM_REG_R1), 20))
            assert view[0] == 20 and view[1] == len(self.draws)
            assert not self.handles and not self.directory_live
            self.draws.append(view)
            self.pending = (
                self.uc.reg_read(UC_ARM_REG_LR) & ~1,
                [self.uc.reg_read(r) for r in SAVED],
                self.uc.reg_read(UC_ARM_REG_SP),
                self.uc.reg_read(UC_ARM_REG_CPSR) & 0x20,
            )
        if address == self.provider_symbols["fixture_mark"]:
            marker = self.uc.reg_read(UC_ARM_REG_R0)
            if marker < 3:
                assert self.completed == list(range(marker + 1))
            elif marker == 11:
                assert self.completed == [0, 1, 2] and self.pending is None
                self.active = False
                self.events.append(("archive.transfer-view-return", 0))
        if SHIM <= address < SHIM + 0x10000:
            return
        if address in (LINE, PIXEL):
            if self.active:
                self.drawing_calls += 1
            self.return_value(0)
            return
        if self.active and not CODE <= address < CODE + 0x100000:
            raise AssertionError(f"External callback during copied/resident drawing: {address:#x}")
        super().hook(uc, address, size, user)


class ArchiveUiARM(unittest.TestCase):
    payload: ClassVar[bytes]
    artifact: ClassVar[bytes]
    helper_symbols: ClassVar[dict[str, int]]
    provider: ClassVar[bytes]
    provider_symbols: ClassVar[dict[str, int]]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = shutil.which("arm-none-eabi-gcc")
        local = ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
        if compiler is None and local.is_file():
            compiler = str(local)
        if compiler is None:
            raise unittest.SkipTest("ARM GCC is required; the ARM contract gate runs these cases")
        with tempfile.TemporaryDirectory(prefix="aspex-archive-ui-arm-") as temporary:
            output = Path(temporary)
            receipt = build_helper(output / "helper", "archive-v2-ui", compiler)
            elf = output / "helper/aspex-original-archive-v2-ui.elf"
            cls.artifact = (output / "helper/aspex-original-archive-v2-ui.axf").read_bytes()
            assert receipt["artifact_sha256"] == hashlib.sha256(cls.artifact).hexdigest()
            cls.payload = image(elf, CODE)
            cls.helper_symbols = symbols(elf, CODE)
            provider = output / "provider.elf"
            subprocess.run(compile_command(provider, compiler), cwd=ROOT, check=True)
            cls.provider = image(provider, SHIM, "fixture_transfer")
            cls.provider_symbols = symbols(provider, SHIM)

    def machine(self, context_bytes: int, tail: bool) -> UiMachine:
        def owned(architecture: int, mode: int) -> ArmMachine:
            engine = OwnedMachine(create_arm_machine(architecture, mode))
            self.addCleanup(engine.close)
            return engine

        with mock.patch.object(original, "create_arm_machine", side_effect=owned):
            return UiMachine(
                self.payload,
                self.helper_symbols,
                self.provider,
                self.provider_symbols,
                context_bytes,
                tail,
                self.artifact,
            )

    def enter(self, machine: UiMachine) -> int | None:
        for number, register in enumerate(SAVED):
            machine.uc.reg_write(register, 0x12340000 + number)
        result = machine.enter()
        self.assertEqual(machine.uc.reg_read(UC_ARM_REG_SP), STACK)
        self.assertEqual(
            [machine.uc.reg_read(r) for r in SAVED], [0x12340000 + n for n in range(8)]
        )
        self.assertFalse(machine.handles)
        self.assertFalse(machine.directory_live)
        self.assertFalse(any(event == "display.redraw" for event, _ in machine.events))
        return result

    def assert_rejected(self, context_bytes: int, tail: bool) -> None:
        machine = self.machine(context_bytes, tail)
        self.assertEqual(self.enter(machine), -2)  # AX_E_ABI
        self.assertFalse(machine.events)
        self.assertFalse(machine.draws)
        self.assertFalse(machine.quiet)

    def test_old_prefix_is_rejected_before_archive(self) -> None:
        self.assert_rejected(40, True)

    def test_null_tail_is_rejected_before_archive(self) -> None:
        self.assert_rejected(44, False)

    def test_closed_handles_precede_three_actual_arm_draw_callbacks(self) -> None:
        machine = self.machine(44, True)
        self.assertEqual(self.enter(machine), -8)  # AX_E_CANCELLED after the supplied F6.
        self.assertEqual(machine.completed, [0, 1, 2])
        self.assertEqual(len(machine.draws), 3)
        self.assertFalse(machine.active)
        self.assertIsNone(machine.pending)
        self.assertGreater(machine.drawing_calls, 0)
        # The helper leaves the quiet owner and restoration to its resident caller.
        self.assertTrue(machine.quiet)
        self.assertFalse(any(event == "archive.transfer" for event, _ in machine.events))
        entry = next(
            i for i, event in enumerate(machine.events) if event[0] == "archive.transfer-view"
        )
        self.assertEqual(machine.close_calls, [1, 2, 3, 90])
        self.assertTrue(
            all(i < entry for i, event in enumerate(machine.events) if event[0] == "close")
        )
        machine.scan()


if __name__ == "__main__":
    unittest.main()
