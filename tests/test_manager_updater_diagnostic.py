"""Independent diagnostic admission and immutable journal ownership regression."""

from __future__ import annotations

import json
import sys
import unittest
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import asdict
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from aspex_manager import __main__ as command
from aspex_manager import ownership
from aspex_manager import updater_diagnostic as diagnostic
from finalizer.windows_output import UnconfirmedWorkerExitError
from tests.test_deployment_return import loader
from tests.test_preparation_cancel import ENDPOINT, fixture
from tools.model_deploy_journal import Directory, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater import Endpoint

Store = Directory | WindowsDirectory


class AdmissionTests(unittest.TestCase):
    def materials(
        self, path: Path, job: str, state: str, bindings: dict[str, object]
    ) -> tuple[bytes, bytes, bytes]:
        config = canonical(
            {
                "schema": "aspex.windows.deployment-input.v1",
                "base_image": str(path / "base.sb"),
                "target_image": str(path / "target.sb"),
            }
        )
        review = canonical(
            {
                "schema": "aspex.windows.worker-exit-review.v1",
                "job_sha256": job,
                "state_sha256": state,
                "worker_exit_confirmed": True,
                "uninterrupted_connection_required": True,
                "evidence_kind": "manager-owner-exit",
                "evidence_sha256": "e" * 64,
            }
        )
        permit = canonical(
            {
                "schema": "aspex.windows.system-read-diagnostic-permit.v1",
                "operation": "read-system-first-block-autosense",
                "predeployment_authorized": True,
                "revision": 17818,
                "firmware_writes_permitted": False,
                "return_command_permitted": False,
                "requests": diagnostic.REQUESTS,
                "diagnostic_source_sha256": diagnostic.source_identity(),
                "config_sha256": sha(config),
                "owner_exit_review_sha256": sha(review),
                "job_sha256": job,
                "state_sha256": state,
                "endpoint": asdict(ENDPOINT),
                "job_bindings": bindings,
                "output_directory": str(path / "diagnostic"),
            }
        )
        return permit, config, review

    def test_scope_and_loader_are_independent_before_device_open(self) -> None:
        with fixture(current=True) as (record, _media, _base, _target, path, _admission):
            record.append("intent")
            bindings = json.loads(record.job.data)["bindings"]
            permit, config, review = self.materials(
                path, record.job.digest, record.state.digest, bindings
            )
            receipt, log = loader()
            result = diagnostic.select(permit, sha(permit), config, review, receipt, log)
            self.assertEqual(result.job_sha256, record.job.digest)
            for key, value in (
                ("firmware_writes_permitted", True),
                ("return_command_permitted", True),
                ("diagnostic_source_sha256", "0" * 64),
                ("revision", 19148),
                ("requests", [{"drive": 0x70, "start_sector": 1, "sector_count": 4}]),
            ):
                altered = json.loads(permit)
                altered[key] = value
                raw = canonical(altered)
                with self.subTest(key=key), self.assertRaises(ValueError):
                    diagnostic.select(raw, sha(raw), config, review, receipt, log)
            with self.assertRaises(ValueError):
                diagnostic.select(permit, "0" * 64, config, review, receipt, log)
            with self.assertRaises(ValueError):
                diagnostic.select(permit, sha(permit), config, review, receipt, log + b"\n")

    def test_failed_ui_flags_are_not_worker_exit_evidence(self) -> None:
        with fixture(current=True) as (record, _media, _base, _target, path, _admission):
            record.append("intent")
            permit, config, _review = self.materials(
                path,
                record.job.digest,
                record.state.digest,
                json.loads(record.job.data)["bindings"],
            )
            receipt, log = loader()
            for review in (
                canonical({"state": "failed", "waiting_for_worker": False}),
                canonical({"worker_exit_confirmed": False}),
            ):
                changed = json.loads(permit)
                changed["owner_exit_review_sha256"] = sha(review)
                raw = canonical(changed)
                with self.assertRaises(ValueError):
                    diagnostic.select(raw, sha(raw), config, review, receipt, log)

    def exercise_run(self, fault: str = "") -> None:
        with fixture(current=True) as (record, _media, base, target, path, _admission):
            record.append("intent")
            if fault == "advanced":
                record.append("verified")
            permit, config, review = self.materials(
                path,
                record.job.digest,
                record.state.digest,
                json.loads(record.job.data)["bindings"],
            )
            (path / "base.sb").write_bytes(base)
            (path / "target.sb").write_bytes(target)
            (path / "permit.json").write_bytes(permit)
            (path / "config.json").write_bytes(config)
            (path / "exit.json").write_bytes(review)
            (path / "loading").mkdir()
            receipt, log = loader()
            (path / "loading" / "load-receipt.json").write_bytes(receipt)
            (path / "loading" / "run.jsonl").write_bytes(log)
            old_names = record.directory.names()
            old_data = {name: record.directory.read(name) for name in old_names if name != ".lock"}
            output: Store | None = None
            journal_path = path / "journal"

            def directories(name: Path, *, create: bool) -> AbstractContextManager[Store]:
                nonlocal output
                if name == journal_path:
                    self.assertFalse(create)
                    if fault == "locked":
                        raise OSError("Original owner still holds journal")
                    return nullcontext(cast(Store, record.directory))
                self.assertTrue(create)
                kind = WindowsDirectory if sys.platform == "win32" else Directory
                output = kind(name, create=True)
                return output

            def captured(
                endpoint: Endpoint,
                identity: str,
                destination: WindowsDirectory,
                trace: EventJournal,
                check: Callable[[], None],
            ) -> dict[str, object]:
                self.assertEqual(endpoint, ENDPOINT)
                self.assertEqual(
                    identity, json.loads(record.job.data)["bindings"]["storage_identity_sha256"]
                )
                self.assertIsNotNone(output)
                self.assertTrue(callable(check))
                check()
                if fault == "unknown":
                    raise UnconfirmedWorkerExitError(Mock())
                if fault == "failure":
                    raise OSError("Malformed diagnostic response")
                destination.publish("response-70.bin", b"native")
                trace.append("transactions", [{"kind": "diagnostic-test-boundary"}])
                check()
                return {"actual_device_writes": False, "worker_closed_successfully": True}

            with (
                patch.object(diagnostic, "WindowsDirectory", side_effect=directories),
                patch.object(diagnostic, "require_windows"),
                patch.object(diagnostic, "capture", side_effect=captured) as capture,
            ):
                args = (
                    path / "permit.json",
                    sha(permit),
                    path / "config.json",
                    journal_path,
                    path / "diagnostic",
                    path / "exit.json",
                    path / "loading",
                )
                if fault:
                    with self.assertRaises((OSError, ValueError)):
                        diagnostic.run(*args)
                else:
                    result = diagnostic.run(*args)
                    self.assertEqual(result["job_sha256"], record.job.digest)
                    self.assertEqual(result["state_sha256"], record.state.digest)
                    self.assertFalse(result["actual_device_writes"])
                    self.assertTrue((path / "diagnostic" / "result.json").exists())
                if fault in ("advanced", "locked"):
                    capture.assert_not_called()
                if fault == "unknown":
                    self.assertEqual(len(ownership._RETAINED_DEPLOYMENTS), 1)
                    retained = ownership._RETAINED_DEPLOYMENTS.pop()
                    self.assertIn(output, retained.resources)
                    self.assertFalse((path / "diagnostic" / "result.json").exists())
                    retained.stack.close()
                elif fault:
                    self.assertFalse((path / "diagnostic" / "result.json").exists())
            self.assertEqual(record.directory.names(), old_names)
            self.assertEqual(
                {name: record.directory.read(name) for name in old_names if name != ".lock"},
                old_data,
            )

    def test_capture_never_changes_original_pending_job(self) -> None:
        self.exercise_run()

    def test_advanced_or_still_owned_job_cannot_open_diagnostic_worker(self) -> None:
        for fault in ("advanced", "locked"):
            with self.subTest(fault=fault):
                self.exercise_run(fault)

    def test_unknown_exit_retains_original_and_output_owners(self) -> None:
        self.exercise_run("unknown")

    def test_structural_failure_cannot_publish_success(self) -> None:
        self.exercise_run("failure")


class CommandTests(unittest.TestCase):
    def arguments(self) -> list[str]:
        return [
            "updater-diagnose",
            "--permit",
            "permit.json",
            "--permit-sha256",
            "a" * 64,
            "--config",
            "deployment.json",
            "--journal",
            "original-journal",
            "--out",
            "diagnostic",
            "--owner-exit-review",
            "exit-review.json",
            "--loader-results",
            "loading",
        ]

    def test_cli_passes_only_the_explicit_reviewed_inputs(self) -> None:
        with (
            patch.object(diagnostic, "run", return_value={"diagnostic": True}) as run,
            patch.object(command, "print_json"),
        ):
            self.assertEqual(command.main(self.arguments()), 0)
        run.assert_called_once_with(
            Path("permit.json"),
            "a" * 64,
            Path("deployment.json"),
            Path("original-journal"),
            Path("diagnostic"),
            Path("exit-review.json"),
            Path("loading"),
        )

    def test_cli_keeps_retained_owner_until_existing_exit_wait_completes(self) -> None:
        error = UnconfirmedWorkerExitError(Mock())
        with (
            patch.object(diagnostic, "run", side_effect=error),
            patch("aspex_manager.original_data_backup.wait_for_retained_exit") as waiting,
            patch("builtins.print"),
        ):
            self.assertEqual(command.main(self.arguments()), 1)
        waiting.assert_called_once_with(error)
