"""V2 admission/automatic Manager tests; all native device APIs are offline fakes."""

from __future__ import annotations

import json
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from typing import Self, cast
from unittest.mock import Mock, patch

from aspex_manager import system_replicas as manager
from tests import test_windows_system_replicas as fixture
from tests.test_deployment_return import loader
from tests.test_preparation_cancel import ENDPOINT
from tests.test_windows_replica_rewrite import directory
from tools import windows_replica_rewrite_native as native
from tools import windows_system_replicas as v2
from tools import windows_system_replicas_admission as admission
from tools.model_deploy_journal import TargetProof, canonical, sha
from tools.windows_replica_rewrite import Mutation, RecoveryPlan
from tools.windows_system_replicas import SystemPlan, Transaction
from tools.windows_updater_worker import WindowsReadWorker

IDENTITY = b"same actual fixture identity"


def target_proof(target: bytes, _identity: object, proof: TargetProof, **kwargs: object) -> None:
    # The synthetic SB has no private firmware. Exercise the unchanged
    # production proof call boundary; admission itself is never mocked.
    if target != fixture.TARGET or proof != TargetProof(
        b'{"test_image":true}\n', b'{"test_boot":true}\n'
    ):
        raise ValueError("Synthetic fixture target proof differs")
    if kwargs.get("context") != "windows" or kwargs.get("predeployment_review_sha256") != "8" * 64:
        raise ValueError("Windows target proof review was omitted")


def phase_permissions(
    plan: SystemPlan,
    history: tuple[bytes, ...],
    evidence: admission.Evidence,
    output: Path,
) -> tuple[bytes, tuple[bytes, ...]]:
    """Expected future states constrain permissions; never write these as evidence."""
    records: list[dict[str, object]] = []
    permits: list[bytes] = []
    expected = list(history)
    first = admission._history(plan, history)
    receipt = json.loads(evidence.loader_receipt)
    for cursor in range(first.cursor, 3):
        attempt = f"{cursor + 100:032x}"
        prior, pending = admission._pending(
            plan,
            tuple(expected),
            attempt,
            evidence.restart_review if cursor == first.cursor else None,
        )
        phase = plan.phase(cursor, sha(pending), pending=prior.pending)
        fields: dict[str, object] = {
            "schema": admission.SCHEMA,
            "operation": "install",
            "system_write_authorized": True,
            "source_sha256": admission.source_identity(),
            "transaction_sha256": plan.digest,
            "state_sha256": prior.digest,
            "pending_state_sha256": sha(pending),
            "cursor": cursor,
            "selected_tag": phase.selected_tag,
            "target_full_sha256": sha(phase.target),
            "peer_full_sha256": admission._hashes(phase.peers),
            "restart": prior.pending,
            "restart_review_sha256": (
                sha(evidence.restart_review)
                if cursor == first.cursor and evidence.restart_review
                else None
            ),
            "v1_permission_reused": False,
            "return_command_permitted": False,
            "connection_binding": "current-loader-connection",
            "endpoint": asdict(ENDPOINT),
            "storage_identity_sha256": sha(IDENTITY),
            "revision": 17818,
            "predeployment_review_sha256": "8" * 64,
            "fixed_updater_loader_sha256": receipt["loader_sha256"],
            "attempt": attempt,
            "output_directory": str(output / f"phase-{cursor}-{phase.selected_tag:02x}-{attempt}"),
            "backup_bindings": {
                "backup_raw_sha256": fixture.BINDINGS["backup_raw_sha256"],
                "backup_receipt_sha256": "9" * 64,
                "device_instance_sha256": ENDPOINT.instance_sha256,
                "physical_port_sha256": ENDPOINT.port_sha256,
                "storage_identity_sha256": sha(IDENTITY),
                "base_sha256": sha(plan.base),
                "target_sha256": sha(plan.target),
                "predeployment_review_sha256": "8" * 64,
                "physical_profile_sha256": "5" * 64,
            },
        }
        for key in (
            "model_qualification",
            "current_image_receipt",
            "original_replica_receipt",
            "image_receipt",
            "bootstrap_receipt",
            "backup_contract",
            "loader_receipt",
            "loader_log",
        ):
            fields[key + "_sha256"] = sha(getattr(evidence, key))
        raw = canonical(fields)
        permits.append(raw)
        records.append({"sha256": sha(raw), "permit_hex": raw.hex()})
        pending_doc = json.loads(pending)
        result = {
            "schema": "aspex.windows.system-replica-complete.v2",
            "transaction_sha256": plan.digest,
            "state_sha256": sha(pending),
            "attempt": attempt,
            "selected_tag": phase.selected_tag,
            "sequence_complete": True,
            "worker_closed": True,
            "c031_issued": False,
            "target_sha256": sha(phase.target),
            "peer_sha256": admission._hashes(phase.peers),
        }
        complete = canonical(
            {
                "kind": "verified",
                "cursor": cursor + 1,
                "pending": False,
                "attempt": attempt,
                "worker_closed": True,
                "attempt_result_sha256": sha(canonical(result)),
                "attempt_result": result,
                "schema": "aspex.windows.system-replicas-state.v2",
                "plan_sha256": plan.digest,
                "generation": pending_doc["generation"] + 1,
                "previous_sha256": sha(pending),
            }
        )
        expected.extend((pending, complete))
    bundle = canonical(
        {
            "schema": "aspex.windows.system-replicas-transaction-admission.v2",
            "source_sha256": admission.source_identity(),
            "transaction_sha256": plan.digest,
            "initial_state_sha256": first.digest,
            "operation": "install",
            "system_write_authorized": True,
            "v1_permission_reused": False,
            "return_command_permitted": False,
            "phases": records,
            "output_directory": str(output),
        }
    )
    return bundle, tuple(permits)


@contextmanager
def materials() -> Iterator[tuple[SystemPlan, admission.Evidence, bytes, tuple[bytes, ...], Path]]:
    with (
        fixture.inputs() as (table, originals),
        tempfile.TemporaryDirectory() as temp,
        patch.object(admission, "CAPACITY", fixture.CAPACITY),
        patch.object(admission, "check", side_effect=fixture.identity),
        patch.object(admission, "validate_target_proof", side_effect=target_proof),
    ):
        path = Path(temp)
        receipt, log = loader()
        current = canonical(
            {
                "schema": "aspex.windows.single-replica-stock-recovery-result.v1",
                "worker_closed_successfully": True,
                "selected_tag": 0x70,
                "protected_tags": [0x50, 0x60],
                "capacity_bytes": fixture.CAPACITY,
                "target_full_sha256": sha(originals[0x70]),
                "peer_full_sha256": {f"{tag:02x}": sha(originals[tag]) for tag in (0x50, 0x60)},
                "old_journal_changed": False,
                "return_command_sent": False,
                "sequence": {"sequence_complete": True},
                **dict.fromkeys(
                    (
                        "permit_sha256",
                        "model_qualification_sha256",
                        "capacity_result_sha256",
                        "old_job_sha256",
                        "old_state_sha256",
                        "plan_sha256",
                    ),
                    "6" * 64,
                ),
            }
        )
        original_receipt = canonical(
            {
                "schema": "aspex.windows.system-replicas-originals.v2",
                "original_sb_sha256": sha(fixture.ORIGINAL),
                "original_raw_sha256": fixture.BINDINGS["backup_raw_sha256"],
                "logical_table_sha256": sha(table),
                "capacity_bytes": fixture.CAPACITY,
                "replica_sha256": {f"{tag:02x}": sha(data) for tag, data in originals.items()},
                "complete_capacities_preserved": True,
                "source_result_sha256": sha(current),
            }
        )
        image, bootstrap = b'{"test_image":true}\n', b'{"test_boot":true}\n'
        bindings = dict(
            fixture.BINDINGS,
            full_capture_sha256=sha(current),
            original_replica_receipt_sha256=sha(original_receipt),
            target_proof_sha256=sha(image),
        )
        plan = v2.prepare(
            fixture.ORIGINAL,
            fixture.TARGET,
            table,
            originals,
            original_sb=fixture.ORIGINAL,
            originals=originals,
            operation="install",
            input_bindings=bindings,
        )
        with directory(path / "job", create=True) as owned:
            tx = Transaction.create(owned, plan)
            history = (tx.state.raw,)
        model: dict[str, object] = {
            "schema": admission.MODEL_SCHEMA,
            "operation": "install",
            "base_sb_sha256": sha(plan.base),
            "target_sb_sha256": sha(plan.target),
            "original_raw_sha256": bindings["backup_raw_sha256"],
            "logical_table_sha256": sha(table),
            "capacity_bytes": fixture.CAPACITY,
            "order": list(v2.ORDER),
            "before_full_sha256": admission._hashes(plan.before),
            "after_full_sha256": admission._hashes(plan.after),
            "original_full_sha256": admission._hashes(plan.originals),
            "growth_replacements": {},
            "growth_review_sha256": None,
            "physical_acceptance_proven": False,
            "physical_write_authorized": False,
            "model_limitations": ["Synthetic test, no physical ECC or ROM claim"],
            **dict.fromkeys(
                (
                    "model_binary_sha256",
                    "model_source_lock_sha256",
                    "source_rewrite_sha256",
                    "updater_sha256",
                    "decoded_seed_sha256",
                ),
                "7" * 64,
            ),
        }
        stages = []
        for cursor, tag in enumerate(v2.ORDER):
            phase = plan.phase(cursor, "1" * 64, pending=True)
            stages.append(
                {
                    "selected_tag": tag,
                    "target_full_sha256": sha(phase.target),
                    "protected_peer_full_sha256": admission._hashes(phase.peers),
                    "programmed_sectors": fixture.CAPACITY // 2048,
                    "model_exit_code": 0,
                    "unexplained_outside_changed_pages": [],
                    **dict.fromkeys(
                        (
                            "actual_sequence_completed",
                            "erase_confirmed_by_full_read",
                            "target_full_readback_matches",
                            "protected_peers_full_readback_match",
                            "original_inputs_unchanged",
                            "outside_scope_review_passed",
                        ),
                        True,
                    ),
                    **dict.fromkeys(
                        (
                            "model_run_sha256",
                            "readback_receipt_sha256",
                            "scope_evidence_sha256",
                            "closed_nand_sha256",
                        ),
                        "7" * 64,
                    ),
                }
            )
        model["stages"] = stages
        evidence = admission.Evidence(
            canonical(model),
            current,
            original_receipt,
            image,
            bootstrap,
            receipt,
            log,
            canonical(
                {
                    "revision": 17818,
                    "connection_binding": "current-loader-connection",
                    "backup_kind": "existing-user-backup",
                }
            ),
        )
        bundle, _ = phase_permissions(plan, history, evidence, path / "output")
        yield plan, evidence, bundle, history, path


class FakeBackup:
    verified = False

    def __init__(self, _path: Path) -> None:
        self.verified = False

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        pass

    def check(self) -> None:
        if not self.verified:
            raise OSError("Backup verification was omitted")

    def verify_admitted(
        self, _contract: dict[str, object], bindings: dict[str, str]
    ) -> dict[str, object]:
        self.verified = True
        return {"raw_sha256": bindings["backup_raw_sha256"]}


class FakeWorker:
    def __init__(
        self,
        plan: RecoveryPlan,
        media: fixture.Media,
        *,
        selected: admission.Admission,
        owned: object,
        check: object,
        pending_check: object,
    ) -> None:
        selected.validate_bound(plan, ENDPOINT, sha(IDENTITY), selected.attempt)
        self.media = media.new_owner(owned)  # type: ignore[arg-type]
        self.guard = native.NativeSequence(plan, selected.attempt)
        self.check, self.pending_check = cast(Mock, check), cast(Mock, pending_check)
        self._failed = False
        self.closed = False

    def endpoints(self) -> tuple[object, ...]:
        return (ENDPOINT,)

    def open(self, _endpoint: object) -> int:
        return 1

    def identity(self, _handle: int) -> bytes:
        return IDENTITY

    def read(self, _handle: int, cdb: bytes, length: int) -> bytes:
        self.check()
        return self.guard.read(cdb, length, self.media.read)

    def mutate(self, _handle: int, mutation: Mutation) -> None:
        self.check()
        self.pending_check()
        self.guard.take_mutation(mutation.raw)
        self.media.mutate(mutation)
        self.guard.mutation_completed()

    def finish(self, _handle: int) -> None:
        self.guard.finish()

    def close(self, _handle: int) -> None:
        self.media.close()
        self.closed = True

    def abort(self) -> None:
        self.media.close()
        self.closed = True


def manager_inputs(
    plan: SystemPlan,
    evidence: admission.Evidence,
    bundle: bytes,
    path: Path,
) -> tuple[Path, Path]:
    source = path / "inputs"
    source.mkdir()
    document: dict[str, object] = {
        "schema": "aspex.windows.system-replicas-config.v2",
        "transaction_sha256": plan.digest,
    }
    for name in (
        "model_qualification",
        "current_image_receipt",
        "original_replica_receipt",
        "image_receipt",
        "bootstrap_receipt",
        "backup_contract",
    ):
        file = source / (name + ".json")
        file.write_bytes(getattr(evidence, name))
        document[name] = str(file)
    config, permit = source / "config.json", source / "permit.json"
    config.write_bytes(canonical(document))
    permit.write_bytes(bundle)
    return config, permit


class V2AdmissionTests(unittest.TestCase):
    def test_valid_phase_and_independent_parent_gate(self) -> None:
        with materials() as (plan, evidence, raw, history, path):
            bundle = admission.inspect_bundle(raw, sha(raw), plan, history)
            data, digest = bundle.phase_permits[0]
            selected = admission.inspect(data, digest, evidence, plan, history)
            selected.validate_bound(selected.plan, ENDPOINT, sha(IDENTITY), selected.attempt)
            with directory(path / "attempt", create=True) as attempt:
                with patch.object(WindowsReadWorker, "__init__") as opening:
                    native.WindowsReplicaRewriteWorker(
                        selected.plan,
                        admission=selected,
                        directory=attempt,
                        source_check=Mock(),
                        pending_check=Mock(),
                        trace=Mock(),
                    )
                    opening.assert_called_once()

    def test_phase_cannot_use_changed_state_or_incomplete_model(self) -> None:
        with materials() as (plan, evidence, raw, history, _path):
            bundle = admission.inspect_bundle(raw, sha(raw), plan, history)
            data, _digest = bundle.phase_permits[0]
            for field, wrong in (
                ("pending_state_sha256", "f" * 64),
                ("selected_tag", 0x60),
                ("cursor", True),
                ("target_full_sha256", "f" * 64),
            ):
                bad = json.loads(data)
                bad[field] = wrong
                encoded = canonical(bad)
                with self.subTest(field=field), self.assertRaises(ValueError):
                    admission.inspect(encoded, sha(encoded), evidence, plan, history)
            model = json.loads(evidence.model_qualification)
            model["stages"][2]["erase_confirmed_by_full_read"] = False
            changed = replace(evidence, model_qualification=canonical(model))
            bad = json.loads(data)
            bad["model_qualification_sha256"] = sha(changed.model_qualification)
            encoded = canonical(bad)
            with self.assertRaises(ValueError):
                admission.inspect(encoded, sha(encoded), changed, plan, history)

    def test_loader_and_complete_target_proof_are_not_skipped(self) -> None:
        with materials() as (plan, evidence, raw, history, _path):
            bundle = admission.inspect_bundle(raw, sha(raw), plan, history)
            data, _ = bundle.phase_permits[0]
            changed = replace(evidence, loader_log=evidence.loader_log + b"{}\n")
            bad = json.loads(data)
            bad["loader_log_sha256"] = sha(changed.loader_log)
            encoded = canonical(bad)
            with self.assertRaises(ValueError):
                admission.inspect(encoded, sha(encoded), changed, plan, history)
            changed = replace(evidence, bootstrap_receipt=b'{"wrong":true}\n')
            bad = json.loads(data)
            bad["bootstrap_receipt_sha256"] = sha(changed.bootstrap_receipt)
            encoded = canonical(bad)
            with self.assertRaises(ValueError):
                admission.inspect(encoded, sha(encoded), changed, plan, history)

    def test_old_v1_and_single70_permissions_cannot_activate_v2(self) -> None:
        with materials() as (plan, evidence, raw, history, _path):
            for schema in (
                "aspex.windows.deployment-admission.v1",
                "aspex.windows.single-replica-stock-recovery-permit.v1",
            ):
                bad = json.loads(raw)
                bad["schema"] = schema
                encoded = canonical(bad)
                with self.subTest(schema=schema), self.assertRaises(ValueError):
                    admission.inspect_bundle(encoded, sha(encoded), plan, history)
            selected = admission.inspect(
                *admission.inspect_bundle(raw, sha(raw), plan, history).phase_permits[0],
                evidence,
                plan,
                history,
            )
            with patch.object(WindowsReadWorker, "__init__") as opening:
                with self.assertRaises(ValueError):
                    native.WindowsReplicaRewriteWorker(
                        selected.plan,
                        admission=selected,
                        directory=Mock(),
                        source_check=Mock(),
                        trace=Mock(),
                    )
                opening.assert_not_called()

    def test_manager_runs_all_three_permitted_phases_without_extra_confirmation(self) -> None:
        with materials() as (plan, evidence, bundle, _history, path):
            config, permit = manager_inputs(plan, evidence, bundle, path)
            media = fixture.Media(plan)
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
                    self.assertTrue(workers[-1].closed)
                workers.append(worker)
                return worker

            with (
                patch.object(manager, "require_windows"),
                patch.object(manager, "WindowsDirectory", side_effect=directory),
                patch("tools.windows_existing_backup.ExistingBackupOwner", FakeBackup),
                patch.object(manager, "open_native_v2", side_effect=create),
            ):
                result = manager.run(
                    config,
                    permit,
                    sha(bundle),
                    path / "backup",
                    path / "job",
                    path / "output",
                    job_sha256=plan.digest,
                    loader_receipt=evidence.loader_receipt,
                    loader_log=evidence.loader_log,
                )
            self.assertTrue(result["all_three_replicas_verified"])
            self.assertEqual(len(workers), 3)
            self.assertTrue(all(worker.closed for worker in workers))
            self.assertEqual(
                [tag for kind, tag, _ in media.mutations if kind == "erase"], [0x70, 0x60, 0x50]
            )
            with directory(path / "job", create=False) as owned:
                actual = Transaction.open(owned, plan.digest)
                self.assertEqual(actual.state.cursor, 3)
                self.assertFalse(actual.state.pending)

    def test_child_and_storage_api_independently_reject_substituted_v2_admission(self) -> None:
        from finalizer.windows_output import _Pipe
        from tests.test_finalizer_windows_output import WorkerPipe
        from tools.windows_updater import StorageApi

        with materials() as (plan, evidence, raw, history, _path):
            selected = admission.inspect(
                *admission.inspect_bundle(raw, sha(raw), plan, history).phase_permits[0],
                evidence,
                plan,
                history,
            )
            forged = replace(selected, pending_raw=b"{}")
            with patch.object(StorageApi, "__init__") as dll:
                with self.assertRaises(ValueError):
                    native.ReplicaStorageApi(forged)
                dll.assert_not_called()
            pipe = WorkerPipe([b"G"])
            with patch.object(native, "ReplicaStorageApi") as opening:
                with self.assertRaises(SystemExit):
                    native._replica_worker(
                        cast(_Pipe, pipe),
                        ENDPOINT,
                        sha(IDENTITY),
                        selected.plan,
                        selected.attempt,
                        forged,
                    )
                opening.assert_not_called()

    def test_parent_refuses_first_mutation_until_pending_is_actually_durable(self) -> None:
        from tools.windows_replica_rewrite import IntentChain

        with materials() as (plan, evidence, raw, history, path):
            selected = admission.inspect(
                *admission.inspect_bundle(raw, sha(raw), plan, history).phase_permits[0],
                evidence,
                plan,
                history,
            )
            with (
                directory(path / "job", create=False) as job,
                directory(path / "attempt", create=True) as attempt,
            ):
                transaction = Transaction.open(job, plan.digest)
                with patch.object(WindowsReadWorker, "__init__"):
                    worker = native.WindowsReplicaRewriteWorker(
                        selected.plan,
                        admission=selected,
                        directory=attempt,
                        source_check=lambda: selected.check_source(transaction),
                        pending_check=lambda: selected.check_source(
                            transaction, require_pending=True
                        ),
                        trace=Mock(),
                    )
                attempt.publish("plan.json", selected.plan.raw)
                attempt.publish(
                    "attempt.json",
                    canonical(
                        {
                            "attempt": selected.attempt,
                            "plan_sha256": selected.plan.digest,
                        }
                    ),
                )
                mutation = IntentChain(selected.plan, selected.attempt).next()
                attempt.publish("intent-00000000.json", mutation.raw)
                with (
                    patch.object(worker, "_require"),
                    patch.object(worker, "_shutdown"),
                    patch.object(worker, "_exchange") as exchange,
                ):
                    with self.assertRaises(ValueError):
                        worker.mutate(1, mutation)
                    exchange.assert_not_called()
                self.assertEqual(transaction.state.generation, 0)
                self.assertFalse(transaction.state.pending)

    def test_transaction_bundle_requires_all_phases_and_one_connection(self) -> None:
        with materials() as (plan, _evidence, raw, history, _path):
            for change in ("missing", "order", "connection"):
                bundle = json.loads(raw)
                if change == "missing":
                    bundle["phases"].pop()
                else:
                    phase = json.loads(bytes.fromhex(bundle["phases"][1]["permit_hex"]))
                    if change == "order":
                        phase["selected_tag"] = 0x70
                    else:
                        phase["endpoint"]["port_sha256"] = "f" * 64
                    encoded = canonical(phase)
                    bundle["phases"][1] = {"sha256": sha(encoded), "permit_hex": encoded.hex()}
                encoded_bundle = canonical(bundle)
                with self.subTest(change=change), self.assertRaises(ValueError):
                    admission.inspect_bundle(encoded_bundle, sha(encoded_bundle), plan, history)

    def test_unknown_close_keeps_owners_pending_and_never_starts_next_replica(self) -> None:
        from aspex_manager import ownership
        from tools.windows_updater_worker import UnconfirmedWorkerExitError

        with materials() as (plan, evidence, bundle, _history, path):
            config, permit = manager_inputs(plan, evidence, bundle, path)
            media = fixture.Media(plan)
            workers: list[FakeWorker] = []
            supervisor = Mock()
            supervisor.confirm_exit.return_value = False
            error = UnconfirmedWorkerExitError(supervisor)

            def create(phase: RecoveryPlan, **values: object) -> FakeWorker:
                worker = FakeWorker(
                    phase,
                    media,
                    selected=cast(admission.Admission, values["admission"]),
                    owned=values["directory"],
                    check=values["source_check"],
                    pending_check=values["pending_check"],
                )
                workers.append(worker)
                return worker

            self.assertFalse(ownership._RETAINED_DEPLOYMENTS)
            try:
                with (
                    patch.object(manager, "require_windows"),
                    patch.object(manager, "WindowsDirectory", side_effect=directory),
                    patch("tools.windows_existing_backup.ExistingBackupOwner", FakeBackup),
                    patch.object(manager, "open_native_v2", side_effect=create),
                    patch.object(FakeWorker, "close", side_effect=error) as close,
                    patch.object(FakeWorker, "abort") as abort,
                ):
                    with self.assertRaises(UnconfirmedWorkerExitError):
                        manager.run(
                            config,
                            permit,
                            sha(bundle),
                            path / "backup",
                            path / "job",
                            path / "output",
                            job_sha256=plan.digest,
                            loader_receipt=evidence.loader_receipt,
                            loader_log=evidence.loader_log,
                        )
                    close.assert_called_once()
                    abort.assert_not_called()
                self.assertEqual(len(workers), 1)
                self.assertEqual(len(ownership._RETAINED_DEPLOYMENTS), 1)
                retained = ownership._RETAINED_DEPLOYMENTS[0]
                job = retained.resources[1]
                assert hasattr(job, "read")
                state = json.loads(job.read("state-00000001.json"))
                self.assertTrue(state["pending"])
                self.assertEqual(state["cursor"], 0)
                self.assertFalse(ownership.confirm_retained_exit(error))
                self.assertEqual(len(ownership._RETAINED_DEPLOYMENTS), 1)
                supervisor.confirm_exit.return_value = True
                self.assertTrue(ownership.confirm_retained_exit(error))
            finally:
                for item in list(ownership._RETAINED_DEPLOYMENTS):
                    item.stack.close()
                    ownership._RETAINED_DEPLOYMENTS.remove(item)
