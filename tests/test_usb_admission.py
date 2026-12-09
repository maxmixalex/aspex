"""Synthetic early USB RAM gates, with the real F observer stop boundary."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import struct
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
from tests.test_finalizer_observer import FixtureBindings, FixtureRSP
from tools.model_protocol import RunStop


def sample() -> dict[str, bytes]:
    flags = bytearray(20)
    struct.pack_into("<I", flags, 12, 0x44AC)
    return {
        "usb_flags": bytes(flags),
        "connection_mode": struct.pack("<I", 2),
        "monitor": struct.pack(
            "<11I", 0x4154494D, 0x13B3E0, 13, 100, 0x13AD49, 0, 0, 0, 0x1BD70, 0x1150C, 0x1150C
        ),
        "workers": struct.pack("<2I", 3, 0x2000),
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
                sum(row["kind"] == "early_usb_ram" for row in rows), 0 if missing_entry else 12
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
        source = (Path(__file__).resolve().parents[1] / "storage/src/usb_msc19148.c").read_text()
        table = re.search(r"expected_table\[38\]\s*=\s*\{([^}]+)\}", source)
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
                if self.change and len(self.calls) > 6 and name == "usb_flags":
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
                self.assertEqual(len(events), 12)
            else:
                result = collect(reader, emit)
                self.assertTrue(result["binding_prerequisites_match"])
                self.assertFalse(result["callback_publication_or_detach_verified"])
                self.assertFalse(result["journal_or_filesystem_write_authorized"])
                self.assertEqual(len(events), 13)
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
            self.assertEqual(sum(row["kind"] == "early_usb_ram" for row in records), 12)


if __name__ == "__main__":
    unittest.main()
