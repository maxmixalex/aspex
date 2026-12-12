"""Optional fixed-loader evidence never replaces independently selected read permission."""

from __future__ import annotations

import base64
import copy
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from aspex_manager import inspection
from aspex_manager.web import Desktop
from tests import test_updater_inspection as inspection_tests
from tests.test_windows_updater_worker import ENDPOINT
from tools.json_data import decode_object, object_value
from tools.model_deploy_journal import canonical, sha
from tools.windows_updater import PORT_SCHEME


def evidence() -> tuple[inspection.Selection, dict[str, object], list[dict[str, object]]]:
    selected = inspection.Selection(
        Path("permit"), "a" * 64, 17818, ENDPOINT.port_sha256, "b" * 64, "c" * 64, "d" * 64
    )
    identity = {
        "path_sha256": "e" * 64,
        "usb_port_sha256": selected.port_sha256,
        "port_scheme": PORT_SCHEME,
    }
    exit_record = {
        "event": "worker-exit",
        "exit_code": 0,
        "reason": None,
        "exit_observed": True,
        "stderr": "",
    }
    events: list[dict[str, object]] = [
        {"event": "result", "status": "rom-inspected-no-commands", **identity},
        dict(exit_record),
        {
            "event": "rom-command",
            "tag": 19,
            "sb_bytes": inspection.FIXED_UPDATER_BYTES,
            "sb_sha256": inspection.FIXED_UPDATER_SHA256,
        },
        {"event": "rom-status-accepted", "tag": 19},
        {
            "event": "result",
            "status": "rom-transfer-complete-awaiting-storage",
            "rom_status_accepted": True,
            "updater_cdbs_sent": 0,
            **identity,
        },
        dict(exit_record),
    ]
    receipt: dict[str, object] = {
        "schema": "aspex.fixed-stock-updater-load.v1",
        "status": "rom-transfer-complete-awaiting-storage",
        "sb_sha256": inspection.FIXED_UPDATER_SHA256,
        "sb_bytes": inspection.FIXED_UPDATER_BYTES,
        "loader_sha256": selected.loader_sha256,
        "rom_path_sha256": "e" * 64,
        "usb_port_sha256": selected.port_sha256,
        "port_scheme": PORT_SCHEME,
        "rom_status_accepted": True,
        "worker_exit_observed": True,
        "worker_exit_code": 0,
        "updater_cdbs_sent": 0,
        "retry_attempted": False,
        "stock_updater_may_maintain_nand": True,
        "physical_device_acceptance": False,
    }
    return selected, receipt, events


def encoded(receipt: dict[str, object], events: list[dict[str, object]]) -> tuple[bytes, bytes]:
    log = b"".join(canonical(event) for event in events)
    return canonical({**receipt, "log_sha256": sha(log)}), log


class LoaderReceiptTests(unittest.TestCase):
    def test_current_connection_comes_only_from_the_complete_verified_loader_log(self) -> None:
        legacy, receipt, events = evidence()
        selected = replace(
            legacy, port_sha256=None, connection_binding=inspection.CURRENT_CONNECTION
        )
        for port in (legacy.port_sha256, "f" * 64):
            changed = copy.deepcopy(events)
            for event in changed:
                if event.get("event") == "result":
                    event["usb_port_sha256"] = port
            raw, log = encoded({**receipt, "usb_port_sha256": port}, changed)
            verified, actual = inspection.validate_connection(selected, raw, log)
            self.assertEqual(actual, port)
            self.assertEqual(verified, decode_object(raw))
            for field, value in (
                ("loader_sha256", "0" * 64),
                ("sb_sha256", "0" * 64),
                ("worker_exit_code", 1),
                ("rom_status_accepted", False),
            ):
                bad, bad_log = encoded({**receipt, "usb_port_sha256": port, field: value}, changed)
                with self.subTest(port=port, field=field), self.assertRaises(ValueError):
                    inspection.validate_connection(selected, bad, bad_log)
            changed[0]["usb_port_sha256"] = "0" * 64
            bad, bad_log = encoded({**receipt, "usb_port_sha256": port}, changed)
            with self.assertRaises(ValueError):
                inspection.validate_connection(selected, bad, bad_log)
        for invalid in (
            replace(selected, port_sha256=legacy.port_sha256),
            replace(selected, loader_sha256=None),
            replace(selected, connection_binding="automatic"),
        ):
            raw, log = encoded(receipt, events)
            with self.assertRaises(ValueError):
                inspection.validate_connection(invalid, raw, log)
        with self.assertRaises(ValueError):
            inspection.validate_connection(selected, None, None)

    def test_current_connection_permission_is_explicit_and_never_overrides_a_legacy_pin(
        self,
    ) -> None:
        from aspex_manager import original_data_backup
        from tests.test_manager_original_data_backup import document as data_document

        for document, read in (
            (inspection_tests.SelectionTests().document(), inspection.load_selection),
            (data_document(), original_data_backup.load_selection),
        ):
            bound = object_value(document["bindings"])
            bound["fixed_updater_loader_sha256"] = "d" * 64
            document["connection_binding"] = inspection.CURRENT_CONNECTION
            with tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / "permit.json"
                path.write_bytes(canonical(document))
                with self.assertRaisesRegex(ValueError, "must not also pin"):
                    read(path, sha(path.read_bytes()))
                del bound["physical_port_sha256"]
                path.write_bytes(canonical(document))
                selected = read(path, sha(path.read_bytes()))
                updater = (
                    selected.updater
                    if isinstance(selected, original_data_backup.Selection)
                    else selected
                )
                self.assertIsNone(updater.port_sha256)
                self.assertEqual(updater.connection_binding, inspection.CURRENT_CONNECTION)
                for mode in ("fixed", "automatic", None):
                    document["connection_binding"] = mode
                    path.write_bytes(canonical(document))
                    with self.assertRaises(ValueError):
                        read(path, sha(path.read_bytes()))

    def test_independent_loader_binding_is_optional_but_never_self_selected(self) -> None:
        selected, receipt, events = evidence()
        raw, log = encoded(receipt, events)
        verified = inspection.validate_loader(selected, raw, log)
        self.assertIsNotNone(verified)
        legacy = replace(selected, loader_sha256=None)
        self.assertIsNone(inspection.validate_loader(legacy, None, None))
        for choice, left, right in (
            (legacy, raw, log),
            (selected, None, None),
            (selected, raw, None),
            (selected, None, log),
            (replace(selected, loader_sha256="f" * 64), raw, log),
            (replace(selected, revision=19148), raw, log),
        ):
            with (
                self.subTest(choice=choice, receipt=left is not None),
                self.assertRaises(ValueError),
            ):
                inspection.validate_loader(choice, left, right)

    def test_receipt_mismatch_reports_the_exact_field_without_relaxing_types(self) -> None:
        selected, receipt, events = evidence()
        for field, value in (
            ("loader_sha256", "f" * 64),
            ("sb_sha256", "f" * 64),
            ("sb_bytes", True),
            ("port_scheme", "unreviewed"),
            ("worker_exit_code", False),
            ("updater_cdbs_sent", False),
            ("rom_status_accepted", 1),
            ("worker_exit_observed", None),
        ):
            raw, log = encoded({**receipt, field: value}, events)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                inspection.validate_loader(selected, raw, log)
        raw, log = encoded(receipt, events)
        with self.assertRaisesRegex(ValueError, "revision"):
            inspection.validate_loader(replace(selected, revision=19148), raw, log)

    def test_moved_rom_port_is_diagnosed_before_manager_opens_any_worker(self) -> None:
        selected, receipt, events = evidence()
        # Match the observed failure shape: the fixed loader/image and port
        # algorithm agree, but both ROM result records name another connection.
        moved_port = "f" * 64
        changed = copy.deepcopy(events)
        for event in changed:
            if event.get("event") == "result":
                event["usb_port_sha256"] = moved_port
        raw, log = encoded({**receipt, "usb_port_sha256": moved_port}, changed)
        self.assertEqual(decode_object(raw)["log_sha256"], sha(log))
        with (
            patch.object(inspection, "load_selection", return_value=selected),
            patch.object(inspection, "require_windows") as windows,
            patch.object(inspection, "open_backup") as backup,
            patch.object(inspection, "WindowsReadWorker") as reader,
            patch.object(inspection, "WindowsReturnWorker") as returned,
            self.assertRaisesRegex(ValueError, "USB connection path") as failure,
        ):
            inspection.run(
                Path("permit"),
                "a" * 64,
                Path("backup"),
                Path("output"),
                Path("trace"),
                loader_receipt=raw,
                loader_log=log,
            )
        message = str(failure.exception)
        self.assertIn("usb_port_sha256", message)
        self.assertIn("Manager has not sent updater commands", message)
        self.assertIn("Keep the calculator connected", message)
        self.assertIn("preserve the loading results", message)
        windows.assert_not_called()
        backup.assert_not_called()
        reader.assert_not_called()
        returned.assert_not_called()

    def test_all_receipt_bindings_and_last_supervised_exit_are_checked(self) -> None:
        selected, receipt, events = evidence()
        for field, value in (
            ("loader_sha256", "f" * 64),
            ("sb_sha256", "f" * 64),
            ("sb_bytes", 1),
            ("usb_port_sha256", "f" * 64),
            ("rom_path_sha256", "f" * 64),
            ("port_scheme", "unreviewed"),
            ("rom_status_accepted", False),
            ("worker_exit_observed", False),
            ("worker_exit_code", False),
            ("updater_cdbs_sent", 1),
            ("retry_attempted", True),
            ("stock_updater_may_maintain_nand", False),
            ("physical_device_acceptance", True),
        ):
            raw, log = encoded({**receipt, field: value}, events)
            with self.subTest(field=field), self.assertRaises(ValueError):
                inspection.validate_loader(selected, raw, log)
        for index, field, value in (
            (-1, "exit_code", 1),
            (-1, "exit_code", False),
            (-1, "exit_observed", False),
            (-1, "reason", "timeout"),
            (-1, "stderr", "failed"),
            (-2, "status", "rom-inspected-no-commands"),
            (-2, "usb_port_sha256", "f" * 64),
            (-2, "updater_cdbs_sent", 1),
            (2, "tag", 0),
            (3, "tag", 20),
        ):
            changed = copy.deepcopy(events)
            changed[index][field] = value
            raw, log = encoded(receipt, changed)
            with self.subTest(index=index, field=field), self.assertRaises(ValueError):
                inspection.validate_loader(selected, raw, log)
        raw, log = encoded(receipt, events[:-1])
        with self.assertRaises(ValueError):
            inspection.validate_loader(selected, raw, log)
        raw, log = encoded(receipt, events)
        with self.assertRaises(ValueError):
            inspection.validate_loader(selected, raw, log + b"\n")

    def test_full_native_progress_log_fits_without_discarding_events(self) -> None:
        selected, receipt, events = evidence()
        progress: list[dict[str, object]] = []
        for offset in range(0, inspection.FIXED_UPDATER_BYTES, 48):
            progress.extend(
                (
                    {"event": "rom-output-begin", "report_id": 2, "api_buffer_bytes": 65},
                    {"event": "rom-output-return", "report_id": 2, "success": True},
                    {"event": "rom-data", "offset": offset, "api_buffer_bytes": 49},
                )
            )
        raw, log = encoded(receipt, events[:3] + progress + events[3:])
        self.assertGreater(len(log.splitlines()), 11000)
        self.assertIsNotNone(inspection.validate_loader(selected, raw, log))

    def test_windows_supervisor_delimiters_keep_original_log_binding(self) -> None:
        selected, receipt, events = evidence()
        progress = [
            {"event": "rom-data", "offset": offset, "api_buffer_bytes": 49}
            for offset in range(0, inspection.FIXED_UPDATER_BYTES, 48)
            for _ in range(3)
        ]
        complete = events[:3] + progress + events[3:]
        for ending in (b"\n", b"\r\n", b"\r\r\n"):
            with self.subTest(ending=ending):
                # The supervisor emits worker records; its own exit records
                # have normal Windows CRLF, including in the shipped loader.
                log = b"".join(
                    canonical(event).removesuffix(b"\n")
                    + (b"\r\n" if event["event"] == "worker-exit" else ending)
                    for event in complete
                )
                if ending == b"\r\r\n":
                    self.assertGreater(len(log.splitlines()), 16384)
                raw = canonical({**receipt, "log_sha256": sha(log)})
                verified = inspection.validate_loader(selected, raw, log)
                self.assertIsNotNone(verified)
                assert verified is not None
                self.assertEqual(verified["log_sha256"], sha(log))
                # Parsing compatibility must not accept a normalized copy
                # against the receipt for the original byte stream.
                with self.assertRaises(ValueError):
                    inspection.validate_loader(selected, raw, log.replace(b"\r", b""))

    def test_loader_framing_still_rejects_empty_malformed_and_over_limit_events(self) -> None:
        selected, receipt, events = evidence()
        _, log = encoded(receipt, events)
        for invalid in (
            b"\n" + log,
            log + b"\n",
            log.replace(b"\n", b"\r\r\r\n", 1),
            log.replace(b"{", b"{\r", 1),
            log.replace(b"\n", b"\r", 1),
            b" " * 65537 + b"\n" + log,
            canonical({"event": "progress"}) * 16385 + log,
            b" " * (inspection.MAX_LOADER_LOG + 1),
        ):
            with self.subTest(bytes=len(invalid)), self.assertRaises(ValueError):
                inspection.validate_loader(
                    selected, canonical({**receipt, "log_sha256": sha(invalid)}), invalid
                )

    def test_loader_executable_digest_comes_from_independently_hashed_permit(self) -> None:
        document = inspection_tests.SelectionTests().document()
        object_value(document["bindings"])["fixed_updater_loader_sha256"] = "d" * 64
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "permit.json"
            path.write_bytes(canonical(document))
            expected = sha(path.read_bytes())
            self.assertEqual(inspection.load_selection(path, expected).loader_sha256, "d" * 64)
            object_value(document["bindings"])["fixed_updater_loader_sha256"] = "f" * 64
            path.write_bytes(canonical(document))
            with self.assertRaisesRegex(ValueError, "independent review"):
                inspection.load_selection(path, expected)

    def test_wrong_storage_port_is_stopped_before_session_or_cdb_and_evidence_is_saved(
        self,
    ) -> None:
        selected, receipt, events = evidence()
        raw, log = encoded(receipt, events)
        assert selected.port_sha256 is not None
        for current, port in (
            (False, selected.port_sha256),
            (False, "f" * 64),
            (True, selected.port_sha256),
        ):
            choice = (
                replace(
                    selected, port_sha256=None, connection_binding=inspection.CURRENT_CONNECTION
                )
                if current
                else selected
            )
            saved: dict[str, bytes] = {}
            owner = Mock()
            owner.__enter__ = Mock(return_value=owner)
            owner.__exit__ = Mock(return_value=False)
            owner.publish = Mock(
                side_effect=lambda name, data, saved=saved: saved.__setitem__(name, data)
            )
            worker = Mock()
            worker._closed = False
            worker.endpoints.return_value = (replace(ENDPOINT, port_sha256=port),)
            with (
                self.subTest(port=port, current=current),
                patch.object(inspection, "load_selection", return_value=choice),
                patch.object(inspection, "require_windows"),
                patch.object(inspection, "open_backup", return_value=owner),
                patch.object(inspection, "verify_backup", return_value=b"original"),
                patch.object(inspection, "WindowsDirectory", return_value=owner),
                patch.object(inspection, "EventJournal", return_value=Mock()),
                patch.object(inspection, "WindowsReadWorker", return_value=worker) as factory,
                patch.object(inspection, "WindowsReadOnly") as session,
                patch.object(
                    inspection, "capture", return_value={"write_permission": False}
                ) as capture,
            ):
                args = (Path("permit"), "a" * 64, Path("backup"), Path("output"), Path("trace"))
                if port != selected.port_sha256:
                    with self.assertRaisesRegex(ValueError, "physical USB port"):
                        inspection.run(*args, loader_receipt=raw, loader_log=log)
                    session.assert_not_called()
                    capture.assert_not_called()
                    worker.abort.assert_called_once()
                else:
                    result = inspection.run(*args, loader_receipt=raw, loader_log=log)
                    chain = object_value(result["fixed_updater_load"])
                    self.assertEqual(chain["receipt_sha256"], sha(raw))
                    self.assertTrue(chain["storage_port_matched"])
                    self.assertFalse(chain["grants_permission"])
                    self.assertFalse(result["write_permission"])
                    self.assertEqual(decode_object(saved["result.json"]), result)
                self.assertEqual(factory.call_args.kwargs["discover_port"], selected.port_sha256)
                self.assertEqual(saved["load-receipt.json"], raw)
                self.assertEqual(saved["loader-run.jsonl"], log)

    def test_ui_missing_or_bad_evidence_never_starts_usb_and_can_select_correct_files(self) -> None:
        selected, receipt, events = evidence()
        raw, log = encoded(receipt, events)
        desktop = Desktop(None, inspection_kit=(Path("permit"), "a" * 64, Path("backup")))
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.object(inspection, "load_selection", return_value=selected),
            patch.object(inspection, "run", return_value={"write_permission": False}) as run,
        ):
            desktop.output = Path(temporary)
            with self.assertRaisesRegex(ValueError, "loading-result"):
                desktop.perform({"action": "updater-inspect"})
            run.assert_not_called()
            self.assertFalse(desktop.inspection_started)
            desktop.perform(
                {
                    "action": "updater-inspect",
                    "loader_receipt": base64.b64encode(raw).decode(),
                    "loader_log": base64.b64encode(log).decode(),
                }
            )
            self.assertEqual(run.call_args.kwargs, {"loader_receipt": raw, "loader_log": log})
            self.assertTrue(desktop.inspection_started)


if __name__ == "__main__":
    unittest.main()
