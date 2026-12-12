"""Reviewed Windows prepare/execute/resume with separate terminal restoration proof."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol

from firmware.delta_image import SECTOR_BYTES, plan
from tools.json_data import decode_object, int_value, object_value, str_value
from tools.model_deploy_journal import (
    MAX_SPAN,
    Journal,
    JournalDirectory,
    NativeCompletion,
    TargetProof,
    execute,
    finalizer_installation,
    inventory,
    sha,
    validate_target_proof,
)
from tools.usb_journal import EventJournal
from tools.windows_backup import BackupOwner
from tools.windows_deploy_admission import Admission
from tools.windows_existing_backup import bind_restore_to_job
from tools.windows_updater import Endpoint, ReadApi, read_command
from tools.windows_updater_transaction import (
    RETURN_MARKER,
    WindowsTransactionWorker,
    WriteIntent,
    return_record,
)
from tools.windows_updater_worker import WindowsReadWorker


class TransactionApi(ReadApi, Protocol):
    def write_current(self, handle: int) -> None: ...
    def synchronize(self, handle: int) -> None: ...


class RestoreArchive(Protocol):
    def verify(self, expected_sha256: str) -> dict[str, object]: ...
    def check(self) -> None: ...


def restoration_guard(
    backup: BackupOwner,
    archive: RestoreArchive | None,
    restored: dict[str, object] | None,
    bindings: dict[str, str],
    *,
    expected_span_bytes: int | None = None,
    finalizer: Mapping[str, object] | None = None,
) -> Callable[[], None]:
    """Retain the complete archive during cleanup deployment and stock restoration."""
    if restored is None and finalizer is None:
        if archive is not None:
            raise ValueError(
                "A user archive is only used by finalizer cleanup or stock restoration"
            )
        return backup.check
    if restored is not None and finalizer is not None:
        raise ValueError("Finalizer installation and stock restoration are separate stages")
    if archive is None:
        raise ValueError("Cleanup or stock restoration requires a retained complete user archive")
    if finalizer is not None:
        if (
            set(finalizer) != {"finalizer_admission_sha256", "user_archive_receipt_sha256"}
            or not bindings.get("predeployment_review_sha256")
            or any(bindings.get(key) != value for key, value in finalizer.items())
        ):
            raise ValueError(
                "Finalizer admission and archive differ from independent physical bindings"
            )
        expected = str_value(finalizer["user_archive_receipt_sha256"])
    else:
        assert restored is not None
        if restored.get("predeployment_review_sha256") is None:
            raise ValueError(
                "Stock restoration lacks its independently selected predeployment review"
            )
        if expected_span_bytes is None or restored.get("span_bytes") != expected_span_bytes:
            raise ValueError(
                "Stock restoration must cover the complete independently verified span"
            )
        for key in (
            "terminal_evidence_sha256",
            "terminal_admission_sha256",
            "terminal_usb_receipt_sha256",
            "user_archive_receipt_sha256",
            "predeployment_review_sha256",
        ):
            if restored.get(key) != bindings.get(key):
                raise ValueError(
                    "Restoration proof differs from the independent physical admission"
                )
        expected = str_value(restored["user_archive_receipt_sha256"])
    if archive.verify(expected).get("receipt_sha256") != expected:
        raise ValueError("The retained user archive differs from the cleanup transaction")

    def check() -> None:
        backup.check()
        archive.check()

    check()
    return check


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
    *,
    restore_archive: RestoreArchive | None = None,
    loader_receipt: bytes | None = None,
    loader_log: bytes | None = None,
) -> dict[str, object]:
    selected = admission.inspect(endpoint, bindings)
    admission.loader_evidence(endpoint, bindings, loader_receipt, loader_log)
    if selected["operation"] != "inspect-system-replicas" or "job_sha256" in selected:
        raise ValueError("Separate read admission required")
    if sha(base) != bindings["base_sha256"] or sha(target) != bindings["target_sha256"]:
        raise ValueError("Image identity differs")
    proposed = plan(base, target)
    restored_span = validate_target_proof(
        target,
        proposed["target"],
        proof,
        base=base,
        context="windows",
        predeployment_review_sha256=bindings.get("predeployment_review_sha256"),
    )
    if proposed["target"]["revision"] != selected["revision"]:
        raise ValueError("Revision differs")
    span = (
        restored_span
        or ((max(len(base), len(target)) + SECTOR_BYTES - 1) // SECTOR_BYTES) * SECTOR_BYTES
    )
    if not 0 < span <= MAX_SPAN:
        raise ValueError("Unsupported system span")
    saved = _backup(backup, selected, bindings)
    check = restoration_guard(
        backup,
        restore_archive,
        decode_object(proof.image_receipt) if restored_span is not None else None,
        bindings,
        finalizer=finalizer_installation(proof),
        expected_span_bytes=(
            int_value(saved.get("restore_span_bytes", selected.get("restore_span_bytes")))
            if restored_span is not None
            else None
        ),
    )
    worker = WindowsReadWorker(endpoint, trace)
    try:
        host = Host(endpoint, worker, bindings, check, trace)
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
    check()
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
    *,
    restore_archive: RestoreArchive | None = None,
    loader_receipt: bytes | None = None,
    loader_log: bytes | None = None,
) -> dict[str, object]:
    if RETURN_MARKER in journal.directory.names():
        raise ValueError(
            "A return attempt is already reserved for this operation; do not repeat it. "
            "Keep the transaction and confirm the calculator state."
        )
    admission.deployment(endpoint, journal.job)
    document = decode_object(journal.job.data)
    bindings = {key: str_value(value) for key, value in object_value(document["bindings"]).items()}
    selected = admission.inspect(endpoint, bindings)
    loaded = admission.loader_evidence(endpoint, bindings, loader_receipt, loader_log)
    saved = _backup(backup, selected, bindings)
    check = restoration_guard(
        backup,
        restore_archive,
        object_value(document["stock_restoration"]) if "stock_restoration" in document else None,
        bindings,
        finalizer=(
            object_value(document["finalizer_installation"])
            if "finalizer_installation" in document
            else None
        ),
        expected_span_bytes=(
            int_value(saved.get("restore_span_bytes", selected.get("restore_span_bytes")))
            if "stock_restoration" in document
            else None
        ),
    )
    bind_restore_to_job(saved, journal.job.table, len(journal.job.desired))
    worker = WindowsTransactionWorker(endpoint, trace, admission, journal)
    try:
        host = Host(endpoint, worker, bindings, check, trace, journal, worker)
    except BaseException:
        worker.abort()
        raise
    returned: dict[str, object] = {}
    try:
        execute(host, journal)
        host.finish()
        check()
        if selected.get("return_command") == "c031":
            if loaded is None:
                raise ValueError("The completed deployment lacks its actual fixed-loader result")
            marker = return_record(admission, journal, endpoint)
            journal.directory.publish(RETURN_MARKER, marker)
            host.check()
            request = {
                "kind": "windows-deployment-return",
                "cdb_hex": (b"\xc0\x31" + bytes(14)).hex(),
                "requested_bytes": 0,
                "direction": "IN",
                "marker_sha256": sha(marker),
            }
            trace.append("transactions", [{**request, "phase": "issued"}])
            assert host.handle is not None
            # No later command can reuse this transport, including on an unknown reply.
            host.failed = True
            worker.return_to_stock(host.handle)
            host.handle = None
            trace.append("transactions", [{**request, "phase": "accepted"}])
            returned = {
                "updater_exit_command_accepted": True,
                "updater_exit_cdb": request["cdb_hex"],
                "updater_exit_worker_closed": True,
                "updater_exit_verified": False,
                "normal_stock_restart_verified": False,
                "safe_to_disconnect_established": False,
                "terminal_return_marker_sha256": sha(marker),
                "next_step": (
                    "The system copies were verified and the original return request was accepted. "
                    "Keep USB connected until the calculator shows its normal Home screen. "
                    "If it does not return, preserve the files and connection; do not repeat the request. / "
                    "系统副本已核验，原厂返回请求已被接受。请保持 USB 连接，等待计算器显示正常主界面。"
                    "若未返回，请保留文件和连接，不要重复操作。"
                ),
            }
    finally:
        host.close()
    check()
    result = {
        "schema": "aspex.windows.deployment-complete.v1",
        "job_sha256": journal.job.digest,
        "admission_sha256": admission.expected_sha256,
        "backup": saved,
        "replicas": host.log["firmware_transfers"],
        "worker_closed_successfully": True,
        "original_system_restart_observed": False,
        "user_data_drive_writes": False,
        **returned,
    }
    trace.append("transactions", [result])
    return result
