"""Manager entry for independently reviewed physical updater transactions."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from typing import TypedDict

from aspex_manager import ownership
from aspex_manager.ownership import (
    confirm_retained_exit as confirm_retained_exit,  # noqa: PLC0414
)
from aspex_manager.ownership import (
    retain_owners as retain_owners,  # noqa: PLC0414
)
from aspex_manager.recovery import bounded_file
from tools.json_data import decode_object, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, Journal, TargetProof, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_archive import ArchiveOwner
from tools.windows_backup import BackupOwner
from tools.windows_deploy import cancel_preparation as cancel_prepared_job
from tools.windows_deploy import deploy, prepare, recover
from tools.windows_deploy_admission import CONNECTION_BINDINGS, CURRENT_CONNECTION, Admission
from tools.windows_existing_backup import ExistingBackupOwner
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater import Endpoint
from tools.windows_updater_transaction import RETURN_MARKER
from tools.windows_updater_worker import UnconfirmedWorkerExitError


class LoaderInputs(TypedDict, total=False):
    loader_receipt: bytes
    loader_log: bytes


class RecoveryInputs(TypedDict, total=False):
    recover_connection: bool


def reviewed_selection(
    config: Path, admission_path: Path, admission_sha256: str
) -> tuple[dict[str, object], Endpoint | None, dict[str, str], Admission, dict[str, object]]:
    """Validate the existing local inputs; no device, worker or backup is opened."""
    document = decode_object(bounded_file(config, 65536))
    if document.get("schema") != "aspex.windows.deployment-input.v1":
        raise ValueError("Reviewed Windows input required")
    device = document.get("endpoint")
    endpoint = None
    if device is not None:
        fields = object_value(device)
        endpoint = Endpoint(
            str_value(fields.get("path")),
            str_value(fields.get("instance_sha256")),
            str_value(fields.get("port_sha256")),
        )
    bindings = {
        key: str_value(value) for key, value in object_value(document.get("bindings")).items()
    }
    admission = Admission(bounded_file(admission_path, 65536), admission_sha256)
    selected = admission.inspect(endpoint, bindings)
    if selected.get("connection_binding") == CURRENT_CONNECTION and (
        device is not None or CONNECTION_BINDINGS.intersection(bindings)
    ):
        raise ValueError("A current-connection package must not preselect a storage endpoint")
    return document, endpoint, bindings, admission, selected


def run(
    config: Path,
    admission_path: Path,
    admission_sha256: str,
    backup_path: Path,
    journal_path: Path,
    trace_path: Path,
    *,
    job_sha256: str | None = None,
    target_proof: TargetProof | None = None,
    restore_archive_path: Path | None = None,
    restoration_selection: dict[str, str] | None = None,
    loader_receipt: bytes | None = None,
    loader_log: bytes | None = None,
    recover_connection: bool = False,
) -> dict[str, object]:
    # V2 is explicit and cannot fall through to the forbidden V1 delta writer.
    if (
        decode_object(bounded_file(config, 65536)).get("schema")
        == "aspex.windows.system-replicas-config.v2"
    ):
        from aspex_manager.system_replicas import run as run_v2

        if target_proof is not None or restoration_selection is not None:
            raise ValueError("V2 lifecycle proofs must be explicitly retained in its configuration")
        if job_sha256 is None:
            from aspex_manager.system_replicas import prepare_current

            return prepare_current(
                config,
                admission_path,
                admission_sha256,
                backup_path,
                journal_path,
                trace_path,
                loader_receipt=loader_receipt,
                loader_log=loader_log,
            )
        return run_v2(
            config,
            admission_path,
            admission_sha256,
            backup_path,
            journal_path,
            trace_path,
            job_sha256=job_sha256,
            loader_receipt=loader_receipt,
            loader_log=loader_log,
            restore_archive_path=restore_archive_path,
        )

    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError(
            "A deployment owner is retained; wait for confirmed worker exit before another operation"
        )
    document, endpoint, bindings, admission, selected = reviewed_selection(
        config, admission_path, admission_sha256
    )
    if recover_connection and (
        job_sha256 is None or selected.get("connection_binding") != CURRENT_CONNECTION
    ):
        raise ValueError("Explicit connection recovery requires its current-scope immutable job")
    loaded = admission.loader_evidence(endpoint, bindings, loader_receipt, loader_log)
    loading: LoaderInputs = {}
    if loaded is not None:
        assert loader_receipt is not None and loader_log is not None
        loading = {"loader_receipt": loader_receipt, "loader_log": loader_log}
    base = bounded_file(Path(str_value(document.get("base_image"))), MAX_SPAN)
    target = bounded_file(Path(str_value(document.get("target_image"))), MAX_SPAN)
    archive_path = restore_archive_path
    if document.get("user_archive") is not None:
        configured_archive = Path(str_value(document["user_archive"]))
        if archive_path is not None and archive_path.resolve() != configured_archive.resolve():
            raise ValueError(
                "The selected complete archive differs from the deployment configuration"
            )
        archive_path = configured_archive
    require_windows()
    owner = (
        ExistingBackupOwner
        if selected.get("backup_kind") == "existing-user-backup"
        else BackupOwner
    )
    with ExitStack() as owners:
        backup = owners.enter_context(owner(backup_path))
        directory = owners.enter_context(WindowsDirectory(journal_path, create=job_sha256 is None))
        trace_owner = owners.enter_context(WindowsDirectory(trace_path, create=True))
        trace = EventJournal(trace_path)
        archive = (
            owners.enter_context(ArchiveOwner(archive_path)) if archive_path is not None else None
        )
        if loaded is not None:
            assert loader_receipt is not None and loader_log is not None
            trace_owner.publish("load-receipt.json", loader_receipt)
            trace_owner.publish("loader-run.jsonl", loader_log)
            trace.append(
                "transactions",
                [
                    {
                        "kind": "fixed-loader-evidence",
                        "receipt_sha256": sha(loader_receipt),
                        "log_sha256": sha(loader_log),
                        "physical_port_sha256": loaded["usb_port_sha256"],
                        "ram_session_nonce_proven": False,
                        "uninterrupted_connection_required": True,
                    }
                ],
            )
        try:
            if job_sha256 is not None and RETURN_MARKER in directory.names():
                raise ValueError(
                    "This saved operation already reserved its one return request. "
                    "Do not run it again; preserve the files and confirm the calculator state."
                )
            if job_sha256 is None:
                proof = target_proof or TargetProof(
                    bounded_file(Path(str_value(document.get("image_receipt"))), MAX_SPAN),
                    bounded_file(Path(str_value(document.get("bootstrap_receipt"))), MAX_SPAN),
                )
                result = prepare(
                    endpoint,
                    admission,
                    bindings,
                    base,
                    target,
                    proof,
                    backup,
                    directory,
                    trace,
                    restore_archive=archive,
                    **loading,
                )
            else:
                if selected.get("connection_binding") == CURRENT_CONNECTION:
                    saved_job = directory.read("job.json")
                    if sha(saved_job) != job_sha256:
                        raise ValueError("Saved transaction differs from its explicit identity")
                    bindings = {
                        key: str_value(value)
                        for key, value in object_value(decode_object(saved_job)["bindings"]).items()
                    }
                    if not recover_connection:
                        admission.loader_evidence(None, bindings, loader_receipt, loader_log)
                journal = Journal.load(
                    directory, base, target, bindings, job_sha256, context="windows"
                )
                if (
                    target_proof is not None
                    and decode_object(journal.job.data).get("target_proof") != target_proof.hashes()
                ):
                    raise ValueError(
                        "Saved transaction differs from the reopened terminal restoration proof"
                    )
                if recover_connection:
                    assert loader_receipt is not None and loader_log is not None
                    result = recover(
                        admission,
                        journal,
                        backup,
                        trace,
                        trace_owner,
                        restore_archive=archive,
                        loader_receipt=loader_receipt,
                        loader_log=loader_log,
                    )
                else:
                    result = deploy(
                        endpoint,
                        admission,
                        journal,
                        backup,
                        trace,
                        restore_archive=archive,
                        **loading,
                    )
        except UnconfirmedWorkerExitError as error:
            # The operation thread retains every owner until it can observe
            # the actual child exit; a timeout alone never releases these.
            retain_owners(error, owners, (backup, directory, trace_owner, archive))
            raise
        result["event_log"] = trace.seal()
        result["transaction"] = {
            "config": str(config.resolve()),
            "backup": str(backup_path.resolve()),
            "journal": str(journal_path.resolve()),
            "job_sha256": str_value(result["job_sha256"]),
        }
        if loaded is not None:
            assert loader_receipt is not None and loader_log is not None
            result["fixed_updater_load"] = {
                "receipt_sha256": sha(loader_receipt),
                "log_sha256": sha(loader_log),
                "loader_sha256": loaded["loader_sha256"],
                "fixed_updater_sb_sha256": loaded["sb_sha256"],
                "physical_port_sha256": loaded["usb_port_sha256"],
                "ram_session_nonce_proven": False,
                "uninterrupted_connection_required": True,
                "grants_permission": False,
            }
        if restoration_selection is not None:
            result["restoration"] = dict(restoration_selection)
        if archive_path is not None:
            result["user_archive"] = str(archive_path.resolve())
        if restore_archive_path is not None:
            result["restore_archive"] = str(restore_archive_path.resolve())
        result["trace"] = str(trace_path.resolve())
        trace_owner.publish("result.json", canonical(result))
        return result


def cancel_preparation(
    config: Path,
    admission_path: Path,
    admission_sha256: str,
    backup_path: Path,
    journal_path: Path,
    trace_path: Path,
    *,
    job_sha256: str,
    loader_receipt: bytes,
    loader_log: bytes,
) -> dict[str, object]:
    """Cancel only the saved zero-write job, using its original read admission."""
    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("Wait for the retained USB worker to exit before cancellation")
    document, endpoint, bindings, admission, selected = reviewed_selection(
        config, admission_path, admission_sha256
    )
    if (
        selected.get("operation") != "inspect-system-replicas"
        or selected.get("return_command") != "c031"
        or "job_sha256" in selected
        or document.get("user_archive") is not None
    ):
        raise ValueError("The original read-only preparation and its return scope are required")
    admission.loader_evidence(endpoint, bindings, loader_receipt, loader_log)
    base = bounded_file(Path(str_value(document.get("base_image"))), MAX_SPAN)
    target = bounded_file(Path(str_value(document.get("target_image"))), MAX_SPAN)
    require_windows()
    owner = (
        ExistingBackupOwner
        if selected.get("backup_kind") == "existing-user-backup"
        else BackupOwner
    )
    with ExitStack() as owners:
        backup = owners.enter_context(owner(backup_path))
        directory = owners.enter_context(WindowsDirectory(journal_path, create=False))
        trace_owner = owners.enter_context(WindowsDirectory(trace_path, create=True))
        trace = EventJournal(trace_path)
        try:
            if RETURN_MARKER in directory.names():
                raise ValueError("A return attempt is already reserved; do not repeat cancellation")
            if selected.get("connection_binding") == CURRENT_CONNECTION:
                saved = directory.read("job.json")
                if sha(saved) != job_sha256:
                    raise ValueError("Saved transaction differs from its explicit identity")
                bindings = {
                    key: str_value(value)
                    for key, value in object_value(decode_object(saved)["bindings"]).items()
                }
                admission.inspect(endpoint, bindings)
                admission.loader_evidence(endpoint, bindings, loader_receipt, loader_log)
            journal = Journal.load(directory, base, target, bindings, job_sha256, context="windows")
            trace_owner.publish("load-receipt.json", loader_receipt)
            trace_owner.publish("loader-run.jsonl", loader_log)
            result = cancel_prepared_job(
                endpoint,
                admission,
                journal,
                backup,
                trace,
                loader_receipt=loader_receipt,
                loader_log=loader_log,
            )
        except UnconfirmedWorkerExitError as error:
            retain_owners(error, owners, (backup, directory, trace_owner))
            raise
        result["event_log"] = trace.seal()
        result["transaction"] = {
            "config": str(config.resolve()),
            "backup": str(backup_path.resolve()),
            "journal": str(journal_path.resolve()),
            "job_sha256": job_sha256,
        }
        result["trace"] = str(trace_path.resolve())
        trace_owner.publish("result.json", canonical(result))
        return result
