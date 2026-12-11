"""Manager CLI/UI select the same independently reviewed deployment entry."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aspex_manager.__main__ import main
from aspex_manager.web import Desktop
from tools.windows_updater_worker import UnconfirmedWorkerExitError, WindowsReadWorker


class DeploymentEntryTests(unittest.TestCase):
    def test_cli_passes_exact_job_and_paths(self) -> None:
        args = [
            "updater-deploy",
            "--config",
            "config.json",
            "--admission",
            "permit.json",
            "--admission-sha256",
            "a" * 64,
            "--backup",
            "backup",
            "--journal",
            "journal",
            "--trace",
            "trace",
            "--job-sha256",
            "b" * 64,
        ]
        with (
            patch("aspex_manager.deployment.run", return_value={"complete": True}) as run,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(args), 0)
        run.assert_called_once_with(
            Path("config.json"),
            Path("permit.json"),
            "a" * 64,
            Path("backup"),
            Path("journal"),
            Path("trace"),
            job_sha256="b" * 64,
        )

    def test_model_mode_does_not_enter_physical_backend(self) -> None:
        args = [
            "--model",
            "never-open.json",
            "updater-prepare",
            "--config",
            "config",
            "--admission",
            "permit",
            "--admission-sha256",
            "a" * 64,
            "--backup",
            "backup",
            "--journal",
            "journal",
            "--trace",
            "trace",
        ]
        with patch("aspex_manager.deployment.run") as run, redirect_stderr(io.StringIO()):
            self.assertEqual(main(args), 1)
        run.assert_not_called()

    def test_desktop_dispatch_and_unknown_writer_block_later_actions(self) -> None:
        desktop = Desktop(None)
        request: dict[str, object] = {
            "action": "updater-prepare",
            "config": "config",
            "admission": "permit",
            "admission_sha256": "a" * 64,
            "backup": "backup",
            "journal": "journal",
            "trace": "trace",
        }
        with patch("aspex_manager.web.run_deployment", return_value={"prepared": True}) as run:
            self.assertEqual(desktop.perform(request), {"prepared": True})
        run.assert_called_once_with(
            Path("config"),
            Path("permit"),
            "a" * 64,
            Path("backup"),
            Path("journal"),
            Path("trace"),
            job_sha256=None,
        )
        error = UnconfirmedWorkerExitError(WindowsReadWorker.__new__(WindowsReadWorker))
        observed, exited = threading.Event(), threading.Event()
        owner_threads: list[int] = []

        def confirm(_: UnconfirmedWorkerExitError) -> bool:
            owner_threads.append(threading.get_ident())
            observed.set()
            return exited.is_set()

        with (
            patch.object(desktop, "perform", side_effect=error),
            patch("aspex_manager.web.LOGGER"),
            patch("aspex_manager.web.confirm_retained_exit", side_effect=confirm),
        ):
            desktop.start(request)
            try:
                self.assertTrue(observed.wait(2))
                self.assertTrue(desktop.closing)
                self.assertTrue(desktop.job["restart_required"])
                with self.assertRaisesRegex(RuntimeError, "Writer exit is unconfirmed"):
                    desktop.begin_close()
                with self.assertRaisesRegex(RuntimeError, "closing"):
                    desktop.start({"action": "probe"})
                self.assertEqual(desktop.start({"action": "worker-check"}), {"accepted": True})
            finally:
                exited.set()
                desktop.worker_check.set()
                assert desktop.worker is not None
                desktop.worker.join(2)
            self.assertFalse(desktop.worker.is_alive())
        self.assertFalse(desktop.closing)
        self.assertFalse(desktop.job["restart_required"])
        self.assertTrue(desktop.job["worker_exit_confirmed"])
        self.assertEqual(set(owner_threads), {desktop.worker.ident})
        desktop.begin_close()

    def test_prepare_carries_exact_transaction_but_never_reuses_read_admission(self) -> None:
        desktop = Desktop(None)
        with tempfile.TemporaryDirectory() as temporary:
            desktop.output = Path(temporary) / "new-manager-output"
            request: dict[str, object] = {
                "action": "updater-prepare",
                "config": "config.json",
                "backup": "backup",
                "admission": "read.json",
                "admission_sha256": "a" * 64,
            }
            prepared = {"schema": "aspex.windows.deployment-prepared.v1", "job_sha256": "b" * 64}
            with patch("aspex_manager.web.run_deployment", return_value=prepared) as run:
                result = desktop.perform(request)
            self.assertIsInstance(result, dict)
            self.assertTrue(desktop.output.is_dir())
            assert desktop.deployment is not None
            self.assertEqual(desktop.deployment["job_sha256"], "b" * 64)
            self.assertEqual(set(desktop.deployment), {"config", "backup", "journal", "job_sha256"})
            assert run.call_args is not None
            first_trace = run.call_args.args[5]
            with patch("aspex_manager.web.run_deployment") as run:
                with self.assertRaises(KeyError):
                    desktop.perform({"action": "updater-deploy"})
                run.assert_not_called()
            with patch("aspex_manager.web.run_deployment", return_value={"complete": True}) as run:
                desktop.perform(
                    {
                        "action": "updater-deploy",
                        "admission": "write.json",
                        "admission_sha256": "c" * 64,
                    }
                )
            assert run.call_args is not None
            self.assertEqual(
                run.call_args.args[:5],
                (
                    Path("config.json").resolve(),
                    Path("write.json"),
                    "c" * 64,
                    Path("backup").resolve(),
                    Path(desktop.deployment["journal"]),
                ),
            )
            self.assertNotEqual(run.call_args.args[5], first_trace)
            self.assertEqual(run.call_args.kwargs, {"job_sha256": "b" * 64})

    def test_saved_transaction_reopens_selection_without_usb_or_write_permission(self) -> None:
        desktop = Desktop(None)
        transaction = {
            "config": "config.json",
            "backup": "backup",
            "journal": "journal",
            "job_sha256": "b" * 64,
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "result.json"
            saved = {
                "schema": "aspex.windows.deployment-prepared.v1",
                "job_sha256": "b" * 64,
                "transaction": transaction,
            }
            path.write_text(json.dumps(saved))
            with patch("aspex_manager.web.run_deployment") as run:
                result = desktop.perform({"action": "updater-select", "result": str(path)})
                run.assert_not_called()
            self.assertEqual(desktop.deployment, transaction)
            assert isinstance(result, dict)
            self.assertFalse(result["device_writes_performed"])
            saved["job_sha256"] = "c" * 64
            path.write_text(json.dumps(saved))
            with self.assertRaisesRegex(ValueError, "identity differs"):
                desktop.perform({"action": "updater-select", "result": str(path)})
            self.assertEqual(desktop.deployment, transaction)

    def test_frozen_entry_and_source_entry_handle_spawn_before_cli(self) -> None:
        from tools.bundle_manager import ENTRY_SOURCE

        self.assertLess(
            ENTRY_SOURCE.index("multiprocessing.freeze_support()"),
            ENTRY_SOURCE.index("from aspex_manager.__main__ import main"),
        )
        source = Path("aspex_manager/__main__.py").read_text()
        self.assertIn("multiprocessing.freeze_support()", source)
