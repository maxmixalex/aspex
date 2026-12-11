"""Reviewed Windows prepare/execute/resume; no ROM entry, reset, erase or stock removal."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from firmware.delta_image import SECTOR_BYTES, plan
from tools.json_data import decode_object, object_value, str_value
from tools.model_deploy_journal import (
    MAX_SPAN,
    Journal,
    JournalDirectory,
    NativeCompletion,
    TargetProof,
    execute,
    inventory,
    sha,
    validate_target_proof,
)
from tools.usb_journal import EventJournal
from tools.windows_backup import BackupOwner
from tools.windows_deploy_admission import Admission
from tools.windows_existing_backup import bind_restore_to_job
from tools.windows_updater import Endpoint, ReadApi, read_command
from tools.windows_updater_transaction import WindowsTransactionWorker, WriteIntent
from tools.windows_updater_worker import WindowsReadWorker


class TransactionApi(ReadApi, Protocol):
    def write_current(self, handle: int) -> None: ...
    def synchronize(self, handle: int) -> None: ...


class Host:
    def __init__(
        self,
        endpoint: Endpoint,
        api: ReadApi,
        bindings: dict[str, str],
        check_backup: Callable[[], None],
        trace: EventJournal,
        journal: Journal | None = None,
        transaction: TransactionApi | None = None,
    ) -> None:
        self.api, self.endpoint, self.bindings = api, endpoint, bindings
        self.check_backup, self.trace, self.journal, self.transaction = (
            check_backup,
            trace,
            journal,
            transaction,
        )
        self.last_response = b""
        self.log: dict[str, object] = {"schema": "aspex.windows.physical-deployment.v1"}
        self.compact, self.delay = True, 0.0
        self.handle: int | None = None
        self.failed = self.close_failed = False
        try:
            self.check_backup()
            if api.endpoints() != (endpoint,):
                raise OSError("Exactly one admitted updater required")
            self.handle = api.open(endpoint)
            self.check()
        except BaseException:
            self.failed = True
            self.close()
            raise

    def check(self) -> None:
        if self.failed or self.handle is None:
            raise OSError("Closed or faulted deployment transport")
        self.check_backup()
        if (
            self.api.endpoints() != (self.endpoint,)
            or sha(self.api.identity(self.handle)) != self.bindings["storage_identity_sha256"]
        ):
            raise OSError("Device/port/retained storage identity changed")

    def scsi(
        self,
        cdb: bytes,
        length: int = 0,
        data: bytes | None = None,
        timeout: float = 3,
        allow_failure: bool = False,
    ) -> NativeCompletion:
        try:
            self.check()
            if allow_failure or timeout != 3:
                raise ValueError("No suppression or custom deadlines")
            assert self.handle is not None
            if data is None:
                read_command(cdb, length)
                self.last_response = self.api.read(self.handle, cdb, length)
                if len(self.last_response) != length:
                    raise OSError("Incomplete native read")
            else:
                if self.journal is None or self.transaction is None:
                    raise ValueError("Read-only preparation")
                intent = WriteIntent.current(self.journal)
                if cdb != intent.cdb() or data != intent.payload or length != len(data):
                    raise ValueError("Write differs from durable intent")
                self.transaction.write_current(self.handle)
                self.last_response = b""
            self.check()
            return {"completion": "windows-scsi-pass-through", "transferred": length, "status": 0}
        except BaseException:
            self.failed = True
            raise

    def save(self, *, force: bool = False) -> None:
        self.trace.append("transactions", [{"kind": "windows-deployment-state", **self.log}])

    def finish(self) -> None:
        self.check()
        if self.transaction is not None:
            assert self.handle is not None
            self.transaction.synchronize(self.handle)
        self.check()

    def close(self) -> None:
        if self.close_failed:
            raise OSError("Unknown device close; retain owner")
        if self.handle is not None:
            try:
                self.api.close(self.handle)
            except BaseException:
                self.failed = self.close_failed = True
                raise
            self.handle = None


def _backup(
    owner: BackupOwner, admission: dict[str, object], bindings: dict[str, str]
) -> dict[str, object]:
    result = owner.verify_admitted(admission, bindings)
    if result["raw_sha256"] != bindings["backup_raw_sha256"]:
        raise ValueError("Backup differs from admission")
    return result


def prepare(
    endpoint: Endpoint,
    admission: Admission,
    bindings: dict[str, str],
    base: bytes,
    target: bytes,
    proof: TargetProof,
    backup: BackupOwner,
    directory: JournalDirectory,
    trace: EventJournal,
) -> dict[str, object]:
    selected = admission.inspect(endpoint, bindings)
    if selected["operation"] != "inspect-system-replicas" or "job_sha256" in selected:
        raise ValueError("Separate read admission required")
    if sha(base) != bindings["base_sha256"] or sha(target) != bindings["target_sha256"]:
        raise ValueError("Image identity differs")
    proposed = plan(base, target)
    validate_target_proof(target, proposed["target"], proof)
    if proposed["target"]["revision"] != selected["revision"]:
        raise ValueError("Revision differs")
    span = ((max(len(base), len(target)) + SECTOR_BYTES - 1) // SECTOR_BYTES) * SECTOR_BYTES
    if not 0 < span <= MAX_SPAN:
        raise ValueError("Unsupported system span")
    saved = _backup(backup, selected, bindings)
    worker = WindowsReadWorker(endpoint, trace)
    try:
        host = Host(endpoint, worker, bindings, backup.check, trace)
    except BaseException:
        worker.abort()
        raise
    try:
        table, before = inventory(host, span)
        bind_restore_to_job(saved, table, span)
        journal = Journal.create(
            directory,
            base,
            target,
            table,
            before,
            bindings,
            {
                "raw_sha256": bindings["backup_raw_sha256"],
                "receipt_sha256": bindings["backup_receipt_sha256"],
            },
            proof,
            context="windows",
        )
        host.finish()
    finally:
        host.close()
    backup.check()
    result = {
        "schema": "aspex.windows.deployment-prepared.v1",
        "job_sha256": journal.job.digest,
        "admission_sha256": admission.expected_sha256,
        "backup": saved,
        "actual_device_writes": False,
        "replicas_read": 3,
        "requires_exact_job_admission": True,
    }
    trace.append("transactions", [result])
    return result


def deploy(
    endpoint: Endpoint,
    admission: Admission,
    journal: Journal,
    backup: BackupOwner,
    trace: EventJournal,
) -> dict[str, object]:
    admission.deployment(endpoint, journal.job)
    document = decode_object(journal.job.data)
    bindings = {key: str_value(value) for key, value in object_value(document["bindings"]).items()}
    selected = admission.inspect(endpoint, bindings)
    saved = _backup(backup, selected, bindings)
    bind_restore_to_job(saved, journal.job.table, len(journal.job.desired))
    worker = WindowsTransactionWorker(endpoint, trace, admission, journal)
    try:
        host = Host(endpoint, worker, bindings, backup.check, trace, journal, worker)
    except BaseException:
        worker.abort()
        raise
    try:
        execute(host, journal)
        host.finish()
    finally:
        host.close()
    backup.check()
    result = {
        "schema": "aspex.windows.deployment-complete.v1",
        "job_sha256": journal.job.digest,
        "admission_sha256": admission.expected_sha256,
        "backup": saved,
        "replicas": host.log["firmware_transfers"],
        "worker_closed_successfully": True,
        "original_system_restart_observed": False,
        "user_data_drive_writes": False,
    }
    trace.append("transactions", [result])
    return result
