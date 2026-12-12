"""Offline GUI selection and automatic V2/independent-return routing."""

from __future__ import annotations

import json
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from aspex_manager import system_replicas as manager
from aspex_manager import system_replicas_return as returning
from aspex_manager import web
from firmware.compatibility import profile_path
from tests import test_deployment_return as loader_fixture
from tests import test_windows_system_replicas as fixture
from tests.test_windows_replica_rewrite import directory
from tests.test_windows_system_replicas_admission import (
    FakeBackup,
    FakeWorker,
    manager_inputs,
    materials,
    target_proof,
)
from tests.test_windows_system_replicas_prepare import ReadBoundary
from tools import model_deploy_journal as journal
from tools import windows_system_replicas_admission as admission
from tools.model_deploy_journal import canonical, sha
from tools.windows_deploy_admission import CONNECTION_BINDINGS, source_identity
from tools.windows_replica_rewrite import RecoveryPlan
from tools.windows_system_replicas import Transaction
from tools.windows_updater_worker import UnconfirmedWorkerExitError


@contextmanager
def selected() -> Iterator[tuple[web.Desktop, Path, fixture.Media]]:
    with materials() as (plan, evidence, bundle, _history, path):
        config, permit = manager_inputs(plan, evidence, bundle, path)
        loading = path / "loading"
        loading.mkdir()
        (loading / "load-receipt.json").write_bytes(evidence.loader_receipt)
        (loading / "run.jsonl").write_bytes(evidence.loader_log)
        with patch.object(web, "WindowsDirectory", side_effect=directory):
            desktop = web.Desktop(
                None,
                deployment_inputs=(config, permit, sha(bundle), path / "backup"),
                loader_results=loading,
                deployment_transaction=(path / "job", plan.digest),
            )
            desktop.output = path
            yield desktop, path, fixture.Media(plan)


def request(desktop: web.Desktop, action: str = "updater-deploy") -> dict[str, object]:
    assert desktop.deployment_inputs is not None
    return {"action": action, **desktop.deployment_inputs}


@contextmanager
def offline_writer(media: fixture.Media) -> Iterator[list[FakeWorker]]:
    workers: list[FakeWorker] = []

    def create(phase: RecoveryPlan, **values: object) -> FakeWorker:
        worker = FakeWorker(
            phase,
            media,
            selected=cast(admission.Admission, values["admission"]),
            owned=values["directory"],
            check=values["source_check"],
            pending_check=values["pending_check"],
        )
        if workers:
            assert workers[-1].closed
        workers.append(worker)
        return worker

    with (
        patch.object(manager, "require_windows"),
        patch.object(manager, "WindowsDirectory", side_effect=directory),
        patch("tools.windows_existing_backup.ExistingBackupOwner", FakeBackup),
        patch.object(manager, "open_native_v2", side_effect=create),
    ):
        yield workers


def configure_return(desktop: web.Desktop, path: Path) -> Path:
    assert desktop.deployment_inputs is not None
    config = Path(desktop.deployment_inputs["config"])
    value = json.loads(config.read_bytes())
    permit = path / "separate-return.json"
    permit.write_bytes(b"{}\n")
    value["completed_system_return"] = {
        "permit": str(permit),
        "permit_sha256": sha(permit.read_bytes()),
        "out": str(path / "returned"),
    }
    config.write_bytes(canonical(value))
    return permit


class V2DesktopTests(unittest.TestCase):
    def test_preselection_reopens_real_v2_transaction_without_v1_or_device(self) -> None:
        with selected() as (desktop, path, _media):
            assert desktop.deployment is not None
            self.assertEqual(desktop.deployment["journal"], str(path / "job"))
            self.assertEqual(desktop.deployment["trace"], str(path / "output"))
            self.assertTrue(desktop.snapshot()["loading_results_selected"])
            with directory(path / "job", create=False) as owned:
                before = owned.read("state-00000000.json")
            assert desktop.deployment_inputs is not None
            with patch.object(web, "run_deployment") as run:
                for name in ("job_sha256", "config"):
                    wrong = dict(desktop.deployment)
                    wrong[name] = "f" * 64 if name == "job_sha256" else str(path / "missing")
                    with self.subTest(name=name), self.assertRaises((ValueError, OSError)):
                        desktop.select_operation(wrong)
                run.assert_not_called()
            self.assertEqual((path / "job/state-00000000.json").read_bytes(), before)

    def test_gui_executes_all_three_real_phases_without_return_permission(self) -> None:
        with selected() as (desktop, path, media), offline_writer(media) as workers:
            with (
                patch.object(web, "run_restoration") as legacy,
                patch.object(returning, "run") as returned,
            ):
                result = desktop.perform(request(desktop))
            self.assertIsInstance(result, dict)
            assert isinstance(result, dict)
            self.assertTrue(result["all_three_replicas_verified"])
            self.assertTrue(result["worker_closed_successfully"])
            self.assertIn("independently reviewed return", str(result["next_step"]))
            self.assertEqual(
                [tag for kind, tag, _ in media.mutations if kind == "erase"], [112, 96, 80]
            )
            self.assertEqual(len(workers), 3)
            legacy.assert_not_called()
            returned.assert_not_called()
            assert desktop.deployment is not None
            with directory(path / "job", create=False) as owned:
                actual = Transaction.open(owned, desktop.deployment["job_sha256"])
                self.assertEqual(actual.state.cursor, 3)
                self.assertFalse(actual.state.pending)
                self.assertEqual(dict(actual.plan.originals), dict(media.plan.originals))
            with self.assertRaisesRegex(ValueError, "already started"):
                desktop.perform(request(desktop))
            self.assertTrue(desktop.snapshot()["deployment_attempt_started"])

    def test_separate_return_runs_after_actual_closed_three_phase_completion(self) -> None:
        with selected() as (desktop, path, media), offline_writer(media):
            configure_return(desktop, path)
            observed: list[str] = []

            def finish(*args: object) -> dict[str, object]:
                # The backend return gate is covered by its own eight tests;
                # this boundary verifies GUI ordering with real writer state.
                self.assertEqual(args[4], path / "output/result.json")
                self.assertEqual(args[7], path / "inputs/backup_contract.json")
                self.assertEqual(args[8], path / "loading")
                with directory(path / "job", create=False) as owned:
                    tx = Transaction.open(owned, cast(str, args[3]))
                    self.assertEqual(tx.state.cursor, 3)
                    self.assertFalse(tx.state.pending)
                completed = json.loads((path / "output/result.json").read_bytes())
                self.assertTrue(completed["worker_closed_successfully"])
                self.assertTrue(completed["all_three_replicas_verified"])
                self.assertTrue(desktop.loading_consumed)
                observed.append("return")
                return {
                    "schema": "aspex.windows.completed-system-return-result.v2",
                    "updater_exit_command_accepted": True,
                    "updater_exit_worker_closed": True,
                    "normal_stock_restart_verified": False,
                    "safe_to_disconnect_established": False,
                    "next_step": "Keep the connection and report the screen.",
                }

            with patch.object(returning, "run", side_effect=finish):
                desktop.run(request(desktop))
            self.assertEqual(observed, ["return"])
            self.assertTrue(desktop.connection_ended)
            self.assertEqual(desktop.job["state"], "completed")
            result = cast(dict[str, object], desktop.job["result"])
            transport = cast(dict[str, object], result["transport"])
            self.assertFalse(transport["safe_to_disconnect_established"])
            with self.assertRaises(ValueError):
                desktop.perform(request(desktop))

    def test_apparent_success_cannot_bypass_actual_return_completion_validation(self) -> None:
        with selected() as (desktop, path, _media):
            configure_return(desktop, path)
            assert desktop.deployment is not None
            fake = {
                "schema": "aspex.manager.system-replicas-complete.v2",
                "transaction_sha256": desktop.deployment["job_sha256"],
                "all_three_replicas_verified": True,
                "worker_closed_successfully": True,
            }
            with directory(path / "output", create=True) as output:
                output.publish("result.json", canonical(fake))
            with (
                patch.object(web, "run_deployment", return_value=fake),
                patch.object(returning, "require_windows"),
                patch.object(returning, "WindowsDirectory", side_effect=directory),
                patch.object(returning, "WindowsCompletedReturnWorker") as native,
                self.assertRaises(ValueError),
            ):
                desktop.perform(request(desktop))
            native.assert_not_called()
            self.assertFalse((path / "job/completed-system-return-attempt.json").exists())
            self.assertTrue(desktop.loading_consumed)

    def test_changed_return_permission_is_rejected_before_any_writer(self) -> None:
        with selected() as (desktop, path, _media):
            permit = configure_return(desktop, path)
            permit.write_bytes(b'{"different":true}\n')
            with (
                patch.object(web, "run_deployment") as write,
                self.assertRaisesRegex(ValueError, "independent return permission differs"),
            ):
                desktop.perform(request(desktop))
            write.assert_not_called()
            self.assertFalse(desktop.v2_attempt_started)

    def test_writer_failure_or_unknown_never_returns_or_reuses_connection(self) -> None:
        for error in (OSError("write failed"), UnconfirmedWorkerExitError(Mock())):
            with self.subTest(error=type(error).__name__), selected() as (desktop, path, _media):
                configure_return(desktop, path)
                with (
                    patch.object(web, "run_deployment", side_effect=error) as write,
                    patch.object(returning, "run") as returned,
                    self.assertRaises(type(error)),
                ):
                    desktop.perform(request(desktop))
                returned.assert_not_called()
                self.assertEqual(write.call_count, 1)
                with self.assertRaisesRegex(ValueError, "already started"):
                    desktop.perform(request(desktop))

    def test_return_unknown_keeps_failed_state_and_cannot_be_reissued(self) -> None:
        with selected() as (desktop, path, media), offline_writer(media):
            configure_return(desktop, path)
            error = UnconfirmedWorkerExitError(Mock())
            with patch.object(returning, "run", side_effect=error) as returned:
                with self.assertRaises(UnconfirmedWorkerExitError):
                    desktop.perform(request(desktop))
                self.assertFalse(desktop.connection_ended)
                self.assertTrue(desktop.loading_consumed)
                with self.assertRaises(ValueError):
                    desktop.perform(request(desktop))
                self.assertEqual(returned.call_count, 1)

    def test_healthy_prepare_keeps_generated_config_and_no_write_or_cancel_authority(self) -> None:
        with fixture.inputs() as (table, originals), tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            base, target = path / "base.sb", path / "target.sb"
            base.write_bytes(fixture.ORIGINAL)
            target.write_bytes(fixture.TARGET)
            image, boot = path / "image.json", path / "boot.json"
            image.write_bytes(b'{"test_image":true}\n')
            boot.write_bytes(b'{"test_boot":true}\n')
            receipt, log = loader_fixture.loader()
            loading = path / "loading"
            loading.mkdir()
            (loading / "load-receipt.json").write_bytes(receipt)
            (loading / "run.jsonl").write_bytes(log)
            bindings = {
                key: value
                for key, value in loader_fixture.bindings().items()
                if key not in CONNECTION_BINDINGS
            }
            bindings.update(
                base_sha256=sha(fixture.ORIGINAL),
                target_sha256=sha(fixture.TARGET),
                physical_profile_sha256=sha(profile_path(17818).read_bytes()),
                transport_source_sha256=source_identity(),
                backup_raw_sha256=fixture.BINDINGS["backup_raw_sha256"],
                predeployment_review_sha256="8" * 64,
            )
            permit = path / "read.json"
            permit.write_bytes(
                canonical(
                    {
                        "schema": "aspex.windows.physical-updater-admission.v1",
                        "operation": "inspect-system-replicas",
                        "connection_binding": "current-loader-connection",
                        "bindings": bindings,
                        "revision": 17818,
                        "nand_id": "adf1001dadf1001d",
                        "chipid": 0x37B00002,
                        "backup_kind": "existing-user-backup",
                        "user_data_drive_writes": False,
                        "complete_system_capacity_capture_authorized": True,
                        "system_replicas_source_sha256": admission.source_identity(),
                        "system_capacity_bytes": fixture.CAPACITY,
                    }
                )
            )
            config = path / "config.json"
            config.write_bytes(
                canonical(
                    {
                        "schema": "aspex.windows.system-replicas-config.v2",
                        "operation": "install",
                        "base_image": str(base),
                        "target_image": str(target),
                        "bindings": bindings,
                        "image_receipt": str(image),
                        "bootstrap_receipt": str(boot),
                    }
                )
            )
            backup = FakeBackup(path / "backup")
            native = ReadBoundary(table, originals, backup)
            with (
                patch.object(admission, "CAPACITY", fixture.CAPACITY),
                patch.object(manager, "require_windows"),
                patch.object(manager, "WindowsDirectory", side_effect=directory),
                patch("tools.windows_existing_backup.ExistingBackupOwner", return_value=backup),
                patch("tools.windows_updater_worker.WindowsReadWorker", return_value=native),
                patch("firmware.compatibility.check", side_effect=fixture.identity),
                patch.object(journal, "validate_target_proof", side_effect=target_proof),
                patch.object(returning, "run") as returned,
            ):
                desktop = web.Desktop(
                    None,
                    deployment_inputs=(config, permit, sha(permit.read_bytes()), path / "backup"),
                    loader_results=loading,
                )
                desktop.output = path
                result = desktop.perform(
                    {
                        **request(desktop, "updater-prepare"),
                        "journal": str(path / "job"),
                        "trace": str(path / "read"),
                    }
                )
            assert isinstance(result, dict) and desktop.deployment is not None
            self.assertEqual(
                desktop.deployment["config"], str((path / "read/deployment-config.json").resolve())
            )
            self.assertEqual(result["deployment_config"], desktop.deployment["config"])
            self.assertIsNone(desktop.deployment_inputs)
            reopened = desktop.perform(
                {
                    "action": "updater-select",
                    "result": str(path / "read/result.json"),
                }
            )
            assert isinstance(reopened, dict)
            self.assertEqual(reopened["transaction"], desktop.deployment)
            self.assertNotIn("admission_selection", reopened)
            with self.assertRaisesRegex(ValueError, "supplied continuation launcher"):
                web.Desktop(None).perform(
                    {
                        "action": "updater-select",
                        "result": str(path / "read/result.json"),
                    }
                )
            self.assertIsNone(desktop.cancellation)
            self.assertFalse(desktop.v2_attempt_started)
            self.assertFalse(result["actual_device_writes"])
            self.assertTrue(native.closed)
            self.assertTrue(
                all(cdb[:2] in (b"\xc0\x05", b"\xc0\x12", b"\xc0\x13") for cdb in native.reads)
            )
            returned.assert_not_called()

    def test_real_restoration_plan_keeps_its_operation_in_gui_selection(self) -> None:
        from dataclasses import replace

        from tests.test_windows_system_replicas_admission import phase_permissions
        from tools.model_deploy_journal import TargetProof
        from tools.windows_system_replicas import execute_replica, prepare

        with materials() as (installed, evidence, _bundle, _history, path):
            # Produce the current installation receipt from the existing real
            # bitwise-NAND fixture, rather than fabricate a completed history.
            media = fixture.Media(installed)
            with directory(path / "job", create=False) as owned:
                transaction = Transaction.open(owned, installed.digest)
                for number in range(1, 4):
                    with directory(path / f"installed-{number}", create=True) as attempt:
                        execute_replica(
                            transaction,
                            attempt,
                            media.new_owner(attempt),
                            attempt=f"{number:032x}",
                        )
                current = manager.completion(transaction)
                current.update(permit_sha256="6" * 64, worker_closed_successfully=True)
            current_raw = canonical(current)
            bindings = {
                **fixture.BINDINGS,
                "full_capture_sha256": sha(current_raw),
                "original_replica_receipt_sha256": sha(evidence.original_replica_receipt),
                "target_proof_sha256": sha(evidence.image_receipt),
            }
            restored = prepare(
                fixture.TARGET,
                fixture.ORIGINAL,
                installed.table,
                dict(installed.after),
                original_sb=fixture.ORIGINAL,
                originals=dict(installed.originals),
                operation="restore-original",
                input_bindings=bindings,
            )
            with directory(path / "restore-job", create=True) as owned:
                restored_tx = Transaction.create(owned, restored)
                history = (restored_tx.state.raw,)
            model = json.loads(evidence.model_qualification)
            model.update(
                operation="restore-original",
                base_sb_sha256=sha(restored.base),
                target_sb_sha256=sha(restored.target),
                before_full_sha256=admission._hashes(restored.before),
                after_full_sha256=admission._hashes(restored.after),
            )
            for cursor, row in enumerate(model["stages"]):
                phase = restored.phase(cursor, "1" * 64, pending=True)
                row.update(
                    target_full_sha256=sha(phase.target),
                    protected_peer_full_sha256=admission._hashes(phase.peers),
                )
            restored_evidence = replace(
                evidence,
                model_qualification=canonical(model),
                current_image_receipt=current_raw,
            )
            raw, _ = phase_permissions(restored, history, restored_evidence, path / "restored")
            outer = json.loads(raw)
            outer["operation"] = "restore-original"
            for item in outer["phases"]:
                phase_permission = json.loads(bytes.fromhex(item["permit_hex"]))
                phase_permission["operation"] = "restore-original"
                phase_raw = canonical(phase_permission)
                item.update(permit_hex=phase_raw.hex(), sha256=sha(phase_raw))
            raw = canonical(outer)
            config, permit = manager_inputs(restored, restored_evidence, raw, path)
            loading = path / "loading"
            loading.mkdir()
            (loading / "load-receipt.json").write_bytes(evidence.loader_receipt)
            (loading / "run.jsonl").write_bytes(evidence.loader_log)

            def original_proof(
                target: bytes, _identity: object, proof: TargetProof, **kwargs: object
            ) -> None:
                self.assertEqual(target, fixture.ORIGINAL)
                self.assertEqual(
                    proof, TargetProof(evidence.image_receipt, evidence.bootstrap_receipt)
                )
                self.assertEqual(kwargs.get("context"), "windows")
                self.assertEqual(kwargs.get("predeployment_review_sha256"), "8" * 64)

            with (
                patch.object(web, "WindowsDirectory", side_effect=directory),
                patch.object(admission, "validate_target_proof", side_effect=original_proof),
                patch.object(web, "run_deployment") as writer,
            ):
                desktop = web.Desktop(
                    None,
                    deployment_inputs=(config, permit, sha(raw), path / "backup"),
                    loader_results=loading,
                    deployment_transaction=(path / "restore-job", restored.digest),
                )
            writer.assert_not_called()
            assert desktop.deployment is not None
            self.assertEqual(desktop.deployment["operation"], "restore-original")
            selected_operation = cast(dict[str, str], desktop.snapshot()["deployment"])
            self.assertEqual(selected_operation["operation"], "restore-original")
            self.assertEqual(selected_operation["job_sha256"], restored.digest)
