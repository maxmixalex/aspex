"""Private reviewed selection for the original updater's read-only first inspection."""

from __future__ import annotations

import hashlib
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from aspex_manager import ownership
from aspex_manager.ownership import retain_owners
from aspex_manager.recovery import bounded_file
from finalizer.windows_output import UnconfirmedWorkerExitError
from firmware.compatibility import check, profile_path
from tools.json_data import decode_object, int_value, object_value
from tools.model_deploy_journal import canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_backup import BLOCK_BYTES, RAW_BYTES, BackupOwner, digest_string
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater import WindowsReadOnly
from tools.windows_updater_inspection import MAX_IMAGE_BYTES, capture
from tools.windows_updater_worker import WindowsReadWorker

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = (
    "aspex_manager/inspection.py",
    "aspex_manager/ownership.py",
    "aspex_manager/recovery.py",
    "aspex_manager/__main__.py",
    "aspex_manager/web.py",
    "aspex_manager/windows.py",
    "tools/windows_updater_inspection.py",
    "tools/windows_updater.py",
    "tools/windows_updater_worker.py",
    "tools/windows_backup.py",
    "tools/windows_transaction_directory.py",
    "tools/usb_journal.py",
    "tools/json_data.py",
    "tools/model_deploy_journal.py",
    "finalizer/windows_output.py",
    "firmware/compatibility.py",
    "firmware/sb_gate.py",
    "firmware/host_load.py",
)


def source_identity() -> str:
    return sha(canonical({name: sha((ROOT / name).read_bytes()) for name in SOURCE_FILES}))


@dataclass(frozen=True)
class Selection:
    path: Path
    digest: str
    revision: int
    port_sha256: str
    raw_sha256: str
    original_sha256: str


def load_selection(path: Path, expected_sha256: str) -> Selection:
    expected = digest_string(expected_sha256)
    raw = bounded_file(path, 65536)
    if sha(raw) != expected:
        raise ValueError("Updater inspection selection differs from its independent review")
    document = decode_object(raw)
    if (
        document.get("schema") != "aspex.windows.updater-inspection-permit.v1"
        or document.get("operation") != "inspect-original-updater"
        or document.get("predeployment_authorized") is not True
        or document.get("model_only") is not False
        or document.get("firmware_writes_permitted") is not False
    ):
        raise ValueError(
            "An independently reviewed read-only updater inspection permit is required"
        )
    revision = int_value(document.get("revision"))
    bindings = object_value(document.get("bindings"))
    if sha(profile_path(revision).read_bytes()) != digest_string(
        bindings.get("physical_profile_sha256")
    ) or source_identity() != digest_string(bindings.get("inspection_source_sha256")):
        raise ValueError("Reviewed inspection source or firmware profile differs")
    return Selection(
        path,
        expected,
        revision,
        digest_string(bindings.get("physical_port_sha256")),
        digest_string(bindings.get("backup_raw_sha256")),
        digest_string(bindings.get("original_sb_sha256")),
    )


def open_backup(path: Path, revision: int) -> BackupOwner:
    # These are retained content identities only. No existing provenance file
    # is rewritten or interpreted as permission for this newly observed updater.
    class SelectedBackup(BackupOwner):
        MEMBERS = (
            (f"Rev{revision}.bin", RAW_BYTES, RAW_BYTES),
            ("original.sb", 128, MAX_IMAGE_BYTES),
        )

    return SelectedBackup(path)


def verify_backup(owner: BackupOwner, selected: Selection) -> bytes:
    owner.check()
    handle = owner.files["original.sb"]
    original = owner.api.read(handle, owner.api.identity(handle).size)
    if (
        sha(original) != selected.original_sha256
        or not check(original, revision=selected.revision)["exact_original_image"]
    ):
        raise ValueError("Retained original SB differs from the exact reviewed stock profile")
    handle = owner.files[f"Rev{selected.revision}.bin"]
    digest = hashlib.sha256()
    for _ in range(RAW_BYTES // BLOCK_BYTES):
        block = owner.api.read_chunk(handle, BLOCK_BYTES)
        if len(block) != BLOCK_BYTES:
            raise ValueError("Retained original NAND is truncated")
        digest.update(block)
    if digest.hexdigest() != selected.raw_sha256:
        raise ValueError("Retained original NAND differs from independent review")
    owner.check()
    owner.verified = True
    return original


def run(
    path: Path, expected_sha256: str, backup: Path, output: Path, trace_path: Path
) -> dict[str, object]:
    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("Wait for the retained USB worker to exit before another operation")
    selected = load_selection(path, expected_sha256)
    require_windows()
    with ExitStack() as owners:
        backup_owner = owners.enter_context(open_backup(backup, selected.revision))
        original = verify_backup(backup_owner, selected)
        directory = owners.enter_context(WindowsDirectory(output, create=True))
        trace_owner = owners.enter_context(WindowsDirectory(trace_path, create=True))
        trace = EventJournal(trace_path)
        worker: WindowsReadWorker | None = None
        session: WindowsReadOnly | None = None
        try:
            if load_selection(path, expected_sha256) != selected:
                raise ValueError("The reviewed inspection selection changed before USB")
            backup_owner.check()
            worker = WindowsReadWorker(None, trace, discover_port=selected.port_sha256)
            endpoint = worker.endpoints()[0]
            session = WindowsReadOnly(endpoint, trace, api=worker, owner_check=backup_owner.check)
            result = capture(
                session, original, selected.revision, directory.publish, backup_owner.check
            )
            session.close()
            session = None
            backup_owner.check()
            trace.seal()
            result.update(
                selection_sha256=selected.digest,
                backup_raw_sha256=selected.raw_sha256,
                original_sb_sha256=selected.original_sha256,
                revision=selected.revision,
                backup_provenance_created=False,
                output=str(output.resolve()),
                trace=str(trace_path.resolve()),
            )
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
                    pending, owners, (backup_owner, directory, trace_owner, worker, session)
                )
                raise
            raise
