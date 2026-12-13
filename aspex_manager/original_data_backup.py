"""Separately admitted Windows data-volume backup using existing updater owners."""

from __future__ import annotations

import sys
import time
import uuid
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from aspex_manager import initial_cleanup, inspection, native_backup, ownership, uninstall_program
from aspex_manager.ownership import retain_owners
from aspex_manager.recovery import bounded_file
from finalizer.backup_inventory import from_verified
from finalizer.windows_output import UnconfirmedWorkerExitError
from firmware.compatibility import profile_path
from migration.maintenance_history import MAX_ARTIFACT, load_history
from migration.resource_ownership import RESOURCE_NAMES
from tools.json_data import decode_object, int_value, object_value
from tools.model_deploy_journal import canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_archive import ArchiveOwner
from tools.windows_backup import digest_string
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater import WindowsReadOnly
from tools.windows_updater_return import WindowsReturnWorker, finish_inspection
from tools.windows_updater_worker import WindowsReadWorker

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = tuple(
    dict.fromkeys(
        (
            *inspection.SOURCE_FILES,
            "aspex_manager/original_data_backup.py",
            "aspex_manager/native_backup.py",
            "aspex_manager/maintenance_history.py",
            "migration/maintenance_history.py",
            "tools/windows_data_volume.py",
            "tools/windows_archive.py",
            "finalizer/backup_inventory.py",
            "finalizer/native_volume.py",
            "finalizer/container_backup.py",
            "finalizer/inventory_plan.py",
            "finalizer/inventory_tree.py",
            "migration/container_inventory.py",
            "migration/msc_archive.py",
            "migration/msc_format.py",
            "migration/msc_tree.py",
            "migration/msc_v2.py",
            "migration/msc_v2_records.py",
            "migration/msc_handle_binding.py",
            "migration/msc_tree_stream.py",
            "migration/removal_protocol.py",
            "migration/snapshot.py",
            "migration/msc_v4.py",
            "migration/msc_tree_records.py",
            "aspex_manager/__init__.py",
            "aspex_manager/app_transfer.py",
            "aspex_manager/catalog_preparation.py",
            "aspex_manager/initial_cleanup.py",
            "aspex_manager/protocol.py",
            "aspex_manager/uninstall_program.py",
            "bootstrap/build.py",
            "catalog/tools/build_hooks.py",
            "finalizer/__init__.py",
            "finalizer/admission.py",
            "finalizer/build_finalizer.py",
            "finalizer/build_transaction_core.py",
            "finalizer/continue_finalizer.py",
            "finalizer/event_codec.py",
            "finalizer/immutable_image.py",
            "finalizer/loader_template.py",
            "finalizer/name_evidence.py",
            "finalizer/output_host.py",
            "finalizer/profile.py",
            "finalizer/qualification.py",
            "finalizer/raw_directory.py",
            "finalizer/template_qualification.py",
            "finalizer/verify_capture.py",
            "firmware/build_image.py",
            "firmware/delta_image.py",
            "firmware/layout.py",
            "migration/__init__.py",
            "migration/maintenance.py",
            "migration/plan.py",
            "migration/resource_ownership.py",
            "migration/terminal_receipt.py",
            "migration/typed.py",
            "migration/values.py",
            "runtime/tools/axf.py",
            "runtime/tools/icons.py",
            "tools/arm_image.py",
            "tools/axrt.py",
            "tools/model_checkpoint.py",
            "tools/platform_finalizer.py",
            "tools/run_resources.py",
        )
    )
)


def source_identity() -> str:
    return sha(canonical({name: sha((ROOT / name).read_bytes()) for name in SOURCE_FILES}))


@dataclass(frozen=True)
class Selection:
    updater: inspection.Selection
    archive_receipt_sha256: str
    history_sha256: str | None = None


@dataclass(frozen=True)
class CleanupSelection:
    installed_image: Path
    installed_sha256: str
    program: uninstall_program.Program


def select_cleanup(
    installed_image: Path | None,
    program: Path | None,
    review_sha256: str | None,
    all_resources: bool,
    revision: int,
) -> CleanupSelection | None:
    fields = (
        installed_image is not None,
        program is not None,
        review_sha256 is not None,
        all_resources,
    )
    if not any(fields):
        return None
    if not all(fields):
        raise ValueError(
            "Cleanup preparation requires installed image, reviewed program and explicit all-resources selection together"
        )
    assert installed_image is not None and program is not None and review_sha256 is not None
    selected = uninstall_program.select(program, review_sha256)
    if selected.facts["revision"] != revision or selected.facts["physical_profile_sha256"] != sha(
        profile_path(revision).read_bytes()
    ):
        raise ValueError("The independently qualified program selects another original revision")
    return CleanupSelection(
        installed_image,
        sha(bounded_file(installed_image, initial_cleanup.MAX_IMAGE_BYTES)),
        selected,
    )


@dataclass(frozen=True)
class HistorySelection:
    path: Path
    sha256: str

    def check(self) -> None:
        if sha(bounded_file(self.path, MAX_ARTIFACT)) != self.sha256:
            raise ValueError("Selected maintenance history changed")


def select_history(
    selected: Selection,
    cleanup: CleanupSelection | None,
    history_path: Path | None,
    expected_history_sha256: str | None,
) -> HistorySelection | None:
    """Require an explicit artifact and independent reviewed permit binding."""
    if history_path is None and expected_history_sha256 is None:
        if selected.history_sha256 is not None:
            raise ValueError("Explicitly select the maintenance history bound by this permit")
        return None
    if history_path is None or expected_history_sha256 is None or cleanup is None:
        raise ValueError(
            "Maintenance history requires its path, independent SHA and cleanup selection"
        )
    expected = digest_string(expected_history_sha256)
    if selected.history_sha256 is None or expected != selected.history_sha256:
        raise ValueError(
            "Maintenance history is not authorized by this reviewed data-backup permit"
        )
    if history_path.is_symlink() or not history_path.is_file():
        raise ValueError("Maintenance history must be an explicit regular file")
    history = HistorySelection(history_path.resolve(strict=True), expected)
    history.check()
    return history


def prepare_cleanup(
    selected: CleanupSelection,
    captured: native_backup.NativeBackup,
    original_backup: Path,
    output: Path,
    *,
    history: HistorySelection | None = None,
) -> dict[str, object]:
    """Pass this operation's actual capture to local preparation, never saved JSON."""
    program = selected.program

    def check_selection() -> None:
        if history is not None:
            history.check()
        if (
            uninstall_program.select(program.path, program.review_sha256) != program
            or sha(bounded_file(selected.installed_image, initial_cleanup.MAX_IMAGE_BYTES))
            != selected.installed_sha256
        ):
            raise ValueError("Selected cleanup program or installed image changed")

    check_selection()
    historical = (
        load_history(
            history.path,
            history.sha256,
            revision=captured.backup.revision,
            census_summary=captured.census.summary,
        )
        if history is not None
        else None
    )
    transaction = uuid.uuid4()
    names = {member.name for member in captured.census.roots}
    resources = [name for name in RESOURCE_NAMES if name.encode("utf-16le") in names]
    original = original_backup.resolve()
    prepared = initial_cleanup.prepare(
        captured.backup,
        captured.census,
        captured.container,
        original_image=original / "original.sb",
        installed_image=selected.installed_image,
        component=program.component,
        recovery_nand=original / f"Rev{captured.backup.revision}.bin",
        selected_resources=resources,
        maintenance_history=historical,
        transaction=transaction.bytes,
        boot_sequence=1,
        output=output,
    )
    check_selection()
    result: dict[str, object] = {
        "preparation": prepared,
        "directory": str(output.resolve()),
        "program_sha256": program.program_sha256,
        "program_review_sha256": program.review_sha256,
        "installed_image_sha256": selected.installed_sha256,
        "selected_resources": resources,
        "transaction_uuid": str(transaction),
        "boot_sequence": 1,
        "boot_sequence_is_hardware_counter": False,
        "files_only": True,
        "separate_deployment_admission_required": True,
    }
    if history is not None:
        result["maintenance_history"] = {"path": str(history.path), "sha256": history.sha256}
    return result


def load_selection(path: Path, expected_sha256: str) -> Selection:
    expected = digest_string(expected_sha256)
    raw = bounded_file(path, 65536)
    if sha(raw) != expected:
        raise ValueError("Data-backup permit differs from its independent review")
    document = decode_object(raw)
    if (
        document.get("schema") != "aspex.windows.original-data-backup-permit.v1"
        or document.get("operation") != "original-data-backup"
        or document.get("data_backup_authorized") is not True
        or document.get("model_only") is not False
        or document.get("firmware_writes_permitted") is not False
        or document.get("physical_device_acceptance") is not False
        or int_value(document.get("revision")) != 17818
    ):
        raise ValueError("A separate reviewed Rev17818 original-data-backup permit is required")
    bindings = object_value(document.get("bindings"))
    if (
        digest_string(bindings.get("physical_profile_sha256"))
        != sha(profile_path(17818).read_bytes())
        or digest_string(bindings.get("data_backup_source_sha256")) != source_identity()
    ):
        raise ValueError("Data-backup source or exact original profile differs from review")
    history_authorized = document.get("maintenance_history_authorized", False)
    history_binding = bindings.get("maintenance_history_sha256")
    if type(history_authorized) is not bool:
        raise ValueError("Maintenance-history permission must be explicit")
    history_sha = None
    if history_authorized:
        history_sha = digest_string(history_binding)
    elif history_binding is not None:
        raise ValueError("A history digest alone does not authorize its consumption")
    returned = document.get("return_command")
    if returned not in (None, "c031"):
        raise ValueError("Only an explicitly selected fixed C031 return is supported")
    connection_binding, port = inspection.connection_selection(document, bindings)
    updater = inspection.Selection(
        path,
        expected,
        17818,
        port,
        digest_string(bindings.get("backup_raw_sha256")),
        digest_string(bindings.get("original_sb_sha256")),
        digest_string(bindings.get("fixed_updater_loader_sha256")),
        "c031" if returned is not None else None,
        connection_binding=connection_binding,
    )
    return Selection(updater, digest_string(bindings.get("v4_archive_receipt_sha256")), history_sha)


def wait_for_retained_exit(error: UnconfirmedWorkerExitError) -> None:
    """Keep CLI owners on their original thread until the child has actually exited."""
    print(
        "The USB worker's exit is not confirmed. Keep Manager running and the calculator "
        "connected. Only process exit is checked; no device command is repeated.",
        file=sys.stderr,
    )
    reported = False
    while True:
        try:
            if ownership.confirm_retained_exit(error):
                return
        except (Exception, KeyboardInterrupt) as problem:
            if error.owner._exit_confirmed:
                raise
            if not reported:
                print(
                    "Exit remains unconfirmed; Manager is retaining the backup and log handles. "
                    f"Keep this process running. {problem}",
                    file=sys.stderr,
                )
                reported = True
        try:
            time.sleep(0.5)
        except KeyboardInterrupt:
            continue


def run(
    permit: Path,
    permit_sha256: str,
    original_backup: Path,
    archive: Path,
    output: Path,
    trace_path: Path,
    *,
    loader_receipt: bytes,
    loader_log: bytes,
    installed_image: Path | None = None,
    finalizer_program: Path | None = None,
    finalizer_review_sha256: str | None = None,
    all_aspex_resources: bool = False,
    history_path: Path | None = None,
    expected_history_sha256: str | None = None,
) -> dict[str, object]:
    """Read only after independent admission; publish success after confirmed close."""
    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("Wait for the retained USB worker to exit before another operation")
    selected = load_selection(permit, permit_sha256)
    cleanup = select_cleanup(
        installed_image,
        finalizer_program,
        finalizer_review_sha256,
        all_aspex_resources,
        selected.updater.revision,
    )
    history = select_history(selected, cleanup, history_path, expected_history_sha256)
    loaded, port = inspection.validate_connection(selected.updater, loader_receipt, loader_log)
    if loaded is None:
        raise ValueError("The separately reviewed fixed-loader result is required")
    inputs: tuple[Path, ...] = (original_backup.resolve(), archive.resolve())
    if history is not None:
        inputs += (history.path,)
    outputs = (output.resolve(), trace_path.resolve())
    if (
        any(
            destination.is_relative_to(source) or source.is_relative_to(destination)
            for destination in outputs
            for source in inputs
        )
        or outputs[0].is_relative_to(outputs[1])
        or outputs[1].is_relative_to(outputs[0])
    ):
        raise ValueError("Use separate new output and trace directories outside both backups")
    require_windows()
    with ExitStack() as owners:
        raw_owner = owners.enter_context(inspection.open_backup(original_backup, 17818))
        inspection.verify_backup(raw_owner, selected.updater)
        archive_owner = owners.enter_context(ArchiveOwner(archive))
        verified = archive_owner.verify(selected.archive_receipt_sha256)
        saved = from_verified(archive, selected.archive_receipt_sha256, verified)
        if saved.revision != selected.updater.revision:
            raise ValueError("Complete v4 archive and reviewed original revision differ")
        archive_owner.check()
        directory = owners.enter_context(WindowsDirectory(output, create=True))
        trace_owner = owners.enter_context(WindowsDirectory(trace_path, create=True))
        trace = EventJournal(trace_path)
        directory.publish("load-receipt.json", loader_receipt)
        directory.publish("loader-run.jsonl", loader_log)

        def check_retained_owners() -> None:
            raw_owner.check()
            archive_owner.check_retained()
            directory._check()
            trace_owner._check()

        def check_owners() -> None:
            check_retained_owners()
            archive_owner.check()
            if history is not None:
                history.check()

        worker: WindowsReadWorker | None = None
        session: WindowsReadOnly | None = None
        try:
            if load_selection(permit, permit_sha256) != selected:
                raise ValueError("The independently reviewed data-backup permit changed before USB")
            check_owners()
            worker_type = (
                WindowsReturnWorker if selected.updater.return_command else WindowsReadWorker
            )
            worker = worker_type(None, trace, discover_port=port)
            endpoints = worker.endpoints()
            if len(endpoints) != 1 or endpoints[0].port_sha256 != loaded["usb_port_sha256"]:
                raise ValueError("Data updater differs from the fixed loader's physical USB port")
            session = WindowsReadOnly(
                endpoints[0], trace, api=worker, owner_check=check_retained_owners
            )
            captured = native_backup.capture(session, saved, output / "capture")
            # Full identities and member sets must still match before C031 or
            # closing this read session, then again before result publication.
            check_owners()
            returned: dict[str, object] = {"updater_exit_verified": False}
            if selected.updater.return_command:
                returned = finish_inspection(session)
            session.close()
            session = None
            check_owners()
            sealed = trace.seal()
            check_owners()
            result: dict[str, object] = {
                "schema": "aspex.manager.original-data-backup.v1",
                "status": "complete-backup-session-closed",
                "permit_sha256": selected.updater.digest,
                "connection_binding": selected.updater.connection_binding,
                "backup_raw_sha256": selected.updater.raw_sha256,
                "original_sb_sha256": selected.updater.original_sha256,
                "v4_archive_receipt_sha256": selected.archive_receipt_sha256,
                "revision": selected.updater.revision,
                "native_backup": captured.summary,
                "transport": {"session_closed": True, "trace": sealed, **returned},
                "fixed_updater_load": {
                    "receipt_sha256": sha(loader_receipt),
                    "log_sha256": sha(loader_log),
                    "loader_sha256": loaded["loader_sha256"],
                    "physical_port_sha256": loaded["usb_port_sha256"],
                    "storage_port_matched": True,
                },
                "output": str(output.resolve()),
                "trace": str(trace_path.resolve()),
                "device_writes_performed": False,
                "stock_updater_may_maintain_nand": True,
                "normal_stock_home_observed": False,
                "physical_device_acceptance": False,
                "deployment_authorized": False,
                "removal_authorized": False,
            }
            if cleanup is not None:
                result["cleanup_preparation"] = prepare_cleanup(
                    cleanup, captured, original_backup, output / "cleanup", history=history
                )
                check_owners()
            directory.publish("result.json", canonical(result))
            return result
        except BaseException as error:
            try:
                if isinstance(error, UnconfirmedWorkerExitError):
                    raise
                if session is not None:
                    session.close()
                elif worker is not None and not worker._closed:
                    worker.abort()
            except UnconfirmedWorkerExitError as pending:
                retain_owners(
                    pending,
                    owners,
                    (
                        raw_owner,
                        archive_owner,
                        directory,
                        trace_owner,
                        worker,
                        session,
                    ),
                )
                raise
            raise
