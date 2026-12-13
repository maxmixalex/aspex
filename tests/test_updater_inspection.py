"""Bounded discovery and preservation of differing actual system images."""

from __future__ import annotations

import hashlib
import json
import struct
import tempfile
import unittest
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from aspex_manager import inspection, ownership
from aspex_manager.web import Desktop, serve
from finalizer.windows_output import UnconfirmedWorkerExitError, _Pipe
from firmware.compatibility import profile_path
from hardware.reader.image import encode
from tests.test_finalizer_windows_output import WorkerPipe
from tests.test_manager_deployment_ownership import Owner
from tests.test_windows_updater import ENDPOINT, ROWS, FakeStorage, table
from tests.test_windows_updater_worker import CDB, Context, NativeBoundary
from tests.test_windows_updater_worker import ENDPOINT as WORKER_ENDPOINT
from tools.model_deploy_journal import canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_backup import BackupOwner
from tools.windows_updater import SECTOR, Endpoint, WindowsReadOnly
from tools.windows_updater_inspection import capture, declared_extent
from tools.windows_updater_return import WindowsReturnWorker
from tools.windows_updater_worker import WindowsReadWorker, _worker


class DifferentStorage(FakeStorage):
    def __init__(self) -> None:
        super().__init__()
        self.images = {2: self.image, 6: encode(b"different" * 500), 8: encode(b"third" * 2300)}
        self.fail_drive: int | None = None

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        if cdb[1] == 0x13:
            if self.fail_drive == cdb[2] and int.from_bytes(cdb[3:11], "big") > 0:
                raise OSError("interrupted native read")
            self.image = self.images[cdb[2]]
        return super().read(handle, cdb, length)


class CaptureTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.native = DifferentStorage()
        self.session = WindowsReadOnly(ENDPOINT, EventJournal(Path(temporary.name)), self.native)
        self.addCleanup(self.session.close)
        self.saved: dict[str, bytes] = {}

    def publish(self, name: str, data: bytes) -> None:
        self.assertNotIn(name, self.saved)
        self.saved[name] = data

    def capture(self) -> dict[str, object]:
        return capture(self.session, self.native.images[2], 17818, self.publish, lambda: None)

    def test_different_images_are_all_saved_and_individually_checked(self) -> None:
        result = self.capture()
        self.assertTrue(result["complete"])
        self.assertFalse(result["all_match_original"])
        # These real small SB-format fixtures are not firmware profile fixtures.
        self.assertFalse(result["all_sb_profile_checks_valid"])
        for drive, tag in ((2, 0x50), (6, 0x60), (8, 0x70)):
            self.assertEqual(self.saved[f"system-{tag:02x}.sb"], self.native.images[drive])
            self.assertEqual(
                self.saved[f"system-{tag:02x}.bin"][: len(self.native.images[drive])],
                self.native.images[drive],
            )
            reads = [c for c, _ in self.native.reads if c[1:3] == bytes((0x13, drive))]
            self.assertEqual(
                sum(struct.unpack_from(">I", c, 11)[0] for c in reads),
                (len(self.native.images[drive]) + SECTOR - 1) // SECTOR,
            )
        self.assertFalse(result["write_permission"])
        self.assertEqual(self.saved["storage-identity.bin"], self.native.same_handle)
        self.assertTrue(all(c[0] == 0xC0 for c, _ in self.native.reads))

    def test_invalid_extent_saves_header_and_reads_other_copies_without_guessing(self) -> None:
        bad = bytearray(self.native.images[6])
        struct.pack_into("<I", bad, 28, 0xFFFFFFFF)
        bad[:20] = hashlib.sha1(bad[20:96]).digest()
        self.native.images[6] = bytes(bad)
        result = self.capture()
        self.assertFalse(result["complete"])
        self.assertIn("system-60-header.bin", self.saved)
        self.assertNotIn("system-60.sb", self.saved)
        self.assertIn("system-70.sb", self.saved)
        self.assertEqual(len([c for c, _ in self.native.reads if c[1:3] == b"\x13\x06"]), 1)

    def test_failed_profile_or_integrity_preserves_all_images(self) -> None:
        bad = bytearray(self.native.images[6])
        bad[-1] ^= 1
        self.native.images[6] = bytes(bad)
        result = self.capture()
        rows = cast(list[dict[str, object]], result["systems"])
        self.assertTrue(result["complete"])
        self.assertFalse(rows[1]["sb_gate_valid"])
        self.assertTrue(rows[2]["sb_gate_valid"])
        self.assertEqual(self.saved["system-60.sb"], bytes(bad))

    def test_transport_failure_preserves_completed_and_partial_without_retry(self) -> None:
        self.native.fail_drive = 6
        with self.assertRaisesRegex(OSError, "interrupted"):
            self.capture()
        self.assertIn("system-50.sb", self.saved)
        self.assertEqual(len(self.saved["system-60-partial.bin"]), SECTOR)
        self.assertNotIn("system-70-header.bin", self.saved)
        count = len(self.native.reads)
        with self.assertRaises(OSError):
            self.capture()
        self.assertEqual(len(self.native.reads), count)

    def test_bad_header_never_authorizes_unbounded_extent(self) -> None:
        raw = bytearray(self.native.images[2][:SECTOR])
        raw[0] ^= 1
        with self.assertRaises(ValueError):
            declared_extent(bytes(raw), 1 << 30)


class DiscoveryTests(unittest.TestCase):
    def test_child_discovery_occurs_only_after_gate_and_binds_actual_endpoint(self) -> None:
        native = NativeBoundary()
        pipe = WorkerPipe([b"G", b"O", b"I", b"C"])
        with patch("tools.windows_updater_worker.StorageApi", return_value=native):
            _worker(cast(_Pipe, pipe), None, WORKER_ENDPOINT.port_sha256)
        self.assertEqual(json.loads(pipe.responses[0][1:]), asdict(WORKER_ENDPOINT))
        self.assertEqual(native.calls.count("open"), 1)
        self.assertNotIn("read", native.calls)
        with patch("tools.windows_updater_worker.StorageApi") as factory:
            with self.assertRaises(SystemExit):
                _worker(cast(_Pipe, WorkerPipe([b"O"])), None, WORKER_ENDPOINT.port_sha256)
            factory.assert_not_called()

    def test_wrong_port_ambiguous_inventory_and_reader_identity_never_open(self) -> None:
        for devices in (
            (),
            (WORKER_ENDPOINT, WORKER_ENDPOINT),
            (replace(WORKER_ENDPOINT, port_sha256="c" * 64),),
        ):
            native = NativeBoundary()
            with (
                patch.object(native, "endpoints", return_value=devices),
                patch("tools.windows_updater_worker.StorageApi", return_value=native),
            ):
                with self.assertRaises(SystemExit):
                    _worker(cast(_Pipe, WorkerPipe([b"G"])), None, WORKER_ENDPOINT.port_sha256)
            self.assertNotIn("open", native.calls)

    def test_parent_discovers_under_job_before_open_and_requires_exact_returned_port(self) -> None:
        for port in (WORKER_ENDPOINT.port_sha256, "c" * 64):
            context = Context()

            def process(
                *,
                target: object,
                args: tuple[object, ...],
                daemon: bool,
                context: Context = context,
            ) -> object:
                self.assertEqual(args, (context.child, None, WORKER_ENDPOINT.port_sha256))
                return context.process

            send = context.parent.send_bytes

            def send_discovery(
                data: bytes,
                context: Context = context,
                port: str = port,
                send: Callable[[bytes], None] = send,
            ) -> None:
                send(data)
                if data == b"G":
                    context.parent.response = b"0" + canonical(
                        asdict(replace(WORKER_ENDPOINT, port_sha256=port))
                    )

            with (
                tempfile.TemporaryDirectory() as path,
                patch("tools.windows_updater_worker._Job", return_value=context.job),
                patch(
                    "tools.windows_updater_worker.multiprocessing.get_context", return_value=context
                ),
                patch.object(context, "Process", side_effect=process),
                patch.object(context.parent, "send_bytes", side_effect=send_discovery),
            ):
                if port != WORKER_ENDPOINT.port_sha256:
                    with self.assertRaisesRegex(ValueError, "port"):
                        WindowsReadWorker(
                            None,
                            EventJournal(Path(path)),
                            discover_port=WORKER_ENDPOINT.port_sha256,
                        )
                    self.assertNotIn(b"O", context.parent.sent)
                else:
                    worker = WindowsReadWorker(None, EventJournal(Path(path)), discover_port=port)
                    self.assertEqual(worker.endpoints(), (WORKER_ENDPOINT,))
                    worker.open(WORKER_ENDPOINT)
                    worker.close(1)
                self.assertTrue(context.process.closed)


class SelectionTests(unittest.TestCase):
    def document(self) -> dict[str, object]:
        return {
            "schema": "aspex.windows.updater-inspection-permit.v1",
            "operation": "inspect-original-updater",
            "predeployment_authorized": True,
            "model_only": False,
            "firmware_writes_permitted": False,
            "revision": 17818,
            "bindings": {
                "physical_profile_sha256": sha(profile_path(17818).read_bytes()),
                "inspection_source_sha256": inspection.source_identity(),
                "physical_port_sha256": "b" * 64,
                "backup_raw_sha256": "a" * 64,
                "original_sb_sha256": "c" * 64,
            },
        }

    def test_no_unknown_endpoint_or_acceptance_is_fabricated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inspection.json"
            path.write_bytes(canonical(self.document()))
            selected = inspection.load_selection(path, sha(path.read_bytes()))
            self.assertEqual(selected.port_sha256, "b" * 64)
            self.assertFalse(hasattr(selected, "endpoint"))
            with self.assertRaises(ValueError):
                inspection.load_selection(path, "0" * 64)

    def test_model_only_wrong_profile_missing_review_and_write_permission_rejected(self) -> None:
        for key, value in (
            ("model_only", True),
            ("revision", 19148),
            ("predeployment_authorized", False),
            ("firmware_writes_permitted", True),
            ("operation", "install-or-update"),
        ):
            with tempfile.TemporaryDirectory() as directory:
                document = self.document()
                document[key] = value
                path = Path(directory) / "selection.json"
                path.write_bytes(canonical(document))
                with self.assertRaises(ValueError):
                    inspection.load_selection(path, sha(path.read_bytes()))

    def test_reviewed_launcher_supplies_every_user_field_and_stops_duplicate_action(self) -> None:
        desktop = Desktop(None, inspection_kit=(Path("permit.json"), "a" * 64, Path("backup")))
        with tempfile.TemporaryDirectory() as directory:
            desktop.output = Path(directory)
            with (
                patch("aspex_manager.web.inspection.load_selection"),
                patch("aspex_manager.web.inspection.validate_loader", return_value=None),
                patch(
                    "aspex_manager.web.inspection.run", return_value={"write_permission": False}
                ) as run,
            ):
                result = desktop.perform({"action": "updater-inspect"})
                self.assertEqual(result, {"write_permission": False})
                self.assertEqual(
                    run.call_args.args[:3], (Path("permit.json"), "a" * 64, Path("backup"))
                )
                self.assertIn("saved_files", desktop.job)
                with self.assertRaisesRegex(ValueError, "already started"):
                    desktop.perform({"action": "updater-inspect"})
                self.assertEqual(run.call_count, 1)

    def test_inspection_launcher_rejects_other_api_actions_before_device_access(self) -> None:
        desktop = Desktop(None, inspection_kit=(Path("permit.json"), "a" * 64, Path("backup")))
        with (
            patch("aspex_manager.web.connect") as connect,
            patch("aspex_manager.web.run_deployment") as deploy,
        ):
            for action in (
                "probe",
                "backup",
                "install",
                "updater-prepare",
                "updater-deploy",
                "updater-select",
                "updater-new",
                "lifecycle-collect",
            ):
                with (
                    self.subTest(action=action),
                    self.assertRaisesRegex(ValueError, "reviewed read-only inspection"),
                ):
                    desktop.perform({"action": action})
            connect.assert_not_called()
            deploy.assert_not_called()

    def test_retained_raw_and_sb_hashes_are_checked_without_provenance(self) -> None:
        selected = inspection.Selection(
            Path("permit"), "a" * 64, 17818, "b" * 64, sha(b"raw-data"), sha(b"original")
        )
        owner = Mock(spec=BackupOwner)
        owner.files = {"original.sb": 1, "Rev17818.bin": 2}
        owner.api = Mock()
        owner.api.read.return_value = b"original"
        owner.api.identity.return_value.size = 8
        with (
            patch.object(inspection, "RAW_BYTES", 8),
            patch.object(inspection, "BLOCK_BYTES", 4),
            patch.object(inspection, "check", return_value={"exact_original_image": True}),
        ):
            for chunks, accepted in (
                ([b"raw-", b"data"], True),
                ([b"raw-", b"fail"], False),
                ([b"raw-", b"bad"], False),
            ):
                owner.api.read_chunk.side_effect = chunks
                if accepted:
                    self.assertEqual(inspection.verify_backup(owner, selected), b"original")
                else:
                    with self.assertRaises(ValueError):
                        inspection.verify_backup(owner, selected)
            owner.api.read.return_value = b"foreign"
            with self.assertRaises(ValueError):
                inspection.verify_backup(owner, selected)

    def test_backup_and_output_owners_survive_unknown_exit_until_actual_observation(self) -> None:
        for mode in (inspection.FULL_INSPECTION, inspection.SHORT_RETURN):
            with self.subTest(mode=mode):
                self.check_unknown_exit(mode)

    def check_unknown_exit(self, mode: str) -> None:
        closed: list[str] = []
        context = Context()

        class Held(Owner):
            def check(self) -> None:
                pass

            def publish(self, name: str, data: bytes) -> None:
                pass

        retained: list[ownership.RetainedDeployment] = []
        selected = inspection.Selection(
            Path("permit"),
            "a" * 64,
            17818,
            WORKER_ENDPOINT.port_sha256,
            "b" * 64,
            "c" * 64,
            return_command="c031" if mode == inspection.SHORT_RETURN else None,
            mode=mode,
        )
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("tools.windows_updater_worker._Job", return_value=context.job),
            patch("tools.windows_updater_worker.multiprocessing.get_context", return_value=context),
        ):
            worker = WindowsReadWorker(WORKER_ENDPOINT, EventJournal(Path(directory)))
            context.process.stubborn = True

            def read(session: WindowsReadOnly, *_: object) -> dict[str, object]:
                context.parent.timeout = b"R"
                session._read(CDB, 8192)
                raise AssertionError("Timeout must fail")

            with (
                patch.object(inspection, "load_selection", return_value=selected),
                patch.object(inspection, "require_windows"),
                patch.object(inspection, "open_backup", return_value=Held("backup", closed)),
                patch.object(inspection, "verify_backup", return_value=b"original"),
                patch.object(
                    inspection,
                    "WindowsDirectory",
                    side_effect=lambda path, create: Held(str(path), closed),
                ),
                patch.object(inspection, "EventJournal", return_value=Mock()),
                patch.object(inspection, "WindowsReadWorker", return_value=worker),
                patch.object(inspection, "capture", side_effect=read),
                patch.object(inspection, "_metadata_return_check", side_effect=read),
                patch.object(inspection, "WindowsReturnWorker", return_value=worker),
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


class ShortReturnTests(unittest.TestCase):
    def document(self) -> dict[str, object]:
        document = SelectionTests().document()
        document["inspection_mode"] = inspection.SHORT_RETURN
        document["return_command"] = "c031"
        bindings = cast(dict[str, object], document["bindings"])
        bindings["fixed_updater_loader_sha256"] = "d" * 64
        bindings.update(
            zip(
                inspection.PRIOR_SYSTEM_BINDINGS,
                ("e" * 64, "f" * 64, sha(table()), *("c" * 64,) * 3),
                strict=True,
            )
        )
        return document

    def selection(self, path: Path) -> inspection.Selection:
        path.write_bytes(canonical(self.document()))
        return inspection.load_selection(path, sha(path.read_bytes()))

    def test_mode_requires_independent_complete_prior_binding(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "selection.json"
            selected = self.selection(path)
            self.assertEqual(selected.mode, inspection.SHORT_RETURN)
            self.assertIsNotNone(selected.prior_system_readback)
            self.assertEqual(selected.return_command, "c031")
            # The unchanged legacy permit continues to select the full read.
            path.write_bytes(canonical(SelectionTests().document()))
            self.assertEqual(
                inspection.load_selection(path, sha(path.read_bytes())).mode,
                inspection.FULL_INSPECTION,
            )
            for key in (*inspection.PRIOR_SYSTEM_BINDINGS, "fixed_updater_loader_sha256"):
                for value in (None, "invalid"):
                    document = self.document()
                    bindings = cast(dict[str, object], document["bindings"])
                    if value is None:
                        del bindings[key]
                    else:
                        bindings[key] = value
                    path.write_bytes(canonical(document))
                    with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                        inspection.load_selection(path, sha(path.read_bytes()))
            for key, choice in (
                ("inspection_mode", inspection.FULL_INSPECTION),
                ("inspection_mode", "caller-choice"),
                ("return_command", None),
                ("revision", 19148),
                ("firmware_writes_permitted", True),
            ):
                document = self.document()
                document[key] = choice
                path.write_bytes(canonical(document))
                with self.subTest(key=key, value=choice), self.assertRaises(ValueError):
                    inspection.load_selection(path, sha(path.read_bytes()))
            for key in ("prior_system_50_sha256", "prior_system_extra_sha256"):
                document = self.document()
                cast(dict[str, object], document["bindings"])[key] = "9" * 64
                path.write_bytes(canonical(document))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    inspection.load_selection(path, sha(path.read_bytes()))
            path.write_bytes(canonical(self.document()))
            old_digest = sha(path.read_bytes())
            document = self.document()
            cast(dict[str, object], document["bindings"])["prior_system_review_sha256"] = "9" * 64
            path.write_bytes(canonical(document))
            with self.assertRaisesRegex(ValueError, "independent review"):
                inspection.load_selection(path, old_digest)

    def test_two_same_handle_metadata_reads_then_one_return_without_c013(self) -> None:
        self.exercise("")

    def test_any_metadata_owner_publish_or_close_failure_prevents_success(self) -> None:
        for fault in (
            "prior-table",
            "table",
            "sector",
            "short",
            "identity",
            "publish",
            "backup",
            "return",
            "close",
            "loader-port",
        ):
            with self.subTest(fault=fault):
                self.exercise(fault)

    def exercise(self, fault: str) -> None:
        # Reuse the real loader-log fixture and run its full production validator.
        # Imported here because that fixture already imports this test module.
        from tests.test_updater_loader_receipt import encoded, evidence

        closed: list[str] = []
        published: dict[str, bytes] = {}

        class Held(Owner):
            checks = 0

            def check(self) -> None:
                self.checks += 1
                if fault == "backup" and self.checks == 2:
                    raise OSError("backup owner changed")

            def publish(self, name: str, data: bytes) -> None:
                if fault == "publish" and name == "logical-table.bin":
                    raise OSError("durable metadata publication failed")
                published[name] = data

        class ReturnStorage(FakeStorage, WindowsReturnWorker):
            def __init__(self) -> None:
                FakeStorage.__init__(self)
                self._closed = False
                self.returns = 0
                self.opens = 0
                self.handles: set[int] = set()

            def open(self, endpoint: Endpoint) -> int:
                self.opens += 1
                return super().open(endpoint)

            def read(self, handle: int, cdb: bytes, length: int) -> bytes:
                self.handles.add(handle)
                if len(self.reads) >= 5:
                    if fault == "table":
                        self.table = table(list(reversed(ROWS)))
                    if fault == "sector":
                        self.bad_sector = True
                    if fault == "short":
                        self.short = True
                result = super().read(handle, cdb, length)
                if fault == "identity" and len(self.reads) == 5:
                    self.same_handle = b"another storage instance"
                return result

            def abort(self) -> None:
                self.closed = True
                self._closed = True

            def return_to_stock(self, handle: int) -> None:
                if handle != 17 or self.returns or self.closed:
                    raise AssertionError("Only one return on the original live handle")
                self.returns += 1
                if fault == "return":
                    raise OSError("C031 response unknown")
                if fault == "close":
                    raise OSError("worker close unknown")
                self.close(handle)
                self._closed = True

        native = ReturnStorage()
        held = Held("backup", closed)
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            selected = self.selection(base / "permit.json")
            if fault == "prior-table":
                document = self.document()
                cast(dict[str, object], document["bindings"])["prior_system_table_sha256"] = (
                    "0" * 64
                )
                (base / "permit.json").write_bytes(canonical(document))
                selected = inspection.load_selection(
                    base / "permit.json", sha((base / "permit.json").read_bytes())
                )
            _, receipt, events = evidence()
            raw, log = encoded(receipt, events)
            if fault == "loader-port":
                # A valid-looking loader result on another port is not admission.
                receipt["usb_port_sha256"] = "0" * 64
                raw, log = encoded(receipt, events)
            (base / "trace").mkdir()
            trace = EventJournal(base / "trace")
            with (
                patch.object(inspection, "require_windows"),
                patch.object(inspection, "open_backup", return_value=held),
                patch.object(inspection, "verify_backup", return_value=b"original") as verify,
                patch.object(
                    inspection,
                    "WindowsDirectory",
                    side_effect=lambda path, create: Held(str(path), closed),
                ),
                patch.object(inspection, "EventJournal", return_value=trace),
                patch.object(inspection, "WindowsReturnWorker", return_value=native) as factory,
                patch.object(inspection, "capture") as full_capture,
            ):
                arguments = (
                    selected.path,
                    selected.digest,
                    base / "backup",
                    base / "output",
                    base / "trace",
                )
                if fault:
                    with self.assertRaises((OSError, ValueError)):
                        inspection.run(*arguments, loader_receipt=raw, loader_log=log)
                    self.assertNotIn("result.json", published)
                    if fault not in ("return", "close"):
                        self.assertEqual(native.returns, 0)
                    else:
                        self.assertEqual(native.returns, 1)
                    if fault == "loader-port":
                        factory.assert_not_called()
                        verify.assert_not_called()
                else:
                    result = inspection.run(*arguments, loader_receipt=raw, loader_log=log)
                    verify.assert_called_once_with(held, selected)
                    factory.assert_called_once_with(None, trace, discover_port=ENDPOINT.port_sha256)
                    self.assertEqual(native.opens, 1)
                    self.assertEqual(native.handles, {17})
                    self.assertEqual(native.returns, 1)
                    self.assertTrue(native.closed)
                    self.assertTrue(trace.sealed)
                    self.assertEqual(
                        [command[1] for command, _ in native.reads],
                        [5, 5, 0x12, 0x12, 0x12] * 2,
                    )
                    self.assertTrue(result["metadata_checks_complete"])
                    self.assertFalse(result["system_images_read_this_run"])
                    self.assertFalse(result["physical_device_acceptance"])
                    self.assertFalse(result["write_permission"])
                    self.assertFalse(result["updater_exit_verified"])
                    self.assertNotIn("complete", result)
                    self.assertNotIn("all_match_original", result)
                    self.assertEqual(
                        result["schema"], "aspex.windows.original-updater-return-check.v1"
                    )
                    prior = cast(dict[str, object], result["prior_system_readback"])
                    self.assertEqual(prior["review_sha256"], "e" * 64)
                    self.assertEqual(prior["trace_sha256"], "f" * 64)
                    self.assertEqual(published["logical-table.bin"], native.table)
                    self.assertEqual(published["result.json"], canonical(result))
                full_capture.assert_not_called()
                self.assertTrue(all(cdb[1] in (5, 0x12) for cdb, _ in native.reads))
                if fault != "loader-port":
                    self.assertEqual(closed, [str(base / "trace"), str(base / "output"), "backup"])

    def test_fixed_desktop_mode_is_loaded_before_display_and_cannot_be_chosen_by_page(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "selection.json"
            selected = self.selection(path)
            kit = (path, selected.digest, Path("backup"))
            observed: list[str] = []

            def server(desktop: Desktop) -> Mock:
                observed.append(str(desktop.snapshot()["inspection_mode"]))
                result = Mock()
                result.server_address = ("127.0.0.1", 9000)
                result.serve_forever.side_effect = KeyboardInterrupt
                return result

            with patch("aspex_manager.web.make_server", side_effect=server):
                self.assertEqual(serve(None, open_browser=False, inspection_kit=kit), 0)
            self.assertEqual(observed, [inspection.SHORT_RETURN])
            desktop = Desktop(None, inspection_kit=kit)
            with patch.object(inspection, "run") as run:
                for key in ("inspection_mode", "permit", "return_command", "backup"):
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        desktop.perform({"action": "updater-inspect", key: "caller-choice"})
                run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
