"""Preselected desktop data backup cannot accept web-supplied device permissions."""

from __future__ import annotations

import base64
import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from typing import cast
from unittest.mock import patch

from aspex_manager import inspection, original_data_backup, uninstall_program
from aspex_manager.__main__ import main
from aspex_manager.web import Desktop
from finalizer.windows_output import UnconfirmedWorkerExitError
from firmware.compatibility import profile_path
from tests.test_manager_original_data_backup import Worker, document
from tests.test_updater_loader_receipt import encoded, evidence
from tools.model_deploy_journal import canonical, sha
from tools.windows_updater_worker import WindowsReadWorker


class DataBackupEntryTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.permit = self.root / "permit.json"
        self.permit.write_bytes(canonical(document()))
        self.kit = (self.permit, sha(self.permit.read_bytes()), self.root / "raw", self.root / "v4")
        _, receipt, events = evidence()
        self.receipt, self.log = encoded(receipt, events)
        self.request: dict[str, object] = {
            "action": "original-data-backup",
            "loader_receipt": base64.b64encode(self.receipt).decode(),
            "loader_log": base64.b64encode(self.log).decode(),
        }

    def desktop(self) -> Desktop:
        desktop = Desktop(None, data_backup_kit=self.kit)
        desktop.output = self.root / "results"
        return desktop

    def test_fixed_inputs_reach_actual_runner_once_without_page_paths(self) -> None:
        desktop = self.desktop()
        with patch.object(original_data_backup, "run", return_value={"complete": True}) as run:
            result = desktop.perform(self.request)
            self.assertEqual(result, {"complete": True})
            self.assertEqual(run.call_args.args[:4], self.kit)
            self.assertEqual(run.call_args.kwargs["loader_receipt"], self.receipt)
            self.assertEqual(run.call_args.kwargs["loader_log"], self.log)
            self.assertIsNone(run.call_args.kwargs["installed_image"])
            self.assertFalse(run.call_args.kwargs["all_aspex_resources"])
            self.assertTrue(desktop.snapshot()["data_backup_selected"])
            self.assertFalse(desktop.snapshot()["data_backup_available"])
            self.assertIn("saved_files", desktop.job)
            with self.assertRaisesRegex(ValueError, "already started"):
                desktop.perform(self.request)
            run.assert_called_once()

    def test_missing_wrong_loader_and_page_overrides_fail_before_usb(self) -> None:
        desktop = self.desktop()
        with patch.object(original_data_backup, "run") as run:
            for extra in (
                "permit",
                "backup",
                "archive",
                "installed_image",
                "all_aspex_resources",
                "finalizer_program",
            ):
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    desktop.perform({**self.request, extra: "caller override"})
            invalid_evidence: tuple[dict[str, object], ...] = (
                {"action": "original-data-backup"},
                {**self.request, "loader_receipt": base64.b64encode(b"{}").decode()},
                {**self.request, "loader_log": "a" * (2 * inspection.MAX_LOADER_LOG + 1)},
            )
            for bad in invalid_evidence:
                with self.assertRaises(ValueError):
                    desktop.perform(bad)
            run.assert_not_called()
        self.assertFalse(desktop.data_backup_started)

    def test_kit_modes_and_web_actions_are_mutually_exclusive(self) -> None:
        with self.assertRaises(ValueError):
            Desktop(
                None, inspection_kit=(self.permit, self.kit[1], self.root), data_backup_kit=self.kit
            )
        with self.assertRaises(ValueError):
            Desktop(self.root / "model", data_backup_kit=self.kit)
        with self.assertRaises(ValueError):
            Desktop(None).perform(self.request)
        desktop = self.desktop()
        with patch.object(original_data_backup, "run") as run:
            for action in (
                "probe",
                "updater-inspect",
                "updater-deploy",
                "lifecycle-collect",
                "uninstall-program-select",
                "archive-copy",
            ):
                with (
                    self.subTest(action=action),
                    self.assertRaisesRegex(ValueError, "reviewed original data backup"),
                ):
                    desktop.perform({"action": action})
            run.assert_not_called()
        inspect = Desktop(None, inspection_kit=(self.permit, self.kit[1], self.root))
        with self.assertRaisesRegex(ValueError, "reviewed read-only inspection"):
            inspect.perform(self.request)

    def test_failed_attempt_remains_unavailable_and_unknown_exit_uses_retained_thread_path(
        self,
    ) -> None:
        for unknown in (False, True):
            desktop = self.desktop()
            pending = UnconfirmedWorkerExitError(cast(WindowsReadWorker, Worker([])))
            error = pending if unknown else OSError("capture stopped")
            with (
                self.subTest(unknown=unknown),
                patch.object(original_data_backup, "run", side_effect=error),
                patch.object(desktop, "wait_for_worker_exit") as wait,
                self.assertLogs("aspex_manager.web", level="ERROR"),
            ):
                desktop.run(self.request)
                self.assertEqual(desktop.job["state"], "failed")
                self.assertNotIn("result", desktop.job)
                self.assertFalse(desktop.snapshot()["data_backup_available"])
                if unknown:
                    wait.assert_called_once_with(pending)
                    with self.assertRaisesRegex(RuntimeError, "exit is unconfirmed"):
                        desktop.begin_close()
                else:
                    wait.assert_not_called()

    def test_optional_cleanup_is_validated_at_launch_and_forwarded_unchanged(self) -> None:
        installed = self.root / "installed.bin"
        installed.write_bytes(b"selected installed image")
        program = uninstall_program.Program(
            self.root / "program.json",
            "a" * 64,
            "b" * 64,
            {"revision": 17818, "physical_profile_sha256": sha(profile_path(17818).read_bytes())},
        )
        for finalizer, cleanup in (
            (None, (installed, True)),
            ((program.path, program.review_sha256), None),
            ((program.path, program.review_sha256), (installed, False)),
        ):
            with self.assertRaises(ValueError):
                Desktop(
                    None,
                    data_backup_kit=self.kit,
                    finalizer_program=finalizer,
                    data_backup_cleanup=cleanup,
                )
        with patch.object(uninstall_program, "select", return_value=program):
            desktop = Desktop(
                None,
                data_backup_kit=self.kit,
                finalizer_program=(program.path, program.review_sha256),
                data_backup_cleanup=(installed, True),
            )
        desktop.output = self.root / "results"
        with patch.object(original_data_backup, "run", return_value={}) as run:
            desktop.perform(self.request)
            self.assertEqual(run.call_args.kwargs["installed_image"], installed)
            self.assertEqual(run.call_args.kwargs["finalizer_program"], program.path)
            self.assertEqual(run.call_args.kwargs["finalizer_review_sha256"], program.review_sha256)
            self.assertIs(run.call_args.kwargs["all_aspex_resources"], True)
        self.assertTrue(desktop.snapshot()["data_backup_cleanup_selected"])

    def test_launcher_requires_complete_groups_and_does_not_mix_cli_or_other_kits(self) -> None:
        args = [
            "--data-backup-kit",
            str(self.permit),
            "--data-backup-kit-sha256",
            self.kit[1],
            "--data-backup-original",
            str(self.kit[2]),
            "--data-backup-archive",
            str(self.kit[3]),
        ]
        with patch("aspex_manager.web.serve", return_value=0) as serve:
            self.assertEqual(main(args), 0)
            self.assertEqual(serve.call_args.kwargs["data_backup_kit"], self.kit)
            self.assertIsNone(serve.call_args.kwargs["data_backup_cleanup"])
            self.assertEqual(
                main(
                    [
                        *args,
                        "--data-backup-installed-image",
                        "installed",
                        "--data-backup-all-aspex-resources",
                        "--finalizer-program",
                        "program",
                        "--finalizer-review-sha256",
                        "a" * 64,
                    ]
                ),
                0,
            )
            self.assertEqual(
                serve.call_args.kwargs["data_backup_cleanup"], (Path("installed"), True)
            )
        for invalid in (
            args[:-2],
            [*args, "probe"],
            [*args, "--model", "model"],
            [
                *args,
                "--inspection-kit",
                "other",
                "--inspection-kit-sha256",
                "a" * 64,
                "--inspection-backup",
                "backup",
            ],
            [*args, "--data-backup-installed-image", "installed"],
            [*args, "--finalizer-program", "program", "--finalizer-review-sha256", "a" * 64],
            ["--data-backup-all-aspex-resources"],
        ):
            with (
                self.subTest(invalid=invalid),
                patch("aspex_manager.web.serve") as serve,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(invalid), 1)
                serve.assert_not_called()


if __name__ == "__main__":
    unittest.main()
