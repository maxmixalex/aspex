"""Actual archive-v2 ARM instructions with controlled original ABI boundaries.

These fixtures do not establish the real directory ABI, physical persistence,
handle-to-slot identity, or that complementary fills detect every short read.
They deny original writes/deletes and never run an OS model or USB controller.
"""

from __future__ import annotations

import io
import json
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from collections import Counter
from pathlib import Path
from typing import ClassVar
from unittest import mock

from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_SP,
)

from catalog.tests.check_alias_sync import REGS
from migration.build_helper import ROOT, build_helper
from migration.msc_format import decode_complete, scan_native
from migration.msc_v2_records import RawSlot, decode_identity, decode_open, u32
from migration.tests.check_helper import (
    API,
    CALL,
    CODE,
    CONTEXT,
    KEY,
    LINE,
    OUTPUT,
    RESULT,
    RETURN,
    SINK_BEGIN,
    SINK_EMIT,
    SINK_FINISH,
    SINK_TRANSFER,
    STACK,
    OriginalFiles,
    words,
)
from tests.test_msc_v2 import begin_v2, finish, fixture, identity
from tools.arm_image import read_arm_image

DIRECTORY = 90
RAW_SLOT, FIRST, NEXT = 0x108D34, 0x3B0D58, 0x3B0BA8
OPEN, READ, CLOSE = 0x3B0944, 0x29000, 0x28F58
MISSING, END, IO_ERROR = 0xF030500C, 0xF030501F, -7


def signed(value: int) -> int:
    return value - 0x100000000 if value & 0x80000000 else value


def fixture_items(
    payload: bytes = b"same content at two locations!!",
) -> list[tuple[bytes, bytes | None]]:
    frames = fixture(payload=payload, empty=True)
    contents: dict[int, bytes] = {}
    for packet in frames:
        if u32(packet, 4) == 1:
            ordinal = u32(packet, 8)
            contents[ordinal] = contents.get(ordinal, b"") + packet[560:]
    return [
        (packet[560:], contents.get(u32(packet, 8))) for packet in frames if u32(packet, 4) == 9
    ]


class ProducerMachine(OriginalFiles):
    """One owned enumeration handle; raw API results occupy r1:r0, not a count."""

    def __init__(
        self,
        payload: bytes,
        symbols: dict[str, int],
        items: list[tuple[bytes, bytes | None]] | None = None,
    ) -> None:
        super().__init__(payload, symbols)
        self.entries: list[bytes] = []
        self.raw_slots: dict[int, RawSlot] = {}
        self.counts: Counter[str] = Counter()
        self.fail: dict[str, int] = {}
        self.raw_short: dict[int, int] = {}
        self.raw_tokens: dict[int, tuple[int, int]] = {}
        self.raw_bytes: dict[int, bytes] = {}
        self.raw_calls: list[tuple[int, bytes, int, int]] = []
        self.read_result: dict[int, int] = {}
        self.open_result: dict[str, int] = {}
        self.next_result: dict[int, int] = {}
        self.close_consumes = False
        self.begin_sets_pointer = True
        self.finish_result: int | None = None
        self.directory_live = False
        self.directory_descriptor = DIRECTORY
        self.next_handle = 1
        self.close_calls: list[int] = []
        self.retained = False
        self.quiet = False
        self.header = begin_v2()
        for raw, content in fixture_items() if items is None else items:
            decoded = decode_identity(raw)
            self.entries.append(decoded.entry)
            for slot in decoded.slots:
                if slot.index in self.raw_slots:
                    assert self.raw_slots[slot.index] == slot
                self.raw_slots[slot.index] = slot
            if content is not None:
                self.files[decoded.alias_name.decode("utf-16le")] = content
        wrapper = words(
            0x31474441,
            40,
            2,
            0,
            OUTPUT + 0x8500,
            OUTPUT + 0x8700,
            SINK_BEGIN,
            SINK_EMIT,
            SINK_FINISH,
            SINK_TRANSFER,
        )
        self.api(7, wrapper)
        self.uc.mem_write(API + 56, words(LINE))  # Pixel has the same no-op graphics fixture.
        self.uc.mem_write(OUTPUT + 0x8500, self.header[64:160])
        self.uc.mem_write(OUTPUT + 0x8600, self.header)
        self.keys = [1, 0, 5, 46]  # F2 export, F1 transfer, F6/ON_C return attempts.

    def hit(self, boundary: str) -> bool:
        self.counts[boundary] += 1
        return self.counts[boundary] == self.fail.get(boundary)

    def directory_entry(self, address: int) -> None:
        assert self.directory_live
        self.uc.mem_write(address, self.entries[self.directory_index])

    def return_value(self, low: int, high: int | None = None) -> None:
        self.uc.reg_write(UC_ARM_REG_R0, low & 0xFFFFFFFF)
        if high is not None:
            self.uc.reg_write(UC_ARM_REG_R1, high & 0xFFFFFFFF)
        self.uc.reg_write(UC_ARM_REG_PC, self.uc.reg_read(UC_ARM_REG_LR))

    def hook(self, uc: object, address: int, size: int, user: object) -> None:
        if CODE <= address < CODE + 0x100000 or address == RETURN:
            super().hook(uc, address, size, user)
            return
        a, b, c, _ = [self.uc.reg_read(register) for register in REGS]
        result = 0
        if address == RAW_SLOT:
            assert a == self.directory_descriptor and self.directory_live
            assert b in self.raw_slots
            failed = self.hit("raw")
            call = self.counts["raw"]
            before = bytes(self.uc.mem_read(c, 32))
            assert before in (bytes([0xA5]) * 32, bytes([0x5A]) * 32)
            slot = self.raw_slots[b]
            low, high = self.raw_tokens.get(call, slot.token)
            if failed:
                low, high = IO_ERROR, 0xFFFFFFFF
            else:
                data = self.raw_bytes.get(call, slot.raw)
                data = data[: self.raw_short.get(call, 32)]
                if data:
                    self.uc.mem_write(c, data)
            self.raw_calls.append((b, before, low & 0xFFFFFFFF, high & 0xFFFFFFFF))
            self.events.append(("raw", b))
            self.return_value(low, high)
            return
        if address == FIRST:
            assert not self.directory_live
            assert bytes(self.uc.mem_read(b, 4)) == b"*.*\0"
            if self.hit("first"):
                result = IO_ERROR
            else:
                self.directory_live = True
                self.directory_index = 0
                self.directory_entry(a)
                result = self.directory_descriptor
            self.events.append(("first", result))
        elif address == NEXT:
            assert a == self.directory_descriptor and self.directory_live
            if self.hit("next"):
                result = IO_ERROR
            elif self.counts["next"] in self.next_result:
                result = self.next_result[self.counts["next"]]
            else:
                self.directory_index += 1
                if self.directory_index == len(self.entries):
                    result = END
                else:
                    self.directory_entry(b)
            self.events.append(("next", result))
        elif address == OPEN:
            assert self.directory_live
            assert bytes(self.uc.mem_read(b, 2)) == b"r\0"
            name = self.name(a)
            if self.hit("open"):
                result = IO_ERROR
            elif name in self.open_result:
                result = self.open_result[name]
            elif name not in self.files:
                result = MISSING
            else:
                result = self.next_handle
                self.next_handle += 1
                self.handles[result] = name, 0
            self.events.append(("open", name))
        elif address == READ:
            assert a in self.handles and self.directory_live and 0 < c <= 4096
            name, at = self.handles[a]
            if self.hit("read"):
                result = IO_ERROR
            elif self.counts["read"] in self.read_result:
                result = self.read_result[self.counts["read"]]
            else:
                data = self.files[name][at : at + min(c, self.read_limit)]
                if data:
                    self.uc.mem_write(b, data)
                result = len(data)
                self.handles[a] = name, at + result
            self.events.append(("read", c))
        elif address == CLOSE:
            assert a not in self.close_calls, "An original descriptor was closed twice"
            assert self.directory_live if a == self.directory_descriptor else a in self.handles
            self.close_calls.append(a)
            failed = self.hit("close")
            if not failed or self.close_consumes:
                if a == self.directory_descriptor:
                    self.directory_live = False
                else:
                    del self.handles[a]
            result = IO_ERROR if failed else 0
            self.events.append(("close", a))
        elif address == SINK_BEGIN:
            self.quiet = True
            self.events.append(("archive.begin", 0))
            if self.begin_sets_pointer:
                self.uc.mem_write(b, words(OUTPUT + 0x8600))
            result = self.sink_begin_error
        elif address == SINK_FINISH:
            self.events.append(("archive.finish", signed(b)))
            if not self.global_value("close_uncertain"):
                assert not self.handles and not self.directory_live
            result = (
                self.sink_finish_error or signed(b)
                if self.finish_result is None
                else self.finish_result
            )
            self.events.append(("archive.finish-result", result))
        elif address == SINK_TRANSFER:
            assert not self.handles and not self.directory_live
            assert not self.global_value("close_uncertain")
            self.events.append(("archive.transfer", 0))
        elif address == KEY and not self.keys:
            assert self.global_value("close_uncertain"), "Unexpected unbounded UI loop"
            self.retained = True
            self.uc.emu_stop()
            return
        elif address in (0x28F76, 0x3B0828, 0x3B0728, 0x1658CC):
            raise AssertionError(f"Forbidden mutation/LongName ABI {address:#x}")
        else:
            super().hook(uc, address, size, user)
            return
        self.return_value(result)

    def enter(self) -> int | None:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        for register, value in zip(REGS, (API, CALL, RESULT, 0), strict=True):
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.stopped = False
        before = dict(self.files)
        self.uc.emu_start(self.symbols["axf_app_entry"], 0, count=30000000)
        assert self.files == before
        if self.retained:
            assert not self.stopped and self.quiet
            return None
        assert self.stopped, "The finite instruction budget ended before normal return"
        return signed(self.uc.reg_read(UC_ARM_REG_R0))

    def scan(self, destination: Path | None = None) -> dict[str, object]:
        assert self.frames == self.native_frames
        assert [u32(packet, 36) for packet in self.frames] == list(range(len(self.frames)))
        count = u32(self.frames[-1], 8)
        stream, complete = finish(self.frames, count, self.header)
        assert stream[256:] == b"".join(self.frames)  # No sequence repair by fixture finish().
        return scan_native(io.BytesIO(stream), decode_complete(complete), destination=destination)


class ArchiveProducerARM(unittest.TestCase):
    payload: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = shutil.which("arm-none-eabi-gcc")
        local = ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
        if compiler is None and local.is_file():
            compiler = str(local)
        if compiler is None:
            raise unittest.SkipTest("ARM GCC is required; the ARM contract gate runs this matrix")
        with tempfile.TemporaryDirectory(prefix="aspex-producer-arm-") as temporary:
            output = Path(temporary) / "helper"
            build_helper(output, "archive-v2", compiler)
            elf = output / "aspex-original-archive-v2.elf"
            arm = read_arm_image(elf)
            payload = bytearray(arm["payload"])
            for relocation in arm["relocations"]:
                value = struct.unpack_from("<I", payload, relocation)[0]
                struct.pack_into("<I", payload, relocation, value + CODE)
            cls.payload = bytes(payload)
            listing = subprocess.check_output(
                [compiler.removesuffix("gcc") + "nm", "-n", str(elf)], text=True
            )
            cls.symbols = {
                fields[2]: int(fields[0], 16) + CODE
                for line in listing.splitlines()
                if len(fields := line.split()) == 3
            }

    def machine(self, items: list[tuple[bytes, bytes | None]] | None = None) -> ProducerMachine:
        return ProducerMachine(self.payload, self.symbols, items)

    def assert_failed(self, machine: ProducerMachine) -> None:
        result = machine.enter()
        self.assertIsNotNone(result)
        assert result is not None
        self.assertLess(result, 0)
        self.assertFalse(machine.handles)
        self.assertFalse(machine.directory_live)
        self.assertNotIn(("archive.transfer", 0), machine.events)
        self.assertTrue(
            any(
                value != 0
                for event, value in machine.events
                if event in ("archive.finish", "archive.finish-result")
            )
        )

    def test_every_helper_return_leaves_display_restore_with_resident(self) -> None:
        for scenario in ("cancel-f6", "cancel-on", "export-f6", "export-on", "begin", "finish"):
            with self.subTest(scenario=scenario):
                machine = self.machine()
                if scenario.startswith("cancel"):
                    machine.keys = [5 if scenario.endswith("f6") else 46]
                elif scenario.startswith("export"):
                    machine.keys = [1, 0, 5 if scenario.endswith("f6") else 46]
                elif scenario == "begin":
                    machine.sink_begin_error = IO_ERROR
                else:
                    machine.sink_finish_error = IO_ERROR
                expected = IO_ERROR if scenario in ("begin", "finish") else -8
                self.assertEqual(machine.enter(), expected)
                self.assertEqual(sum(event == "display.borrow" for event, _ in machine.events), 1)
                self.assertFalse(
                    any(event == "display.redraw" for event, _ in machine.events),
                    "Original UI must wait for archive/quiet cleanup and helper unload",
                )
                self.assertFalse(machine.handles or machine.directory_live)
                self.assertEqual(machine.quiet, not scenario.startswith("cancel"))

    def test_colliding_lfn_aliases_owned_cursor_and_r1_survive_independent_host_scan(self) -> None:
        machine = self.machine()
        self.assertEqual(machine.enter(), -8)
        self.assertIn(("archive.transfer", 0), machine.events)
        self.assertFalse(machine.handles or machine.directory_live)
        self.assertNotIn(("open", "ASPEXUSB.DAT"), machine.events)
        self.assertTrue(any(high for _, _, _, high in machine.raw_calls))
        for at in range(0, len(machine.raw_calls), 2):
            a, b = machine.raw_calls[at : at + 2]
            self.assertEqual((a[0], a[2:]), (b[0], b[2:]))
            self.assertEqual(a[1], bytes([0xA5]) * 32)
            self.assertEqual(b[1], bytes([0x5A]) * 32)
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "native"
            report = machine.scan(destination)
            rows = [
                json.loads(line)
                for line in (destination / "manifest.jsonl").read_text().splitlines()
            ]
            self.assertEqual(rows[0]["derived_long_name_utf16_hex"], "eeee")
            self.assertEqual(rows[1]["derived_long_name_utf16_hex"], "eeee")
            self.assertNotEqual(rows[0]["sfn_slot"], rows[1]["sfn_slot"])
            self.assertNotEqual(
                rows[0]["selected_open_path_utf16_hex"], rows[1]["selected_open_path_utf16_hex"]
            )
            self.assertEqual(rows[0]["sha256"], rows[1]["sha256"])
            self.assertFalse(rows[0]["raw_read_count_proven"])
            self.assertEqual(
                (destination / "00000000.dat").read_bytes(),
                (destination / "00000001.dat").read_bytes(),
            )
            self.assertFalse(report["conversion_authorized"])
            self.assertFalse(report["opened_handle_to_raw_slot_proven"])
            self.assertFalse(report["raw_directory_end_proven"])
            self.assertEqual(report["original_file_count"], 4)

    def test_every_raw_file_read_open_and_enumeration_error_closes_without_transfer(self) -> None:
        baseline = self.machine()
        self.assertEqual(baseline.enter(), -8)
        for boundary in ("raw", "read", "open", "first", "next"):
            for at in range(1, baseline.counts[boundary] + 1):
                machine = self.machine()
                machine.fail[boundary] = at
                with self.subTest(boundary=boundary, at=at):
                    self.assert_failed(machine)
                    self.assertEqual(machine.counts[boundary], at)

    def test_failed_close_keeps_helper_and_quiet_scope_without_double_close_or_return(self) -> None:
        baseline = self.machine()
        self.assertEqual(baseline.enter(), -8)
        for at in range(1, baseline.counts["close"] + 1):
            for consumes in (False, True):
                machine = self.machine()
                machine.fail["close"] = at
                machine.close_consumes = consumes
                with self.subTest(at=at, consumes=consumes):
                    self.assertIsNone(machine.enter())
                    self.assertTrue(machine.retained and machine.quiet)
                    self.assertFalse(machine.stopped)
                    self.assertEqual(len(machine.close_calls), len(set(machine.close_calls)))
                    self.assertNotIn(("archive.transfer", 0), machine.events)
                    self.assertIn(("archive.finish", IO_ERROR), machine.events)

    def test_negative_high_word_is_an_error_even_with_nonnegative_low_word(self) -> None:
        for call in (1, 2):
            for low in (0, 123, 0xFFFFFFF9):
                machine = self.machine()
                machine.raw_tokens[call] = low, 0x80000000
                with self.subTest(call=call, low=low):
                    self.assert_failed(machine)
                    self.assertEqual(machine.counts["raw"], call)

    def test_complementary_fills_detect_each_bounded_prefix_short_read(self) -> None:
        for count in range(32):
            for calls in ((1,), (2,), (1, 2)):
                machine = self.machine()
                machine.raw_short = dict.fromkeys(calls, count)
                with self.subTest(count=count, calls=calls):
                    self.assert_failed(machine)
                    self.assertEqual(machine.counts["raw"], 2)

    def test_inconsistent_token_bytes_and_post_capture_changes_fail(self) -> None:
        for kind in (
            "second-token",
            "second-high",
            "second-bytes",
            "post-token",
            "post-high",
            "post-bytes",
        ):
            machine = self.machine()
            slot = machine.raw_slots[3]
            calls = (2,) if kind.startswith("second") else (7, 8)
            for call in calls:
                if kind.endswith("token"):
                    machine.raw_tokens[call] = slot.token_low ^ 1, slot.token_high
                elif kind.endswith("high"):
                    machine.raw_tokens[call] = slot.token_low, slot.token_high ^ 1
                else:
                    machine.raw_bytes[call] = (
                        slot.raw[:12] + bytes([slot.raw[12] ^ 1]) + slot.raw[13:]
                    )
            with self.subTest(kind=kind):
                self.assert_failed(machine)
                self.assertFalse(any(u32(packet, 4) == 11 for packet in machine.frames))

    def test_twenty_lfn_slots_at_start_or_outer_boundary_succeed_twenty_one_refuses(self) -> None:
        for slot in (20, 25):
            long_name = "x" * 255
            items = [
                (identity(0, slot, b"LONG~1.DAT", 3, long_name=long_name), b"abc"),
                (identity(1, 30, b"ASPEXUSB.DAT", 69632), None),
            ]
            machine = self.machine(items)
            machine.files[long_name] = b"abc"
            self.assertEqual(machine.enter(), -8)
            self.assertEqual(machine.scan()["original_file_count"], 2)
            opened = next(packet for packet in machine.frames if u32(packet, 4) == 10)
            captured = next(packet for packet in machine.frames if u32(packet, 4) == 9)
            parsed = decode_identity(captured[560:])
            self.assertEqual(parsed.boundary_kind, 1 if slot == 20 else 2)
            self.assertEqual(decode_open(opened[560:], parsed).selected_kind, 1)
        machine = self.machine(items)
        outer = machine.raw_slots[4]
        raw = bytearray(outer.raw)
        raw[11] = 15
        machine.raw_slots[4] = RawSlot(
            outer.index, outer.role, outer.token_low, outer.token_high, bytes(raw)
        )
        self.assert_failed(machine)
        self.assertEqual(machine.counts["raw"], 44)

    def test_streamed_large_and_zero_files_short_positive_reads_and_exact_eof(self) -> None:
        payload = bytes(range(256)) * 16 + b"x"
        machine = self.machine(fixture_items(payload))
        machine.read_limit = 7
        self.assertEqual(machine.enter(), -8)
        self.assertEqual(machine.scan()["archived_original_files"], 3)
        self.assertTrue(
            any(u32(packet, 4) == 1 and u32(packet, 20) == 0 for packet in machine.frames)
        )
        for result in (0, 31):
            machine = self.machine()
            machine.read_result[1] = result
            with self.subTest(read_result=result):
                self.assert_failed(machine)
        machine = self.machine()
        name = next(iter(machine.files))
        machine.files[name] += b"unexpected trailing byte"
        self.assert_failed(machine)

    def test_nonmissing_long_open_refuses_alias_fallback(self) -> None:
        machine = self.machine()
        machine.open_result["\ueeee"] = 0xF030500D
        self.assert_failed(machine)
        self.assertEqual([value for event, value in machine.events if event == "open"], ["\ueeee"])

    def test_active_exclusion_requires_one_exact_name_and_complete_backing_size(self) -> None:
        for kind in ("missing", "duplicate", "case", "size"):
            items = fixture_items()
            if kind == "missing":
                items = items[:2]
            elif kind == "duplicate":
                items.append((identity(4, 30, b"ASPEXUSB.DAT", 69632), None))
            elif kind == "case":
                items[2] = identity(2, 20, b"aspexusb.dat", 69632), None
            else:
                items[2] = identity(2, 20, b"ASPEXUSB.DAT", 69633), None
            machine = self.machine(items)
            with self.subTest(kind=kind):
                self.assert_failed(machine)
                self.assertFalse(
                    any(
                        event == "open" and str(value).upper() == "ASPEXUSB.DAT"
                        for event, value in machine.events
                    )
                )

    def test_malformed_bounded_lfn_is_archived_with_unresolved_identity(self) -> None:
        items = [
            (identity(0, 3, b"USER~1.DAT", 3, long_name="long name", malformed=True), b"abc"),
            (identity(1, 20, b"ASPEXUSB.DAT", 69632), None),
        ]
        machine = self.machine(items)
        self.assertEqual(machine.enter(), -8)
        report = machine.scan()
        self.assertEqual(report["unresolved_lfn_observations"], 1)
        self.assertFalse(report["conversion_authorized"])
        self.assertEqual(
            [value for event, value in machine.events if event == "open"], ["USER~1.DAT"]
        )

    def test_zero_out_of_range_or_repeated_enumeration_cursor_refuses(self) -> None:
        for value in (0, 0x04000000):
            machine = self.machine()
            entry = bytearray(machine.entries[0])
            struct.pack_into("<I", entry, 12, value)
            machine.entries[0] = bytes(entry)
            with self.subTest(next_cursor=value):
                self.assert_failed(machine)
                self.assertEqual(machine.counts["raw"], 0)
        machine = self.machine()
        machine.entries[1] = machine.entries[0]
        self.assert_failed(machine)
        self.assertEqual(machine.counts["next"], 1)
        self.assertEqual(sum(u32(packet, 4) == 11 for packet in machine.frames), 1)

    def test_sink_failures_never_transfer_and_old_transport_refuses_before_begin(self) -> None:
        baseline = self.machine()
        self.assertEqual(baseline.enter(), -8)
        for sequence in range(len(baseline.frames)):
            machine = self.machine()
            machine.sink_emit_failure = sequence
            with self.subTest(sequence=sequence):
                self.assert_failed(machine)
                self.assertEqual(len(machine.frames), sequence + 1)
        for boundary in ("begin", "finish"):
            machine = self.machine()
            if boundary == "begin":
                machine.sink_begin_error = IO_ERROR
            else:
                machine.sink_finish_error = IO_ERROR
            with self.subTest(boundary=boundary):
                self.assert_failed(machine)
        machine = self.machine()
        machine.uc.mem_write(CONTEXT + 8, words(1))
        self.assertLess(machine.enter() or 0, 0)
        self.assertFalse(machine.events)

    def test_finish_zero_cannot_mask_begin_or_source_error(self) -> None:
        for boundary in ("begin", "raw", "read", "next"):
            machine = self.machine()
            machine.finish_result = 0
            if boundary == "begin":
                machine.sink_begin_error = IO_ERROR
            else:
                machine.fail[boundary] = 1
            with self.subTest(boundary=boundary):
                self.assertEqual(machine.enter(), IO_ERROR)
                self.assertIn(("archive.finish", IO_ERROR), machine.events)
                self.assertIn(("archive.finish-result", 0), machine.events)
                self.assertNotIn(("archive.transfer", 0), machine.events)
                self.assertFalse(machine.handles or machine.directory_live)
                if boundary == "begin":
                    self.assertEqual(machine.counts["first"], 0)
        machine = self.machine()
        machine.finish_result = 0
        machine.fail["close"] = 1
        self.assertIsNone(machine.enter())
        self.assertIn(("archive.finish", IO_ERROR), machine.events)
        self.assertNotIn(("archive.transfer", 0), machine.events)

    def test_begin_requires_a_fresh_pointer_and_bounded_matching_header(self) -> None:
        for offset, value in (
            (0, 0),
            (8, 1),
            (12, 255),
            (16, 559),
            (20, 4097),
            (24, 0),
            (28, 19149),
            (52, 2),
            (56, 0),
            (56, 65),
            (56, 23),
            (64, 0),
        ):
            machine = self.machine()
            changed = bytearray(machine.header)
            struct.pack_into("<I", changed, offset, value)
            struct.pack_into("<I", changed, 252, zlib.crc32(changed[:252]))
            machine.uc.mem_write(OUTPUT + 0x8600, bytes(changed))
            with self.subTest(offset=offset, value=value):
                self.assert_failed(machine)
                self.assertEqual(machine.counts["first"], 0)
        machine = self.machine()
        machine.uc.mem_write(OUTPUT + 0x8600 + 252, words(0))
        self.assert_failed(machine)
        self.assertEqual(machine.counts["first"], 0)
        machine = self.machine()
        machine.begin_sets_pointer = False
        machine.uc.mem_write(machine.symbols["backing"], words(OUTPUT + 0x8600))
        self.assert_failed(machine)
        self.assertEqual(machine.counts["first"], 0)


class ProducerToolchainAvailability(unittest.TestCase):
    def test_host_only_runner_skips_before_building(self) -> None:
        with (
            mock.patch.object(shutil, "which", return_value=None),
            mock.patch.object(Path, "is_file", return_value=False),
            mock.patch("subprocess.run") as build,
        ):
            with self.assertRaises(unittest.SkipTest):
                ArchiveProducerARM.setUpClass()
            build.assert_not_called()


if __name__ == "__main__":
    unittest.main()
