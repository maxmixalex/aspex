"""Manager CLI/UI select the same independently reviewed deployment entry."""

from __future__ import annotations

import base64
import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from aspex_manager.__main__ import main
from aspex_manager.recovery import bounded_file
from aspex_manager.web import Desktop
from tools.windows_updater_worker import UnconfirmedWorkerExitError, WindowsReadWorker


class DeploymentEntryTests(unittest.TestCase):
    def setUp(self) -> None:
        # These dispatch fixtures deliberately replace the device entry. Give
        # their selected config paths a valid legacy schema for local routing.
        def read(path: Path, maximum: int) -> bytes:
            if path.resolve() in {
                Path(name).resolve() for name in ("config", "config.json", "input.json")
            }:
                return b'{"schema":"aspex.windows.deployment-input.v1"}'
            return bounded_file(path, maximum)

        selected = patch("aspex_manager.web.bounded_file", side_effect=read)
        selected.start()
        self.addCleanup(selected.stop)

    def test_maintenance_launcher_prefills_existing_inputs_without_device_action(self) -> None:
        args = [
            "--no-browser",
            "--deployment-config",
            "config.json",
            "--deployment-admission",
            "read.json",
            "--deployment-admission-sha256",
            "a" * 64,
            "--deployment-backup",
            "backup",
        ]
        with (
            patch("aspex_manager.web.serve", return_value=0) as serve,
            patch("aspex_manager.web.connect") as connect,
            patch("aspex_manager.web.run_deployment") as run,
        ):
            self.assertEqual(main(args), 0)
            serve.assert_called_once_with(
                None,
                open_browser=False,
                read_kit=None,
                inspection_kit=None,
                finalizer_program=None,
                data_backup_kit=None,
                data_backup_cleanup=None,
                data_backup_history=None,
                loader_results=None,
                deployment_transaction=None,
                cancellation_admission=None,
                deployment_inputs=(
                    Path("config.json"),
                    Path("read.json"),
                    "a" * 64,
                    Path("backup"),
                ),
            )
            connect.assert_not_called()
            run.assert_not_called()
        for extra in (
            ["--model", "missing-model.json"],
            [
                "--inspection-kit",
                "inspect.json",
                "--inspection-kit-sha256",
                "b" * 64,
                "--inspection-backup",
                "backup",
            ],
            [
                "--read-kit",
                "read-kit.json",
                "--read-kit-sha256",
                "c" * 64,
                "--read-kit-backup",
                "archive",
            ],
            ["probe"],
        ):
            with (
                self.subTest(extra=extra),
                patch("aspex_manager.web.serve") as serve,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(args + extra), 1)
                serve.assert_not_called()
        with patch("aspex_manager.web.serve") as serve, redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--deployment-config", "config.json"]), 1)
            serve.assert_not_called()

    def test_preselected_read_inputs_are_cleared_after_preparation(self) -> None:
        inputs = (Path("config.json"), Path("read.json"), "a" * 64, Path("backup"))
        desktop = Desktop(None, deployment_inputs=inputs)
        selected = desktop.snapshot()["deployment_inputs"]
        self.assertEqual(
            selected,
            {
                "config": "config.json",
                "admission": "read.json",
                "admission_sha256": "a" * 64,
                "backup": "backup",
            },
        )
        self.assertEqual(desktop.job["state"], "idle")
        with self.assertRaisesRegex(ValueError, "Choose one physical"):
            Desktop(
                None, read_kit=(Path("kit"), "b" * 64, Path("archive")), deployment_inputs=inputs
            )
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("aspex_manager.web.run_deployment", return_value={"job_sha256": "b" * 64}) as run,
        ):
            desktop.output = Path(temporary)
            assert isinstance(selected, dict)
            desktop.perform({"action": "updater-prepare", **selected})
            self.assertIsNone(desktop.deployment_inputs)
            self.assertEqual(run.call_args.args[:4], inputs)
            self.assertIsNone(run.call_args.kwargs["job_sha256"])

    def test_uploaded_saved_result_reuses_only_matching_supplied_write_review(self) -> None:
        inputs = (Path("config.json"), Path("write.json"), "a" * 64, Path("backup"))
        transaction = {
            "config": "config.json",
            "backup": "backup",
            "journal": "journal",
            "job_sha256": "b" * 64,
        }
        saved = {
            "schema": "aspex.windows.deployment-prepared.v1",
            "job_sha256": "b" * 64,
            "transaction": transaction,
        }
        request: dict[str, object] = {
            "action": "updater-select",
            "data": base64.b64encode(json.dumps(saved).encode()).decode(),
        }
        for operation, selected_hash in (
            ("install-or-update", "b" * 64),
            ("inspect-system-replicas", None),
            ("install-or-update", "c" * 64),
        ):
            desktop = Desktop(None, deployment_inputs=inputs)
            admitted = {"operation": operation, "job_sha256": selected_hash}
            with (
                self.subTest(operation=operation, selected_hash=selected_hash),
                patch(
                    "aspex_manager.web.reviewed_selection",
                    return_value=({}, None, {}, None, admitted),
                ) as review,
                patch("aspex_manager.web.run_deployment") as run,
            ):
                if selected_hash == "c" * 64:
                    with self.assertRaisesRegex(ValueError, "different saved transaction"):
                        desktop.perform(request)
                    self.assertIsNone(desktop.deployment)
                else:
                    result = desktop.perform(request)
                    assert isinstance(result, dict)
                    self.assertEqual(desktop.deployment, transaction)
                    if operation == "install-or-update":
                        self.assertEqual(
                            result["admission_selection"],
                            {"admission": "write.json", "admission_sha256": "a" * 64},
                        )
                    else:
                        self.assertNotIn("admission_selection", result)
                review.assert_called_once_with(Path("config.json"), Path("write.json"), "a" * 64)
                run.assert_not_called()
        with self.assertRaisesRegex(ValueError, "too large"):
            Desktop(None).perform({"action": "updater-select", "data": "A" * (2 * 1024 * 1024 + 1)})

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

    def test_new_selection_clears_backend_fallback_without_deleting_transaction(self) -> None:
        desktop = Desktop(None)
        with tempfile.TemporaryDirectory() as temporary:
            journal = Path(temporary) / "job.json"
            journal.write_bytes(b"existing immutable transaction")
            desktop.deployment = {
                "config": "old.json",
                "backup": "old-backup",
                "journal": temporary,
                "job_sha256": "a" * 64,
            }
            with patch("aspex_manager.web.run_deployment") as run:
                result = desktop.perform({"action": "updater-new"})
                self.assertIsNone(desktop.deployment)
                self.assertEqual(journal.read_bytes(), b"existing immutable transaction")
                with self.assertRaisesRegex(ValueError, "Select the config"):
                    desktop.perform(
                        {
                            "action": "updater-deploy",
                            "admission": "write.json",
                            "admission_sha256": "b" * 64,
                        }
                    )
                run.assert_not_called()
            assert isinstance(result, dict)
            self.assertTrue(result["transaction_selection_cleared"])
            self.assertFalse(result["device_writes_performed"])

    def test_failed_prepare_preserves_existing_output_paths_without_inventing_job(self) -> None:
        desktop = Desktop(None)
        with tempfile.TemporaryDirectory() as temporary:
            desktop.output = Path(temporary)
            backup = desktop.output / "backup"
            backup.mkdir()

            def fail(*arguments: object, **kwargs: object) -> dict[str, object]:
                journal, trace = arguments[4:6]
                assert isinstance(journal, Path) and isinstance(trace, Path)
                journal.mkdir()
                trace.mkdir()
                (trace / "events.json").write_bytes(b"partial trace")
                raise OSError("Actual read failure")

            with (
                patch("aspex_manager.web.run_deployment", side_effect=fail),
                patch("aspex_manager.web.LOGGER"),
            ):
                desktop.run(
                    {
                        "action": "updater-prepare",
                        "config": "input.json",
                        "admission": "read.json",
                        "admission_sha256": "a" * 64,
                        "backup": str(backup),
                    }
                )
            self.assertEqual(desktop.job["state"], "failed")
            self.assertEqual(desktop.job["message"], "Actual read failure")
            self.assertIsNone(desktop.deployment)
            saved = desktop.job["saved_files"]
            assert isinstance(saved, dict)
            self.assertEqual(set(saved), {"backup", "trace", "journal"})
            self.assertTrue(all(Path(value).exists() for value in saved.values()))
            self.assertNotIn("job_sha256", desktop.job)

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

    def test_recovery_cli_requires_current_loading_results_and_passes_original_job(self) -> None:
        args = [
            "updater-recover",
            "--config",
            "config.json",
            "--admission",
            "job-admission.json",
            "--admission-sha256",
            "a" * 64,
            "--backup",
            "backup",
            "--journal",
            "old-journal",
            "--trace",
            "new-trace",
            "--job-sha256",
            "b" * 64,
        ]
        with patch("aspex_manager.deployment.run") as run, redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                main(args)
            run.assert_not_called()
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / "load-receipt.json").write_bytes(b"selected receipt")
            (folder / "run.jsonl").write_bytes(b"selected log")
            with (
                patch("aspex_manager.deployment.run", return_value={"complete": True}) as run,
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(main([*args, "--loader-results", str(folder)]), 0)
            run.assert_called_once_with(
                Path("config.json"),
                Path("job-admission.json"),
                "a" * 64,
                Path("backup"),
                Path("old-journal"),
                Path("new-trace"),
                job_sha256="b" * 64,
                loader_receipt=b"selected receipt",
                loader_log=b"selected log",
                recover_connection=True,
            )

    def test_recovery_buttons_use_saved_job_and_explicit_current_loading_results(self) -> None:
        for action, target in (
            ("updater-recover", "run_deployment"),
            ("restoration-recover", "run_restoration"),
        ):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as temporary:
                desktop = Desktop(None)
                desktop.output = Path(temporary)
                desktop.deployment = {
                    "config": "config.json",
                    "backup": "backup",
                    "journal": "old-journal",
                    "job_sha256": "b" * 64,
                }
                desktop.read_kit = {
                    "kit": "kit.json",
                    "kit_sha256": "c" * 64,
                    "backup": "archive",
                    "usb_output": "stage-nine",
                }
                request: dict[str, object] = {
                    "action": action,
                    "admission": "job-admission.json",
                    "admission_sha256": "a" * 64,
                    "loader_receipt": base64.b64encode(b"selected receipt").decode(),
                    "loader_log": base64.b64encode(b"selected log").decode(),
                }
                with patch("aspex_manager.web." + target, return_value={"complete": True}) as run:
                    desktop.perform(request)
                self.assertEqual(
                    run.call_args.args[:5],
                    (
                        Path("config.json"),
                        Path("job-admission.json"),
                        "a" * 64,
                        Path("backup"),
                        Path("old-journal"),
                    ),
                )
                self.assertEqual(run.call_args.kwargs["job_sha256"], "b" * 64)
                self.assertEqual(run.call_args.kwargs["loader_receipt"], b"selected receipt")
                self.assertEqual(run.call_args.kwargs["loader_log"], b"selected log")
                self.assertIs(run.call_args.kwargs["recover_connection"], True)
                self.assertNotEqual(run.call_args.args[5], Path("old-journal"))
