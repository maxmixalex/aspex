"""Separately admitted read-only diagnostics for one existing interrupted job."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path

from aspex_manager import ownership
from aspex_manager.inspection import MAX_LOADER_LOG, Selection, validate_loader
from aspex_manager.recovery import bounded_file
from firmware.compatibility import profile_path
from tools.json_data import decode_object, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, Journal, canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_backup import digest_string
from tools.windows_deploy_admission import SOURCE_FILES as DEPLOYMENT_SOURCES
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater import Endpoint
from tools.windows_updater_diagnostic import (
    DRIVES,
    HEALTHY_CAPACITY,
    HEALTHY_DRIVES,
    HEALTHY_SPAN,
    capture,
    capture_healthy,
)
from tools.windows_updater_transaction import RETURN_MARKER
from tools.windows_updater_worker import UnconfirmedWorkerExitError

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = tuple(
    sorted(
        {
            *DEPLOYMENT_SOURCES,
            "aspex_manager/updater_diagnostic.py",
            "tools/windows_updater_diagnostic.py",
        }
    )
)
REQUESTS = [{"drive": tag, "start_sector": 0, "sector_count": 4} for tag in DRIVES]
HEALTHY_OPERATION = "verify-healthy-system-preimages"
CAPACITY_OPERATION = "capture-healthy-system-capacities"
CAPACITY_BYTES = {f"{tag:02x}": HEALTHY_CAPACITY for tag in HEALTHY_DRIVES}
CAPACITY_REQUESTS = [
    {"drive": tag, "start_sector": 0, "sector_count": HEALTHY_CAPACITY // 2048}
    for tag in HEALTHY_DRIVES
]
HEALTHY_REQUESTS = [
    {"drive": tag, "start_sector": 0, "sector_count": HEALTHY_SPAN // 2048}
    for tag in HEALTHY_DRIVES
]


def source_identity() -> str:
    return sha(canonical({name: sha((ROOT / name).read_bytes()) for name in SOURCE_FILES}))


@dataclass(frozen=True)
class DiagnosticSelection:
    document: dict[str, object]
    endpoint: Endpoint
    bindings: dict[str, str]
    job_sha256: str
    state_sha256: str


def _select_bound_source(
    raw: bytes,
    expected_sha256: str,
    config: bytes,
    exit_review: bytes,
    loader_receipt: bytes,
    loader_log: bytes,
    previous_diagnostic: bytes | None = None,
    *,
    expected_source_sha256: str,
) -> DiagnosticSelection:
    if not 0 < len(raw) <= 65536 or sha(raw) != digest_string(expected_sha256):
        raise ValueError("Independent diagnostic permission SHA differs")
    document = decode_object(raw)
    capacity = document.get("operation") == CAPACITY_OPERATION
    healthy = document.get("operation") in (HEALTHY_OPERATION, CAPACITY_OPERATION)
    requests = CAPACITY_REQUESTS if capacity else HEALTHY_REQUESTS if healthy else REQUESTS
    if capacity:
        if (
            document.get("capacity_bytes") != CAPACITY_BYTES
            or document.get("prefix_verified_bytes") != HEALTHY_SPAN
            or document.get("tail_has_prior_baseline") is not False
            or "span_bytes" in document
        ):
            raise ValueError("Full capacities and the separately verified prefix must be explicit")
    elif any(
        key in document
        for key in ("capacity_bytes", "prefix_verified_bytes", "tail_has_prior_baseline")
    ):
        raise ValueError("An older diagnostic scope cannot authorize capacity or tail reads")
    if (
        document.get("schema") != "aspex.windows.system-read-diagnostic-permit.v1"
        or document.get("operation")
        not in ("read-system-first-block-autosense", HEALTHY_OPERATION, CAPACITY_OPERATION)
        or document.get("predeployment_authorized") is not True
        or document.get("revision") != 17818
        or document.get("firmware_writes_permitted") is not False
        or document.get("return_command_permitted") is not False
        or document.get("requests") != requests
        or document.get("diagnostic_source_sha256") != digest_string(expected_source_sha256)
        or document.get("config_sha256") != sha(config)
        or document.get("owner_exit_review_sha256") != sha(exit_review)
    ):
        raise ValueError("This is not the reviewed fixed read-only diagnostic scope")
    job_sha256 = digest_string(document.get("job_sha256"))
    state_sha256 = digest_string(document.get("state_sha256"))
    fields = object_value(document.get("endpoint"))
    if set(fields) != {"path", "instance_sha256", "port_sha256"}:
        raise ValueError("Exact original endpoint fields required")
    endpoint = Endpoint(
        str_value(fields["path"]),
        digest_string(fields["instance_sha256"]),
        digest_string(fields["port_sha256"]),
    )
    endpoint.validate()
    bindings = {
        name: digest_string(value)
        for name, value in object_value(document.get("job_bindings")).items()
    }
    if (
        bindings.get("device_instance_sha256") != endpoint.instance_sha256
        or bindings.get("physical_port_sha256") != endpoint.port_sha256
        or bindings.get("physical_profile_sha256") != sha(profile_path(17818).read_bytes())
        or bindings.get("loader_receipt_sha256") != sha(loader_receipt)
        or bindings.get("loader_log_sha256") != sha(loader_log)
        or any(
            bindings.get(name) in (None, "0" * 64)
            for name in (
                "device_instance_sha256",
                "physical_port_sha256",
                "storage_identity_sha256",
                "fixed_updater_loader_sha256",
                "backup_raw_sha256",
                "base_sha256",
                "target_sha256",
                "transport_source_sha256",
            )
        )
    ):
        raise ValueError("Diagnostic identity differs from the immutable original job")
    review = decode_object(exit_review)
    if (
        review.get("schema") != "aspex.windows.worker-exit-review.v1"
        or review.get("job_sha256") != job_sha256
        or review.get("state_sha256") != state_sha256
        or review.get("worker_exit_confirmed") is not True
        or review.get("uninterrupted_connection_required") is not True
        or review.get("evidence_kind") not in ("manager-owner-exit", "host-process-exit")
        or digest_string(review.get("evidence_sha256")) == "0" * 64
    ):
        raise ValueError("Independent previous-worker exit review required before USB")
    if healthy:
        if (
            previous_diagnostic is None
            or not 0 < len(previous_diagnostic) <= 65536
            or sha(previous_diagnostic) != digest_string(document.get("previous_diagnostic_sha256"))
            or (not capacity and document.get("span_bytes") != HEALTHY_SPAN)
        ):
            raise ValueError("The independently selected completed diagnostic is required")
        previous = decode_object(previous_diagnostic)
        if (
            previous.get("schema") != "aspex.windows.system-read-diagnostic.v1"
            or previous.get("worker_closed_successfully") is not True
            or previous.get("job_sha256") != job_sha256
            or previous.get("state_sha256") != state_sha256
            or previous.get("endpoint") != asdict(endpoint)
            or previous.get("storage_identity_sha256") != bindings["storage_identity_sha256"]
            or previous.get("actual_device_writes") is not False
            or previous.get("return_command_sent") is not False
            or previous.get("journal_state_changed") is not False
            or previous.get("diagnostic_reads_attempted") != 3
        ):
            raise ValueError(
                "Previous diagnostic does not prove this closed unchanged read session"
            )
    elif previous_diagnostic is not None or "previous_diagnostic_sha256" in document:
        raise ValueError("A first-block permit cannot authorize complete healthy reads")
    # The review is independently selected evidence, not a deduction from
    # failed/waiting UI flags or a claim of a device-side session nonce.
    validate_loader(
        Selection(
            Path("diagnostic-permission"),
            expected_sha256,
            17818,
            endpoint.port_sha256,
            bindings["backup_raw_sha256"],
            bindings["base_sha256"],
            loader_sha256=bindings["fixed_updater_loader_sha256"],
        ),
        loader_receipt,
        loader_log,
    )
    return DiagnosticSelection(document, endpoint, bindings, job_sha256, state_sha256)


def select(
    raw: bytes,
    expected_sha256: str,
    config: bytes,
    exit_review: bytes,
    loader_receipt: bytes,
    loader_log: bytes,
    previous_diagnostic: bytes | None = None,
) -> DiagnosticSelection:
    # A live diagnostic can only run its current complete source closure.
    return _select_bound_source(
        raw,
        expected_sha256,
        config,
        exit_review,
        loader_receipt,
        loader_log,
        previous_diagnostic,
        expected_source_sha256=source_identity(),
    )


def validate_completed_capacity_permission(
    raw: bytes,
    expected_sha256: str,
    config: bytes,
    exit_review: bytes,
    loader_receipt: bytes,
    loader_log: bytes,
    previous_diagnostic: bytes,
    *,
    historical_source_sha256: str,
) -> DiagnosticSelection:
    """Validate historical evidence only; never issue or authorize a new read.

    The independent recovery permit must explicitly pin this historical source.
    The live select/run entry never accepts this parameter.
    """
    if digest_string(historical_source_sha256) == "0" * 64:
        raise ValueError("An independently pinned historical source is required")
    selected = _select_bound_source(
        raw,
        expected_sha256,
        config,
        exit_review,
        loader_receipt,
        loader_log,
        previous_diagnostic,
        expected_source_sha256=historical_source_sha256,
    )
    if selected.document["operation"] != CAPACITY_OPERATION:
        raise ValueError("Only a completed full-capacity scope is historical recovery evidence")
    return selected


def run(
    permit_path: Path,
    permit_sha256: str,
    config_path: Path,
    journal_path: Path,
    output_path: Path,
    exit_review_path: Path,
    loader_results: Path,
    *,
    previous_diagnostic_path: Path | None = None,
) -> dict[str, object]:
    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("A previous USB worker still retains its owners")
    config_raw = bounded_file(config_path, 65536)
    receipt = bounded_file(loader_results / "load-receipt.json", 65536)
    loader_log = bounded_file(loader_results / "run.jsonl", MAX_LOADER_LOG)
    exit_review = bounded_file(exit_review_path, 65536)
    permit_raw = bounded_file(permit_path, 65536)
    previous_raw = (
        bounded_file(previous_diagnostic_path, 65536)
        if previous_diagnostic_path is not None
        else None
    )
    selected = select(
        permit_raw,
        permit_sha256,
        config_raw,
        exit_review,
        receipt,
        loader_log,
        previous_raw,
    )
    if (
        Path(str_value(selected.document.get("output_directory"))).resolve()
        != output_path.resolve()
    ):
        raise ValueError("Use the one independently selected diagnostic output directory")
    config = decode_object(config_raw)
    if config.get("schema") != "aspex.windows.deployment-input.v1":
        raise ValueError("Original deployment configuration required")
    base = bounded_file(Path(str_value(config.get("base_image"))), MAX_SPAN)
    target = bounded_file(Path(str_value(config.get("target_image"))), MAX_SPAN)
    require_windows()
    with ExitStack() as owners:
        directory = owners.enter_context(WindowsDirectory(journal_path, create=False))
        names = directory.names()
        if RETURN_MARKER in names:
            raise ValueError("A return was already reserved; this diagnostic is not permitted")
        journal = Journal.load(
            directory, base, target, selected.bindings, selected.job_sha256, context="windows"
        )
        state_name = f"state-{journal.state.generation:08d}.json"
        state_raw = directory.read(state_name)
        job_raw = directory.read("job.json")
        if (
            sha(state_raw) != selected.state_sha256
            or journal.state.complete
            or not journal.state.pending
            or journal.state.generation != 1
            or journal.state.cursor != 0
        ):
            raise ValueError("Only the independently reviewed first pending intent is diagnostic")
        capacity = selected.document["operation"] == CAPACITY_OPERATION
        healthy = selected.document["operation"] in (HEALTHY_OPERATION, CAPACITY_OPERATION)
        if healthy and (
            len(journal.job.desired) != HEALTHY_SPAN
            or any(len(journal.job.before[tag]) != HEALTHY_SPAN for tag in HEALTHY_DRIVES)
            or not journal.job.batches
            or journal.job.batches[0].tag != 0x70
            or journal.job.batches[0].start != 0
            or journal.job.batches[0].count != 4
        ):
            raise ValueError("Complete healthy reads require the frozen first tag70 pending extent")
        output = owners.enter_context(WindowsDirectory(output_path, create=True))
        trace = EventJournal(output_path)
        output.publish("diagnostic-permit.json", permit_raw)
        output.publish("owner-exit-review.json", exit_review)
        output.publish("load-receipt.json", receipt)
        output.publish("loader-run.jsonl", loader_log)
        if previous_raw is not None:
            output.publish("previous-diagnostic.json", previous_raw)

        def check() -> None:
            if (
                directory.names() != names
                or directory.read("job.json") != job_raw
                or directory.read(state_name) != state_raw
            ):
                raise OSError("Original journal changed; diagnostic stopped")
            output.names()

        try:
            check()
            if healthy:
                result = capture_healthy(
                    selected.endpoint,
                    selected.bindings["storage_identity_sha256"],
                    journal.job.table,
                    {tag: journal.job.before[tag] for tag in HEALTHY_DRIVES},
                    output,
                    trace,
                    check,
                    **({"complete_capacity": True} if capacity else {}),
                )
            else:
                result = capture(
                    selected.endpoint,
                    selected.bindings["storage_identity_sha256"],
                    output,
                    trace,
                    check,
                )
            check()
            reopened = Journal.load(
                directory, base, target, selected.bindings, selected.job_sha256, context="windows"
            )
            if reopened.state.digest != journal.state.digest:
                raise OSError("Original journal state changed during diagnostics")
        except UnconfirmedWorkerExitError as error:
            ownership.retain_owners(error, owners, (directory, output))
            raise
        except BaseException as error:
            output.publish(
                "failure.json",
                canonical(
                    {
                        "success": False,
                        "healthy_preimages_verified": False,
                        "complete_capacities_captured": False,
                        "healthy_prefixes_verified": False,
                        "job_sha256": selected.job_sha256,
                        "error": str(error),
                        "actual_device_writes": False,
                        "return_command_sent": False,
                        "safe_to_disconnect_established": False,
                    }
                ),
            )
            trace.seal()
            raise
        result.update(
            {
                "job_sha256": selected.job_sha256,
                "state_sha256": selected.state_sha256,
                "permit_sha256": permit_sha256,
                "source_sha256": selected.document["diagnostic_source_sha256"],
                "original_transport_source_sha256": selected.bindings["transport_source_sha256"],
                "ram_session_nonce_proven": False,
                "event_log": trace.seal(),
            }
        )
        if previous_raw is not None:
            result["previous_diagnostic_sha256"] = sha(previous_raw)
        output.publish("result.json", canonical(result))
        return result
