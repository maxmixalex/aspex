"""Manager entry for independently reviewed physical updater transactions."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from aspex_manager.recovery import bounded_file
from tools.json_data import decode_object, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, Journal, TargetProof, canonical
from tools.usb_journal import EventJournal
from tools.windows_backup import BackupOwner
from tools.windows_deploy import deploy, prepare
from tools.windows_deploy_admission import Admission
from tools.windows_existing_backup import ExistingBackupOwner
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater import Endpoint
from tools.windows_updater_worker import UnconfirmedWorkerExitError


@dataclass
class RetainedDeployment:
    error: UnconfirmedWorkerExitError
    stack: ExitStack
    resources: tuple[object, ...]
    release_failed: bool = False


_RETAINED_DEPLOYMENTS: list[RetainedDeployment] = []


def confirm_retained_exit(error: UnconfirmedWorkerExitError) -> bool:
    """Called by the still-running operation thread; never retries device I/O."""
    retained = next((item for item in _RETAINED_DEPLOYMENTS if item.error is error), None)
    if retained is None:
        raise OSError("The failed deployment owner is not retained")
    if retained.release_failed:
        raise OSError("Deployment cleanup previously failed; restart Manager after confirmed exit")
    if not error.owner.confirm_exit():
        return False
    try:
        retained.stack.close()
    except BaseException:
        # Keep the resource objects alive even after ExitStack has popped its
        # callbacks. An uncertain native CloseHandle must never be repeated.
        retained.release_failed = True
        raise
    _RETAINED_DEPLOYMENTS.remove(retained)
    return True


def run(
    config: Path,
    admission_path: Path,
    admission_sha256: str,
    backup_path: Path,
    journal_path: Path,
    trace_path: Path,
    *,
    job_sha256: str | None = None,
) -> dict[str, object]:
    if _RETAINED_DEPLOYMENTS:
        raise OSError(
            "A deployment owner is retained; wait for confirmed worker exit before another operation"
        )
    document = decode_object(bounded_file(config, 65536))
    if document.get("schema") != "aspex.windows.deployment-input.v1":
        raise ValueError("Reviewed Windows input required")
    device = object_value(document.get("endpoint"))
    endpoint = Endpoint(
        str_value(device.get("path")),
        str_value(device.get("instance_sha256")),
        str_value(device.get("port_sha256")),
    )
    bindings = {
        key: str_value(value) for key, value in object_value(document.get("bindings")).items()
    }
    admission = Admission(bounded_file(admission_path, 65536), admission_sha256)
    selected = admission.inspect(endpoint, bindings)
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
        directory = owners.enter_context(WindowsDirectory(journal_path, create=job_sha256 is None))
        trace_owner = owners.enter_context(WindowsDirectory(trace_path, create=True))
        trace = EventJournal(trace_path)
        try:
            if job_sha256 is None:
                proof = TargetProof(
                    bounded_file(Path(str_value(document.get("image_receipt"))), MAX_SPAN),
                    bounded_file(Path(str_value(document.get("bootstrap_receipt"))), MAX_SPAN),
                )
                result = prepare(
                    endpoint, admission, bindings, base, target, proof, backup, directory, trace
                )
            else:
                journal = Journal.load(
                    directory, base, target, bindings, job_sha256, context="windows"
                )
                result = deploy(endpoint, admission, journal, backup, trace)
        except UnconfirmedWorkerExitError as error:
            # The operation thread retains every owner until it can observe
            # the actual child exit; a timeout alone never releases these.
            _RETAINED_DEPLOYMENTS.append(
                RetainedDeployment(error, owners.pop_all(), (backup, directory, trace_owner))
            )
            raise
        result["event_log"] = trace.seal()
        result["transaction"] = {
            "config": str(config.resolve()),
            "backup": str(backup_path.resolve()),
            "journal": str(journal_path.resolve()),
            "job_sha256": str_value(result["job_sha256"]),
        }
        result["trace"] = str(trace_path.resolve())
        trace_owner.publish("result.json", canonical(result))
        return result
