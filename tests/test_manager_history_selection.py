"""Fixed maintenance-history selection cannot be supplied or replaced by a webpage."""

from __future__ import annotations

import base64
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aspex_manager import original_data_backup
from aspex_manager.__main__ import main
from aspex_manager.web import Desktop
from tests.test_manager_original_data_backup import document
from tests.test_manager_uninstall_program import package, put
from tests.test_updater_loader_receipt import encoded, evidence
from tools.json_data import object_value
from tools.model_deploy_journal import canonical, sha


class HistorySelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.history = self.root / "maintenance-history.json"
        self.history.write_bytes(b"separately selected history fixture")
        self.digest = sha(self.history.read_bytes())
        data = document()
        data["maintenance_history_authorized"] = True
        object_value(data["bindings"])["maintenance_history_sha256"] = self.digest
        self.permit = self.root / "permit.json"
        self.permit.write_bytes(canonical(data))
        self.kit = (self.permit, sha(self.permit.read_bytes()), self.root / "raw", self.root / "v4")
        self.installed = self.root / "installed.sb"
        self.installed.write_bytes(b"bounded selected image")
        files, template, self.review = package(17818)
        put(self.root, files)
        self.program = self.root / "finalizer/program-qualification.json"
        self.symbols = template["symbols"]
        _, receipt, events = evidence()
        self.receipt, self.log = encoded(receipt, events)
        self.request: dict[str, object] = {
            "action": "original-data-backup",
            "loader_receipt": base64.b64encode(self.receipt).decode(),
            "loader_log": base64.b64encode(self.log).decode(),
        }

    def desktop(self, selected: tuple[Path, str] | None) -> Desktop:
        with patch("finalizer.loader_template._sections", return_value=(self.symbols, {})):
            desktop = Desktop(
                None,
                data_backup_kit=self.kit,
                data_backup_cleanup=(self.installed, True),
                finalizer_program=(self.program, self.review),
                data_backup_history=selected,
            )
        desktop.output = self.root / "output"
        return desktop

    def test_fixed_history_reaches_runner_and_web_cannot_replace_it(self) -> None:
        desktop = self.desktop((self.history, self.digest))
        self.assertTrue(desktop.snapshot()["data_backup_history_selected"])
        with patch.object(original_data_backup, "run", return_value={"files_only": True}) as run:
            for name in ("history_path", "expected_history_sha256", "maintenance_history"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    desktop.perform({**self.request, name: "web replacement"})
            run.assert_not_called()
            self.assertFalse(desktop.data_backup_started)
            self.assertEqual(desktop.perform(self.request), {"files_only": True})
            self.assertEqual(run.call_args.kwargs["history_path"], self.history)
            self.assertEqual(run.call_args.kwargs["expected_history_sha256"], self.digest)
            self.assertEqual(run.call_args.kwargs["loader_receipt"], self.receipt)
            self.assertEqual(run.call_args.kwargs["loader_log"], self.log)
            self.assertEqual(run.call_args.args[:4], self.kit)
            with self.assertRaisesRegex(ValueError, "already started"):
                desktop.perform(self.request)
            run.assert_called_once()

    def test_permit_requires_exact_history_and_cleanup_selection(self) -> None:
        with patch.object(original_data_backup, "run") as run:
            for selected in (None, (self.history, "f" * 64)):
                with self.subTest(selected=selected), self.assertRaises(ValueError):
                    self.desktop(selected)
            with self.assertRaises(ValueError):
                Desktop(
                    None, data_backup_kit=self.kit, data_backup_history=(self.history, self.digest)
                )
            self.permit.write_bytes(canonical(document()))
            self.kit = (
                self.permit,
                sha(self.permit.read_bytes()),
                self.root / "raw",
                self.root / "v4",
            )
            with self.assertRaises(ValueError):
                self.desktop((self.history, self.digest))
            # The old permit still opens its existing cleanup flow without a history selection.
            self.assertFalse(self.desktop(None).snapshot()["data_backup_history_selected"])
            run.assert_not_called()

    def test_launcher_history_is_an_all_or_nothing_fixed_cleanup_input(self) -> None:
        kit = [
            "--data-backup-kit",
            str(self.permit),
            "--data-backup-kit-sha256",
            self.kit[1],
            "--data-backup-original",
            str(self.kit[2]),
            "--data-backup-archive",
            str(self.kit[3]),
        ]
        cleanup = [
            "--data-backup-installed-image",
            str(self.installed),
            "--data-backup-all-aspex-resources",
            "--finalizer-program",
            str(self.program),
            "--finalizer-review-sha256",
            self.review,
        ]
        selected = [
            "--data-backup-history",
            str(self.history),
            "--data-backup-history-sha256",
            self.digest,
        ]
        with patch("aspex_manager.web.serve", return_value=0) as serve:
            self.assertEqual(main([*kit, *cleanup, *selected]), 0)
            self.assertEqual(
                serve.call_args.kwargs["data_backup_history"], (self.history, self.digest)
            )
        for arguments in (
            selected,
            [*kit, *selected],
            [*kit, *cleanup, *selected[:2]],
            [*kit, *cleanup, *selected[2:]],
            [*kit, *cleanup, *selected, "probe"],
        ):
            with (
                self.subTest(arguments=arguments),
                patch("aspex_manager.web.serve") as serve,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(arguments), 1)
                serve.assert_not_called()

    def test_direct_command_passes_explicit_history_and_rejects_partial_inputs(self) -> None:
        receipt_path, log_path = self.root / "receipt.json", self.root / "run.jsonl"
        receipt_path.write_bytes(self.receipt)
        log_path.write_bytes(self.log)
        command = [
            "original-data-backup",
            "--permit",
            str(self.permit),
            "--permit-sha256",
            self.kit[1],
            "--original-backup",
            str(self.kit[2]),
            "--archive",
            str(self.kit[3]),
            "--out",
            str(self.root / "result"),
            "--trace",
            str(self.root / "trace"),
            "--loader-receipt",
            str(receipt_path),
            "--loader-log",
            str(log_path),
        ]
        cleanup = [
            "--installed-image",
            str(self.installed),
            "--all-aspex-resources",
            "--finalizer-program",
            str(self.program),
            "--finalizer-review-sha256",
            self.review,
        ]
        selected = [
            "--maintenance-history-file",
            str(self.history),
            "--maintenance-history-sha256",
            self.digest,
        ]
        with (
            patch.object(original_data_backup, "run", return_value={}) as run,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main([*command, *cleanup, *selected]), 0)
            self.assertEqual(run.call_args.kwargs["history_path"], self.history)
            self.assertEqual(run.call_args.kwargs["expected_history_sha256"], self.digest)
            self.assertEqual(run.call_args.kwargs["loader_receipt"], self.receipt)
        for arguments in (
            [*command, *selected],
            [*command, *cleanup, *selected[:2]],
            [*command, *cleanup, *selected[2:]],
        ):
            with (
                self.subTest(arguments=arguments),
                patch.object(original_data_backup, "run") as run,
                patch("aspex_manager.recovery.bounded_file") as read,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(arguments), 1)
                run.assert_not_called()
                read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
