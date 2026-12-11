"""Manager CLI/UI select the same independently reviewed deployment entry."""

from __future__ import annotations

import io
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
        with patch.object(desktop, "perform", side_effect=error), patch("aspex_manager.web.LOGGER"):
            desktop.run(request)
        self.assertTrue(desktop.closing)
        self.assertTrue(desktop.job["restart_required"])
        with self.assertRaisesRegex(RuntimeError, "Writer exit is unconfirmed"):
            desktop.begin_close()
        with self.assertRaisesRegex(RuntimeError, "closing"):
            desktop.start({"action": "probe"})

    def test_frozen_entry_and_source_entry_handle_spawn_before_cli(self) -> None:
        from tools.bundle_manager import ENTRY_SOURCE

        self.assertLess(
            ENTRY_SOURCE.index("multiprocessing.freeze_support()"),
            ENTRY_SOURCE.index("from aspex_manager.__main__ import main"),
        )
        source = Path("aspex_manager/__main__.py").read_text()
        self.assertIn("multiprocessing.freeze_support()", source)
