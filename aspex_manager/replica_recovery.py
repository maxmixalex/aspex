"""Separately permitted original-system single-replica recovery."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from pathlib import Path

from aspex_manager import ownership
from aspex_manager.inspection import MAX_LOADER_LOG
from aspex_manager.recovery import bounded_file
from aspex_manager.updater_diagnostic import validate_completed_capacity_permission
from tools.json_data import decode_object, str_value
from tools.model_deploy_journal import MAX_SPAN, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_backup import digest_string
from tools.windows_replica_rewrite import (
    Mutation,
    WindowsReplicaRewriteWorker,
    _execute_sequence,
    hold_source,
    prepare_draft,
)
from tools.windows_replica_rewrite_admission import CAPACITY, Evidence, inspect
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater_worker import UnconfirmedWorkerExitError


class _Transport:
    def __init__(self, worker: WindowsReplicaRewriteWorker, handle: int) -> None:
        self.worker, self.handle = worker, handle

    def read(self, cdb: bytes, length: int) -> bytes:
        return self.worker.read(self.handle, cdb, length)

    def mutate(self, mutation: Mutation) -> None:
        self.worker.mutate(self.handle, mutation)


def run(
    permit_path: Path,
    permit_sha256: str,
    config_path: Path,
    journal_path: Path,
    output_path: Path,
    exit_review_path: Path,
    loader_results: Path,
    capacity_results: Path,
    model_qualification_path: Path,
    target_path: Path,
    input_receipt_path: Path,
) -> dict[str, object]:
    """Retain the existing owners; no V1 permit or pending journal is rewritten."""
    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("A previous USB worker still retains its owners")
    permit_raw = bounded_file(permit_path, 65536)
    if sha(permit_raw) != digest_string(permit_sha256):
        raise ValueError("Independent recovery permission SHA differs")
    permit = decode_object(permit_raw)
    config_raw = bounded_file(config_path, 65536)
    receipt = bounded_file(loader_results / "load-receipt.json", 65536)
    loader_log = bounded_file(loader_results / "run.jsonl", MAX_LOADER_LOG)
    review = bounded_file(exit_review_path, 65536)
    model_raw = bounded_file(model_qualification_path, 65536)
    input_receipt = bounded_file(input_receipt_path, 65536)
    model = decode_object(model_raw)
    config = decode_object(config_raw)
    if config.get("schema") != "aspex.windows.deployment-input.v1":
        raise ValueError("Original deployment configuration required")
    base = bounded_file(Path(str_value(config.get("base_image"))), MAX_SPAN)
    old_target = bounded_file(Path(str_value(config.get("target_image"))), MAX_SPAN)
    target = bounded_file(target_path, CAPACITY)
    if len(target) != CAPACITY:
        raise ValueError("The original tag70 target requires its complete actual capacity")
    require_windows()
    with ExitStack() as owners:
        capture = owners.enter_context(WindowsDirectory(capacity_results, create=False))
        capacity_raw = capture.read("result.json")
        diagnostic_permit = capture.read("diagnostic-permit.json")
        previous = capture.read("previous-diagnostic.json")
        files = tuple(
            (name, capture.read(name))
            for tag in (0x50, 0x60)
            for name in (f"system-{tag:02x}-capacity.bin", f"system-{tag:02x}-tail.bin")
        )
        diagnostic = validate_completed_capacity_permission(
            diagnostic_permit,
            sha(diagnostic_permit),
            config_raw,
            review,
            receipt,
            loader_log,
            previous,
            historical_source_sha256=digest_string(
                permit.get("historical_diagnostic_source_sha256")
            ),
        )
        source = owners.enter_context(
            hold_source(
                journal_path,
                base=base,
                old_target=old_target,
                bindings=diagnostic.bindings,
                job_sha256=diagnostic.job_sha256,
                state_sha256=diagnostic.state_sha256,
            )
        )
        plan = prepare_draft(
            source,
            target=target,
            peers={tag: dict(files)[f"system-{tag:02x}-capacity.bin"] for tag in (0x50, 0x60)},
            revision=17818,
            input_bindings={
                "original_raw_sha256": diagnostic.bindings["backup_raw_sha256"],
                "full_capacity_input_receipt_sha256": sha(input_receipt),
                "model_binary_sha256": str_value(model.get("model_binary_sha256")),
                "model_source_lock_sha256": str_value(model.get("model_source_lock_sha256")),
            },
        )
        evidence = Evidence(
            config_raw,
            review,
            receipt,
            loader_log,
            diagnostic_permit,
            previous,
            capacity_raw,
            model_raw,
            input_receipt,
            files,
        )
        selected = inspect(permit_raw, permit_sha256, evidence, plan)
        if Path(selected.output_directory).resolve() != output_path.resolve():
            raise ValueError("Use the one independently selected new recovery attempt")
        output = owners.enter_context(WindowsDirectory(output_path, create=True))
        trace = EventJournal(output_path)
        for name, data in (
            ("recovery-permit.json", permit_raw),
            ("capacity-result.json", capacity_raw),
            ("model-qualification.json", model_raw),
            ("owner-exit-review.json", review),
            ("load-receipt.json", receipt),
            ("loader-run.jsonl", loader_log),
            ("full-capacity-input-receipt.json", input_receipt),
        ):
            output.publish(name, data)
        attempt = owners.enter_context(WindowsDirectory(output_path / "attempt", create=True))

        def check() -> None:
            source.check()
            capture.names()
            output.names()

        try:
            # Parent and child independently validate this exact new admission.
            # Old V1 permissions and incomplete model/capture evidence fail closed.
            worker = WindowsReplicaRewriteWorker(
                plan,
                admission=selected,
                directory=attempt,
                source_check=check,
                trace=trace,
            )
            try:
                if worker.endpoints() != (selected.endpoint,):
                    raise OSError("The admitted recovery endpoint changed")
                handle = worker.open(selected.endpoint)
                if sha(worker.identity(handle)) != selected.storage_identity_sha256:
                    raise OSError("The admitted recovery storage identity changed")
                sequence = _execute_sequence(
                    source,
                    plan,
                    attempt,
                    _Transport(worker, handle),
                    attempt=selected.attempt,
                )
                worker.finish(handle)
                worker.close(handle)
            except UnconfirmedWorkerExitError:
                raise
            except BaseException:
                worker.abort()
                raise
            source.check(deep=True)
        except UnconfirmedWorkerExitError as error:
            ownership.retain_owners(
                error, owners, (source.journal.directory, capture, output, attempt)
            )
            raise
        except BaseException as error:
            output.publish(
                "failure.json",
                canonical(
                    {
                        "success": False,
                        "error": str(error),
                        "attempt": selected.attempt,
                        "old_job_sha256": diagnostic.job_sha256,
                        "old_state_sha256": diagnostic.state_sha256,
                        "return_command_sent": False,
                        "restart_requires_new_attempt_and_fresh_erase": True,
                    }
                ),
            )
            trace.seal()
            raise
        result = {
            "schema": "aspex.windows.single-replica-stock-recovery-result.v1",
            "sequence": sequence,
            "worker_closed_successfully": True,
            "selected_tag": 0x70,
            "protected_tags": [0x50, 0x60],
            "capacity_bytes": CAPACITY,
            "target_full_sha256": sha(plan.target),
            "peer_full_sha256": {f"{tag:02x}": sha(data) for tag, data in plan.peers},
            "old_job_sha256": diagnostic.job_sha256,
            "old_state_sha256": diagnostic.state_sha256,
            "old_journal_changed": False,
            "return_command_sent": False,
            "safe_to_disconnect_established": False,
            "permit_sha256": permit_sha256,
            "plan_sha256": plan.digest,
            "model_qualification_sha256": sha(model_raw),
            "capacity_result_sha256": sha(capacity_raw),
            "event_log": trace.seal(),
        }
        output.publish("result.json", canonical(result))
        return result


def add_arguments(parser: argparse.ArgumentParser) -> None:
    for name in (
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
    ):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--permit-sha256", required=True)


def run_arguments(args: argparse.Namespace) -> dict[str, object]:
    try:
        return run(
            args.permit,
            args.permit_sha256,
            args.config,
            args.journal,
            args.out,
            args.owner_exit_review,
            args.loader_results,
            args.capacity_results,
            args.model_qualification,
            args.target_full,
            args.input_receipt,
        )
    except UnconfirmedWorkerExitError as error:
        from aspex_manager.original_data_backup import wait_for_retained_exit

        wait_for_retained_exit(error)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    print(canonical(run_arguments(parser.parse_args(argv))).decode(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
