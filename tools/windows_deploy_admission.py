"""Exact independently reviewed physical updater admission; never self-issued."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from firmware.compatibility import profile_path
from tools.json_data import decode_object, int_value, object_value, str_value
from tools.model_deploy_journal import BoundJob, Journal, State, canonical, geometry, sha
from tools.platform_image import BOOTSTRAP_SOURCES
from tools.windows_backup import digest_string
from tools.windows_updater import Endpoint

CURRENT_CONNECTION = "current-loader-connection"
CONNECTION_BINDINGS = frozenset(
    {
        "device_instance_sha256",
        "physical_port_sha256",
        "storage_identity_sha256",
        "loader_receipt_sha256",
        "loader_log_sha256",
    }
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = (
    *BOOTSTRAP_SOURCES,
    "aspex_manager/platform_install.py",
    "aspex_manager/uninstall_program.py",
    "tools/platform_finalizer.py",
    "aspex_manager/web.py",
    "tools/platform_image.py",
    "tools/bundle_platform.py",
    "firmware/build_image.py",
    "aspex_manager/ownership.py",
    "aspex_manager/deployment.py",
    "aspex_manager/inspection.py",
    "aspex_manager/original_data_backup.py",
    "tools/windows_updater_inspection.py",
    "tools/windows_updater_return.py",
    "aspex_manager/restoration.py",
    "tools/windows_archive.py",
    "migration/msc_archive.py",
    "migration/msc_format.py",
    "migration/msc_v2.py",
    "migration/msc_v2_records.py",
    "migration/msc_handle_binding.py",
    "migration/msc_tree_records.py",
    "migration/msc_tree_stream.py",
    "aspex_manager/lifecycle.py",
    "aspex_manager/recovery.py",
    "finalizer/output_host.py",
    "finalizer/qualification.py",
    "finalizer/loader_template.py",
    "finalizer/template_qualification.py",
    "finalizer/continue_finalizer.py",
    "aspex_manager/__main__.py",
    "tools/windows_deploy_admission.py",
    "tools/windows_deploy.py",
    "tools/windows_backup.py",
    "tools/windows_existing_backup.py",
    "tools/windows_updater.py",
    "tools/windows_updater_worker.py",
    "tools/windows_updater_transaction.py",
    "tools/windows_transaction_directory.py",
    "tools/model_deploy_journal.py",
    "tools/stock_restore.py",
    "tools/usb_journal.py",
    "tools/json_data.py",
    "finalizer/windows_output.py",
    "aspex_manager/windows.py",
    "firmware/compatibility.py",
    "firmware/qualify_runtime.py",
    "firmware/delta_image.py",
    "firmware/sb_gate.py",
    "firmware/layout.py",
    "firmware/host_load.py",
)


def source_identity() -> str:
    return sha(canonical({name: sha((ROOT / name).read_bytes()) for name in SOURCE_FILES}))


@dataclass(frozen=True)
class Admission:
    raw: bytes
    expected_sha256: str

    def inspect(self, endpoint: Endpoint | None, bindings: dict[str, str]) -> dict[str, object]:
        if endpoint is not None:
            endpoint.validate()
        if not 0 < len(self.raw) <= 65536 or sha(self.raw) != digest_string(self.expected_sha256):
            raise ValueError("Deployment admission differs from independently selected SHA256")
        document = decode_object(self.raw)
        supplied = object_value(document.get("bindings"))
        mode = document.get("connection_binding", "fixed")
        if mode not in ("fixed", CURRENT_CONNECTION):
            raise ValueError("Unknown deployment connection binding")
        current = mode == CURRENT_CONNECTION
        present = CONNECTION_BINDINGS.intersection(bindings)
        if current:
            if CONNECTION_BINDINGS.intersection(supplied) or present not in (
                frozenset(),
                CONNECTION_BINDINGS,
            ):
                raise ValueError(
                    "Package connection pins and incomplete current bindings are forbidden"
                )
            comparable = {
                key: value for key, value in bindings.items() if key not in CONNECTION_BINDINGS
            }
        else:
            comparable = bindings
            if endpoint is None:
                raise ValueError("Legacy admission requires its exact endpoint")
        if endpoint is not None and (
            bindings.get("device_instance_sha256") != endpoint.instance_sha256
            or bindings.get("physical_port_sha256") != endpoint.port_sha256
        ):
            raise ValueError("Current endpoint differs from this transaction")
        if (
            document.get("schema") != "aspex.windows.physical-updater-admission.v1"
            or document.get("operation")
            not in ("inspect-system-replicas", "install-or-update", "restore-stock")
            or supplied != comparable
            or bindings.get("transport_source_sha256") != source_identity()
        ):
            raise ValueError("Admission operation, exact device/port or source bindings differ")
        required = {
            "device_instance_sha256",
            "physical_port_sha256",
            "storage_identity_sha256",
            "backup_receipt_sha256",
            "backup_raw_sha256",
            "physical_profile_sha256",
            "transport_source_sha256",
            "native_admission_sha256",
            "acquisition_evidence_sha256",
            "stock_recovery_evidence_sha256",
            "base_sha256",
            "target_sha256",
        }
        if current and not present:
            required -= CONNECTION_BINDINGS
        if not required <= bindings.keys():
            raise ValueError("Missing physical admission evidence")
        for value in bindings.values():
            if digest_string(value) == "0" * 64:
                raise ValueError("Zero evidence identity")
        if document.get("user_data_drive_writes") is not False:
            raise ValueError("System replicas only")
        revision = int_value(document.get("revision"))
        if sha(profile_path(revision).read_bytes()) != bindings["physical_profile_sha256"]:
            raise ValueError("Physical firmware profile differs")
        if not re.fullmatch(r"[0-9a-f]{16}", str_value(document.get("nand_id"))):
            raise ValueError("Exact NAND identity required")
        fixed_names = {key for key in bindings if key.startswith("fixed_updater_")}
        command = document.get("return_command")
        if command is not None or current:
            from aspex_manager.inspection import FIXED_UPDATER_SHA256

            if (
                command not in (None, "c031")
                or revision != 17818
                or fixed_names != {"fixed_updater_loader_sha256", "fixed_updater_sb_sha256"}
                or bindings["fixed_updater_sb_sha256"] != FIXED_UPDATER_SHA256
            ):
                raise ValueError("A fixed Rev17818 loader and SRAM image are required for C031")
        elif fixed_names:
            raise ValueError("Fixed-loader scope requires an independently selected C031 return")
        kind = document.get("backup_kind", "reader-two-pass")
        if kind == "reader-two-pass":
            if not re.fullmatch(r"[0-9a-f]{32}", str_value(document.get("reader_build_id"))):
                raise ValueError("Exact Reader build required")
        elif kind == "existing-user-backup":
            if (
                revision != 17818
                or document["nand_id"] != "adf1001dadf1001d"
                or type(document.get("chipid")) is not int
                or document["chipid"] != 0x37B00002
            ):
                raise ValueError("Existing backup physical profile differs")
        else:
            raise ValueError("Unknown backup provenance")
        return document

    def loader_evidence(
        self,
        endpoint: Endpoint | None,
        bindings: dict[str, str],
        receipt: bytes | None,
        log: bytes | None,
    ) -> dict[str, object] | None:
        """Verify actual loader files, without claiming a RAM-session nonce."""
        document = self.inspect(endpoint, bindings)
        current = document.get("connection_binding") == CURRENT_CONNECTION
        if document.get("return_command") is None and not current:
            if receipt is not None or log is not None:
                raise ValueError("This admission has no fixed-loader evidence scope")
            return None
        from aspex_manager.inspection import Selection, validate_loader

        # validate_loader uses the reviewed revision, port and loader identity.
        # The base image remains the deployment base, not a claimed loader input.
        selection = Selection(
            Path("physical-deployment-admission"),
            self.expected_sha256,
            int_value(document["revision"]),
            None if current else endpoint.port_sha256 if endpoint is not None else None,
            bindings["backup_raw_sha256"],
            bindings["base_sha256"],
            loader_sha256=bindings["fixed_updater_loader_sha256"],
            return_command="c031" if document.get("return_command") else None,
            connection_binding=CURRENT_CONNECTION if current else "fixed",
        )
        loaded = validate_loader(selection, receipt, log)
        if current:
            assert loaded is not None and receipt is not None and log is not None
            if endpoint is not None and endpoint.port_sha256 != loaded["usb_port_sha256"]:
                raise ValueError(
                    "Current updater differs from the fully verified Loader connection"
                )
            if CONNECTION_BINDINGS.intersection(bindings) and (
                bindings.get("loader_receipt_sha256") != sha(receipt)
                or bindings.get("loader_log_sha256") != sha(log)
                or bindings.get("physical_port_sha256") != loaded["usb_port_sha256"]
            ):
                raise ValueError(
                    "Saved transaction requires the same Loader results and connection"
                )
        return loaded

    def deployment(self, endpoint: Endpoint | None, job: BoundJob) -> None:
        record = decode_object(job.data)
        bindings = {
            key: str_value(value) for key, value in object_value(record["bindings"]).items()
        }
        document = self.inspect(endpoint, bindings)
        if (
            document.get("connection_binding") == CURRENT_CONNECTION
            and not bindings.keys() >= CONNECTION_BINDINGS
        ):
            raise ValueError("Immutable job lacks its actual current connection")
        if (
            job.context != "windows"
            or document.get("operation")
            != ("restore-stock" if "stock_restoration" in record else "install-or-update")
            or document.get("job_sha256") != job.digest
            or record.get("base_sha256") != bindings["base_sha256"]
            or record.get("target_sha256") != bindings["target_sha256"]
            or sha(job.target) != bindings["target_sha256"]
            or job.desired != job.target.ljust(len(job.desired), b"\xff")
            or record.get("span_bytes") != len(job.desired)
            or record.get("logical_table_hex") != job.table.hex()
            or job.drives != geometry(job.table, len(job.desired))
            or record.get("batches") != [batch.record() for batch in job.batches]
        ):
            raise ValueError("Admission does not select this exact immutable Windows job")
        if "finalizer_installation" in record:
            finalizer = object_value(record["finalizer_installation"])
            if (
                set(finalizer) != {"finalizer_admission_sha256", "user_archive_receipt_sha256"}
                or not bindings.get("predeployment_review_sha256")
                or any(bindings.get(key) != value for key, value in finalizer.items())
            ):
                raise ValueError("Physical finalizer admission lacks its exact package and archive")
        if "stock_restoration" in record:
            restored = object_value(record["stock_restoration"])
            if (
                restored.get("context") != "windows"
                or restored.get("predeployment_review_sha256") is None
                or restored.get("base_sha256") != bindings["base_sha256"]
                or restored.get("target_sha256") != bindings["target_sha256"]
                or restored.get("span_bytes") != len(job.desired)
                or restored.get("revision") != document["revision"]
                or restored.get("profile_sha256") != bindings["physical_profile_sha256"]
                or any(
                    restored.get(key) != bindings.get(key)
                    for key in (
                        "terminal_evidence_sha256",
                        "terminal_admission_sha256",
                        "terminal_usb_receipt_sha256",
                        "user_archive_receipt_sha256",
                        "predeployment_review_sha256",
                    )
                )
            ):
                raise ValueError("Physical restoration admission lacks its exact terminal proof")


@dataclass(frozen=True)
class RecoveryConnection:
    """A new connection for one retained job; not a new plan or device nonce."""

    endpoint: Endpoint
    identity_sha256: str
    loader_receipt: bytes
    loader_log: bytes
    initial_state: State
    initial_record: bytes
    raw: bytes

    def _record(self, admission: Admission, job: BoundJob) -> bytes:
        return canonical(
            {
                "schema": "aspex.windows.connection-recovery.v1",
                "purpose": "explicit-new-connection-recovery-request",
                "admission_sha256": admission.expected_sha256,
                "job_sha256": job.digest,
                "initial_state_sha256": self.initial_state.digest,
                "initial_generation": self.initial_state.generation,
                "initial_cursor": self.initial_state.cursor,
                "initial_pending": self.initial_state.pending,
                "initial_complete": self.initial_state.complete,
                "endpoint": asdict(self.endpoint),
                "storage_identity_sha256": self.identity_sha256,
                "loader_receipt_sha256": sha(self.loader_receipt),
                "loader_log_sha256": sha(self.loader_log),
                "ram_session_nonce_proven": False,
            }
        )

    @classmethod
    def create(
        cls,
        admission: Admission,
        journal: Journal,
        endpoint: Endpoint,
        identity: bytes,
        receipt: bytes,
        log: bytes,
    ) -> RecoveryConnection:
        state = journal.state
        result = cls(
            endpoint,
            sha(identity),
            receipt,
            log,
            state,
            journal.directory.read(f"state-{state.generation:08d}.json"),
            b"",
        )
        result = replace(result, raw=result._record(admission, journal.job))
        result.check_start(admission, journal.job, state, result.initial_record)
        return result

    def bindings(self, admission: Admission, job: BoundJob) -> dict[str, str]:
        admission.deployment(None, job)
        if decode_object(admission.raw).get("connection_binding") != CURRENT_CONNECTION:
            raise ValueError("New-connection recovery requires explicit current-connection scope")
        self.endpoint.validate()
        if digest_string(self.identity_sha256) == "0" * 64:
            raise ValueError("Recovery storage identity is unknown")
        original = object_value(decode_object(job.data)["bindings"])
        immutable = {
            key: str_value(value)
            for key, value in original.items()
            if key not in CONNECTION_BINDINGS
        }
        loaded = admission.loader_evidence(None, immutable, self.loader_receipt, self.loader_log)
        if loaded is None or loaded["usb_port_sha256"] != self.endpoint.port_sha256:
            raise ValueError("Recovery endpoint differs from its validated loading connection")
        if sha(self.initial_record) != self.initial_state.digest or self.raw != self._record(
            admission, job
        ):
            raise ValueError("Recovery request or initial durable state changed")
        current = {
            **immutable,
            "device_instance_sha256": self.endpoint.instance_sha256,
            "physical_port_sha256": self.endpoint.port_sha256,
            "storage_identity_sha256": self.identity_sha256,
            "loader_receipt_sha256": sha(self.loader_receipt),
            "loader_log_sha256": sha(self.loader_log),
        }
        admission.inspect(self.endpoint, current)
        return current

    def check_start(
        self, admission: Admission, job: BoundJob, state: State, record: bytes
    ) -> dict[str, str]:
        if state != self.initial_state or record != self.initial_record:
            raise ValueError("Recovery no longer starts at the retained immutable state")
        return self.bindings(admission, job)
