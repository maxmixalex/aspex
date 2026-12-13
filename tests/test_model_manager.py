"""Manager error and concurrent-request boundaries, without booting a guest."""

from __future__ import annotations

import http.client
import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aspex_manager.model import Model, ModelConfig
from aspex_manager.web import Desktop, make_server
from catalog.tools.hpapp import package as app_distribution
from emulator.program_stream import StreamObserver
from emulator.ui import Panel
from tests.test_distribution import executable


def configuration(root: Path) -> ModelConfig:
    firmware = root / "owner-firmware.fixture"
    firmware.write_bytes(b"not an executable firmware image")
    return ModelConfig(
        root / "session.json",
        root / "qemu.fixture",
        root / "emulator-receipt.json",
        firmware,
        root / "seed.fixture",
        root / "bootstrap",
        root / "runtime.axrt",
        root / "runtime-build",
        root / "sessions",
    )


class ModelManagerBoundaries(unittest.TestCase):
    def test_complete_app_uses_original_receive_and_does_not_claim_start(self) -> None:
        data = app_distribution(executable()).item.message
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model = Model(configuration(root))
            with (
                patch.object(
                    model, "run_import", return_value={"app_workspace_restored": True}
                ) as received,
                patch.object(model, "accept_checkpoint") as saved,
                patch("aspex_manager.model.prepare_stream_packages") as stream,
            ):
                result = model.install(data, lambda _message: None, output=root / "received")
            arguments = received.call_args.args[0]
            self.assertIn("--restore-app", arguments)
            self.assertNotIn("--execute-stream", arguments)
            self.assertEqual((root / "received/incoming.axapp").read_bytes(), data)
            self.assertTrue(result["transferred"])
            self.assertFalse(result["executed"])
            saved.assert_called_once()
            stream.assert_not_called()

    def test_importer_argument_failure_becomes_a_normal_operation_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model = Model(configuration(root))
            with (
                patch("aspex_manager.model.import_programs", side_effect=SystemExit(2)),
                self.assertRaises(RuntimeError),
            ):
                model.run_import(["--invalid-preflight-fixture"], root, lambda _message: None)

    def test_unexpected_worker_exception_finishes_the_job(self) -> None:
        desktop = Desktop(None)
        desktop.job = {"state": "running", "message": "Starting"}
        with (
            self.assertLogs("aspex_manager.web", level="ERROR"),
            patch.object(desktop, "perform", side_effect=AssertionError("decoder failed")),
        ):
            desktop.run({"action": "inspect"})
        self.assertEqual(desktop.job["state"], "failed")

    def test_frame_keeps_a_stable_panel_reference_during_close(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            model = Model(configuration(Path(temporary)))
            panel = Mock(spec=Panel)
            png = b"\x89PNG\r\n\x1a\nactual cached frame fixture"
            panel.screenshot.return_value = png

            def detach_after_alive() -> bool:
                model.panel = None
                return True

            panel.alive.side_effect = detach_after_alive
            with patch.object(model, "panel", panel):
                self.assertEqual(model.frame(), png)

    def test_panel_input_is_rejected_during_reserved_job_start(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            desktop = Desktop(None)
            desktop.model = Model(configuration(Path(temporary)))
            # start() reserves a running job before its Thread has started.
            desktop.job = {"state": "running", "message": "Starting"}
            self.assertIsNone(desktop.worker)
            server = make_server(desktop)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            thread.start()
            try:
                connection.request("GET", "/")
                document = connection.getresponse().read().decode()
                token = re.search(r"const token='([a-f0-9]{48})'", document)
                self.assertIsNotNone(token)
                assert token is not None
                with patch.object(desktop.model, "action", return_value={"ok": True}) as action:
                    connection.request(
                        "POST",
                        "/api/input",
                        json.dumps({"kind": "key", "key": "f5"}),
                        {"X-Aspex-Token": token[1], "Content-Type": "application/json"},
                    )
                    response = connection.getresponse()
                    response.read()
                    self.assertEqual(response.status, 400)
                    action.assert_not_called()
            finally:
                connection.close()
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)
            self.assertFalse(thread.is_alive())

    def test_config_publication_failure_does_not_retain_a_closed_panel(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model = Model(configuration(root))
            panel = Mock(spec=Panel)
            panel.out, panel.nand, panel.report = root / "run", root / "saved-nand.fixture", {}
            panel.qmp_lock = threading.RLock()
            panel.rsp, panel.qmp = Mock(), Mock()
            panel.rsp.reg.return_value = 0
            panel.qmp.command.return_value = {"running": True}
            panel.screenshot.return_value = b"cached frame"
            observer = Mock(spec=StreamObserver)
            observer.active = set()
            observer.persistence_status.return_value = {}
            with (
                patch.object(model, "panel", panel),
                patch("aspex_manager.model.inspect", return_value={}),
                patch("aspex_manager.model.save_profile.select_revision", return_value=19148),
                patch("aspex_manager.model.save_profile.verify", return_value={}),
                patch("aspex_manager.model.StreamObserver", return_value=observer),
                patch(
                    "aspex_manager.model.save_profile.assess",
                    return_value={"completed": True, "successful": True},
                ),
                patch.object(model.config, "save", side_effect=OSError("disk is full")),
            ):
                with self.assertRaises(OSError):
                    model.save_and_stop()
                panel.close.assert_called_once()
                self.assertIsNone(model.panel)

    def test_failed_save_observer_closes_target_and_preserves_confirmed_seed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model = Model(configuration(root))
            confirmed_seed = model.config.seed
            panel = Mock(spec=Panel)
            panel.out, panel.nand, panel.report = root / "run", root / "failed-nand.fixture", {}
            panel.qmp_lock = threading.RLock()
            panel.rsp, panel.qmp = Mock(), Mock()
            panel.rsp.reg.return_value = 0
            panel.qmp.command.return_value = {"running": True}
            observer = Mock(spec=StreamObserver)
            observer.active = set()
            observer.until_virtual.side_effect = RuntimeError("save observer lost its target")
            with (
                patch.object(model, "panel", panel),
                patch("aspex_manager.model.inspect", return_value={}),
                patch("aspex_manager.model.save_profile.select_revision", return_value=19148),
                patch("aspex_manager.model.save_profile.verify", return_value={}),
                patch("aspex_manager.model.StreamObserver", return_value=observer),
                patch.object(model.config, "save") as publish,
            ):
                with self.assertRaisesRegex(RuntimeError, "lost its target"):
                    model.save_and_stop()
                observer.begin_persistence.assert_called_once()
                panel.close.assert_called_once()
                self.assertIsNone(model.panel)
                self.assertEqual(model.config.seed, confirmed_seed)
                publish.assert_not_called()
                self.assertIn("lost its target", panel.report["shutdown_error"])

    def test_screenshot_failure_does_not_discard_a_confirmed_save(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model = Model(configuration(root))
            panel = Mock(spec=Panel)
            panel.nand, panel.report = root / "confirmed-nand.fixture", {}
            panel.screenshot.side_effect = OSError("image capture failed")
            with (
                patch.object(model, "panel", panel),
                patch.object(model, "_save_panel") as save,
                patch.object(model.config, "save") as publish,
                self.assertLogs("aspex_manager.model", level="ERROR"),
            ):
                result = model.save_and_stop()
                save.assert_called_once_with(panel)
                panel.close.assert_called_once()
                publish.assert_called_once()
                self.assertIsNone(model.panel)
                self.assertEqual(model.config.seed, panel.nand)
                self.assertTrue(result["original_save_completed"])
                self.assertIn("image capture failed", panel.report["shutdown_screenshot_error"])


if __name__ == "__main__":
    unittest.main()
