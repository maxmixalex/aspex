"""Small local desktop UI using the user's browser and native Windows HID."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import threading
import time
import webbrowser
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from aspex_manager import VERSION, inspection, lifecycle, original_data_backup
from aspex_manager.__main__ import connect, probe
from aspex_manager.archive import copy_archive, verify_archive
from aspex_manager.backup import backup_device
from aspex_manager.deployment import LoaderInputs, RecoveryInputs, reviewed_selection
from aspex_manager.deployment import cancel_preparation as cancel_deployment
from aspex_manager.deployment import run as run_deployment
from aspex_manager.model import Model, ModelConfig
from aspex_manager.operations import install_package, prepare_stream_packages
from aspex_manager.ownership import confirm_retained_exit
from aspex_manager.packages import control_source, inspect
from aspex_manager.recovery import bounded_file, prepare_continuation, verify_recovery
from aspex_manager.restoration import run as run_restoration
from firmware.compatibility import check as check_image
from tools.json_data import decode_object, int_value, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, Journal, sha
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater_transaction import RETURN_MARKER
from tools.windows_updater_worker import UnconfirmedWorkerExitError

LOGGER = logging.getLogger(__name__)


def v2_selection(
    config: Path,
    admission_path: Path,
    admission_sha256: str,
    loading: LoaderInputs,
    journal: Path | None = None,
    transaction_sha256: str | None = None,
) -> tuple[dict[str, object], str | None]:
    """Reopen the production V2 selection locally; no device or output is opened."""
    from tools.windows_deploy_admission import CONNECTION_BINDINGS, CURRENT_CONNECTION, Admission
    from tools.windows_system_replicas import Transaction
    from tools.windows_system_replicas_admission import (
        CAPACITY,
        Evidence,
        inspect_bundle,
        source_identity,
    )
    from tools.windows_system_replicas_admission import (
        inspect as inspect_phase,
    )

    document = decode_object(bounded_file(config, 65536))
    if document.get("schema") != "aspex.windows.system-replicas-config.v2":
        raise ValueError("Explicit full-replica configuration required")
    receipt, log = loading.get("loader_receipt"), loading.get("loader_log")
    if receipt is None or log is None:
        raise ValueError("Select this connection's complete loading results")
    permission = bounded_file(admission_path, 65536)
    if journal is None:
        bindings = {
            key: str_value(value) for key, value in object_value(document.get("bindings")).items()
        }
        admitted = Admission(permission, admission_sha256)
        selected = admitted.inspect(None, bindings)
        if (
            document.get("operation") != "install"
            or document.get("endpoint") is not None
            or CONNECTION_BINDINGS.intersection(bindings)
            or selected.get("operation") != "inspect-system-replicas"
            or selected.get("connection_binding") != CURRENT_CONNECTION
            or "job_sha256" in selected
            or selected.get("complete_system_capacity_capture_authorized") is not True
            or selected.get("system_replicas_source_sha256") != source_identity()
            or type(selected.get("system_capacity_bytes")) is not int
            or selected.get("system_capacity_bytes") != CAPACITY
        ):
            raise ValueError("The separate read permission must authorize complete V2 preparation")
        if admitted.loader_evidence(None, bindings, receipt, log) is None:
            raise ValueError("This connection's fixed loading result is required")
        return document, None
    if transaction_sha256 is None or document.get("transaction_sha256") != transaction_sha256:
        raise ValueError("The selected complete-replica transaction differs")

    def read(name: str, maximum: int = 65536) -> bytes:
        return bounded_file(Path(str_value(document.get(name))), maximum)

    evidence = Evidence(
        read("model_qualification"),
        read("current_image_receipt"),
        read("original_replica_receipt"),
        read("image_receipt", MAX_SPAN),
        read("bootstrap_receipt", MAX_SPAN),
        receipt,
        log,
        read("backup_contract"),
        read("restart_review") if document.get("restart_review") is not None else None,
    )
    with WindowsDirectory(journal, create=False) as directory:
        transaction = Transaction.open(directory, transaction_sha256)
        history = tuple(
            directory.read(f"state-{n:08d}.json") for n in range(transaction.state.generation + 1)
        )
        bundle = inspect_bundle(permission, admission_sha256, transaction.plan, history)
        raw, digest = bundle.phase_permits[0]
        inspect_phase(raw, digest, evidence, transaction.plan, history)
        document = {**document, "operation": decode_object(transaction.plan.raw)["operation"]}
    return document, bundle.output_directory


def completed_return_selection(document: dict[str, object]) -> tuple[Path, str, Path] | None:
    """Pin only the separately supplied return files; runtime admission remains authoritative."""
    value = document.get("completed_system_return")
    if value is None:
        return None
    selected = object_value(value)
    if set(selected) != {"permit", "permit_sha256", "out"}:
        raise ValueError("The separate return selection must specify its file, digest and output")
    permit = Path(str_value(selected["permit"]))
    digest = str_value(selected["permit_sha256"])
    if sha(bounded_file(permit, 65536)) != digest:
        raise ValueError("The independent return permission differs")
    output = Path(str_value(selected["out"]))
    if output.exists():
        raise ValueError("The separate return output already exists; do not retry")
    return permit, digest, output


class Desktop:
    def __init__(
        self,
        model_path: Path | None,
        read_kit: tuple[Path, str, Path] | None = None,
        inspection_kit: tuple[Path, str, Path] | None = None,
        deployment_inputs: tuple[Path, Path, str, Path] | None = None,
        finalizer_program: tuple[Path, str] | None = None,
        data_backup_kit: tuple[Path, str, Path, Path] | None = None,
        data_backup_cleanup: tuple[Path, bool] | None = None,
        data_backup_history: tuple[Path, str] | None = None,
        loader_results: Path | None = None,
        deployment_transaction: tuple[Path, str] | None = None,
        cancellation_admission: tuple[Path, str] | None = None,
    ) -> None:
        kits = sum(
            value is not None
            for value in (read_kit, inspection_kit, deployment_inputs, data_backup_kit)
        )
        if kits > 1 or (kits and model_path is not None):
            raise ValueError("Choose one physical maintenance, inspection or uninstall read kit")
        if finalizer_program is not None and (model_path is not None or inspection_kit is not None):
            raise ValueError("Uninstall program selection cannot use model or inspection-only mode")
        from aspex_manager.uninstall_program import select as select_program

        if data_backup_cleanup is not None and data_backup_kit is None:
            raise ValueError("Data-backup preparation requires its independently selected kit")
        if data_backup_history is not None and (
            data_backup_kit is None or data_backup_cleanup is None or finalizer_program is None
        ):
            raise ValueError("Maintenance history requires the complete fixed cleanup selection")
        if data_backup_kit is not None:
            selected_data = original_data_backup.load_selection(*data_backup_kit[:2])
            if selected_data.history_sha256 != (
                data_backup_history[1] if data_backup_history else None
            ):
                raise ValueError("Selected maintenance history differs from the data-backup permit")
            if selected_data.history_sha256 is not None and data_backup_cleanup is None:
                raise ValueError("Maintenance history is only consumed during cleanup preparation")
            original_data_backup.select_cleanup(
                data_backup_cleanup[0] if data_backup_cleanup else None,
                finalizer_program[0] if finalizer_program else None,
                finalizer_program[1] if finalizer_program else None,
                data_backup_cleanup[1] if data_backup_cleanup else False,
                selected_data.updater.revision,
            )
        self.finalizer_program = select_program(*finalizer_program) if finalizer_program else None
        self.data_backup_kit = data_backup_kit
        self.data_backup_cleanup = data_backup_cleanup
        self.data_backup_history = data_backup_history
        self.data_backup_program = finalizer_program if data_backup_kit is not None else None
        self.data_backup_started = False
        self.deployment_inputs = (
            {
                "config": str(deployment_inputs[0]),
                "admission": str(deployment_inputs[1]),
                "admission_sha256": deployment_inputs[2],
                "backup": str(deployment_inputs[3]),
            }
            if deployment_inputs is not None
            else None
        )
        self.model = Model(ModelConfig.load(model_path)) if model_path else None
        self.lock = threading.Lock()
        self.job: dict[str, object] = {"state": "idle", "message": "Ready"}
        self.worker: threading.Thread | None = None
        self.worker_check = threading.Event()
        self.closing = False
        self.deployment: dict[str, str] | None = None
        self.read_kit = (
            {"kit": str(read_kit[0]), "kit_sha256": read_kit[1], "backup": str(read_kit[2])}
            if read_kit
            else None
        )
        self.output = Path.home() / "Downloads" / "Aspex"
        self.inspection_kit = inspection_kit
        self.inspection_started = False
        self.inspection_mode = inspection.FULL_INSPECTION
        self.connection_ended = False
        self.loading_consumed = False
        self.v2_attempt_started = False
        self.fixed_loading_directory: Path | None = None
        self.fixed_loading: LoaderInputs | None = None
        self.fixed_loading_name: str | None = None
        self.cancellation: tuple[dict[str, str], LoaderInputs] | None = None
        if loader_results is not None:
            loading: LoaderInputs = {
                "loader_receipt": bounded_file(loader_results / "load-receipt.json", 65536),
                "loader_log": bounded_file(loader_results / "run.jsonl", inspection.MAX_LOADER_LOG),
            }
            if inspection_kit is not None:
                selected = inspection.load_selection(*inspection_kit[:2])
                inspection.validate_loader(
                    selected, loading["loader_receipt"], loading["loader_log"]
                )
            elif deployment_inputs is not None:
                if decode_object(bounded_file(deployment_inputs[0], 65536)).get("schema") == (
                    "aspex.windows.system-replicas-config.v2"
                ):
                    # A preselected transaction is reopened below after the
                    # same loading bytes have been retained on this Desktop.
                    if deployment_transaction is None:
                        v2_selection(*deployment_inputs[:3], loading)
                else:
                    _, endpoint, bindings, admission, _ = reviewed_selection(*deployment_inputs[:3])
                    admission.loader_evidence(
                        endpoint, bindings, loading["loader_receipt"], loading["loader_log"]
                    )
            elif data_backup_kit is not None:
                selected = original_data_backup.load_selection(*data_backup_kit[:2]).updater
                inspection.validate_loader(
                    selected, loading["loader_receipt"], loading["loader_log"]
                )
            else:
                raise ValueError("Loading results require the matching physical kit launcher")
            self.fixed_loading = loading
            self.fixed_loading_directory = loader_results
            self.fixed_loading_name = loader_results.name

        if deployment_transaction is not None:
            if self.deployment_inputs is None:
                raise ValueError("A saved transaction requires the deployment kit")
            journal, digest = deployment_transaction
            document = decode_object(bounded_file(Path(self.deployment_inputs["config"]), 65536))
            name = (
                "transaction.json"
                if document.get("schema") == "aspex.windows.system-replicas-config.v2"
                else "job.json"
            )
            raw = bounded_file(journal / name, 32 * 1024 * 1024)
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("Saved transaction differs from the independent launcher digest")
            selected_operation = {key: self.deployment_inputs[key] for key in ("config", "backup")}
            selected_operation.update(journal=str(journal), job_sha256=digest)
            if self.select_operation(selected_operation) is None:
                raise ValueError("Saved transaction requires its matching write admission")

        if cancellation_admission is not None:
            if deployment_transaction is None or self.fixed_loading is None:
                raise ValueError(
                    "Cancellation selection requires the exact saved transaction and current loading results"
                )
            self.select_cancellation(*cancellation_admission)

    def select_cancellation(self, path: Path, digest: str) -> None:
        """Restore a UI choice from a separately reviewed, still-unwritten local job."""
        if self.deployment is None or self.fixed_loading is None:
            raise ValueError("Select the transaction and loading results before cancellation")
        original = self.deployment
        loading = self.fixed_loading
        config, endpoint, _bindings, admission, selected = reviewed_selection(
            Path(original["config"]), path, digest
        )
        if (
            selected.get("operation") != "inspect-system-replicas"
            or selected.get("return_command") != "c031"
            or "job_sha256" in selected
            or config.get("user_archive") is not None
        ):
            raise ValueError(
                "Cancellation requires the separately reviewed original read admission"
            )
        base = bounded_file(Path(str_value(config.get("base_image"))), MAX_SPAN)
        target = bounded_file(Path(str_value(config.get("target_image"))), MAX_SPAN)
        with WindowsDirectory(Path(original["journal"]), create=False) as directory:
            if RETURN_MARKER in directory.names():
                raise ValueError(
                    "A return attempt is already reserved; do not reuse this connection"
                )
            data = directory.read("job.json")
            if sha(data) != original["job_sha256"]:
                raise ValueError("The saved cancellation transaction changed")
            document = decode_object(data)
            if "stock_restoration" in document or "finalizer_installation" in document:
                raise ValueError(
                    "Only an original-system installation preparation can be cancelled"
                )
            bindings = {
                key: str_value(value) for key, value in object_value(document["bindings"]).items()
            }
            admission.inspect(endpoint, bindings)
            loaded = admission.loader_evidence(
                endpoint, bindings, loading["loader_receipt"], loading["loader_log"]
            )
            if (
                loaded is None
                or bindings.get("loader_receipt_sha256") != sha(loading["loader_receipt"])
                or bindings.get("loader_log_sha256") != sha(loading["loader_log"])
            ):
                raise ValueError(
                    "Cancellation must use the loading results stored with this transaction"
                )
            journal = Journal.load(
                directory, base, target, bindings, original["job_sha256"], context="windows"
            )
            if (
                check_image(base, revision=int_value(selected["revision"]))["exact_original_image"]
                is not True
            ):
                raise ValueError("Cancellation requires the exact original system base")
            state = journal.state
            if state.generation != 0 or state.cursor != 0 or state.pending or state.complete:
                # A valid progressed job can still be continued or recovered.
                # Optional cancellation must not prevent opening that selection.
                self.cancellation = None
                return
        # No journal state is changed. The existing backend repeats every check
        # while retaining the real owners before it may send a device command.
        self.cancellation = (
            {
                **original,
                "admission": str(path.resolve()),
                "admission_sha256": digest,
            },
            loading.copy(),
        )

    def select_operation(self, selected: dict[str, str]) -> dict[str, str] | None:
        """Select saved inputs only; the device entry reopens and verifies the journal."""
        admission_selection: dict[str, str] | None = None
        if self.deployment_inputs is not None:
            supplied = self.deployment_inputs
            config = Path(selected["config"])
            admitted: dict[str, object]
            if decode_object(bounded_file(config, 65536)).get("schema") == (
                "aspex.windows.system-replicas-config.v2"
            ):
                document, output = v2_selection(
                    config,
                    Path(supplied["admission"]),
                    supplied["admission_sha256"],
                    self.fixed_loading or {},
                    Path(selected["journal"]),
                    selected["job_sha256"],
                )
                completed_return_selection(document)
                assert output is not None
                self.deployment = {
                    **selected,
                    "trace": output,
                    "operation": str_value(document["operation"]),
                }
                return {key: supplied[key] for key in ("admission", "admission_sha256")}
            _, _, _, _, admitted = reviewed_selection(
                config, Path(supplied["admission"]), supplied["admission_sha256"]
            )
            if admitted.get("operation") in ("install-or-update", "restore-stock"):
                if admitted.get("job_sha256") != selected["job_sha256"]:
                    raise ValueError(
                        "The maintenance package selects a different saved transaction"
                    )
                admission_selection = {
                    key: supplied[key] for key in ("admission", "admission_sha256")
                }
        self.deployment = selected
        return admission_selection

    def snapshot(self) -> dict[str, object]:
        with self.lock:
            job = dict(self.job)
        panel = self.model.panel if self.model else None
        running = bool(panel and panel.alive())
        return {
            "mode": "emulator" if self.model else "physical",
            "version": VERSION,
            "running": running,
            "job": job,
            "output": str(self.output),
            "deployment": self.deployment,
            "connection_ended": self.connection_ended,
            "loading_results_consumed": self.loading_consumed,
            "deployment_attempt_started": self.v2_attempt_started,
            "cancellation_available": self.cancellation is not None,
            "loading_results_selected": self.fixed_loading is not None,
            "loading_results_name": self.fixed_loading_name,
            "deployment_inputs": self.deployment_inputs,
            "read_kit": self.read_kit,
            "inspection_available": self.inspection_kit is not None and not self.inspection_started,
            "inspection_selected": self.inspection_kit is not None,
            "inspection_mode": self.inspection_mode,
            "data_backup_selected": self.data_backup_kit is not None,
            "data_backup_available": self.data_backup_kit is not None
            and not self.data_backup_started,
            "data_backup_cleanup_selected": self.data_backup_cleanup is not None,
            "data_backup_history_selected": self.data_backup_history is not None,
            "finalizer_program_selected": self.finalizer_program is not None,
        }

    def progress(self, message: str) -> None:
        with self.lock:
            self.job["message"] = message

    def destination(self, label: str) -> Path:
        self.output.mkdir(parents=True, exist_ok=True)
        return self.output / (
            time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "-" + secrets.token_hex(3) + "-" + label
        )

    @staticmethod
    def package(request: dict[str, object]) -> bytes:
        return base64.b64decode(str_value(request["data"], "package"), validate=True)

    @staticmethod
    def loading_results(request: dict[str, object]) -> LoaderInputs:
        def decoded(name: str, limit: int) -> bytes:
            encoded = str_value(request[name])
            if len(encoded) > 2 * limit:
                raise ValueError("The loading-result file is too large")
            return Desktop.package({"data": encoded})

        loading: LoaderInputs = {}
        if request.get("loader_receipt") is not None:
            loading["loader_receipt"] = decoded("loader_receipt", 65536)
        if request.get("loader_log") is not None:
            loading["loader_log"] = decoded("loader_log", inspection.MAX_LOADER_LOG)
        return loading

    def selected_loading_results(self, request: dict[str, object]) -> LoaderInputs:
        if self.v2_attempt_started:
            raise ValueError(
                "This complete-replica attempt has already started; preserve its result without retry"
            )
        if self.loading_consumed:
            raise ValueError("These loading results were used for a return attempt; do not retry")
        if self.connection_ended:
            raise ValueError(
                "The return operation finished; these loading results cannot be reused"
            )
        if self.fixed_loading is not None:
            if {"loader_receipt", "loader_log"}.intersection(request):
                raise ValueError("The launcher-selected loading results cannot be overridden")
            return self.fixed_loading.copy()
        return self.loading_results(request)

    def start(self, request: dict[str, object]) -> dict[str, object]:
        with self.lock:
            if request.get("action") == "worker-check":
                if not self.job.get("waiting_for_worker_exit"):
                    raise RuntimeError("No pending worker exit to check")
                self.worker_check.set()
                return {"accepted": True}
            if self.closing:
                raise RuntimeError("Aspex Manager is closing")
            if self.job["state"] == "running":
                raise RuntimeError("Wait for the current operation to finish")
            self.job = {"state": "running", "message": "Starting", "action": request.get("action")}
        self.worker = threading.Thread(target=self.run, args=(request,), daemon=False)
        try:
            self.worker.start()
        except RuntimeError as error:
            with self.lock:
                self.job.update(state="failed", message=str(error))
            raise
        return {"accepted": True}

    def run(self, request: dict[str, object]) -> None:
        try:
            result = self.perform(request)
        except Exception as error:
            LOGGER.exception("The desktop operation failed")
            with self.lock:
                self.job.update(state="failed", message=str(error))
                if isinstance(error, UnconfirmedWorkerExitError):
                    self.closing = True
                    self.job["restart_required"] = True
            if isinstance(error, UnconfirmedWorkerExitError):
                self.wait_for_worker_exit(error)
        else:
            transport = result.get("transport", result) if isinstance(result, dict) else None
            if isinstance(transport, dict) and (
                transport.get("updater_exit_command_accepted") is True
                and transport.get("updater_exit_worker_closed") is True
            ):
                self.connection_ended = True
                self.fixed_loading = None
                self.cancellation = None
            with self.lock:
                self.job.update(state="completed", message="Completed", result=result)

    def wait_for_worker_exit(self, error: UnconfirmedWorkerExitError) -> None:
        # Stay on the exact operation thread that owns the native handles.
        # The UI can request an immediate observation; automatic observations
        # are bounded and never release a child gate or replay a device command.
        with self.lock:
            self.closing = True
            self.job.update(
                state="waiting",
                restart_required=True,
                waiting_for_worker_exit=True,
                message="Waiting for the USB worker to exit. Keep Manager and the calculator connected. Manager checks automatically; no device command is repeated.",
            )
        try:
            while not confirm_retained_exit(error):
                self.worker_check.wait(0.5)
                self.worker_check.clear()
        except Exception as cleanup_error:
            LOGGER.exception("Retained deployment cleanup failed")
            with self.lock:
                self.job.update(
                    state="failed",
                    waiting_for_worker_exit=False,
                    worker_exit_confirmed=error.owner._exit_confirmed,
                    message=(
                        "Worker exit was confirmed, but local cleanup failed. Preserve the files and close Manager before reopening the saved transaction."
                        if error.owner._exit_confirmed
                        else "Worker exit could not be observed. Keep Manager and the calculator connected and preserve the files. "
                        + str(cleanup_error)
                    ),
                )
            return
        with self.lock:
            self.closing = False
            self.job.update(
                state="failed",
                restart_required=False,
                waiting_for_worker_exit=False,
                worker_exit_confirmed=True,
                message="The USB worker has exited and its handles have been released. The operation did not complete. Preserve the evidence and reopen the same operation before continuing, or close Manager.",
            )

    def input(self, request: dict[str, object]) -> dict[str, bool]:
        # Hold the same lock used to reserve a background operation until this
        # input completes. A newly reserved job must never race a panel key.
        with self.lock:
            if self.closing or self.job["state"] == "running":
                raise RuntimeError("Wait for the current operation before using the panel")
            if self.model is None:
                raise ValueError("Select an emulator configuration to use the panel")
            return self.model.action(request)

    def begin_close(self) -> None:
        with self.lock:
            if self.job.get("restart_required") and not self.job.get("worker_exit_confirmed"):
                raise RuntimeError(
                    "Writer exit is unconfirmed. Keep Manager and the device connected; "
                    "preserve the logs and confirm the worker has exited before recovery."
                )
            if self.job["state"] == "running":
                raise RuntimeError("Finish the current operation before closing Manager")
            self.closing = True

    def perform(self, request: dict[str, object]) -> object:
        action = str_value(request["action"], "action")
        if self.inspection_kit is not None and action != "updater-inspect":
            raise ValueError("This launcher only supports its reviewed read-only inspection")
        if self.data_backup_kit is not None and action != "original-data-backup":
            raise ValueError("This launcher only supports its reviewed original data backup")
        if action == "original-data-backup":
            if self.model is not None or self.data_backup_kit is None:
                raise ValueError("Open the independently reviewed data-backup launcher")
            if self.data_backup_started:
                raise ValueError(
                    "This backup was already started; preserve its evidence, without retry"
                )
            expected_keys = (
                {"action"}
                if self.fixed_loading is not None
                else {"action", "loader_receipt", "loader_log"}
            )
            if set(request) != expected_keys:
                raise ValueError(
                    "Use only the fixed loading selection or the two completed loading-result files"
                )
            path, permit_digest, original, archive = self.data_backup_kit
            selected_data = original_data_backup.load_selection(path, permit_digest)
            loading = self.selected_loading_results(request)
            inspection.validate_loader(
                selected_data.updater, loading["loader_receipt"], loading["loader_log"]
            )
            output, trace = (
                self.destination("original-data-backup"),
                self.destination("data-backup-trace"),
            )
            self.data_backup_started = True
            with self.lock:
                self.job["saved_files"] = {"output": str(output), "trace": str(trace)}
            self.progress("Creating the complete backup / 正在创建完整备份")
            return original_data_backup.run(
                path,
                permit_digest,
                original,
                archive,
                output,
                trace,
                loader_receipt=loading["loader_receipt"],
                loader_log=loading["loader_log"],
                installed_image=self.data_backup_cleanup[0] if self.data_backup_cleanup else None,
                all_aspex_resources=self.data_backup_cleanup[1]
                if self.data_backup_cleanup
                else False,
                finalizer_program=self.data_backup_program[0] if self.data_backup_program else None,
                finalizer_review_sha256=self.data_backup_program[1]
                if self.data_backup_program
                else None,
                history_path=self.data_backup_history[0] if self.data_backup_history else None,
                expected_history_sha256=self.data_backup_history[1]
                if self.data_backup_history
                else None,
            )
        if action == "updater-inspect":
            if set(request) - {"action", "loader_receipt", "loader_log"}:
                raise ValueError("The reviewed inspection launcher supplies the mode and all paths")
            if self.model is not None or self.inspection_kit is None:
                raise ValueError(
                    "Open the independently reviewed inspection launcher in physical mode"
                )
            if self.inspection_started:
                raise ValueError(
                    "This inspection was already started. Preserve its saved evidence for review; no automatic retry is available"
                )
            path, inspection_digest, backup = self.inspection_kit
            selected_inspection = inspection.load_selection(path, inspection_digest)
            self.inspection_mode = selected_inspection.mode
            loading = self.selected_loading_results(request)
            inspection.validate_loader(
                selected_inspection, loading.get("loader_receipt"), loading.get("loader_log")
            )
            output, trace = (
                self.destination("updater-inspection"),
                self.destination("inspection-trace"),
            )
            self.inspection_started = True
            with self.lock:
                self.job["saved_files"] = {"output": str(output), "trace": str(trace)}
            self.progress(
                "Saving current maintenance records and their archive program before update / 正在更新前保存当前维护记录及配套归档程序"
                if selected_inspection.mode == inspection.PRE_UPDATE_HISTORY
                else "Checking the retained backup and current metadata before one return request; prior system images are not reread / 正在核对原始备份及本次元数据，随后仅请求一次返回；不重读已核验的系统映像"
                if selected_inspection.mode == inspection.SHORT_RETURN
                else "Checking the retained original backup, then reading the three actual system images / 正在核对原始备份并只读检查三份系统映像"
            )
            return inspection.run(path, inspection_digest, backup, output, trace, **loading)
        if action == "uninstall-program-select":
            from aspex_manager.uninstall_program import import_platform

            if self.finalizer_program is None:
                raise ValueError(
                    "Open the release launcher with its independent uninstall program review"
                )
            if len(str_value(request.get("data"))) > 128 * 1024 * 1024:
                raise ValueError("The public platform package is too large")
            self.finalizer_program = import_platform(
                self.package(request), self.finalizer_program, self.destination("uninstall-program")
            )
            return {
                "program_selected": True,
                "device_writes_performed": False,
                "next_step": "The uninstall program matches the independent release review. It grants no device permission.",
            }
        if action in (
            "lifecycle-select",
            "lifecycle-collect",
            "lifecycle-continue",
            "lifecycle-verify",
        ):
            if self.model is not None:
                raise ValueError("Physical USB proof collection cannot run in model mode")
            values = dict(self.read_kit or {})
            for key in ("kit", "kit_sha256", "backup", "usb_output"):
                if request.get(key):
                    values[key] = str_value(request[key])
            if not all(values.get(key) for key in ("kit", "kit_sha256", "backup")):
                raise ValueError(
                    "Select the independently reviewed read kit and complete backup before USB proof collection"
                )
            path, reviewed_digest, backup = (
                Path(values["kit"]),
                values["kit_sha256"],
                Path(values["backup"]),
            )
            self.progress("Verifying the reviewed read kit, embedded image and complete backup")
            if action == "lifecycle-select":
                result = lifecycle.describe(lifecycle.load_kit(path, reviewed_digest), backup)
            elif action == "lifecycle-collect":
                proof_output, proof_trace = (
                    self.destination("usb-proof"),
                    self.destination("proof-trace"),
                )
                with self.lock:
                    self.job["saved_files"] = {
                        "usb_output": str(proof_output),
                        "trace": str(proof_trace),
                    }
                result = lifecycle.collect(path, reviewed_digest, backup, proof_output, proof_trace)
                values["usb_output"] = str_value(result["usb_output"])
            else:
                if not values.get("usb_output"):
                    raise ValueError(
                        "Collect or reopen the exact first-stage USB proof before continuing"
                    )
                if action == "lifecycle-verify":
                    result = lifecycle.verify_saved(
                        path, reviewed_digest, backup, Path(values["usb_output"])
                    )
                    self.read_kit = values
                    return result
                saved_operation = self.deployment_inputs or self.deployment or {}
                source_config = str_value(
                    request.get("config") or saved_operation.get("config", "")
                )
                original_backup = str_value(
                    request.get("original_backup") or saved_operation.get("backup", "")
                )
                result = lifecycle.continue_cleanup(
                    path,
                    reviewed_digest,
                    backup,
                    Path(values["usb_output"]),
                    self.destination("continuation"),
                    program=self.finalizer_program,
                    original_backup=Path(original_backup) if original_backup else None,
                    config=Path(source_config) if source_config else None,
                )
                self.deployment_inputs = {
                    key: str_value(value)
                    for key, value in object_value(result.get("deployment_inputs", {})).items()
                } or None
                self.deployment = None
            self.read_kit = values
            return result
        if action == "updater-new":
            self.cancellation = None
            if self.model is not None:
                raise ValueError("The reviewed Windows updater cannot run in model mode")
            self.deployment = None
            return {
                "transaction_selection_cleared": True,
                "device_writes_performed": False,
                "next_step": "Previous transaction selection cleared. Existing files are retained. Select the reviewed read admission before preparing a new transaction.",
            }
        if action == "platform-prepare":
            from aspex_manager.platform_install import MAX_PLATFORM_BYTES
            from aspex_manager.platform_install import prepare as prepare_platform

            if self.model is not None:
                raise ValueError("Select physical maintenance before preparing a platform image")
            encoded = str_value(request.get("data"))
            if len(encoded) > 2 * MAX_PLATFORM_BYTES:
                raise ValueError("The public platform package is too large")
            selected: dict[str, str] = dict(self.deployment_inputs or {})
            for key in ("config", "admission", "admission_sha256", "backup"):
                if request.get(key):
                    selected[key] = str_value(request[key])
            if not all(
                selected.get(key) for key in ("config", "admission", "admission_sha256", "backup")
            ):
                raise ValueError(
                    "Open the reviewed maintenance selection and original backup first"
                )
            saved_read = request.get("inspection_result")
            if saved_read is not None and len(str_value(saved_read)) > 2 * 1024 * 1024:
                raise ValueError("The saved system inspection result is too large")
            self.progress("Preparing installation files locally; no device is opened")
            result = prepare_platform(
                self.package(request),
                Path(selected["config"]),
                Path(selected["admission"]),
                selected["admission_sha256"],
                Path(selected["backup"]),
                self.destination("installation-files"),
                inspection_result=self.package({"data": saved_read}) if saved_read else None,
            )
            self.deployment_inputs = {
                key: str_value(value)
                for key, value in object_value(result["deployment_inputs"]).items()
            }
            self.deployment = None
            return result
        if action == "updater-select":
            self.cancellation = None
            if self.model is not None:
                raise ValueError("The reviewed Windows updater cannot run in model mode")
            if request.get("data") is not None:
                encoded = str_value(request["data"])
                if len(encoded) > 2 * 1024 * 1024:
                    raise ValueError("The saved transaction result is too large")
                raw = self.package(request)
                if not 0 < len(raw) <= 1024 * 1024:
                    raise ValueError("The saved transaction result is empty or too large")
            else:
                raw = bounded_file(Path(str_value(request["result"])), 1024 * 1024)
            saved = decode_object(raw)
            if saved.get("schema") not in {
                "aspex.windows.deployment-prepared.v1",
                "aspex.windows.deployment-complete.v1",
                "aspex.manager.system-replicas-prepared.v2",
                "aspex.manager.system-replicas-complete.v2",
            }:
                raise ValueError("Select a saved Manager transaction result")
            transaction_fields = saved.get("transaction")
            if transaction_fields is None and saved.get("schema") in {
                "aspex.manager.system-replicas-prepared.v2",
                "aspex.manager.system-replicas-complete.v2",
            }:
                if self.deployment is None:
                    raise ValueError(
                        "Open the supplied continuation launcher for this exact saved operation"
                    )
                # V2's backend receipt is unchanged. Reuse only the transaction
                # already selected by this window/launcher, never infer a path.
                transaction_fields = self.deployment
            transaction = object_value(transaction_fields)
            selected = {
                key: str_value(transaction[key])
                for key in ("config", "backup", "journal", "job_sha256")
            }
            if selected["job_sha256"] != saved.get("job_sha256", saved.get("transaction_sha256")):
                raise ValueError("Saved transaction identity differs from its result")
            admission_selection = self.select_operation(selected)
            if saved.get("restoration") is not None:
                restored = object_value(saved["restoration"])
                self.read_kit = {
                    key: str_value(restored[key])
                    for key in ("kit", "kit_sha256", "backup", "usb_output")
                }
            return {
                "transaction": selected,
                **(
                    {"admission_selection": admission_selection}
                    if admission_selection is not None
                    else {}
                ),
                **({"restoration": self.read_kit} if saved.get("restoration") is not None else {}),
                "device_writes_performed": False,
                "next_step": (
                    "The saved operation matches the maintenance package. Choose Install, update or continue when ready."
                    if admission_selection is not None
                    else "Saved operation selected. Its matching independent write review is still required before continuing."
                ),
            }
        if action == "updater-cancel":
            if set(request) != {"action"}:
                raise ValueError("Cancellation uses only this prepared operation")
            cancellation_selection = self.cancellation
            if cancellation_selection is None:
                raise ValueError("This preparation cannot be cancelled again")
            # Consume the UI capability before any operation; backend owns the
            # durable marker and rejects a changed or already-started journal.
            self.cancellation = None
            self.loading_consumed = True
            self.fixed_loading = None
            self.deployment = None
            cancellation_inputs, cancellation_loader = cancellation_selection
            trace = self.destination("cancel-trace")
            with self.lock:
                self.job["saved_files"] = {
                    "journal": cancellation_inputs["journal"],
                    "trace": str(trace),
                    "backup": cancellation_inputs["backup"],
                }
            self.progress("Ending preparation without installing / 正在取消准备，不安装")
            return cancel_deployment(
                Path(cancellation_inputs["config"]),
                Path(cancellation_inputs["admission"]),
                cancellation_inputs["admission_sha256"],
                Path(cancellation_inputs["backup"]),
                Path(cancellation_inputs["journal"]),
                trace,
                job_sha256=cancellation_inputs["job_sha256"],
                loader_receipt=cancellation_loader["loader_receipt"],
                loader_log=cancellation_loader["loader_log"],
            )
        if action in (
            "updater-prepare",
            "updater-deploy",
            "updater-recover",
            "restoration-prepare",
            "restoration-deploy",
            "restoration-recover",
        ):
            if self.model is not None:
                raise ValueError("The reviewed Windows updater cannot run in model mode")
            self.progress("Verifying the reviewed device, backup and immutable transaction")
            # Preparation cannot issue write permission. Only the immutable job
            # and its locations carry forward; Deploy still needs its separate
            # independently reviewed admission and exact admission hash.
            preparing = action.endswith("-prepare")
            restoring = action.startswith("restoration-")
            recovery: RecoveryInputs = (
                {"recover_connection": True} if action.endswith("-recover") else {}
            )
            previous = self.deployment if not preparing else None
            self.cancellation = None
            loading = self.selected_loading_results(request)

            def selected_value(key: str) -> str:
                value = request.get(key)
                if value is not None and value != "":
                    return str_value(value, key)
                if previous is not None and key in previous:
                    return previous[key]
                raise ValueError("Select the " + key + " before continuing")

            config = Path(selected_value("config"))
            backup = Path(selected_value("backup"))
            if preparing:
                journal = (
                    Path(str_value(request["journal"]))
                    if request.get("journal")
                    else self.destination("transaction")
                )
                job_hash = None
            else:
                journal = Path(selected_value("journal"))
                job_hash = selected_value("job_sha256")
            v2 = decode_object(bounded_file(config, 65536)).get("schema") == (
                "aspex.windows.system-replicas-config.v2"
            )
            return_selection = None
            admitted_output = None
            if v2:
                document, admitted_output = v2_selection(
                    config,
                    Path(str_value(request["admission"])),
                    str_value(request["admission_sha256"]),
                    loading,
                    None if preparing else journal,
                    job_hash,
                )
                if restoring and document.get("operation") != "restore-original":
                    raise ValueError("The selected full-replica operation is not stock restoration")
                if not preparing:
                    return_selection = completed_return_selection(document)
                    if return_selection is not None and self.fixed_loading_directory is None:
                        raise ValueError(
                            "Automatic return requires the launcher-selected loading directory"
                        )
            trace = (
                Path(str_value(request["trace"]))
                if request.get("trace")
                else Path(admitted_output)
                if admitted_output is not None
                else self.destination("trace")
            )
            if v2 and not preparing:
                self.v2_attempt_started = True
            try:
                if restoring and not v2:
                    read_kit = dict(self.read_kit or {})
                    for key in ("kit", "kit_sha256", "usb_output"):
                        if request.get(key):
                            read_kit[key] = str_value(request[key])
                    if request.get("user_archive"):
                        read_kit["backup"] = str_value(request["user_archive"])
                    if not all(
                        read_kit.get(key) for key in ("kit", "kit_sha256", "backup", "usb_output")
                    ):
                        raise ValueError(
                            "Select the reviewed terminal read kit, complete user archive and stage-nine USB proof before stock restoration"
                        )
                    result = run_restoration(
                        config,
                        Path(str_value(request["admission"])),
                        str_value(request["admission_sha256"]),
                        backup,
                        journal,
                        trace,
                        job_sha256=job_hash,
                        kit_path=Path(read_kit["kit"]),
                        kit_sha256=read_kit["kit_sha256"],
                        user_archive=Path(read_kit["backup"]),
                        usb_output=Path(read_kit["usb_output"]),
                        **loading,
                        **recovery,
                    )
                    self.read_kit = read_kit
                else:
                    result = run_deployment(
                        config,
                        Path(str_value(request["admission"])),
                        str_value(request["admission_sha256"]),
                        backup,
                        journal,
                        trace,
                        job_sha256=job_hash,
                        **loading,
                        **recovery,
                    )
            finally:
                saved_files = {}
                for label, path in (("journal", journal), ("trace", trace), ("backup", backup)):
                    try:
                        if path.exists():
                            saved_files[label] = str(path.resolve())
                    except OSError:
                        # An output-path observation must not replace the actual
                        # transport/ownership failure or release retained owners.
                        continue
                with self.lock:
                    self.job["saved_files"] = saved_files
            if v2 and not preparing:
                if (
                    result.get("schema") != "aspex.manager.system-replicas-complete.v2"
                    or result.get("transaction_sha256") != job_hash
                    or result.get("all_three_replicas_verified") is not True
                    or result.get("worker_closed_successfully") is not True
                ):
                    raise ValueError(
                        "The complete-replica operation did not produce a closed completion"
                    )
                result = {**result, "job_sha256": job_hash}
                if return_selection is not None:
                    from aspex_manager.system_replicas_return import run as return_system

                    return_path, return_digest, return_output = return_selection
                    assert self.fixed_loading_directory is not None and job_hash is not None
                    self.loading_consumed = True
                    with self.lock:
                        saved_files["return_output"] = str(return_output)
                        self.job["saved_files"] = saved_files
                    self.progress(
                        "Checking the completed system operation before the separate return / 正在核对完整系统操作并执行独立返回"
                    )
                    # The production entry reopens the actual deep cursor-3 state,
                    # completion, retained backup and Loader; it alone may send X.
                    returned = return_system(
                        return_path,
                        return_digest,
                        journal,
                        job_hash,
                        trace / "result.json",
                        return_output,
                        backup,
                        Path(str_value(document.get("backup_contract"))),
                        self.fixed_loading_directory,
                    )
                    result = {**result, "transport": returned, "next_step": returned["next_step"]}
                else:
                    result = {
                        **result,
                        "next_step": "All three copies are verified. Keep the connection and await the independently reviewed return step. / 三份系统副本已核验。请保持连接，等待独立审定的返回步骤。",
                    }
            digest = result.get("job_sha256")
            if isinstance(digest, str):
                if preparing:
                    self.deployment_inputs = None
                self.deployment = {
                    "config": str(
                        Path(str_value(result["deployment_config"])).resolve()
                        if v2 and preparing
                        else config.resolve()
                    ),
                    "backup": str(backup.resolve()),
                    "journal": str(journal.resolve()),
                    "job_sha256": digest,
                    **({"operation": str_value(document["operation"])} if v2 else {}),
                }
                if (
                    preparing
                    and not restoring
                    and result.get("schema") == "aspex.windows.deployment-prepared.v1"
                    and result.get("actual_device_writes") is False
                    and result.get("cancellation_available") is True
                    and "loader_receipt" in loading
                    and "loader_log" in loading
                ):
                    original_admission = Path(str_value(request["admission"]))
                    original_digest = str_value(request["admission_sha256"])
                    _, _, _, _, prepared_admission = reviewed_selection(
                        config, original_admission, original_digest
                    )
                    if (
                        prepared_admission.get("operation") == "inspect-system-replicas"
                        and prepared_admission.get("return_command") == "c031"
                    ):
                        self.cancellation = (
                            {
                                **self.deployment,
                                "admission": str(original_admission.resolve()),
                                "admission_sha256": original_digest,
                            },
                            loading.copy(),
                        )
                result = {
                    **result,
                    "transaction": self.deployment,
                    "trace": str(trace.resolve()),
                    "next_step": result["next_step"]
                    if (restoring and not v2)
                    or (v2 and not preparing)
                    or result.get("updater_exit_command_accepted") is True
                    else (
                        "The three system copies were read and the transaction was saved. "
                        "Select the separate write admission for this exact transaction, "
                        "then choose Write or resume. Manager has retained its paths and identity."
                        if preparing
                        else "All three system copies were verified. Keep the backup and transaction "
                        "until the calculator has restarted successfully."
                    ),
                }
            return result
        if action in ("finalizer-verify", "finalizer-continue"):
            self.progress("Reopening the exact image, complete backup and both USB proof reads")
            image = Path(str_value(request["image"], "exact finalizer image directory"))
            image_hash = str_value(request["image_sha256"], "reviewed image SHA-256")
            usb_output = Path(str_value(request["usb_output"], "saved USB proof directory"))
            backup = Path(str_value(request["backup"], "external backup directory"))
            if action == "finalizer-continue":
                return prepare_continuation(
                    image,
                    image_hash,
                    usb_output,
                    backup,
                    Path(str_value(request["output"], "new continuation package file")),
                )
            return verify_recovery(image, image_hash, usb_output, backup)
        if action == "archive-copy":
            self.progress(
                "Copying the saved original files and FAT tree; verifying both source passes"
            )
            return copy_archive(
                Path(str_value(request["mount"], "mounted calculator volume")),
                Path(str_value(request["capture"], "exact capture directory")),
                Path(str_value(request["output"], "new external backup directory")),
            )
        if action == "archive-verify":
            self.progress("Flushing and independently reopening every external backup payload")
            return verify_archive(
                Path(str_value(request["backup"], "external backup directory")),
                str_value(request["receipt_sha256"], "receipt SHA-256"),
            )
        if action == "inspect":
            return asdict(inspect(self.package(request)))
        if action == "prepare":
            return prepare_stream_packages([self.package(request)], self.destination("programs"))
        if action == "probe":
            if self.model:
                return {
                    "physical_device": False,
                    "mode": "Rev 19148 original OS in EmuGII",
                    "firmware": str(self.model.config.firmware),
                    "seed": str(self.model.config.seed),
                }
            self.progress("Reading the original calculator identity and object directory")
            return probe()
        if action == "boot":
            if self.model is None:
                raise ValueError("Select an emulator configuration to start the model")
            self.progress("Starting the original calculator OS")
            return self.model.boot()
        if action in ("power-off", "restart"):
            if self.model is None:
                raise ValueError("Use the calculator's own power key on physical devices")
            self.progress("Waiting for the original OS to save its workspace")
            saved = self.model.save_and_stop()
            return {"saved": saved, "boot": self.model.boot()} if action == "restart" else saved
        if action == "install" and self.model:
            return self.model.install(self.package(request), self.progress)
        if action == "manage":
            command = str_value(request["operation"], "management operation")
            identifier = request.get("app_id")
            if identifier is not None and type(identifier) is not int:
                raise TypeError("Application ID must be an integer")
            if self.model:
                return self.model.manage(command, identifier, self.progress)
            name = "AXMANAGE"
            source = control_source(command, identifier, name)
            directory = self.destination("management")
            directory.mkdir(parents=True)
            (directory / f"{name}.ppl").write_text(source, encoding="utf-8")
            return {
                "program": name,
                "source": str(directory / f"{name}.ppl"),
                "transferred": False,
                "executed": False,
                "next_step": "Management source prepared. Native physical operations require a separately verified Rev 19148 Bootstrap ABI 1.1 environment.",
            }
        if action in ("backup", "install"):
            if self.model:
                raise ValueError(
                    "Use the model's saved environment or original menus for this operation"
                )
            client = connect()
            try:
                if action == "backup":
                    return asdict(
                        backup_device(
                            client, self.destination("backup").with_suffix(".axb"), self.progress
                        )
                    )
                if action == "install":
                    return install_package(
                        client,
                        self.package(request),
                        self.destination("installation"),
                        self.progress,
                    )
            finally:
                client.close()
        raise ValueError("Unknown desktop operation")

    def close(self) -> None:
        if self.worker and self.worker.is_alive():
            self.worker.join()
        if self.model:
            try:
                self.model.save_and_stop()
            finally:
                self.model.close()


def make_server(desktop: Desktop, port: int = 0) -> ThreadingHTTPServer:
    token = secrets.token_hex(24)
    html = (
        Path(__file__)
        .with_suffix(".html")
        .read_text(encoding="utf-8")
        .replace("__ASPEX_VERSION__", VERSION)
        .replace("__ASPEX_TOKEN__", token)
        .encode()
    )

    class Handler(BaseHTTPRequestHandler):
        server: ThreadingHTTPServer

        def log_message(self, format: str, *args: object) -> None:
            pass

        def reply(self, code: int, content: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(content)

        def json_reply(self, code: int, value: object) -> None:
            self.reply(
                code,
                json.dumps(value, ensure_ascii=False, default=str).encode(),
                "application/json; charset=utf-8",
            )

        def do_GET(self) -> None:
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.json_reply(403, {"error": "Use the local Aspex Manager address"})
                return
            path = urlsplit(self.path).path
            if path == "/":
                self.reply(200, html, "text/html; charset=utf-8")
            elif path == "/api/state":
                self.json_reply(200, desktop.snapshot())
            elif path == "/frame.png" and desktop.model:
                try:
                    frame = desktop.model.frame()
                    self.reply(200 if frame else 204, frame, "image/png")
                except (OSError, ValueError, RuntimeError):
                    self.reply(204, b"", "image/png")
            else:
                self.json_reply(404, {"error": "Not found"})

        def do_POST(self) -> None:
            if self.headers.get("X-Aspex-Token") != token:
                self.json_reply(
                    403, {"error": "Open the local Aspex Manager page to use this operation"}
                )
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 0x7FFFFFFF:
                    raise ValueError("Invalid request length")
                request = object_value(json.loads(self.rfile.read(length)), "request")
                path = urlsplit(self.path).path
                if path == "/api/action":
                    self.json_reply(202, desktop.start(request))
                elif path == "/api/input" and desktop.model:
                    self.json_reply(200, desktop.input(request))
                elif path == "/api/quit":
                    desktop.begin_close()
                    self.json_reply(200, {"closing": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                else:
                    self.json_reply(404, {"error": "Not found"})
            except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
                self.json_reply(400, {"error": str(error)})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(
    model: Path | None = None,
    *,
    open_browser: bool = True,
    read_kit: tuple[Path, str, Path] | None = None,
    inspection_kit: tuple[Path, str, Path] | None = None,
    deployment_inputs: tuple[Path, Path, str, Path] | None = None,
    finalizer_program: tuple[Path, str] | None = None,
    data_backup_kit: tuple[Path, str, Path, Path] | None = None,
    data_backup_cleanup: tuple[Path, bool] | None = None,
    data_backup_history: tuple[Path, str] | None = None,
    loader_results: Path | None = None,
    deployment_transaction: tuple[Path, str] | None = None,
    cancellation_admission: tuple[Path, str] | None = None,
) -> int:
    desktop = Desktop(
        model,
        read_kit,
        inspection_kit,
        deployment_inputs,
        finalizer_program,
        data_backup_kit,
        data_backup_cleanup,
        data_backup_history,
        loader_results,
        deployment_transaction,
        cancellation_admission,
    )
    if inspection_kit is not None:
        desktop.inspection_mode = inspection.load_selection(*inspection_kit[:2]).mode
    server = make_server(desktop)
    address = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Aspex Manager: {address}", flush=True)
    if open_browser:
        webbrowser.open(address)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        desktop.close()
    return 0
