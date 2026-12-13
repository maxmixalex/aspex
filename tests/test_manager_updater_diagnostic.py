"""Independent diagnostic admission and immutable journal ownership regression."""

from __future__ import annotations

import json
import struct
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
from tests import test_windows_physical_transaction as physical
from tests.test_deployment_return import loader
from tests.test_model_deploy_journal import fixture_bytes
from tests.test_preparation_cancel import ENDPOINT, fixture
from tools.model_deploy_journal import Directory, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater import Endpoint
from tools.windows_updater_diagnostic import HEALTHY_CAPACITY, HEALTHY_SPAN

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


class HealthyAdmissionTests(unittest.TestCase):
    def documents(
        self,
        path: Path,
        job: str,
        state: str,
        bindings: dict[str, object],
        *,
        capacity: bool = False,
    ) -> tuple[bytes, bytes, bytes, bytes]:
        permit, config, review = AdmissionTests().materials(path, job, state, bindings)
        previous = canonical(
            {
                "schema": "aspex.windows.system-read-diagnostic.v1",
                "worker_closed_successfully": True,
                "job_sha256": job,
                "state_sha256": state,
                "endpoint": asdict(ENDPOINT),
                "storage_identity_sha256": bindings["storage_identity_sha256"],
                "actual_device_writes": False,
                "return_command_sent": False,
                "journal_state_changed": False,
                "diagnostic_reads_attempted": 3,
            }
        )
        fields = json.loads(permit)
        fields.update(
            operation=diagnostic.HEALTHY_OPERATION,
            requests=diagnostic.HEALTHY_REQUESTS,
            span_bytes=HEALTHY_SPAN,
            previous_diagnostic_sha256=sha(previous),
        )
        if capacity:
            fields.update(
                operation=diagnostic.CAPACITY_OPERATION,
                requests=diagnostic.CAPACITY_REQUESTS,
                capacity_bytes=diagnostic.CAPACITY_BYTES,
                prefix_verified_bytes=HEALTHY_SPAN,
                tail_has_prior_baseline=False,
            )
            del fields["span_bytes"]
        return canonical(fields), config, review, previous

    def test_distinct_scope_and_closed_previous_diagnostic_are_required(self) -> None:
        with fixture(current=True) as (record, _media, _base, _target, path, _admission):
            record.append("intent")
            permit, config, review, previous = self.documents(
                path,
                record.job.digest,
                record.state.digest,
                json.loads(record.job.data)["bindings"],
            )
            receipt, log = loader()
            diagnostic.select(permit, sha(permit), config, review, receipt, log, previous)
            for key, value in (
                ("operation", "read-system-first-block-autosense"),
                ("requests", diagnostic.REQUESTS),
                ("span_bytes", HEALTHY_SPAN + 2048),
                ("previous_diagnostic_sha256", "0" * 64),
            ):
                fields = json.loads(permit)
                fields[key] = value
                raw = canonical(fields)
                with self.subTest(key=key), self.assertRaises(ValueError):
                    diagnostic.select(raw, sha(raw), config, review, receipt, log, previous)
            with self.assertRaises(ValueError):
                diagnostic.select(permit, sha(permit), config, review, receipt, log)
            for key, value in (
                ("worker_closed_successfully", False),
                ("state_sha256", "0" * 64),
                ("storage_identity_sha256", "0" * 64),
                ("actual_device_writes", True),
            ):
                altered = json.loads(previous)
                altered[key] = value
                prior = canonical(altered)
                fields = json.loads(permit)
                fields["previous_diagnostic_sha256"] = sha(prior)
                raw = canonical(fields)
                with self.subTest(previous_field=key), self.assertRaises(ValueError):
                    diagnostic.select(raw, sha(raw), config, review, receipt, log, prior)

    def exercise(self, fault: str = "", *, capacity: bool = False) -> None:
        original, _target, _table, _before = fixture_bytes()
        base = original.ljust(HEALTHY_SPAN, b"\xff")
        changed = bytearray(base)
        for sector in range(4):
            changed[sector * 2048 + 100] ^= 1
        target = bytes(changed)
        table = struct.pack(">H", 3) + b"".join(
            struct.pack(">BBBQ", tag, 1, tag, HEALTHY_CAPACITY if capacity else len(base))
            for tag in (0x70, 0x60, 0x50)
        )
        with (
            patch.object(
                physical,
                "fixture_bytes",
                return_value=(base, target, table, dict.fromkeys((0x70, 0x60, 0x50), base)),
            ),
            fixture(current=True) as (record, _media, base, target, path, _admission),
        ):
            record.append("intent")
            permit, config, review, previous = self.documents(
                path,
                record.job.digest,
                record.state.digest,
                json.loads(record.job.data)["bindings"],
                capacity=capacity,
            )
            for name, data in (
                ("base.sb", base),
                ("target.sb", target),
                ("permit.json", permit),
                ("config.json", config),
                ("exit.json", review),
                ("previous.json", previous),
            ):
                (path / name).write_bytes(data)
            (path / "loading").mkdir()
            receipt, log = loader()
            (path / "loading" / "load-receipt.json").write_bytes(receipt)
            (path / "loading" / "run.jsonl").write_bytes(log)
            names = record.directory.names()
            contents = {n: record.directory.read(n) for n in names if n != ".lock"}
            journal_path = path / "journal"
            output: Store | None = None

            def directories(name: Path, *, create: bool) -> AbstractContextManager[Store]:
                nonlocal output
                if name == journal_path:
                    self.assertFalse(create)
                    return nullcontext(cast(Store, record.directory))
                self.assertTrue(create)
                kind = WindowsDirectory if sys.platform == "win32" else Directory
                output = kind(name, create=True)
                return output

            def captured(
                endpoint: Endpoint,
                identity: str,
                frozen_table: bytes,
                preimages: dict[int, bytes],
                destination: WindowsDirectory,
                trace: EventJournal,
                check: Callable[[], None],
                *,
                complete_capacity: bool = False,
            ) -> dict[str, object]:
                self.assertEqual(complete_capacity, capacity)
                self.assertEqual(endpoint, ENDPOINT)
                self.assertEqual(frozen_table, table)
                self.assertEqual(set(preimages), {0x50, 0x60})
                self.assertTrue(all(v == base for v in preimages.values()))
                check()
                if fault == "unknown":
                    raise UnconfirmedWorkerExitError(Mock())
                if fault:
                    raise OSError("Read mismatch; no retry")
                trace.append("transactions", [{"kind": "healthy-capture-boundary"}])
                return {
                    "healthy_preimages_verified": not capacity,
                    "complete_capacities_captured": capacity,
                    "healthy_prefixes_verified": True,
                    "worker_closed_successfully": True,
                    "actual_device_writes": False,
                }

            with (
                patch.object(diagnostic, "require_windows"),
                patch.object(diagnostic, "WindowsDirectory", side_effect=directories),
                patch.object(diagnostic, "capture_healthy", side_effect=captured) as capture,
                patch.object(diagnostic, "capture") as old_capture,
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
                    with self.assertRaises(OSError):
                        diagnostic.run(*args, previous_diagnostic_path=path / "previous.json")
                    self.assertFalse((path / "diagnostic" / "result.json").exists())
                    if fault == "unknown":
                        retained = ownership._RETAINED_DEPLOYMENTS.pop()
                        self.assertIn(output, retained.resources)
                        retained.stack.close()
                    else:
                        saved = json.loads((path / "diagnostic" / "failure.json").read_bytes())
                        self.assertFalse(saved["healthy_preimages_verified"])
                else:
                    result = diagnostic.run(*args, previous_diagnostic_path=path / "previous.json")
                    self.assertEqual(result["complete_capacities_captured"], capacity)
                    self.assertTrue(result["healthy_prefixes_verified"])
                    self.assertEqual(result["previous_diagnostic_sha256"], sha(previous))
                capture.assert_called_once()
                old_capture.assert_not_called()
            self.assertEqual(record.directory.names(), names)
            self.assertEqual({n: record.directory.read(n) for n in names if n != ".lock"}, contents)
            self.assertEqual(record.state.generation, 1)
            self.assertTrue(record.state.pending)
            self.assertEqual(record.state.cursor, 0)

    def test_complete_mode_never_updates_pending_journal(self) -> None:
        self.exercise()

    def test_failed_full_read_cannot_publish_success(self) -> None:
        self.exercise("mismatch")

    def test_unknown_full_read_exit_retains_owners(self) -> None:
        self.exercise("unknown")

    def test_cli_passes_previous_result_only_when_explicit(self) -> None:
        with (
            patch.object(diagnostic, "run", return_value={}) as run,
            patch.object(command, "print_json"),
        ):
            self.assertEqual(
                command.main([*CommandTests().arguments(), "--previous-diagnostic", "prior.json"]),
                0,
            )
        self.assertEqual(run.call_args.kwargs, {"previous_diagnostic_path": Path("prior.json")})

    def test_capacity_scope_never_mutates_original_job_or_uses_head_diagnostic(self) -> None:
        self.exercise(capacity=True)

    def test_capacity_failure_or_unknown_exit_never_publishes_success(self) -> None:
        for fault in ("mismatch", "unknown"):
            with self.subTest(fault=fault):
                self.exercise(fault, capacity=True)

    def test_capacity_permission_cannot_be_inferred_from_old_span_scope(self) -> None:
        with fixture(current=True) as (record, _media, _base, _target, path, _admission):
            record.append("intent")
            permit, config, review, previous = self.documents(
                path,
                record.job.digest,
                record.state.digest,
                json.loads(record.job.data)["bindings"],
                capacity=True,
            )
            receipt, log = loader()
            selected = diagnostic.select(
                permit, sha(permit), config, review, receipt, log, previous
            )
            self.assertEqual(selected.document["operation"], diagnostic.CAPACITY_OPERATION)
            for key, value in (
                ("operation", diagnostic.HEALTHY_OPERATION),
                ("operation", "read-system-first-block-autosense"),
                ("requests", diagnostic.HEALTHY_REQUESTS),
                ("capacity_bytes", {"50": HEALTHY_SPAN, "60": HEALTHY_CAPACITY}),
                ("prefix_verified_bytes", HEALTHY_CAPACITY),
                ("tail_has_prior_baseline", True),
                ("span_bytes", HEALTHY_SPAN),
            ):
                fields = json.loads(permit)
                fields[key] = value
                raw = canonical(fields)
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    diagnostic.select(raw, sha(raw), config, review, receipt, log, previous)
            for missing in ("capacity_bytes", "prefix_verified_bytes", "tail_has_prior_baseline"):
                fields = json.loads(permit)
                del fields[missing]
                raw = canonical(fields)
                with self.subTest(missing=missing), self.assertRaises(ValueError):
                    diagnostic.select(raw, sha(raw), config, review, receipt, log, previous)
