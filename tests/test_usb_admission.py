"""Synthetic early USB RAM gates, with the real F observer stop boundary."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

from emulator import ui
from finalizer import observe
from finalizer.observation import Bindings, FenceObserver, ReadOnlyRSP
from finalizer.profile import ENTRY
from finalizer.usb_admission import EXPECTED_TABLE, REGIONS, AdmissionCaptured, assess, collect
from finalizer.usb_environment import REGIONS as ENVIRONMENT_REGIONS
from tests.test_finalizer_observer import FixtureBindings, FixtureRSP
from tools.model_protocol import RunStop


def sample() -> dict[str, bytes]:
    flags = bytearray(20)
    struct.pack_into("<I", flags, 12, 0x44AC)
    environment = {name: bytes(size) for name, (_, size) in ENVIRONMENT_REGIONS.items()}
    queue = (0x51554555, 0x23FCC, 2, 8, 0, 8, 0x18AD0, 0x18B10, 0x18AD0, 0x18AD0, 0, 0, 0, 0)
    task = [0] * 39
    task[0] = 0x54485244
    task[3:6] = (0x18B10, 0x18F0F, 1024)
    task[12] = task[16] = 15
    task[18:20] = (0x26ED1, 0x189FC)
    environment["worker0_object"] = struct.pack("<14I", *queue) + struct.pack("<39I", *task)
    return {
        **environment,
        "usb_flags": bytes(flags),
        "connection_mode": struct.pack("<I", 2),
        "monitor": struct.pack(
            "<11I", 0x4154494D, 0x13B3E0, 13, 100, 0x13AD49, 0, 0, 0, 0x1BD70, 0x1150C, 0x1150C
        ),
        "workers": struct.pack("<2I", 3, 0x189FC),
        "msc_task_readiness": struct.pack("<I", 1),
        "scsi_table": struct.pack("<38I", *EXPECTED_TABLE),
        "msc_state_prefix": bytes(64),
    }


class USBAdmission(unittest.TestCase):
    def test_main_collects_admission_before_boot_return_and_closes_all_owners(self) -> None:
        for match, missing_entry in ((False, False), (True, False), (True, True)):
            with self.subTest(match=match, missing_entry=missing_entry):
                self._main_admission_case(match, missing_entry)

    def _main_admission_case(self, match: bool, missing_entry: bool) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "input"
            source.write_bytes(b"synthetic admission source")
            binding = FixtureBindings()
            binding.path = source  # type: ignore[attr-defined]
            binding.candidate = source  # type: ignore[attr-defined]
            transports: list[Any] = []

            class Transport(FixtureRSP):
                def __init__(self, tcp_port: int, out: Path) -> None:
                    del tcp_port, out
                    super().__init__(binding)
                    self.g["r15"] = ENTRY
                    regions = sample()
                    if not match:
                        regions["scsi_table"] = bytes(152)
                    for name, (address, _) in REGIONS.items():
                        self.put_bytes(address, regions[name])
                    self.closed = False
                    self.s = SimpleNamespace(close=mock.Mock())
                    transports.append(self)

                def close(self) -> None:
                    self.closed = True

            class Panel:
                def __init__(self, args: Any) -> None:
                    self.out = args.out
                    self.out.mkdir()
                    self.rsp: Any = None
                    self.process = None
                    self.closed = False
                    self.report: dict[str, Any] = {}

                def boot(self) -> None:
                    self.rsp = ui.BootRSP(0, self.out)
                    if missing_entry:
                        return
                    self.rsp.run(1)
                    raise AssertionError("Boot continued after admission")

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
                "--usb-admission-only",
            ]
            with (
                mock.patch("sys.argv", argv),
                mock.patch.object(observe, "Bindings", return_value=binding),
                mock.patch.object(observe, "check_model", return_value={}),
                mock.patch.object(
                    observe,
                    "installed_seed",
                    return_value={"seed_sha256": hashlib.sha256(source.read_bytes()).hexdigest()},
                ),
                mock.patch.object(ui, "BootRSP", Transport),
                mock.patch.object(ui, "Panel", Panel),
                mock.patch.object(observe, "physical_f6", side_effect=AssertionError("F6")),
                mock.patch.object(observe, "boot_handoff", side_effect=AssertionError("handoff")),
            ):
                self.assertEqual(observe.main(), int(not (match and not missing_entry)))
                self.assertIs(ui.BootRSP, Transport)
            self.assertEqual(len(transports), 1)
            owner = transports[0]
            self.assertTrue(owner.closed and owner.fence_observer.closed)
            self.assertIsNone(owner.fence_observer.arena)
            owner.s.close.assert_called_once()
            report = json.loads((root / "run/report.json").read_text())
            self.assertEqual(report["completed"], match and not missing_entry)
            self.assertTrue(report["panel_closed"])
            if missing_entry:
                self.assertIn("returned from boot", report["error"])
                self.assertNotIn("usb_admission", report)
            else:
                self.assertTrue(report["stopped_before_first_f_instruction"])
                self.assertTrue(report["observation_complete"])
            self.assertTrue(report["seed_unchanged"] and report["sources_unchanged"])
            self.assertFalse(report["normal_off_performed"] or report["model_started"])
            self.assertFalse(report["assessment"]["diagnostic_pass"])
            self.assertEqual(report["finalization_errors"], [])
            rows = [
                json.loads(row)
                for row in gzip.decompress(
                    (root / "run/fence-events.jsonl.gz").read_bytes()
                ).splitlines()
            ]
            self.assertEqual(
                sum(row["kind"] == "early_usb_ram" for row in rows), 0 if missing_entry else 40
            )

    def test_deadline_or_unowned_sealed_stop_cannot_return_to_panel_cont(self) -> None:
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                self._rejected_boot_stop(timeout)

    def _rejected_boot_stop(self, timeout: bool) -> None:
        binding = FixtureBindings()
        holders: list[Any] = []

        class Transport(FixtureRSP):
            def __init__(self, tcp_port: int, out: Path) -> None:
                del tcp_port, out
                super().__init__(binding)
                self.g["r15"] = 0x200
                self.sealed = True

            def run(self, seconds: float) -> RunStop:
                del seconds
                return {"timeout": timeout, "reason": "synthetic unowned stop"}

        with (
            tempfile.TemporaryDirectory() as temporary,
            mock.patch.object(ui, "BootRSP", Transport),
        ):
            original = observe.install_observer(
                cast(Bindings, binding), holders, usb_admission_only=True
            )
            try:
                transport = ui.BootRSP(0, Path(temporary))
                with mock.patch("finalizer.observe.time.monotonic", side_effect=[0, 0, 0, 2]):
                    with self.assertRaisesRegex((TimeoutError, ValueError), "Early USB admission"):
                        transport.run(1)
                self.assertIsNone(holders[0].fence_observer.usb_admission)
                self.assertIsNone(holders[0].fence_observer.arena)
            finally:
                for owner in holders:
                    owner.fence_observer.close()
                ui.__dict__["BootRSP"] = original
            self.assertEqual(
                gzip.decompress((Path(temporary) / "fence-events.jsonl.gz").read_bytes()), b""
            )

    def test_binding_is_the_exact_existing_table_not_a_prefix(self) -> None:
        root = Path(__file__).resolve().parents[1]
        source = (root / "storage/src/usb_msc19148.c").read_text()
        declaration = re.search(r"static const ax_u32 expected_table\[38\]\s*=[^;]+;", source)
        self.assertIsNotNone(declaration)
        assert declaration is not None
        expanded = subprocess.run(
            ["cc", "-E", "-P", "-x", "c", "-Iservices/include", "-"],
            input='#include "stock_profile.h"\n' + declaration[0],
            cwd=root,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(expanded.returncode, 0, expanded.stderr)
        table = re.search(r"expected_table\[38\]\s*=\s*\{([^}]+)\}", expanded.stdout)
        self.assertIsNotNone(table)
        assert table is not None
        words = tuple(int(word.strip(), 0) for word in table[1].split(",") if word.strip())
        self.assertEqual(words, EXPECTED_TABLE)
        self.assertTrue(assess(sample())["binding_prerequisites_match"])
        for index in range(38):
            regions = sample()
            raw = bytearray(regions["scsi_table"])
            raw[4 * index] ^= 1
            regions["scsi_table"] = bytes(raw)
            self.assertFalse(assess(regions)["binding_prerequisites_match"])

    def test_monitor_worker_mode_and_pending_state_do_not_get_repaired(self) -> None:
        cases = [
            ("usb_flags", 1, 1),
            ("usb_flags", 12, 0),
            ("usb_flags", 16, 2),
            ("monitor", 0, 0),
            ("monitor", 8, 0),
            ("monitor", 12, 99),
            ("monitor", 16, 0),
            ("monitor", 32, 0),
            ("workers", 0, 0),
            ("workers", 4, 0),
            ("msc_task_readiness", 0, 0),
            ("msc_task_readiness", 0, 2),
            ("connection_mode", 0, 1),
        ]
        for name, at, value in cases:
            with self.subTest(name=name, at=at):
                regions = sample()
                raw = bytearray(regions[name])
                if name == "usb_flags" and at in (1, 16):
                    raw[at] = value
                else:
                    struct.pack_into("<I", raw, at, value)
                regions[name] = bytes(raw)
                self.assertFalse(assess(regions)["binding_prerequisites_match"])
        regions = sample()
        flags = bytearray(regions["usb_flags"])
        flags[16] = 1
        regions["usb_flags"], regions["connection_mode"] = bytes(flags), bytes(4)
        self.assertFalse(assess(regions)["binding_prerequisites_match"])

    def test_full_timer_capture_does_not_claim_membership_or_an_owner(self) -> None:
        regions = sample()
        result = assess(regions)
        fields = result["observed"]["monitor_fields"]
        self.assertEqual(REGIONS["monitor"], (0x1150C, 44))
        self.assertEqual(fields["remaining_ticks"], 13)
        self.assertEqual(fields["period_ticks"], 100)
        self.assertEqual(fields["active_list_head_pointer"], 0x1BD70)
        self.assertEqual(fields["created_next"], 0x1150C)
        self.assertEqual(fields["created_previous"], 0x1150C)
        self.assertFalse(result["timer_created_list_membership_verified"])
        self.assertFalse(result["timer_wheel_membership_verified"])
        self.assertFalse(result["timer_callback_retirement_verified"])
        self.assertFalse(any("owner" in name for name in result["checks"]))
        self.assertFalse(any("owner" in name for name in fields))
        for pointer in (0, 0x1C24C):
            with self.subTest(active_list_head_pointer=pointer):
                timer = bytearray(regions["monitor"])
                struct.pack_into("<I", timer, 32, pointer)
                observed = assess({**regions, "monitor": bytes(timer)})
                self.assertEqual(
                    observed["observed"]["monitor_fields"]["active_list_head_pointer"], pointer
                )
                self.assertFalse(observed["timer_wheel_membership_verified"])
                self.assertFalse(observed["timer_callback_retirement_verified"])
        regions["monitor"] = regions["monitor"][:36]
        with self.assertRaisesRegex(ValueError, "Incomplete early USB RAM snapshot"):
            assess(regions)

    def test_readiness_is_observed_without_claiming_initialization_success(self) -> None:
        regions = sample()
        self.assertEqual(REGIONS["msc_task_readiness"], (0x193A8, 4))
        for readiness in (0, 1, 2, 0xFFFFFFFF):
            with self.subTest(readiness=readiness):
                regions["msc_task_readiness"] = struct.pack("<I", readiness)
                result = assess(regions)
                self.assertEqual(result["observed"]["msc_task_readiness_word"], readiness)
                self.assertEqual(result["checks"]["msc_task_readiness_published"], readiness == 1)
                self.assertFalse(result["media_initialization_success_proven"])
                self.assertFalse(result["early_usb_initialization_executed"])
        regions["msc_task_readiness"] = bytes(3)
        with self.assertRaisesRegex(ValueError, "Incomplete early USB RAM snapshot"):
            assess(regions)

    def test_two_read_only_passes_and_instability_preserve_raw_evidence(self) -> None:
        class Reader:
            def __init__(self, change: bool) -> None:
                self.seq = 0
                self.change = change
                self.calls: list[tuple[int, int]] = []

            def read(self, address: int, extent: int) -> bytes:
                self.calls.append((address, extent))
                self.seq += 2
                name = next(name for name, span in REGIONS.items() if span == (address, extent))
                data = sample()[name]
                if self.change and len(self.calls) > len(REGIONS) and name == "usb_flags":
                    return bytes([1]) + data[1:]
                return data

        for change in (False, True):
            reader = Reader(change)
            events: list[tuple[str, dict[str, Any]]] = []

            def emit(
                kind: str, value: dict[str, Any], output: list[tuple[str, dict[str, Any]]] = events
            ) -> None:
                output.append((kind, value))

            if change:
                with self.assertRaisesRegex(ValueError, "changed while CPU was stopped"):
                    collect(reader, emit)
                self.assertEqual(len(events), 40)
            else:
                result = collect(reader, emit)
                self.assertTrue(result["binding_prerequisites_match"])
                self.assertFalse(result["callback_publication_or_detach_verified"])
                self.assertFalse(result["journal_or_filesystem_write_authorized"])
                self.assertEqual(len(events), 41)
            self.assertEqual(reader.calls, list(REGIONS.values()) * 2)

    def test_actual_observer_stops_before_stepping_the_first_f_instruction(self) -> None:
        bindings = FixtureBindings()
        rsp = FixtureRSP(bindings)
        rsp.g["r15"] = ENTRY
        for name, (address, _) in REGIONS.items():
            rsp.put_bytes(address, sample()[name])
        with tempfile.TemporaryDirectory(prefix="aspex-usb-admission-") as temporary:
            observer = FenceObserver(
                cast(ReadOnlyRSP, rsp),
                cast(Bindings, bindings),
                Path(temporary),
                usb_admission_only=True,
            )
            try:
                with mock.patch.object(
                    observer, "step", side_effect=AssertionError("guest stepped")
                ):
                    with self.assertRaises(AdmissionCaptured):
                        observer.process(ENTRY)
                self.assertIsNotNone(observer.usb_admission)
                self.assertIsNone(observer.arena)
                self.assertFalse(observer.done)
                self.assertFalse(observer.pending)
            finally:
                observer.close()
            with gzip.open(Path(temporary) / "fence-events.jsonl.gz", "rt") as stream:
                records = [json.loads(row) for row in stream]
            self.assertEqual(records[-1]["kind"], "early_usb_admission")
            self.assertEqual(sum(row["kind"] == "early_usb_ram" for row in records), 40)

    def test_worker_queue_and_task_corruption_never_decodes_pending_callbacks(self) -> None:
        # Offsets follow original queue construction and the separate TCB
        # constructor, not a name-based task role or current-thread pointer.
        for offset, value in (
            (0, 0),
            (8, 1),
            (12, 16),
            (16, 9),
            (20, 7),
            (24, 0x18AD4),
            (28, 0x18B18),
            (32, 0x18B10),
            (36, 0x18AD4),
            (36, 0x18AD8),
            (56, 0),
            (56 + 12, 0x18B18),
            (56 + 16, 0x18F13),
            (56 + 20, 2048),
            (56 + 48, 20),
            (56 + 64, 20),
            (56 + 72, 0x13B10F),
            (56 + 76, 0x2000),
        ):
            with self.subTest(offset=offset):
                regions = sample()
                raw = bytearray(regions["worker0_object"])
                struct.pack_into("<I", raw, offset, value)
                regions["worker0_object"] = bytes(raw)
                result = assess(regions)
                self.assertFalse(result["binding_prerequisites_match"])
                self.assertFalse(result["environment"]["worker_structure_matches"])
                self.assertFalse(result["environment"]["worker"]["queued_entries_decoded"])
                self.assertEqual(result["environment"]["worker"]["queued_entries"], [])

    def test_queue_wrap_and_registered_callbacks_are_observed_without_retirement(self) -> None:
        regions = sample()
        raw = bytearray(regions["worker0_object"])
        for offset, value in ((16, 2), (20, 6), (32, 0x18B08), (36, 0x18AD8)):
            struct.pack_into("<I", raw, offset, value)
        regions["worker0_object"] = bytes(raw)
        storage = bytearray(64)
        struct.pack_into("<2I", storage, 56, 0x3AB919, 0xB0000)
        struct.pack_into("<2I", storage, 0, 0x3ABA81, 0)
        regions["worker0_storage"] = bytes(storage)
        regions["usb_irq_flags"] = bytes((0, 1))
        regions["usb_irq_slots"] = struct.pack("<4I", 0x24DF3, 0x5898, 0x24EDB, 0x5898)
        slots = [0] * 27
        slots[3:5] = (0x3B375D, 0x3B3729)
        regions["usb_completion_slots"] = struct.pack("<27I", *slots)
        regions["power_driver_pointers"] = struct.pack("<2I", 0xDEADBEEF, 0xFFFFFFFF)
        result = assess(regions)["environment"]
        self.assertEqual(
            result["worker"]["queued_entries"],
            [
                {"slot_address": 0x18B08, "callback": 0x3AB919, "argument": 0xB0000},
                {"slot_address": 0x18AD0, "callback": 0x3ABA81, "argument": 0},
            ],
        )
        self.assertEqual(result["irq11"], {"flags": 0, "callback": 0x24DF3, "argument": 0x5898})
        self.assertEqual(result["irq12"], {"flags": 1, "callback": 0x24EDB, "argument": 0x5898})
        self.assertEqual(result["msc_in3_callback"], 0x3B375D)
        self.assertEqual(result["msc_out4_callback"], 0x3B3729)
        self.assertEqual(result["power_driver_pointer"], 0xDEADBEEF)
        self.assertFalse(result["driver_pointers_followed"])
        self.assertFalse(result["queue_drained_or_callbacks_retired"])
        self.assertFalse(result["controller_call_admitted"])
        self.assertFalse(result["physical_event_dependency_closure_verified"])


if __name__ == "__main__":
    unittest.main()
