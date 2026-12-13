"""Actual v3 helper/owner instructions with controlled original file boundaries.

No original OS, real USB, media persistence or global writer fence is tested.
The provider observes real producer ordering and rejects any transport, file
read, close or drawing boundary while the original FS owner remains held.
"""

from __future__ import annotations

import io
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import ClassVar
from unittest import mock

from unicorn.arm_const import UC_ARM_REG_R0

from catalog.tests.check_alias_sync import REGS, ArmMachine, create_arm_machine
from migration.build_helper import ROOT, build_helper
from migration.msc_format import decode_complete, scan_native
from migration.msc_handle_binding import decode_handle_binding
from migration.msc_v2_records import decode_identity, decode_open, u32
from migration.tests import check_helper as original
from migration.tests.check_helper import (
    CODE,
    CONTEXT,
    OUTPUT,
    SINK_EMIT,
    SINK_FINISH,
    words,
)
from tests.test_archive_producer_arm import CLOSE, FIRST, NEXT, OPEN, RAW_SLOT, READ, signed
from tests.test_archive_ui_arm import OwnedMachine, UiMachine, compile_command, image, symbols
from tests.test_msc_v2 import finish

TAKE, GIVE, MAIN, TABLE = 0x29038, 0x29078, 0xA3C4, 0x1A704


class BoundMachine(UiMachine):
    def __init__(
        self,
        payload: bytes,
        helper_symbols: dict[str, int],
        provider: bytes,
        provider_symbols: dict[str, int],
        artifact: bytes,
        fault: str,
    ) -> None:
        super().__init__(payload, helper_symbols, provider, provider_symbols, 44, True, artifact)
        self.directory_descriptor = 0
        self.fault = fault
        self.fs_calls: list[str] = []
        self.owner_entry: int | None = None
        self.locked_raw = 0
        header = bytearray(self.header)
        header[:8] = b"AXMSCAP3"
        struct.pack_into("<I", header, 8, 3)
        struct.pack_into("<I", header, 100, 0x30003)
        struct.pack_into("<I", header, 252, zlib.crc32(header[:252]))
        self.header = bytes(header)
        self.uc.mem_write(OUTPUT + 0x8500, self.header[64:160])
        self.uc.mem_write(OUTPUT + 0x8600, self.header)
        self.uc.mem_write(CONTEXT + 8, words(3))
        for at, value in {
            0x1BB90: MAIN,
            MAIN: 0x54485244,
            0x1F878: 0x1F84C,
            0x1F84C: 0x4D555445,
            0x1F854: 0,
            0x1F858: MAIN,
            0x22050: 0x4D555445,
            0x22058: 0,
            0x1F87C: TABLE,
            0x24068: 8,
        }.items():
            self.uc.mem_write(at, words(value))

    def depth(self) -> int:
        return int.from_bytes(self.uc.mem_read(0x1F854, 4), "little")

    def handle(self, descriptor: int) -> None:
        assert 1 <= descriptor < 8
        slot = self.raw_slots[u32(self.entries[self.directory_index], 12) - 1]
        record = bytearray(44)
        record[:3] = bytes((1, slot.token_high >> 12, 1))
        cluster = (slot.raw[26] | slot.raw[27] << 8) | (slot.raw[20] << 16 | slot.raw[21] << 24)
        struct.pack_into("<I", record, 4, cluster)
        struct.pack_into("<I", record, 12, cluster)
        struct.pack_into("<I", record, 28, slot.token_low)
        struct.pack_into("<I", record, 32, slot.token_high & 4095)
        struct.pack_into("<I", record, 40, u32(slot.raw, 28))
        if self.fault == "writable":
            record[2] = 2
        elif self.fault == "wrong-slot":
            struct.pack_into("<I", record, 28, slot.token_low + 1)
        self.uc.mem_write(TABLE + 44 * descriptor, bytes(record))

    def hook(self, uc: object, address: int, size: int, user: object) -> None:
        if address == self.symbols["ax_archive_owner_uncertain"]:
            self.owner_entry = signed(self.uc.reg_read(UC_ARM_REG_R0))
        if (
            self.owner_entry is not None
            and signed(self.global_value("owner_fault")) == self.owner_entry
        ):
            self.retained = True
            self.uc.emu_stop()
            return
        a, b, _, _ = [self.uc.reg_read(register) for register in REGS]
        if address == TAKE:
            assert self.depth() == 0 and self.directory_live
            self.fs_calls.append("take")
            if self.fault != "take-error":
                self.uc.mem_write(0x1F854, words(1))
            self.return_value(-7 if self.fault == "take-error" else 0)
            return
        if address == GIVE:
            assert self.depth() == 1
            self.fs_calls.append("give")
            if self.fault != "give-error":
                self.uc.mem_write(0x1F854, words(0))
            self.return_value(-7 if self.fault == "give-error" else 0)
            return
        if address in (READ, CLOSE, FIRST, NEXT, SINK_EMIT, SINK_FINISH):
            assert self.depth() == 0, f"Unreleased owner before {address:#x}"
        if address == OPEN:
            assert self.depth() == 1
            super().hook(uc, address, size, user)
            result = signed(self.uc.reg_read(UC_ARM_REG_R0))
            if result >= 0:
                self.handle(result)
            return
        if address == RAW_SLOT and self.depth():
            self.locked_raw += 1
            if self.fault == "short-raw":
                self.raw_short[self.counts["raw"] + 1] = 31
            super().hook(uc, address, size, user)
            if self.fault == "owner-loss":
                self.uc.mem_write(0x1F858, words(MAIN + 4))
            return
        if address == SINK_EMIT:
            kind = u32(bytes(self.uc.mem_read(b, 40)), 4)
            if (self.fault == "emit-open" and kind == 10) or (
                self.fault == "emit-binding" and kind == 13
            ):
                self.sink_emit_failure = u32(bytes(self.uc.mem_read(b, 40)), 36)
        super().hook(uc, address, size, user)
        if address == FIRST and self.directory_live:
            self.uc.mem_write(TABLE, b"\x01" + bytes(43))
        elif address == CLOSE:
            self.uc.mem_write(TABLE + 44 * a, bytes(44))

    def scan(self, destination: Path | None = None) -> dict[str, object]:
        assert self.frames == self.native_frames
        assert [u32(frame, 36) for frame in self.frames] == list(range(len(self.frames)))
        stream, end = finish(self.frames, u32(self.frames[-1], 8), self.header)
        assert stream[256:] == b"".join(self.frames)
        complete = bytearray(end)
        complete[:8] = b"AXMSEND3"
        struct.pack_into("<I", complete, 8, 3)
        struct.pack_into("<I", complete, 92, zlib.crc32(complete[:92]))
        return scan_native(
            io.BytesIO(stream), decode_complete(bytes(complete)), destination=destination
        )


class ArchiveBoundProducerARM(unittest.TestCase):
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
            raise unittest.SkipTest("ARM GCC is required by the target gate")
        with tempfile.TemporaryDirectory(prefix="aspex-bound-producer-") as temporary:
            output = Path(temporary)
            build_helper(output / "helper", "archive-v3", compiler)
            elf = output / "helper/aspex-original-archive-v3.elf"
            cls.payload, cls.helper_symbols = image(elf, CODE), symbols(elf, CODE)
            cls.artifact = (output / "helper/aspex-original-archive-v3.axf").read_bytes()
            provider = output / "provider.elf"
            subprocess.run(compile_command(provider, compiler), cwd=ROOT, check=True)
            cls.provider = image(provider, 0x520000, "fixture_transfer")
            cls.provider_symbols = symbols(provider, 0x520000)

    def machine(self, fault: str = "") -> BoundMachine:
        def owned(architecture: int, mode: int) -> ArmMachine:
            engine = OwnedMachine(create_arm_machine(architecture, mode))
            self.addCleanup(engine.close)
            return engine

        with mock.patch.object(original, "create_arm_machine", side_effect=owned):
            return BoundMachine(
                self.payload,
                self.helper_symbols,
                self.provider,
                self.provider_symbols,
                self.artifact,
                fault,
            )

    def test_bound_records_follow_checked_release_and_precede_data(self) -> None:
        machine = self.machine()
        self.assertEqual(machine.enter(), -8)
        self.assertEqual(machine.fs_calls, ["take", "give"] * 3)
        self.assertEqual(machine.locked_raw, 6)
        self.assertEqual(machine.completed, [0, 1, 2])
        self.assertFalse(machine.handles or machine.directory_live)
        selected = opened = None
        bound = 0
        for frame in machine.frames:
            kind = u32(frame, 4)
            if kind == 9:
                selected = decode_identity(frame[560:])
            elif kind == 10:
                assert selected is not None
                opened = decode_open(frame[560:], selected)
            elif kind == 13:
                assert selected is not None and opened is not None
                record = decode_handle_binding(frame[560:], selected, opened, 0)
                self.assertEqual(record.descriptor, bound + 1)
                bound += 1
        self.assertEqual(bound, 3)
        report = machine.scan()
        self.assertTrue(report["opened_handle_to_raw_slot_proven"])
        self.assertFalse(report["raw_directory_end_proven"])
        self.assertEqual(report["guarantee_level"], "logical-tree")

    def test_ordinary_binding_and_transport_errors_close_each_real_owner_once(self) -> None:
        for fault in ("writable", "wrong-slot", "short-raw", "emit-open", "emit-binding"):
            with self.subTest(fault=fault):
                machine = self.machine(fault)
                result = machine.enter()
                self.assertIsNotNone(result)
                assert result is not None
                self.assertLess(result, 0)
                self.assertEqual(machine.fs_calls, ["take", "give"])
                self.assertEqual(machine.close_calls, [1, 0])
                self.assertFalse(machine.handles or machine.directory_live or machine.draws)
                self.assertEqual(machine.depth(), 0)
                self.assertTrue(any(event == "archive.finish" for event, _ in machine.events))

    def test_uncertain_take_capture_or_release_never_calls_cleanup_or_returns(self) -> None:
        for fault in ("take-error", "owner-loss", "give-error"):
            with self.subTest(fault=fault):
                machine = self.machine(fault)
                self.assertIsNone(machine.enter())
                self.assertIsNotNone(machine.owner_entry)
                self.assertTrue(machine.directory_live and machine.quiet)
                self.assertEqual(
                    machine.fs_calls, ["take", "give"] if fault == "give-error" else ["take"]
                )
                self.assertFalse(machine.close_calls or machine.draws)
                self.assertFalse(
                    any(event.startswith("archive.finish") for event, _ in machine.events)
                )
                self.assertFalse(any(u32(frame, 4) in (10, 13, 1, 2) for frame in machine.frames))


if __name__ == "__main__":
    unittest.main()
