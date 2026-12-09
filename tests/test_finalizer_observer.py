"""Synthetic observer/receipt contracts. These do not execute an original OS."""

from __future__ import annotations

import gzip
import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

from emulator import ui
from finalizer import observe
from finalizer.observation import (
    ARENA_BYTES,
    CANARY,
    DIRECTORY_END,
    OWN_POINTS,
    STATE_FIELDS,
    Bindings,
    FenceObserver,
)
from finalizer.profile import ENTRY, EXTERNAL_CALLS, FILE_IDENTITY_POINTS, RAW_DIRECTORY_POINTS
from finalizer.raw_directory import RawSlot

ARENA = 0x3000000
OLD_SP = 0x1142C
RETURN = ENTRY + 0x800


class FixtureBindings:
    def __init__(self) -> None:
        self.open_mode = "r"
        self.points = {
            name: {"address": ENTRY + index * 16} for index, name in enumerate(OWN_POINTS)
        }
        self.points.update(
            {name: {"address": address & ~1} for name, address in EXTERNAL_CALLS.items()}
        )
        self.points["forbidden_original_resume"] = {"address": 0x13B168}
        self.addon_end = ENTRY + 2400
        self.data = {"candidate_sha256": "fixture"}
        self.receipt = {"image_layout": "preserved-original-gap"}

    def code(self, address: int) -> bytes:
        return struct.pack("<II", address, address)

    def raw_directory_points(self) -> dict[str, dict[str, Any]]:
        return {
            name: {"address": address, "bytes_hex": self.code(address).hex()}
            for name, (address, _) in RAW_DIRECTORY_POINTS.items()
        }

    def file_identity_points(self) -> dict[str, dict[str, Any]]:
        return {
            name: {"address": address, "bytes_hex": self.code(address).hex()}
            for name, (address, _) in FILE_IDENTITY_POINTS.items()
        }


class FixtureRSP:
    def __init__(self, bindings: FixtureBindings) -> None:
        self.bindings = bindings
        self.g = {f"r{i}": 0 for i in range(16)} | {"cpsr": 0x13}
        self.memory: dict[int, int] = {}
        self.seq = 0
        self.breakpoints: set[int] = set()
        self.commands: list[str] = []
        self.error: str | None = None
        self.released = False
        self.same_pc_steps = 0
        self.put(0x1BB90, 0xA3C4)
        self.put(0x1939C, 200)

    def put(self, address: int, *values: int) -> None:
        self.put_bytes(address, struct.pack("<" + "I" * len(values), *values))

    def put_bytes(self, address: int, data: bytes) -> None:
        self.memory.update((address + i, byte) for i, byte in enumerate(data))

    def regs(self) -> dict[str, int]:
        self.seq += 34
        return dict(self.g)

    def reg(self, index: int) -> int:
        self.seq += 2
        return self.g[f"r{index}"]

    def system_registers(self) -> dict[str, str]:
        raise AssertionError("This fixture supplies no original CP15 evidence")

    def word(self, address: int) -> int:
        return int.from_bytes(self.read(address, 4), "little")

    def read(self, address: int, size: int) -> bytes:
        self.seq += 2
        if self.released and ARENA <= address < ARENA + ARENA_BYTES:
            raise AssertionError("Observer read a released arena")
        if size == 8 and address == self.g["r15"]:
            if self.error:
                raise RuntimeError(("memory read", hex(address), size, self.error))
            return self.bindings.code(address)
        return bytes(self.memory.get(address + i, 0) for i in range(size))

    def bp(self, address: int, enabled: bool = True) -> None:
        self.seq += 2
        self.breakpoints.add(address) if enabled else self.breakpoints.discard(address)

    def command(self, body: str) -> str:
        if body != "s":
            raise AssertionError("Synthetic observer tried a non-step command: " + body)
        self.commands.append(body)
        self.seq += 2
        if self.same_pc_steps:
            self.same_pc_steps -= 1
        elif self.g["r15"] == 0x3B0C14 and self.g["cpsr"] & (1 << 30):
            self.g["r15"] = 0x3B0CFE
        else:
            self.g["r15"] += 4
        return "T05"


class ObserverContract(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.out = Path(self.temporary.name)
        self.bindings = FixtureBindings()
        self.r = FixtureRSP(self.bindings)
        self.observer = FenceObserver(self.r, cast(Bindings, self.bindings), self.out)
        self.addCleanup(self.observer.close)

    def stop(self, name: str, **values: int) -> None:
        points = (
            self.bindings.points
            | self.bindings.raw_directory_points()
            | self.bindings.file_identity_points()
        )
        self.r.g = (
            {f"r{i}": 0 for i in range(16)}
            | {
                "cpsr": 0x13,
                "r14": RETURN | 1,
                "r13": ARENA + ARENA_BYTES - 128,
                "r15": points[name]["address"],
            }
            | values
        )
        self.observer.process(self.r.g["r15"])

    def call(self, name: str, result: int = 0, **values: int) -> None:
        self.stop(name, **values)
        self.r.g["r15"] = RETURN
        self.r.g["r0"] = result
        self.observer.process(RETURN)

    def allocate(self) -> None:
        self.stop("ax_fence_entry", r13=OLD_SP, r14=0x13B15F)
        self.r.put(OLD_SP - 32, ARENA)
        self.call(
            "allocate_status", r0=OLD_SP - 32, r1=ARENA_BYTES, r2=1, r3=2, r13=(OLD_SP & ~7) - 64
        )
        self.call("allocation_guard", r0=ARENA, r1=ARENA_BYTES, r13=(OLD_SP & ~7) - 64)
        self.stop("ax_fence_run", r3=ARENA)

    def inventory(self, close_status: int = 0) -> None:
        self.call("find_first", result=9, r0=ARENA + 140)
        words = [9, 0, 0xFFFFFFFA, 0, 9, 1, 1, 0]
        self.r.put(ARENA + 108, *words)
        # Preserve bytes that must not be normalized as Unicode or a C string.
        raw = (
            struct.pack("<4I", 0x20, 7, 0x12345678, 3)
            + bytes.fromhex("fffeeeee00d800000000000000000000")
            + struct.pack("<2I", 0x99, 0xAABB)
        )
        self.r.put_bytes(ARENA + 140, raw)
        self.stop("ax_fence_probe_record", r0=ARENA + 108, r1=ARENA + 140)
        self.call("find_next", result=DIRECTORY_END, r0=9, r1=ARENA + 140)
        self.call("close", result=close_status & 0xFFFFFFFF, r0=9)
        words = [
            9,
            DIRECTORY_END,
            close_status & 0xFFFFFFFF,
            close_status & 0xFFFFFFFF,
            9,
            1,
            int(bool(close_status)),
            1,
        ]
        self.r.put(ARENA + 108, *words)
        self.stop("ax_fence_probe_record", r0=ARENA + 108, r1=0)
        self.assertEqual(self.observer.directory_hash.hexdigest(), hashlib.sha256(raw).hexdigest())

    def release(self) -> None:
        state = dict.fromkeys(STATE_FIELDS, 0) | {
            "magic": 0x314E4641,
            "phase": 1,
            "flags": 15,
            "keyboard_flags": 7,
            "last_key": 5,
            "key_count": 1,
            "incoming_sp": OLD_SP,
            "incoming_lr": 0x13B15F,
        }
        self.r.put(ARENA + 48, *[state[name] for name in STATE_FIELDS])
        self.r.put(ARENA + 4096, CANARY)
        released_pc = self.bindings.points["ax_fence_released"]["address"]
        self.stop("release_raw", r0=ARENA, r13=OLD_SP & ~7, r14=released_pc)
        self.r.released = True
        self.stop("ax_fence_released", r13=OLD_SP & ~7, r0=0xAABBCCDD)
        self.stop("ax_fence_park", r13=OLD_SP & ~7)

    def test_exact_lifecycle_raw_metadata_and_no_arena_reads_after_release(self) -> None:
        self.allocate()
        self.call("display_setup")
        self.call("pixel")
        self.inventory()
        self.call("key_wait", result=5)
        self.release()
        # One old metadata scan must not be reported as the F5 two-pass capture.
        self.assertFalse(self.observer.assessment()["diagnostic_pass"])
        self.assertTrue(self.observer.assessment()["checks"]["arena_released_on_entry_stack"])
        self.assertFalse(self.observer.assessment()["raw_slot_open_binding_proven"])
        self.observer.close()
        data = gzip.decompress((self.out / "fence-events.jsonl.gz").read_bytes())
        summary = self.observer.journal.summary()
        self.assertEqual(hashlib.sha256(data).hexdigest(), summary["uncompressed_sha256"])
        self.assertEqual(len(data.splitlines()), summary["records"])
        self.assertEqual(set(self.r.commands), {"s"})

    def test_observed_park_is_retired_and_original_interrupts_can_progress(self) -> None:
        self.allocate()
        self.inventory()
        self.release()
        self.assertNotIn(self.bindings.points["ax_fence_park"]["address"], self.observer.active)
        before = len(self.r.commands)
        self.stop("scanner_start", r14=0x2D181, r13=0xFFFF0018)
        self.assertEqual(len(self.r.commands), before + 1)
        self.assertIn(
            self.bindings.points["forbidden_original_resume"]["address"], self.observer.active
        )

    def test_failed_close_cannot_release_and_keeps_uncertain_owner(self) -> None:
        self.allocate()
        self.inventory(-77)
        self.r.put(ARENA + 4096, CANARY)
        with self.assertRaisesRegex(ValueError, "uncertain owner"):
            self.stop("release_raw", r0=ARENA, r13=OLD_SP & ~7)
        self.assertFalse(self.observer.released)
        self.assertEqual(self.observer.terminal["owns_handle"], 1)  # type: ignore[index]

    def test_release_on_arena_stack_is_rejected(self) -> None:
        self.allocate()
        with self.assertRaisesRegex(ValueError, "retained entry stack"):
            self.stop("release_raw", r0=ARENA)

    def test_return_needs_same_thread_and_stack(self) -> None:
        self.allocate()
        self.stop("find_first", r0=ARENA + 140)
        self.r.g.update(r15=RETURN, r0=9, r13=self.r.g["r13"] - 8)
        self.observer.process(RETURN)
        self.assertEqual(len(self.observer.pending), 1)
        self.assertEqual(self.observer.returns["find_first"], 0)

    def test_same_pc_steps_do_not_replay_call_ownership(self) -> None:
        self.allocate()
        self.r.same_pc_steps = 2
        before = len(self.r.commands)
        self.stop("find_first", r0=ARENA + 140)
        self.assertEqual(len(self.r.commands) - before, 3)
        self.assertEqual(self.observer.calls["find_first"], 1)
        self.assertEqual(len(self.observer.pending), 1)
        self.assertIn(EXTERNAL_CALLS["find_first"] & ~1, self.r.breakpoints)

    def test_same_pc_retries_are_bounded_with_owner_retained(self) -> None:
        self.allocate()
        self.r.same_pc_steps = 8
        before = len(self.r.commands)
        with self.assertRaisesRegex(ValueError, "eight attempts"):
            self.stop("find_first", r0=ARENA + 140)
        self.assertEqual(len(self.r.commands) - before, 8)
        self.assertEqual(len(self.observer.pending), 1)

    def test_same_pc_changed_register_is_not_retried(self) -> None:
        self.allocate()

        def changed_register(command: str) -> str:
            self.assertEqual(command, "s")
            self.r.g["r13"] -= 4
            return "T05"

        with (
            mock.patch.object(self.r, "command", side_effect=changed_register) as step,
            self.assertRaisesRegex(ValueError, "ownership is uncertain"),
        ):
            self.stop("find_first", r0=ARENA + 140)
        step.assert_called_once_with("s")
        self.assertEqual(len(self.observer.pending), 1)

    def test_exact_e14_preserves_minimum_then_single_steps_without_claiming_entry(self) -> None:
        self.r.error = "E14"
        self.stop("ax_fence_entry", r13=OLD_SP)
        self.assertIsNone(self.observer.entry)
        self.assertEqual(self.r.commands, ["s"])
        self.r.error = None
        self.stop("ax_fence_entry", r13=OLD_SP)
        self.assertIsNotNone(self.observer.entry)

    def test_other_read_error_and_instruction_mismatch_fail_closed(self) -> None:
        self.r.error = "E01"
        with self.assertRaises(RuntimeError):
            self.stop("ax_fence_entry", r13=OLD_SP)
        self.assertFalse(self.r.commands)
        self.r.error = None
        with (
            mock.patch.object(self.r, "read", return_value=bytes(8)),
            self.assertRaisesRegex(ValueError, "binding differs"),
        ):
            self.stop("ax_fence_entry", r13=OLD_SP)

    def test_original_continuation_is_never_stepped(self) -> None:
        with self.assertRaisesRegex(ValueError, "manager continuation"):
            self.stop("forbidden_original_resume")
        self.assertFalse(self.r.commands)

    def test_failed_startup_closes_empty_journal(self) -> None:
        with (
            tempfile.TemporaryDirectory() as other,
            mock.patch.object(self.r, "bp", side_effect=RuntimeError("fixture breakpoint error")),
        ):
            with self.assertRaisesRegex(RuntimeError, "fixture breakpoint"):
                FenceObserver(self.r, cast(Bindings, self.bindings), Path(other))
            self.assertEqual(
                gzip.decompress((Path(other) / "fence-events.jsonl.gz").read_bytes()), b""
            )

    def test_raw_slots_belong_to_nested_original_find_and_actual_zero_return(self) -> None:
        self.observer.close()
        target = self.out / "raw"
        target.mkdir()
        self.observer = FenceObserver(
            self.r, cast(Bindings, self.bindings), target, raw_directory=True
        )
        self.addCleanup(self.observer.close)
        self.allocate()
        parent_sp = ARENA + ARENA_BYTES - 128
        raw = b"FILE    BIN\x20" + bytes(14) + struct.pack("<HI", 9, 27)
        self.stop("find_first", r0=ARENA + 140)
        nested_sp = parent_sp - 140
        self.r.put_bytes(nested_sp + 12, raw)
        self.stop("raw_directory_slot", r0=9, r1=0, r2=nested_sp + 12, r13=nested_sp, r14=0x3B0BE9)
        self.stop("raw_directory_slot_return", r0=51, r1=0, r13=nested_sp)
        self.r.g.update(r15=RETURN, r0=9, r13=parent_sp)
        self.observer.process(RETURN)
        self.r.put(ARENA + 108, 9, 0, 0xFFFFFFFA, 0, 9, 1, 1, 0)
        self.r.put_bytes(
            ARENA + 140,
            struct.pack("<4I", 0x20, 27, 0, 1)
            + b"FILE.BIN".ljust(16, b"\0")
            + struct.pack("<II", 51, 0),
        )
        self.stop("ax_fence_probe_record", r0=ARENA + 108, r1=ARENA + 140)
        self.stop("find_next", r0=9, r1=ARENA + 140)
        nested_sp = parent_sp - 64
        self.r.put_bytes(nested_sp + 12, bytes(32))
        self.stop("raw_directory_slot", r0=9, r1=1, r2=nested_sp + 12, r13=nested_sp, r14=0x3B0BE9)
        self.stop("raw_directory_slot_return", r0=51, r1=32, r13=nested_sp)
        self.stop("raw_directory_zero_branch", r1=0, r7=9, r13=nested_sp, cpsr=0x40000013)
        self.r.g.update(r15=RETURN, r0=DIRECTORY_END, r13=parent_sp)
        self.observer.process(RETURN)
        report = self.observer.assessment()
        self.assertTrue(report["raw_directory_eof_proven"])
        self.assertEqual(report["raw_directory"]["slots"], 2)
        self.assertFalse(report["raw_slot_open_binding_proven"])
        self.assertEqual(self.observer.calls["raw_directory_slot"], 2)

        self.assertEqual(self.observer.returns["raw_directory_slot"], 2)
        self.assertFalse(self.observer.pending)

        # An unrelated original call may still occur after the owned scan.
        self.stop("raw_directory_slot", r0=1, r1=9, r2=0, r13=OLD_SP, r14=0x3B0BE9)
        self.assertEqual(self.observer.calls["raw_directory_slot"], 2)

    def test_actual_open_constructor_copy_and_close_share_one_raw_owner(self) -> None:
        self.observer.close()
        target = self.out / "file"
        target.mkdir()
        self.observer = FenceObserver(
            self.r, cast(Bindings, self.bindings), target, raw_directory=True, file_identity=True
        )
        self.addCleanup(self.observer.close)
        self.allocate()
        self.stop("ax_fence_pass_record", r0=1)
        raw = b"FILE    BIN\x20" + bytes(14) + struct.pack("<HI", 42, 27)
        assert self.observer.raw_directory is not None
        slot = RawSlot(2, 0, raw, (51, 0), 100, 120)
        self.observer.raw_directory.add(slot)
        assert self.observer.names is not None
        self.observer.names.add(slot)
        self.r.put(ARENA + 108, 2, 0, 0xFFFFFFFA, 0, 2, 1, 1, 0)
        self.r.put_bytes(
            ARENA + 140,
            struct.pack("<4I", 0x20, 27, 0, 1)
            + b"FILE.BIN".ljust(16, b"\0")
            + struct.pack("<II", 51, 0),
        )
        self.stop("ax_fence_probe_record", r0=ARENA + 108, r1=ARENA + 140)
        stack = ARENA + ARENA_BYTES - 128
        self.r.put_bytes(stack + 32, "FILE.BIN\0".encode("utf-16le").ljust(26, b"\xa5"))
        self.r.put_bytes(ENTRY + 0x400, b"r\0")
        self.r.put(0x1F87C, 0x20000)
        self.r.put(0x24068, 4)
        handle_address = 0x20000 + 3 * 44
        before = bytearray(44)
        before[0] = 1
        struct.pack_into("<II", before, 16, 51, 0)
        self.r.put_bytes(handle_address, bytes(before))
        self.stop("open_readonly", r0=stack + 32, r1=ENTRY + 0x400)
        self.stop("file_constructor", r0=3, r1=42, r13=stack - 84, r14=0x3B0B67)
        self.stop("file_constructor_copy", r1=42, r2=handle_address, r13=stack - 96)
        after = bytearray(44)
        after[0] = after[2] = 1
        struct.pack_into("<I", after, 40, 27)
        struct.pack_into("<I", after, 4, 42)
        struct.pack_into("<I", after, 12, 42)
        struct.pack_into("<II", after, 28, 51, 0)
        self.r.put_bytes(handle_address, bytes(after))
        self.stop("file_constructor_return", r0=0, r13=stack - 84)
        self.r.g.update(r15=RETURN, r0=3, r13=stack)
        self.observer.process(RETURN)
        self.r.put(ARENA + 180, 3, 0xFFFFFFFA, 3, 3, 1, 1, 0, 1)
        self.stop("ax_fence_file_record", r0=ARENA + 180, r1=ARENA + 140)
        self.call("read_original", result=27, r0=3, r1=ARENA + 244, r2=27)
        self.r.put_bytes(ARENA + 244, b"x" * 27)
        self.r.put(ARENA + 212, 1, 1, 27, 0, 27, 27, 0, 0)
        self.stop("ax_fence_content_record", r0=ARENA + 212, r1=ARENA + 244)
        self.call("read_original", result=0, r0=3, r1=ARENA + 244, r2=1)
        self.r.put(ARENA + 212, 1, 1, 27, 27, 1, 0, 0, 1)
        self.stop("ax_fence_content_record", r0=ARENA + 212, r1=ARENA + 244)
        self.call("close", r0=3)
        self.r.put(ARENA + 180, 3, 0, 0, 3, 1, 1, 1, 0)
        self.stop("ax_fence_file_record", r0=ARENA + 180, r1=ARENA + 140)
        self.assertTrue(self.observer.assessment()["raw_slot_open_binding_proven"])
        self.assertFalse(self.observer.pending)


class InstalledSeedContract(unittest.TestCase):
    def test_exact_stopped_nand_and_all_three_replica_records_are_required(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            seed = root / "seed.bin"
            seed.write_bytes(b"abc")
            candidate = cast(
                Bindings, SimpleNamespace(candidate=seed, data={"candidate_sha256": "candidate"})
            )
            report: dict[str, Any] = {
                "schema": "aspex.runtime.model-install.v1",
                "status": "installed-and-readback-verified",
                "exit_code": 0,
                "seed_unchanged": True,
                "candidate_sha256": "candidate",
                "data_volume_formatted": False,
                "input_seed_overwritten": False,
                "nand": {"after_sha256": hashlib.sha256(b"abc").hexdigest()},
                "usb_session": {
                    "firmware_transfers": [
                        {
                            "tag": tag,
                            "matches_input": True,
                            "original_bytes_sha256": "candidate",
                            "read_only": False,
                            "sector_size": 2048,
                            "writes": 1,
                            "reads": 1,
                        }
                        for tag in ("0x50", "0x60", "0x70")
                    ]
                },
            }
            receipt = root / "run.json"
            receipt.write_text(json.dumps(report))
            with mock.patch.object(observe, "NAND_BYTES", 3):
                self.assertEqual(observe.installed_seed(seed, receipt, candidate)["raw_bytes"], 3)
                seed.write_bytes(b"abd")
                with self.assertRaisesRegex(ValueError, "stopped installed NAND"):
                    observe.installed_seed(seed, receipt, candidate)
                seed.write_bytes(b"abc")
                report["usb_session"]["firmware_transfers"][2]["tag"] = "0x60"
                receipt.write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, "system-drive set"):
                    observe.installed_seed(seed, receipt, candidate)


class StartupFinalizationContract(unittest.TestCase):
    def test_consumed_breakpoint_at_slice_deadline_is_not_replayed(self) -> None:
        clock = [0.0]
        observer = mock.Mock(active={0x100}, done=False)

        class Transport:
            def __init__(self, tcp_port: int, out: Path) -> None:
                del tcp_port, out
                self.pc = 0

            def reg(self, index: int) -> int:
                self.asserted_index = index
                return self.pc

            def run(self, seconds: float) -> dict[str, Any]:
                del seconds
                self.pc = 0x100
                return {"timeout": False, "reason": "T05thread:p01.01;"}

        with (
            mock.patch.object(ui, "BootRSP", Transport),
            mock.patch.object(observe, "FenceObserver", return_value=observer),
            mock.patch("finalizer.observe.time.monotonic", side_effect=lambda: clock[0]),
        ):
            observe.install_observer(cast(Bindings, FixtureBindings()), [])
            transport = ui.BootRSP(0, Path("unused"))

            def consume(address: int) -> None:
                self.assertEqual(address, 0x100)
                transport.pc = 0x102  # type: ignore[attr-defined]
                clock[0] = 2.0

            observer.process.side_effect = consume
            self.assertTrue(transport.run(1.0)["timeout"])
            observer.process.assert_called_once_with(0x100)

    def test_unowned_real_stop_still_escapes_the_natural_observer(self) -> None:
        observer = mock.Mock(active=set(), done=False)
        stop = {"timeout": False, "reason": "T05thread:p01.01;"}
        with (
            mock.patch.object(ui.BootRSP, "__init__", return_value=None),
            mock.patch.object(ui.BootRSP, "reg", return_value=0x200),
            mock.patch.object(ui.BootRSP, "run", return_value=stop),
            mock.patch.object(observe, "FenceObserver", return_value=observer),
        ):
            original = observe.install_observer(cast(Bindings, FixtureBindings()), [])
            try:
                transport = ui.BootRSP(0, Path("unused"))
                self.assertEqual(transport.run(1.0), stop)
                observer.process.assert_not_called()
            finally:
                ui.__dict__["BootRSP"] = original

    def test_input_retries_only_explicit_paused_rejection(self) -> None:
        rsp = mock.Mock()
        rsp.reg.return_value = 0x1234
        rsp.word.return_value = 123
        qmp = mock.Mock()
        qmp.command.side_effect = [RuntimeError("QMP input-send-event: VM not running"), {}]
        observer = mock.Mock()
        observer.active = set()
        result = observe.deliver_input_edge(
            cast(ui.Panel, SimpleNamespace(rsp=rsp, qmp=qmp)), observer, True
        )
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(rsp.send.call_args_list, [mock.call("c"), mock.call("c")])
        self.assertEqual(rsp.wait_running.call_count, 2)
        self.assertEqual(qmp.command.call_count, 2)

    def test_uncertain_input_error_is_never_retried(self) -> None:
        rsp = mock.Mock()
        rsp.reg.return_value = 0x1234
        rsp.word.return_value = 123
        qmp = mock.Mock()
        qmp.command.side_effect = TimeoutError("synthetic uncertain QMP outcome")
        observer = mock.Mock()
        observer.active = set()
        with self.assertRaises(TimeoutError):
            observe.deliver_input_edge(
                cast(ui.Panel, SimpleNamespace(rsp=rsp, qmp=qmp)), observer, True
            )
        self.assertEqual(qmp.command.call_count, 1)

    def test_input_retry_virtual_budget_is_checked_before_request(self) -> None:
        rsp = mock.Mock()
        rsp.reg.return_value = 0x1234
        rsp.word.side_effect = [100, 50101]
        qmp = mock.Mock()
        observer = mock.Mock()
        observer.active = set()
        with self.assertRaisesRegex(ValueError, "clock bounds"):
            observe.deliver_input_edge(
                cast(ui.Panel, SimpleNamespace(rsp=rsp, qmp=qmp)), observer, True
            )
        qmp.command.assert_not_called()

    def test_qmp_paused_without_rsp_reply_does_not_request_second_interrupt(self) -> None:
        rsp = mock.Mock()
        rsp.receive.side_effect = TimeoutError("synthetic absent unsolicited stop")
        rsp.reg.return_value = ENTRY
        qmp = mock.Mock()
        qmp.command.return_value = {"running": False}
        result = observe.boot_handoff(cast(ui.Panel, SimpleNamespace(rsp=rsp, qmp=qmp)))
        self.assertEqual(result, {"initial_running": False, "paused_pc": ENTRY})
        rsp.wait_running.assert_not_called()

    def test_handoff_timeout_cannot_accept_still_running_model(self) -> None:
        rsp = mock.Mock()
        rsp.wait_running.side_effect = TimeoutError("synthetic unresponsive interrupt")
        qmp = mock.Mock()
        qmp.command.return_value = {"running": True}
        with self.assertRaisesRegex(ValueError, "still running"):
            observe.boot_handoff(cast(ui.Panel, SimpleNamespace(rsp=rsp, qmp=qmp)))

    def test_boot_failure_adopts_and_closes_startup_observer(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "input"
            source.write_bytes(b"fixture")
            binding = FixtureBindings()
            binding.path = source  # type: ignore[attr-defined]
            binding.candidate = source  # type: ignore[attr-defined]
            transports: list[Any] = []

            class Transport(FixtureRSP):
                def __init__(self, tcp_port: int, out: Path) -> None:
                    del tcp_port, out
                    super().__init__(binding)
                    self.s = SimpleNamespace(close=mock.Mock())
                    self.closed = False
                    transports.append(self)

                def close(self) -> None:
                    self.closed = True

            class Panel:
                def __init__(self, args: Any) -> None:
                    self.out = args.out
                    self.out.mkdir()
                    self.process = None
                    self.rsp: Any = None
                    self.closed = False
                    self.report: dict[str, Any] = {}

                def boot(self) -> None:
                    self.rsp = ui.BootRSP(0, self.out)
                    raise RuntimeError("Synthetic startup failure before Panel.boot returned")

                def close(self) -> None:
                    self.closed = True
                    self.rsp.close()

            argv = [
                "observe",
                "--candidate-dir",
                str(root),
                "--binary",
                str(source),
                "--seed",
                str(source),
                "--install-receipt",
                str(source),
                "--out",
                str(root / "run"),
                "--execute",
                "--observe-raw-directory",
                "--observe-file-identity",
            ]
            with (
                mock.patch("sys.argv", argv),
                mock.patch.object(observe, "Bindings", return_value=binding),
                mock.patch.object(observe, "check_model", return_value={}),
                mock.patch.object(
                    observe,
                    "installed_seed",
                    return_value={"seed_sha256": hashlib.sha256(b"fixture").hexdigest()},
                ),
                mock.patch.object(ui, "BootRSP", Transport),
                mock.patch.object(ui, "Panel", Panel),
            ):
                self.assertEqual(observe.main(), 1)
            self.assertEqual(len(transports), 1)
            self.assertTrue(transports[0].closed)
            self.assertTrue(transports[0].fence_observer.closed)
            self.assertEqual(
                gzip.decompress((root / "run/fence-events.jsonl.gz").read_bytes()), b""
            )
            report = json.loads((root / "run/report.json").read_text())
            self.assertFalse(report["completed"])
            self.assertFalse(report["assessment"]["diagnostic_pass"])
            self.assertEqual(report["finalization_errors"], [])
            self.assertIn("Synthetic startup failure", report["error"])


if __name__ == "__main__":
    unittest.main()
