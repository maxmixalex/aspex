"""Explicit history permission borrows the existing retained updater session."""

from __future__ import annotations

import copy
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from aspex_manager import __main__ as entry
from aspex_manager import inspection, maintenance_history, ownership
from aspex_manager.web import Desktop
from finalizer.windows_output import UnconfirmedWorkerExitError
from tests import test_updater_inspection as inspection_fixture
from tests.test_maintenance_history import fixture
from tests.test_manager_deployment_ownership import Owner
from tests.test_native_volume import CAPACITY, PARTITION, ROOT, SECTOR
from tests.test_updater_loader_receipt import encoded, evidence
from tests.test_windows_updater import ENDPOINT, ROWS, FakeStorage, table
from tests.test_windows_updater_worker import CDB, Context
from tests.test_windows_updater_worker import ENDPOINT as WORKER_ENDPOINT
from tools.bundle_manager import maintained_source_files
from tools.model_deploy_journal import canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_updater import Endpoint, WindowsReadOnly, read_command
from tools.windows_updater_return import WindowsReturnWorker
from tools.windows_updater_worker import WindowsReadWorker


def document() -> dict[str, object]:
    result = inspection_fixture.SelectionTests().document()
    result.update(
        inspection_mode=inspection.PRE_UPDATE_HISTORY,
        maintenance_history_authorized=True,
        physical_device_acceptance=False,
        return_command="c031",
    )
    bindings = cast(dict[str, object], result["bindings"])
    bindings.update(
        fixed_updater_loader_sha256="d" * 64,
        maintenance_history_source_sha256=sha(canonical(maintenance_history.source_hashes())),
    )
    return result


def select(path: Path, value: dict[str, object] | None = None) -> inspection.Selection:
    path.write_bytes(canonical(document() if value is None else value))
    return inspection.load_selection(path, sha(path.read_bytes()))


class HistoryEntryTests(unittest.TestCase):
    def test_separate_permission_sources_and_legacy_scope(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "permit.json"
            selected = select(path)
            self.assertEqual(selected.mode, inspection.PRE_UPDATE_HISTORY)
            self.assertIsNone(selected.prior_system_readback)
            self.assertEqual(
                selected.history_source_sha256, sha(canonical(maintenance_history.source_hashes()))
            )
            for key, value in (
                ("maintenance_history_authorized", False),
                ("physical_device_acceptance", True),
                ("return_command", None),
                ("revision", 19148),
                ("firmware_writes_permitted", True),
                ("model_only", True),
                ("inspection_mode", inspection.FULL_INSPECTION),
                ("inspection_mode", inspection.SHORT_RETURN),
            ):
                bad = document()
                bad[key] = value
                with self.subTest(key=key), self.assertRaises(ValueError):
                    select(path, bad)
            for key, value in (
                (inspection.HISTORY_SOURCE_BINDING, None),
                (inspection.HISTORY_SOURCE_BINDING, "0" * 64),
                ("maintenance_history_extra_sha256", "1" * 64),
                ("fixed_updater_loader_sha256", None),
                ("prior_system_review_sha256", "1" * 64),
            ):
                bad = document()
                bindings = cast(dict[str, object], bad["bindings"])
                if value is None:
                    del bindings[key]
                else:
                    bindings[key] = value
                with self.subTest(binding=key), self.assertRaises(ValueError):
                    select(path, bad)
            for legacy in (
                inspection_fixture.SelectionTests().document(),
                {
                    **inspection_fixture.SelectionTests().document(),
                    "maintenance_history_authorized": False,
                },
            ):
                if "maintenance_history_authorized" in legacy:
                    with self.assertRaises(ValueError):
                        select(path, legacy)
                else:
                    self.assertEqual(select(path, legacy).mode, inspection.FULL_INSPECTION)

    def test_cli_requires_fixed_history_kit_and_page_cannot_expand_it(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "permit.json"
            chosen = select(path)
            args = [
                "--maintenance-history",
                "--inspection-kit",
                str(path),
                "--inspection-kit-sha256",
                chosen.digest,
                "--inspection-backup",
                str(Path(temporary) / "backup"),
                "--no-browser",
            ]
            with patch("aspex_manager.web.serve", return_value=0) as serving:
                self.assertEqual(entry.main(args), 0)
                self.assertEqual(
                    serving.call_args.kwargs["inspection_kit"],
                    (path, chosen.digest, Path(temporary) / "backup"),
                )
            with patch("aspex_manager.web.serve") as serving, redirect_stderr(io.StringIO()):
                self.assertEqual(entry.main(["--maintenance-history"]), 1)
                chosen = select(path, inspection_fixture.SelectionTests().document())
                args[4] = chosen.digest
                self.assertEqual(entry.main(args), 1)
                serving.assert_not_called()
            chosen = select(path)
            desktop = Desktop(
                None, inspection_kit=(path, chosen.digest, Path(temporary) / "backup")
            )
            with patch.object(inspection, "run") as running:
                for key in (
                    "inspection_mode",
                    "maintenance_history_authorized",
                    "permit",
                    "backup",
                ):
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        desktop.perform({"action": "updater-inspect", key: "caller-choice"})
                running.assert_not_called()
            self.assertLessEqual(
                set(maintenance_history.SOURCE_FILES), set(maintained_source_files())
            )

    def test_actual_same_handle_volume_capture_published_only_after_close_and_seal(self) -> None:
        self.exercise("")

    def test_faults_never_publish_success_or_retry_return(self) -> None:
        for fault in (
            "empty",
            "read",
            "metadata",
            "owner",
            "source",
            "return",
            "close",
            "seal",
            "publish",
        ):
            with self.subTest(fault=fault):
                self.exercise(fault)

    def exercise(self, fault: str) -> None:
        _row, _summary, source = fixture(17818)
        if fault == "empty":
            source.sectors[PARTITION + ROOT] = bytes(SECTOR)
        closed: list[str] = []
        published: dict[str, bytes] = {}
        events: list[str] = []
        expected_sources = maintenance_history.source_hashes()
        checked = self

        class Storage(FakeStorage, WindowsReturnWorker):
            def __init__(self) -> None:
                FakeStorage.__init__(self)
                self.table = table([ROWS[0], (3, 0, 0x0A, CAPACITY), *ROWS[2:]])
                self._closed = False
                self.returns = 0
                self.opens = 0
                self.handles: set[int] = set()
                self.data_reads = 0

            def open(self, endpoint: Endpoint) -> int:
                self.opens += 1
                return super().open(endpoint)

            def read(self, handle: int, cdb: bytes, length: int) -> bytes:
                self.handles.add(handle)
                if cdb[1] == 0x13:
                    read_command(cdb, length)
                    checked.assertEqual((handle, cdb[2]), (17, 3))
                    checked.assertFalse(self.closed)
                    self.reads.append((cdb, length))
                    self.data_reads += 1
                    start, count = struct.unpack(">QI", cdb[3:15])
                    checked.assertLessEqual(count, 4)
                    data = source.read(start, count)
                    return data[:-1] if fault == "read" else data
                if fault == "metadata" and self.data_reads and cdb[1] == 5:
                    self.table = table([ROWS[0], (3, 0, 0x0A, CAPACITY + SECTOR), *ROWS[2:]])
                return super().read(handle, cdb, length)

            def abort(self) -> None:
                self.closed = True
                self._closed = True

            def return_to_stock(self, handle: int) -> None:
                checked.assertEqual(handle, 17)
                checked.assertFalse(self.closed)
                checked.assertEqual(self.returns, 0)
                self.returns += 1
                if fault in ("return", "close"):
                    raise OSError("Return or close unknown")
                self.close(handle)
                self._closed = True
                events.append("closed")

        native = Storage()

        class Held(Owner):
            def check(self) -> None:
                if fault == "owner" and native.data_reads:
                    raise OSError("retained backup identity changed")

            def publish(self, name: str, data: bytes) -> None:
                if name == "maintenance-history.json":
                    checked.assertTrue(native.closed)
                    checked.assertTrue(trace.sealed)
                    events.append("history")
                    if fault == "publish":
                        raise OSError("history publication failed")
                if name == "result.json":
                    checked.assertIn("history", events)
                    events.append("result")
                published[name] = data

        def hashes() -> dict[str, str]:
            value = copy.copy(expected_sources)
            if fault == "source" and native.data_reads:
                value[next(iter(value))] = "0" * 64
            return value

        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            chosen = select(base / "permit.json")
            _, receipt, loader_events = evidence()
            raw, log = encoded(receipt, loader_events)
            (base / "trace").mkdir()
            trace = EventJournal(base / "trace")
            original_seal = trace.seal

            def seal() -> dict[str, object]:
                checked.assertTrue(native.closed)
                if fault == "seal":
                    raise OSError("trace sealing failed")
                result = original_seal()
                events.append("sealed")
                return result

            with (
                patch.object(inspection, "require_windows"),
                patch.object(inspection, "open_backup", return_value=Held("backup", closed)),
                patch.object(inspection, "verify_backup", return_value=b"original"),
                patch.object(
                    inspection,
                    "WindowsDirectory",
                    side_effect=lambda path, create: Held(str(path), closed),
                ),
                patch.object(inspection, "EventJournal", return_value=trace),
                patch.object(trace, "seal", side_effect=seal),
                patch.object(inspection, "WindowsReturnWorker", return_value=native),
                patch.object(inspection, "capture") as system_capture,
                patch.object(maintenance_history, "source_hashes", side_effect=hashes),
            ):
                args = (
                    chosen.path,
                    chosen.digest,
                    base / "backup",
                    base / "output",
                    base / "trace",
                )
                if fault:
                    with self.assertRaises((OSError, ValueError)):
                        inspection.run(*args, loader_receipt=raw, loader_log=log)
                    self.assertNotIn("result.json", published)
                    self.assertNotIn("maintenance-history.json", published)
                    self.assertEqual(
                        native.returns, int(fault in ("return", "close", "seal", "publish"))
                    )
                else:
                    result = inspection.run(*args, loader_receipt=raw, loader_log=log)
                    self.assertEqual(events, ["closed", "sealed", "history", "result"])
                    self.assertEqual(native.returns, 1)
                    self.assertEqual(native.opens, 1)
                    self.assertEqual(native.handles, {17})
                    self.assertGreater(native.data_reads, 0)
                    artifact = published["maintenance-history.json"]
                    history = json.loads(artifact)
                    self.assertEqual(len(history["files"]), 3)
                    self.assertEqual(
                        history["source"]["storage_identity_sha256"], sha(native.same_handle)
                    )
                    self.assertEqual(history["source"]["port_sha256"], ENDPOINT.port_sha256)
                    summary = cast(dict[str, object], result["maintenance_history"])
                    self.assertEqual(summary["sha256"], sha(artifact))
                    self.assertTrue(summary["session_closed"])
                    self.assertEqual(summary["source_sha256"], chosen.history_source_sha256)
                    for key in (
                        "system_images_read_this_run",
                        "write_permission",
                        "physical_device_acceptance",
                        "update_authorized",
                        "arm_performed",
                        "updater_exit_verified",
                        "updater_initialization_media_writes_excluded",
                    ):
                        self.assertFalse(result[key], key)
                    self.assertEqual(published["result.json"], canonical(result))
                system_capture.assert_not_called()
                self.assertTrue(all(cdb[1] in (5, 0x12, 0x13) for cdb, _ in native.reads))
                self.assertEqual(closed, [str(base / "trace"), str(base / "output"), "backup"])

    def test_unknown_worker_exit_keeps_all_owners_and_never_reissues(self) -> None:
        closed: list[str] = []
        context = Context()

        class Held(Owner):
            def check(self) -> None:
                pass

            def publish(self, name: str, data: bytes) -> None:
                if name in ("maintenance-history.json", "result.json"):
                    raise AssertionError("Unconfirmed worker cannot publish history")

        retained: list[ownership.RetainedDeployment] = []
        chosen = inspection.Selection(
            Path("permit"),
            "a" * 64,
            17818,
            WORKER_ENDPOINT.port_sha256,
            "b" * 64,
            "c" * 64,
            return_command="c031",
            mode=inspection.PRE_UPDATE_HISTORY,
        )
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("tools.windows_updater_worker._Job", return_value=context.job),
            patch("tools.windows_updater_worker.multiprocessing.get_context", return_value=context),
        ):
            worker = WindowsReadWorker(WORKER_ENDPOINT, EventJournal(Path(temporary)))
            context.process.stubborn = True

            def capture(session: WindowsReadOnly, _revision: int) -> bytes:
                context.parent.timeout = b"R"
                session._read(CDB, 8192)
                raise AssertionError("Timeout must fail")

            with (
                patch.object(inspection, "load_selection", return_value=chosen),
                patch.object(inspection, "require_windows"),
                patch.object(inspection, "open_backup", return_value=Held("backup", closed)),
                patch.object(inspection, "verify_backup", return_value=b"original"),
                patch.object(
                    inspection,
                    "WindowsDirectory",
                    side_effect=lambda path, create: Held(str(path), closed),
                ),
                patch.object(inspection, "EventJournal", return_value=Mock()),
                patch.object(inspection, "WindowsReturnWorker", return_value=worker),
                patch.object(maintenance_history, "capture", side_effect=capture),
                patch.object(ownership, "_RETAINED_DEPLOYMENTS", retained),
            ):
                with self.assertRaises(UnconfirmedWorkerExitError) as caught:
                    inspection.run(
                        Path("permit"), "a" * 64, Path("backup"), Path("output"), Path("trace")
                    )
                self.assertEqual(closed, [])
                self.assertEqual(len(retained), 1)
                commands = list(context.parent.sent)
                self.assertFalse(ownership.confirm_retained_exit(caught.exception))
                context.process.alive, context.process.exitcode = False, -9
                self.assertTrue(ownership.confirm_retained_exit(caught.exception))
                self.assertEqual(closed, ["trace", "output", "backup"])
                self.assertEqual(context.parent.sent, commands)


if __name__ == "__main__":
    unittest.main()
