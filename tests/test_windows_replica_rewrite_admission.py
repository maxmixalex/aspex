"""New recovery proof selection: no physical activation and no V1 permission reuse."""

from __future__ import annotations

import json
import struct
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from aspex_manager import replica_recovery as manager
from finalizer.windows_output import _Pipe
from tests import test_manager_updater_diagnostic as diagnostic_tests
from tests.test_deployment_return import loader
from tests.test_finalizer_windows_output import WorkerPipe
from tests.test_preparation_cancel import ENDPOINT, fixture
from tools import windows_replica_rewrite_admission as admission
from tools import windows_replica_rewrite_native as native
from tools.model_deploy_journal import canonical, sha
from tools.windows_replica_rewrite import RecoveryPlan
from tools.windows_updater import logical_table
from tools.windows_updater_worker import WindowsReadWorker


@contextmanager
def materials() -> Iterator[tuple[bytes, admission.Evidence, RecoveryPlan]]:
    with fixture(current=True) as (record, _media, base, _target, path, _old_permit):
        record.append("intent")
        bindings = json.loads(record.job.data)["bindings"]
        diag, config, review, previous = diagnostic_tests.HealthyAdmissionTests().documents(
            path, record.job.digest, record.state.digest, bindings, capacity=True
        )
        receipt, log = loader()
        prefix = base.ljust(admission.PREFIX, b"\xff")
        full = {
            tag: prefix + bytes([tag]) * (admission.CAPACITY - len(prefix))
            for tag in (0x70, 0x50, 0x60)
        }
        table = struct.pack(">H", 3) + b"".join(
            struct.pack(">BBBQ", tag, 1, tag, admission.CAPACITY) for tag in (0x70, 0x60, 0x50)
        )
        input_receipt = b'{"synthetic_full_capacity_source":true}\n'
        inputs = {
            "original_raw_sha256": bindings["backup_raw_sha256"],
            "full_capacity_input_receipt_sha256": sha(input_receipt),
            "model_binary_sha256": "7" * 64,
            "model_source_lock_sha256": "8" * 64,
        }
        replicas = {
            f"{tag:02x}": {"image_sha256": sha(base), "old_preimage_bytes": admission.PREFIX}
            for tag in full
        }
        for replica in replicas.values():
            replica["image_bytes"] = len(base)
        plan = RecoveryPlan(
            canonical(
                {
                    "old_job_sha256": record.job.digest,
                    "old_state_sha256": record.state.digest,
                    "input_bindings": inputs,
                    "replicas": replicas,
                }
            ),
            table,
            full[0x70],
            ((0x50, full[0x50]), (0x60, full[0x60])),
            logical_table(table),
        )
        capture_records = []
        files: list[tuple[str, bytes]] = []
        for tag in (0x50, 0x60):
            data, tail = full[tag], full[tag][admission.PREFIX :]
            name, tail_name = f"system-{tag:02x}-capacity.bin", f"system-{tag:02x}-tail.bin"
            files.extend(((name, data), (tail_name, tail)))
            capture_records.append(
                {
                    "tag": tag,
                    "capacity_bytes": admission.CAPACITY,
                    "prefix_verified_bytes": admission.PREFIX,
                    "expected_prefix_sha256": sha(prefix),
                    "observed_prefix_sha256": sha(prefix),
                    "tail_bytes": len(tail),
                    "tail_sha256": sha(tail),
                    "tail_has_prior_baseline": False,
                    "capacity_sha256": sha(data),
                    "capacity_file": name,
                    "tail_file": tail_name,
                }
            )
        capacity = canonical(
            {
                "schema": "aspex.windows.healthy-system-capacity-capture.v1",
                "success": True,
                "complete_capacities_captured": True,
                "healthy_prefixes_verified": True,
                "worker_closed_successfully": True,
                "actual_device_writes": False,
                "return_command_sent": False,
                "journal_state_changed": False,
                "drive70_read": False,
                "tail_has_prior_baseline": False,
                "capacity_bytes": admission.CAPACITY,
                "prefix_verified_bytes": admission.PREFIX,
                "endpoint": asdict(ENDPOINT),
                "storage_identity_sha256": bindings["storage_identity_sha256"],
                "logical_table_sha256": sha(table),
                "job_sha256": record.job.digest,
                "state_sha256": record.state.digest,
                "permit_sha256": sha(diag),
                "source_sha256": json.loads(diag)["diagnostic_source_sha256"],
                "previous_diagnostic_sha256": sha(previous),
                "replicas": capture_records,
            }
        )
        model = {
            "schema": admission.MODEL_SCHEMA,
            "model_binary_sha256": "7" * 64,
            "model_source_lock_sha256": "8" * 64,
            "original_raw_sha256": bindings["backup_raw_sha256"],
            "original_sb_sha256": sha(base),
            "selected_tag": 0x70,
            "protected_tags": [0x50, 0x60],
            "capacity_bytes": admission.CAPACITY,
            "target_full_sha256": sha(plan.target),
            "peer_full_sha256": {f"{tag:02x}": sha(data) for tag, data in plan.peers},
            "programmed_sectors": 3648,
            "model_exit_code": 0,
            "unexplained_outside_changed_pages": [],
            "physical_acceptance_proven": False,
            "physical_write_authorized": False,
            "model_limitations": ["No physical ECC or ROM boot qualification"],
        }
        for name in (
            "actual_sequence_completed",
            "erase_confirmed_by_full_read",
            "target_full_readback_matches",
            "protected_peers_full_readback_match",
            "original_inputs_unchanged",
            "outside_scope_review_passed",
        ):
            model[name] = True
        for name in (
            "source_rewrite_sha256",
            "updater_sha256",
            "decoded_seed_sha256",
            "model_run_sha256",
            "readback_receipt_sha256",
            "baseline_receipt_sha256",
            "scope_evidence_sha256",
            "closed_nand_sha256",
        ):
            model[name] = "9" * 64
        input_receipt = canonical(
            {
                "schema": "aspex.windows.original-system-replica-input.v1",
                "selected_tag": 112,
                "original_raw_sha256": bindings["backup_raw_sha256"],
                "decoded_seed_sha256": model["decoded_seed_sha256"],
                "original_sb_sha256": sha(base),
                "original_sb_bytes": len(base),
                "target_full_sha256": sha(plan.target),
                "capacity_bytes": admission.CAPACITY,
                "known_prefix_sha256": sha(plan.target[: admission.PREFIX]),
                "known_prefix_bytes": admission.PREFIX,
                "baseline_receipt_sha256": model["baseline_receipt_sha256"],
                "capacity_result_sha256": sha(capacity),
                "peer_full_sha256": model["peer_full_sha256"],
                "tail_has_prior_physical_baseline": False,
            }
        )
        inputs["full_capacity_input_receipt_sha256"] = sha(input_receipt)
        plan_record = json.loads(plan.raw)
        plan_record["input_bindings"] = inputs
        plan = replace(plan, raw=canonical(plan_record))
        evidence = admission.Evidence(
            config,
            review,
            receipt,
            log,
            diag,
            previous,
            capacity,
            canonical(model),
            input_receipt,
            tuple(files),
        )
        permit = {
            "schema": admission.SCHEMA,
            "operation": "restore-original-system-replica",
            "recovery_authorized": True,
            "revision": 17818,
            "selected_tag": 0x70,
            "protected_tags": [0x50, 0x60],
            "capacity_bytes": admission.CAPACITY,
            "return_command_permitted": False,
            "v1_write_permission_reused": False,
            "source_sha256": admission.source_identity(),
            "plan_sha256": plan.digest,
            "target_full_sha256": sha(plan.target),
            "peer_full_sha256": {f"{tag:02x}": sha(data) for tag, data in plan.peers},
            "config_sha256": sha(config),
            "owner_exit_review_sha256": sha(review),
            "loader_receipt_sha256": sha(receipt),
            "loader_log_sha256": sha(log),
            "previous_diagnostic_sha256": sha(previous),
            "full_capacity_input_receipt_sha256": sha(input_receipt),
            "diagnostic_permit_sha256": sha(diag),
            "historical_diagnostic_source_sha256": json.loads(diag)["diagnostic_source_sha256"],
            "capacity_result_sha256": sha(capacity),
            "model_qualification_sha256": sha(evidence.model_qualification),
            "job_sha256": record.job.digest,
            "state_sha256": record.state.digest,
            "endpoint": asdict(ENDPOINT),
            "storage_identity_sha256": bindings["storage_identity_sha256"],
            "attempt": "a" * 32,
            "output_directory": str(path / "recovery-attempt"),
        }
        yield canonical(permit), evidence, plan


class RecoveryAdmissionTests(unittest.TestCase):
    def test_valid_admission_reaches_only_the_fake_existing_worker_owner(self) -> None:
        with materials() as (raw, evidence, plan):
            selected = admission.inspect(raw, sha(raw), evidence, plan)
            selected.validate_bound(plan, ENDPOINT, selected.storage_identity_sha256, "a" * 32)
            directory = Mock()
            directory.names.return_value = (".lock",)
            check, trace = Mock(), Mock()
            with patch.object(WindowsReadWorker, "__init__") as opening:
                native.WindowsReplicaRewriteWorker(
                    plan, admission=selected, directory=directory, source_check=check, trace=trace
                )
                opening.assert_called_once_with(selected.endpoint, trace)
                check.assert_called_once()

    def test_v1_old_read_scope_or_changed_independent_permission_is_rejected(self) -> None:
        with materials() as (raw, evidence, plan):
            with self.assertRaises(ValueError):
                admission.inspect(raw, "0" * 64, evidence, plan)
            for key, value in (
                ("schema", "aspex.windows.transaction-admission.v1"),
                ("operation", "capture-healthy-system-capacities"),
                ("capacity_bytes", admission.PREFIX),
                ("capacity_bytes", True),
                ("selected_tag", 0x60),
                ("protected_tags", [0x70, 0x60]),
                ("source_sha256", "0" * 64),
                ("return_command_permitted", True),
                ("v1_write_permission_reused", True),
                ("state_sha256", "a" * 64),
                ("plan_sha256", "b" * 64),
                ("storage_identity_sha256", "c" * 64),
                ("attempt", "../old"),
            ):
                doc = json.loads(raw)
                doc[key] = value
                changed = canonical(doc)
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    admission.inspect(changed, sha(changed), evidence, plan)

    def test_missing_or_changed_model_and_capacity_documents_cannot_activate(self) -> None:
        with materials() as (raw, evidence, plan):
            for changed in (b"", b"{}"):
                for altered in (
                    replace(evidence, model_qualification=changed),
                    replace(evidence, capacity_result=changed),
                    replace(evidence, diagnostic_permit=changed),
                    replace(evidence, owner_review=changed),
                    replace(evidence, loader_log=changed),
                    replace(evidence, input_receipt=changed),
                ):
                    with self.assertRaises(ValueError):
                        admission.inspect(raw, sha(raw), altered, plan)

    def test_rebound_model_booleans_do_not_substitute_for_actual_complete_scope(self) -> None:
        with materials() as (raw, evidence, plan):
            for key, value in (
                ("erase_confirmed_by_full_read", False),
                ("outside_scope_review_passed", False),
                ("target_full_readback_matches", False),
                ("protected_peers_full_readback_match", False),
                ("model_exit_code", -24),
                ("model_exit_code", False),
                ("programmed_sectors", True),
                ("capacity_bytes", admission.PREFIX),
                ("unexplained_outside_changed_pages", [12354]),
                ("scope_evidence_sha256", "0" * 64),
                ("original_raw_sha256", "0" * 64),
                ("target_full_sha256", "0" * 64),
                ("physical_acceptance_proven", True),
                ("model_limitations", []),
            ):
                doc = json.loads(evidence.model_qualification)
                doc[key] = value
                changed_model = canonical(doc)
                permit = json.loads(raw)
                permit["model_qualification_sha256"] = sha(changed_model)
                changed = canonical(permit)
                with self.subTest(key=key), self.assertRaises(ValueError):
                    admission.inspect(
                        changed,
                        sha(changed),
                        replace(evidence, model_qualification=changed_model),
                        plan,
                    )

    def test_unclosed_or_different_capacity_session_and_extra_drive_are_rejected(self) -> None:
        with materials() as (raw, evidence, plan):
            for key, value in (
                ("worker_closed_successfully", False),
                ("actual_device_writes", True),
                ("journal_state_changed", True),
                ("drive70_read", True),
                ("state_sha256", "0" * 64),
                ("storage_identity_sha256", "0" * 64),
                ("tail_has_prior_baseline", True),
                ("capacity_bytes", admission.PREFIX),
                ("replicas", json.loads(evidence.capacity_result)["replicas"] * 2),
            ):
                doc = json.loads(evidence.capacity_result)
                doc[key] = value
                result = canonical(doc)
                permit = json.loads(raw)
                permit["capacity_result_sha256"] = sha(result)
                changed = canonical(permit)
                with self.subTest(key=key), self.assertRaises(ValueError):
                    admission.inspect(
                        changed, sha(changed), replace(evidence, capacity_result=result), plan
                    )

    def test_completed_capture_source_is_separate_from_current_recovery_source(self) -> None:
        from aspex_manager import updater_diagnostic as diagnostic

        with materials() as (raw, evidence, plan):
            historical = json.loads(evidence.diagnostic_permit)["diagnostic_source_sha256"]
            # A later Manager source cannot use an old permit to issue reads.
            with patch.object(diagnostic, "source_identity", return_value="e" * 64):
                with self.assertRaises(ValueError):
                    diagnostic.select(
                        evidence.diagnostic_permit,
                        sha(evidence.diagnostic_permit),
                        evidence.config,
                        evidence.owner_review,
                        evidence.loader_receipt,
                        evidence.loader_log,
                        evidence.previous_diagnostic,
                    )
                # The new independent recovery permission explicitly names the
                # old source as historical evidence, while pinning new source.
                selected = admission.inspect(raw, sha(raw), evidence, plan)
                self.assertEqual(selected.plan, plan)
                changed = json.loads(raw)
                changed["historical_diagnostic_source_sha256"] = "e" * 64
                changed_raw = canonical(changed)
                with self.assertRaises(ValueError):
                    admission.inspect(changed_raw, sha(changed_raw), evidence, plan)
            self.assertNotEqual(historical, "e" * 64)

    def test_actual_tail_file_full_file_and_names_are_checked(self) -> None:
        with materials() as (raw, evidence, plan):
            files = dict(evidence.capacity_files)
            for name in ("system-50-tail.bin", "system-60-capacity.bin"):
                changed_files = {**files, name: files[name][:-1] + b"x"}
                with self.subTest(name=name), self.assertRaises(ValueError):
                    admission.inspect(
                        raw,
                        sha(raw),
                        replace(evidence, capacity_files=tuple(changed_files.items())),
                        plan,
                    )
            with self.assertRaises(ValueError):
                admission.inspect(
                    raw,
                    sha(raw),
                    replace(evidence, capacity_files=evidence.capacity_files[:-1]),
                    plan,
                )

    def test_parent_and_child_use_the_same_exact_admission(self) -> None:
        with materials() as (raw, evidence, plan):
            selected = admission.inspect(raw, sha(raw), evidence, plan)
            with self.assertRaises(ValueError):
                selected.validate_bound(plan, ENDPOINT, "0" * 64, "a" * 32)
            forged = replace(selected, attempt="b" * 32)
            with self.assertRaises(ValueError):
                forged.validate_bound(plan, ENDPOINT, selected.storage_identity_sha256, "b" * 32)
            pipe = WorkerPipe([b"G"])
            with patch.object(native, "ReplicaStorageApi") as opening:
                with self.assertRaises(SystemExit):
                    native._replica_worker(
                        cast(_Pipe, pipe),
                        ENDPOINT,
                        selected.storage_identity_sha256,
                        plan,
                        "b" * 32,
                        selected,
                    )
                opening.assert_not_called()

    def test_manager_cli_has_explicit_inputs_and_uses_existing_retained_exit_wait(self) -> None:
        names = (
            "permit",
            "config",
            "journal",
            "out",
            "owner-exit-review",
            "loader-results",
            "capacity-results",
            "model-qualification",
            "target-full",
            "input-receipt",
        )
        argv = [word for name in names for word in ("--" + name, name)]
        argv += ["--permit-sha256", "a" * 64]
        with patch.object(manager, "run", return_value={}) as run, patch("builtins.print"):
            self.assertEqual(manager.main(argv), 0)
        self.assertEqual(run.call_args.args[0], Path("permit"))
        self.assertEqual(run.call_args.args[1], "a" * 64)
        from aspex_manager import __main__ as command

        with (
            patch.object(manager, "run", return_value={}) as packaged,
            patch.object(command, "print_json"),
        ):
            self.assertEqual(command.main(["updater-restore-replica", *argv]), 0)
        self.assertEqual(packaged.call_args.args, run.call_args.args)
        from tools.windows_updater_worker import UnconfirmedWorkerExitError

        error = UnconfirmedWorkerExitError(Mock())
        with (
            patch.object(manager, "run", side_effect=error),
            patch("aspex_manager.original_data_backup.wait_for_retained_exit") as waiting,
        ):
            with self.assertRaises(UnconfirmedWorkerExitError):
                manager.main(argv)
        waiting.assert_called_once_with(error)


if __name__ == "__main__":
    unittest.main()
