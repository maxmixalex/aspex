"""Manager ownership bridge for prepared V2 full-replica lifecycle jobs.

The durable transaction engine is complete. Physical activation deliberately
requires a separately reviewed V2 native admission, never a V1/single70 permit.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING

from aspex_manager import ownership
from tools.model_deploy_journal import JournalDirectory, canonical, sha
from tools.windows_system_replicas import (
    OwnedTransport,
    SystemPlan,
    Transaction,
    execute_replica,
    open_native_v2,
)
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater_worker import UnconfirmedWorkerExitError

if TYPE_CHECKING:
    from tools.windows_replica_rewrite import Mutation
    from tools.windows_replica_rewrite_native import WindowsReplicaRewriteWorker


def prepare(plan: SystemPlan, path: Path) -> dict[str, object]:
    """Publish every complete original/current/target image before any device use."""
    require_windows()
    with WindowsDirectory(path, create=True) as directory:
        transaction = Transaction.create(directory, plan)
        return {
            "schema": "aspex.manager.system-replicas-prepared.v2",
            "transaction_sha256": transaction.plan.digest,
            "state_sha256": transaction.state.digest,
            "directory": str(path.resolve()),
            "complete_original_capacities_preserved": True,
            "actual_device_writes": False,
            "physical_execution_authorized": False,
        }


def execute_owned(
    transaction: Transaction,
    *,
    owners: ExitStack,
    retained: tuple[object, ...],
    attempt_directory: JournalDirectory,
    transport_factory: Callable[[], OwnedTransport],
    attempt: str,
    restart_admission_sha256: str | None = None,
    previous_worker_exit_sha256: str | None = None,
) -> dict[str, object]:
    """One admitted phase, using the existing retained-owner shutdown contract.

    The Windows frontend must validate the phase admission before supplying its
    native factory. This function never accepts a CDB, payload or worker PID.
    """
    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("Wait for confirmed exit of the retained USB worker")
    transaction.check(deep=True)
    # Do not open a new native owner for a repeated attempt or unadmitted restart.
    if transaction.state.cursor == 3:
        raise ValueError("All system replicas are already verified")
    if transaction.state.pending != (restart_admission_sha256 is not None):
        raise ValueError("Interrupted V2 phase requires independent restart admission")
    if transaction.state.pending != (previous_worker_exit_sha256 is not None):
        raise ValueError("Previous V2 native worker closure proof is required")
    transaction.preview_begin(
        attempt,
        restart_admission_sha256=restart_admission_sha256,
        previous_worker_exit_sha256=previous_worker_exit_sha256,
    )
    transport = transport_factory()
    try:
        return execute_replica(
            transaction,
            attempt_directory,
            transport,
            attempt=attempt,
            restart_admission_sha256=restart_admission_sha256,
            previous_worker_exit_sha256=previous_worker_exit_sha256,
        )
    except UnconfirmedWorkerExitError as error:
        ownership.retain_owners(error, owners, retained)
        raise


def run(
    config: Path,
    admission_path: Path,
    admission_sha256: str,
    backup_path: Path,
    journal_path: Path,
    trace_path: Path,
    *,
    job_sha256: str | None = None,
    loader_receipt: bytes | None = None,
    loader_log: bytes | None = None,
    restore_archive_path: Path | None = None,
) -> dict[str, object]:
    """One user operation automatically completes all admitted remaining replicas."""
    from aspex_manager.inspection import MAX_LOADER_LOG
    from aspex_manager.recovery import bounded_file
    from tools.json_data import decode_object, int_value, str_value
    from tools.model_deploy_journal import MAX_SPAN, TargetProof, finalizer_installation
    from tools.usb_journal import EventJournal
    from tools.windows_archive import ArchiveOwner
    from tools.windows_backup import BackupOwner, digest_string
    from tools.windows_deploy import restoration_guard
    from tools.windows_existing_backup import ExistingBackupOwner
    from tools.windows_system_replicas_admission import (
        Admission,
        Evidence,
        inspect,
        inspect_bundle,
        source_identity,
    )

    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("Wait for confirmed exit of the retained USB worker")
    document = decode_object(bounded_file(config, 65536))
    if document.get("schema") != "aspex.windows.system-replicas-config.v2" or job_sha256 is None:
        raise ValueError("An explicitly prepared full-replica V2 transaction is required")
    if document.get("transaction_sha256") != digest_string(job_sha256):
        raise ValueError("The configured V2 transaction differs")
    if loader_receipt is None or loader_log is None:
        raise ValueError("This connection's complete fixed Loader results are required")
    if len(loader_receipt) > 65536 or len(loader_log) > MAX_LOADER_LOG:
        raise ValueError("Oversized fixed Loader results")
    permission = bounded_file(admission_path, 65536)
    if sha(permission) != digest_string(admission_sha256):
        raise ValueError("Independent V2 transaction admission differs")

    def read(name: str, maximum: int = 65536) -> bytes:
        return bounded_file(Path(str_value(document.get(name))), maximum)

    common = {
        "model_qualification": read("model_qualification"),
        "current_image_receipt": read("current_image_receipt"),
        "original_replica_receipt": read("original_replica_receipt"),
        "image_receipt": read("image_receipt", MAX_SPAN),
        "bootstrap_receipt": read("bootstrap_receipt", MAX_SPAN),
        "loader_receipt": loader_receipt,
        "loader_log": loader_log,
        "backup_contract": read("backup_contract"),
    }
    restart = read("restart_review") if document.get("restart_review") is not None else None
    require_windows()
    with ExitStack() as owners:
        directory = owners.enter_context(WindowsDirectory(journal_path, create=False))
        transaction = Transaction.open(directory, job_sha256)
        history = tuple(
            directory.read(f"state-{n:08d}.json") for n in range(transaction.state.generation + 1)
        )
        bundle = inspect_bundle(permission, admission_sha256, transaction.plan, history)
        if Path(bundle.output_directory).resolve() != trace_path.resolve():
            raise ValueError("Use the one admitted V2 output root")
        evidence = Evidence(**common, restart_review=restart)
        first_raw, first_sha = bundle.phase_permits[0]
        selected = inspect(first_raw, first_sha, evidence, transaction.plan, history)
        owner = (
            ExistingBackupOwner
            if selected.backup_contract.get("backup_kind") == "existing-user-backup"
            else BackupOwner
        )
        backup = owners.enter_context(owner(backup_path))
        saved = backup.verify_admitted(selected.backup_contract, selected.backup_bindings)
        if saved.get("raw_sha256") != selected.backup_bindings["backup_raw_sha256"]:
            raise ValueError("Full local original backup differs from its V2 admission")
        archive_path = restore_archive_path
        if document.get("user_archive") is not None:
            configured = Path(str_value(document["user_archive"]))
            if archive_path is not None and archive_path.resolve() != configured.resolve():
                raise ValueError("Different retained cleanup/restoration archive")
            archive_path = configured
        archive = (
            owners.enter_context(ArchiveOwner(archive_path)) if archive_path is not None else None
        )
        proof = TargetProof(evidence.image_receipt, evidence.bootstrap_receipt)
        restored = (
            decode_object(evidence.image_receipt)
            if decode_object(transaction.plan.raw)["operation"] == "restore-original"
            else None
        )
        guard = restoration_guard(
            backup,
            archive,
            restored,
            selected.backup_bindings,
            finalizer=finalizer_installation(proof),
            expected_span_bytes=(
                int_value(
                    saved.get(
                        "restore_span_bytes", selected.backup_contract.get("restore_span_bytes")
                    )
                )
                if restored is not None
                else None
            ),
        )
        output = owners.enter_context(WindowsDirectory(trace_path, create=True))
        trace = EventJournal(trace_path)
        output.publish("transaction-permission.json", permission)
        for name, data in common.items():
            output.publish(
                name.replace("_", "-") + (".jsonl" if name == "loader_log" else ".json"), data
            )
        if restart is not None:
            output.publish("restart-review.json", restart)
        phase_results: list[dict[str, object]] = []
        attempt_owner: JournalDirectory | None = None
        try:
            for index, (phase_raw, phase_sha) in enumerate(bundle.phase_permits):
                transaction.check(deep=True)
                history = tuple(
                    directory.read(f"state-{n:08d}.json")
                    for n in range(transaction.state.generation + 1)
                )
                evidence = Evidence(**common, restart_review=restart if index == 0 else None)
                selected = inspect(phase_raw, phase_sha, evidence, transaction.plan, history)
                expected_output = trace_path / (
                    f"phase-{transaction.state.cursor}-{selected.plan.selected_tag:02x}-{selected.attempt}"
                )
                if Path(selected.output_directory).resolve() != expected_output.resolve():
                    raise ValueError("Phase output differs from the admitted transaction root")
                attempt_owner = owners.enter_context(WindowsDirectory(expected_output, create=True))

                def check(admitted: Admission = selected) -> None:
                    guard()
                    admitted.check_source(transaction)

                def pending_check(admitted: Admission = selected) -> None:
                    guard()
                    admitted.check_source(transaction, require_pending=True)

                worker = open_native_v2(
                    selected.plan,
                    admission=selected,
                    directory=attempt_owner,
                    source_check=check,
                    pending_check=pending_check,
                    trace=trace,
                )
                transport: _Transport | None = None
                try:
                    if worker.endpoints() != (selected.endpoint,):
                        raise OSError("V2 endpoint changed between complete replicas")
                    handle = worker.open(selected.endpoint)
                    if sha(worker.identity(handle)) != selected.storage_identity_sha256:
                        raise OSError("V2 current storage identity changed")
                    transport = _Transport(worker, handle)
                    pending = decode_object(selected.pending_raw)
                    result = execute_replica(
                        transaction,
                        attempt_owner,
                        transport,
                        attempt=selected.attempt,
                        restart_admission_sha256=(
                            str_value(pending["restart_admission_sha256"])
                            if pending["restart_admission_sha256"] is not None
                            else None
                        ),
                        previous_worker_exit_sha256=(
                            str_value(pending["previous_worker_exit_sha256"])
                            if pending["previous_worker_exit_sha256"] is not None
                            else None
                        ),
                    )
                except UnconfirmedWorkerExitError:
                    raise
                except BaseException:
                    if transport is None or not transport.close_attempted:
                        worker.abort()
                    raise
                phase_results.append(result)
                # Only the actual close and durable verified state above enable
                # the following phase. No anticipated state is ever published.
            result = completion(transaction)
            result.update(
                permit_sha256=admission_sha256,
                source_sha256=source_identity(),
                worker_closed_successfully=True,
                phase_results=phase_results,
                event_log=trace.seal(),
            )
            output.publish("result.json", canonical(result))
            return result
        except UnconfirmedWorkerExitError as error:
            ownership.retain_owners(
                error, owners, (backup, directory, output, archive, attempt_owner)
            )
            raise
        except BaseException as error:
            output.publish(
                "failure.json",
                canonical(
                    {
                        "success": False,
                        "error": str(error),
                        "transaction_sha256": transaction.plan.digest,
                        "state_sha256": transaction.state.digest,
                        "cursor": transaction.state.cursor,
                        "pending": transaction.state.pending,
                        "return_command_sent": False,
                        "restart_requires_new_review_and_fresh_erase": transaction.state.pending,
                    }
                ),
            )
            trace.seal()
            raise


class _Transport:
    def __init__(self, worker: WindowsReplicaRewriteWorker, handle: int) -> None:
        self.worker, self.handle = worker, handle
        self.close_attempted = False

    def read(self, cdb: bytes, length: int) -> bytes:
        return self.worker.read(self.handle, cdb, length)

    def mutate(self, mutation: Mutation) -> None:
        self.worker.mutate(self.handle, mutation)

    def finish(self) -> None:
        self.worker.finish(self.handle)

    def close(self) -> None:
        self.close_attempted = True
        if self.worker._failed:
            self.worker.abort()
        else:
            self.worker.close(self.handle)


def completion(transaction: Transaction) -> dict[str, object]:
    """Describe already verified replicas; never invent Home/ROM acceptance."""
    transaction.check(deep=True)
    if transaction.state.cursor != 3 or transaction.state.pending:
        raise ValueError("All three complete replica checkpoints are required")
    return {
        "schema": "aspex.manager.system-replicas-complete.v2",
        "transaction_sha256": transaction.plan.digest,
        "state_sha256": transaction.state.digest,
        "target_sha256": {f"{tag:02x}": sha(data) for tag, data in transaction.plan.after},
        "original_sha256": {f"{tag:02x}": sha(data) for tag, data in transaction.plan.originals},
        "all_three_replicas_verified": True,
        "return_command_issued": False,
        "normal_home_verified": False,
        "physical_acceptance_proven": False,
        "record_sha256": sha(
            canonical({"transaction": transaction.plan.digest, "state": transaction.state.digest})
        ),
    }


def prepare_current(
    config: Path,
    admission_path: Path,
    admission_sha256: str,
    backup_path: Path,
    journal_path: Path,
    trace_path: Path,
    *,
    loader_receipt: bytes | None,
    loader_log: bytes | None,
) -> dict[str, object]:
    """Normal healthy first installation: read all capacities before creating V2."""
    from dataclasses import asdict

    from aspex_manager.recovery import bounded_file
    from firmware.compatibility import check
    from firmware.replica_image import GrowthReplacement
    from tools.json_data import decode_object, int_value, object_value, str_value
    from tools.model_deploy_journal import (
        MAX_SPAN,
        TargetProof,
        _inventory_geometry,
        inventory,
        validate_target_proof,
    )
    from tools.usb_journal import EventJournal
    from tools.windows_backup import BackupOwner
    from tools.windows_deploy import Host
    from tools.windows_deploy_admission import (
        CONNECTION_BINDINGS,
        CURRENT_CONNECTION,
    )
    from tools.windows_deploy_admission import (
        Admission as ReadAdmission,
    )
    from tools.windows_existing_backup import ExistingBackupOwner
    from tools.windows_system_replicas import ORDER
    from tools.windows_system_replicas import prepare as build_plan
    from tools.windows_system_replicas_admission import CAPACITY, source_identity
    from tools.windows_updater import logical_table
    from tools.windows_updater_worker import WindowsReadWorker

    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("Wait for confirmed exit of the retained USB worker")
    document = decode_object(bounded_file(config, 65536))
    if (
        document.get("schema") != "aspex.windows.system-replicas-config.v2"
        or document.get("operation") != "install"
        or document.get("endpoint") is not None
    ):
        raise ValueError("Explicit healthy first-install V2 configuration required")
    bindings = {
        key: str_value(value) for key, value in object_value(document.get("bindings")).items()
    }
    if CONNECTION_BINDINGS.intersection(bindings):
        raise ValueError("New preparation derives the actual Loader connection")
    raw = bounded_file(admission_path, 65536)
    permit = ReadAdmission(raw, admission_sha256)
    selected = permit.inspect(None, bindings)
    if (
        selected.get("operation") != "inspect-system-replicas"
        or selected.get("connection_binding") != CURRENT_CONNECTION
        or "job_sha256" in selected
        or selected.get("complete_system_capacity_capture_authorized") is not True
        or selected.get("system_replicas_source_sha256") != source_identity()
        or type(selected.get("system_capacity_bytes")) is not int
        or selected.get("system_capacity_bytes") != CAPACITY
    ):
        raise ValueError("Existing read admission must explicitly bind complete V2 capture")
    loaded = permit.loader_evidence(None, bindings, loader_receipt, loader_log)
    if loaded is None or loader_receipt is None or loader_log is None:
        raise ValueError("Complete fixed Loader results are required before discovery")
    base = bounded_file(Path(str_value(document.get("base_image"))), MAX_SPAN)
    target = bounded_file(Path(str_value(document.get("target_image"))), MAX_SPAN)
    proof = TargetProof(
        bounded_file(Path(str_value(document.get("image_receipt"))), MAX_SPAN),
        bounded_file(Path(str_value(document.get("bootstrap_receipt"))), MAX_SPAN),
    )
    base_identity, target_identity = check(base), check(target)
    if (
        base_identity["exact_original_image"] is not True
        or target_identity["exact_original_image"] is not False
        or sha(base) != bindings.get("base_sha256")
        or sha(target) != bindings.get("target_sha256")
    ):
        raise ValueError(
            "Healthy first preparation requires exact original and reviewed Aspex target"
        )
    validate_target_proof(
        target,
        target_identity,
        proof,
        base=base,
        context="windows",
        predeployment_review_sha256=bindings.get("predeployment_review_sha256"),
    )
    growth: dict[int, GrowthReplacement] = {}
    for key, value in object_value(selected.get("growth_replacements", {})).items():
        fields = object_value(value)
        growth[int(key, 16)] = GrowthReplacement(
            int_value(fields["start"]),
            int_value(fields["end"]),
            str_value(fields["before_sha256"]),
            str_value(fields["target_sha256"]),
        )
    require_windows()
    with ExitStack() as owners:
        owner_type = (
            ExistingBackupOwner
            if selected.get("backup_kind") == "existing-user-backup"
            else BackupOwner
        )
        backup = owners.enter_context(owner_type(backup_path))
        directory = owners.enter_context(WindowsDirectory(journal_path, create=True))
        output = owners.enter_context(WindowsDirectory(trace_path, create=True))
        trace = EventJournal(trace_path)
        worker: WindowsReadWorker | None = None
        host: Host | None = None
        opened: int | None = None
        try:
            try:
                worker = WindowsReadWorker(
                    None,
                    trace,
                    discover_port=str_value(loaded["usb_port_sha256"]),
                )
                endpoints = worker.endpoints()
                if len(endpoints) != 1:
                    raise OSError("Exactly one verified Loader connection is required")
                endpoint = endpoints[0]
                opened = worker.open(endpoint)
                bindings = {
                    **bindings,
                    "physical_port_sha256": endpoint.port_sha256,
                    "device_instance_sha256": endpoint.instance_sha256,
                    "storage_identity_sha256": sha(worker.identity(opened)),
                    "loader_receipt_sha256": sha(loader_receipt),
                    "loader_log_sha256": sha(loader_log),
                }
                selected = permit.inspect(endpoint, bindings)
                permit.loader_evidence(endpoint, bindings, loader_receipt, loader_log)
                saved = backup.verify_admitted(selected, bindings)
                if saved.get("raw_sha256") != bindings["backup_raw_sha256"]:
                    raise ValueError("Full original raw backup differs")

                def guard() -> None:
                    backup.check()

                transferred, opened = opened, None
                host = Host(endpoint, worker, bindings, guard, trace, opened_handle=transferred)
                table, before = inventory(host, CAPACITY)
                system = [d for d in logical_table(table) if d.tag in ORDER]
                if len(system) != 3 or any(
                    d.capacity != CAPACITY or d.number != d.tag for d in system
                ):
                    raise ValueError("Complete-capacity system geometry differs")
                for tag in ORDER:
                    name = f"system-{tag:02x}-capacity.bin"
                    output.publish(name, before[tag])
                    if output.read(name) != before[tag] or not before[tag].startswith(base):
                        raise ValueError("Saved complete original replica differs")
                _inventory_geometry(host, CAPACITY, expected_table=table)
                host.finish()
            except UnconfirmedWorkerExitError:
                # No second close after an unknown owner outcome.
                raise
            except BaseException:
                if host is not None:
                    host.close()
                elif worker is not None:
                    if opened is not None:
                        worker.close(opened)
                    else:
                        worker.abort()
                raise
            else:
                assert host is not None
                host.close()
            backup.check()
            if selected["system_replicas_source_sha256"] != source_identity():
                raise ValueError("V2 capture source changed")
            capture = {
                "schema": "aspex.windows.system-replicas-capacity-capture.v2",
                "success": True,
                "worker_closed_successfully": True,
                "complete_capacities_captured": True,
                "tags": list(ORDER),
                "capacity_bytes": CAPACITY,
                "replica_sha256": {f"{tag:02x}": sha(before[tag]) for tag in ORDER},
                "logical_table_sha256": sha(table),
                "base_sha256": sha(base),
                "backup_raw_sha256": bindings["backup_raw_sha256"],
                "endpoint": asdict(endpoint),
                "storage_identity_sha256": bindings["storage_identity_sha256"],
                "read_admission_sha256": admission_sha256,
                "source_sha256": source_identity(),
                "loader_receipt_sha256": sha(loader_receipt),
                "loader_log_sha256": sha(loader_log),
                "actual_device_writes": False,
                "return_command_sent": False,
                "event_log": trace.seal(),
            }
            capture_raw = canonical(capture)
            original = canonical(
                {
                    "schema": "aspex.windows.system-replicas-originals.v2",
                    "original_sb_sha256": sha(base),
                    "original_raw_sha256": bindings["backup_raw_sha256"],
                    "logical_table_sha256": sha(table),
                    "capacity_bytes": CAPACITY,
                    "replica_sha256": capture["replica_sha256"],
                    "complete_capacities_preserved": True,
                    "source_result_sha256": sha(capture_raw),
                }
            )
            bound = {
                "backup_raw_sha256": bindings["backup_raw_sha256"],
                "full_capture_sha256": sha(capture_raw),
                "target_proof_sha256": sha(proof.image_receipt),
                "original_replica_receipt_sha256": sha(original),
            }
            if growth:
                bound["growth_review_sha256"] = str_value(selected.get("growth_review_sha256"))
            plan = build_plan(
                base,
                target,
                table,
                before,
                original_sb=base,
                originals=before,
                operation="install",
                input_bindings=bound,
                growth_replacements=growth,
            )
            transaction = Transaction.create(directory, plan)
            for name, data in (
                ("capture-result.json", capture_raw),
                ("original-replicas.json", original),
                ("read-permission.json", raw),
                ("loader-receipt.json", loader_receipt),
                ("loader-log.jsonl", loader_log),
            ):
                output.publish(name, data)
            configuration = dict(document)
            configuration.update(
                transaction_sha256=plan.digest,
                current_image_receipt=str((trace_path / "capture-result.json").resolve()),
                original_replica_receipt=str((trace_path / "original-replicas.json").resolve()),
                backup_contract=str((trace_path / "read-permission.json").resolve()),
            )
            for key in ("image_receipt", "bootstrap_receipt", "model_qualification"):
                if key in configuration:
                    configuration[key] = str(Path(str_value(configuration[key])).resolve())
            output.publish("deployment-config.json", canonical(configuration))
            result = {
                "schema": "aspex.manager.system-replicas-prepared.v2",
                "job_sha256": plan.digest,
                "transaction_sha256": plan.digest,
                "state_sha256": transaction.state.digest,
                "capture_sha256": sha(capture_raw),
                "original_replica_receipt_sha256": sha(original),
                "bindings": bindings,
                "replicas_read": 3,
                "complete_original_capacities_preserved": True,
                "worker_closed_successfully": True,
                "actual_device_writes": False,
                "requires_exact_job_admission": True,
                "cancellation_available": False,
                "deployment_config": str((trace_path / "deployment-config.json").resolve()),
            }
            output.publish("result.json", canonical(result))
            return result
        except UnconfirmedWorkerExitError as error:
            ownership.retain_owners(error, owners, (backup, directory, output))
            raise
