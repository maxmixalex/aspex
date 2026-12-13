"""Exact, non-activating admission for one original-system replica recovery."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from aspex_manager.updater_diagnostic import (
    CAPACITY_OPERATION,
    DiagnosticSelection,
    validate_completed_capacity_permission,
)
from aspex_manager.updater_diagnostic import (
    SOURCE_FILES as DIAGNOSTIC_SOURCES,
)
from tools.json_data import decode_object, list_value, object_value, str_value
from tools.model_deploy_journal import canonical, sha
from tools.windows_backup import digest_string
from tools.windows_replica_rewrite import RecoveryPlan
from tools.windows_updater import Endpoint

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "aspex.windows.single-replica-stock-recovery-permit.v1"
MODEL_SCHEMA = "aspex.model.single-replica-stock-recovery-qualification.v1"
CAPACITY = 7471104
PREFIX = 6545408
SOURCE_FILES = tuple(
    sorted(
        {
            *DIAGNOSTIC_SOURCES,
            "tools/windows_replica_rewrite.py",
            "tools/windows_replica_rewrite_native.py",
            "tools/windows_replica_rewrite_admission.py",
            "aspex_manager/replica_recovery.py",
            "aspex_manager/__main__.py",
            "firmware/replica_image.py",
            "tools/windows_system_replicas.py",
            "tools/windows_system_replicas_admission.py",
            "aspex_manager/system_replicas.py",
            "aspex_manager/deployment.py",
        }
    )
)


def source_identity() -> str:
    return sha(canonical({name: sha((ROOT / name).read_bytes()) for name in SOURCE_FILES}))


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _document(raw: bytes, expected: object, label: str) -> dict[str, object]:
    _require(0 < len(raw) <= 65536, f"{label} is absent or exceeds its bound")
    _require(sha(raw) == digest_string(expected), f"{label} SHA differs")
    return decode_object(raw)


@dataclass(frozen=True)
class Evidence:
    config: bytes
    owner_review: bytes
    loader_receipt: bytes
    loader_log: bytes
    diagnostic_permit: bytes
    previous_diagnostic: bytes
    capacity_result: bytes
    model_qualification: bytes
    input_receipt: bytes
    capacity_files: tuple[tuple[str, bytes], ...]


@dataclass(frozen=True)
class Admission:
    raw: bytes
    digest: str
    evidence: Evidence
    plan: RecoveryPlan
    endpoint: Endpoint
    storage_identity_sha256: str
    attempt: str
    output_directory: str

    def validate_bound(
        self, plan: RecoveryPlan, endpoint: Endpoint, storage_identity: str, attempt: str
    ) -> None:
        """Reparse once in each process; never trust a constructed dataclass alone."""
        current = inspect(self.raw, self.digest, self.evidence, plan)
        _require(current == self, "Recovery admission was substituted")
        _require(
            (plan, endpoint, storage_identity, attempt)
            == (self.plan, self.endpoint, self.storage_identity_sha256, self.attempt),
            "Recovery worker inputs differ from the same validated admission",
        )


def _capacity(
    raw: bytes, selected: DiagnosticSelection, plan: RecoveryPlan, evidence: Evidence
) -> None:
    result = decode_object(raw)
    _require(
        result.get("schema") == "aspex.windows.healthy-system-capacity-capture.v1"
        and result.get("success") is True
        and result.get("complete_capacities_captured") is True
        and result.get("healthy_prefixes_verified") is True
        and result.get("worker_closed_successfully") is True
        and result.get("actual_device_writes") is False
        and result.get("return_command_sent") is False
        and result.get("journal_state_changed") is False
        and result.get("drive70_read") is False
        and result.get("tail_has_prior_baseline") is False
        and type(result.get("capacity_bytes")) is int
        and result.get("capacity_bytes") == CAPACITY
        and type(result.get("prefix_verified_bytes")) is int
        and result.get("prefix_verified_bytes") == PREFIX
        and result.get("endpoint") == asdict(selected.endpoint)
        and result.get("storage_identity_sha256") == selected.bindings["storage_identity_sha256"]
        and result.get("logical_table_sha256") == sha(plan.table)
        and result.get("job_sha256") == selected.job_sha256
        and result.get("state_sha256") == selected.state_sha256
        and result.get("permit_sha256") == sha(evidence.diagnostic_permit)
        and result.get("source_sha256") == selected.document["diagnostic_source_sha256"]
        and result.get("previous_diagnostic_sha256") == sha(evidence.previous_diagnostic),
        "Full-capacity evidence is not the closed unchanged selected read session",
    )
    files = dict(evidence.capacity_files)
    _require(
        len(files) == len(evidence.capacity_files) == 4, "Exactly four capacity files required"
    )
    expected_names = {
        f"system-{tag:02x}-{kind}.bin" for tag in (0x50, 0x60) for kind in ("capacity", "tail")
    }
    _require(set(files) == expected_names, "Capacity filenames are not the fixed read outputs")
    replicas = [object_value(value) for value in list_value(result.get("replicas"))]
    _require(
        [r.get("tag") for r in replicas] == [0x50, 0x60], "Only the two healthy peers are permitted"
    )
    peers = dict(plan.peers)
    for record, tag in zip(replicas, (0x50, 0x60), strict=True):
        name, tail_name = f"system-{tag:02x}-capacity.bin", f"system-{tag:02x}-tail.bin"
        data, tail = files[name], files[tail_name]
        _require(
            len(data) == CAPACITY
            and data == peers[tag]
            and len(tail) == CAPACITY - PREFIX
            and tail == data[PREFIX:]
            and record.get("capacity_file") == name
            and record.get("tail_file") == tail_name
            and record.get("capacity_bytes") == CAPACITY
            and record.get("prefix_verified_bytes") == PREFIX
            and record.get("tail_bytes") == len(tail)
            and record.get("tail_has_prior_baseline") is False
            and record.get("capacity_sha256") == sha(data)
            and record.get("tail_sha256") == sha(tail)
            and record.get("expected_prefix_sha256") == sha(data[:PREFIX])
            and record.get("observed_prefix_sha256") == sha(data[:PREFIX]),
            "Actual capacity, prefix or separately captured tail differs",
        )


def _model(raw: bytes, plan: RecoveryPlan) -> None:
    model, record = decode_object(raw), decode_object(plan.raw)
    bindings = object_value(record["input_bindings"])
    _require(
        model.get("schema") == MODEL_SCHEMA
        and model.get("model_binary_sha256") == bindings["model_binary_sha256"]
        and model.get("model_source_lock_sha256") == bindings["model_source_lock_sha256"]
        and model.get("original_raw_sha256") == bindings["original_raw_sha256"]
        and model.get("original_sb_sha256")
        == object_value(object_value(record["replicas"])["70"])["image_sha256"]
        and model.get("selected_tag") == 0x70
        and model.get("protected_tags") == [0x50, 0x60]
        and model.get("capacity_bytes") == CAPACITY
        and model.get("target_full_sha256") == sha(plan.target)
        and model.get("peer_full_sha256") == {f"{tag:02x}": sha(data) for tag, data in plan.peers}
        and type(model.get("programmed_sectors")) is int
        and model.get("programmed_sectors") == CAPACITY // 2048
        and type(model.get("model_exit_code")) is int
        and model.get("model_exit_code") == 0
        and model.get("unexplained_outside_changed_pages") == []
        and model.get("physical_acceptance_proven") is False
        and model.get("physical_write_authorized") is False,
        "Model qualification identities, full scope or closure differ",
    )
    for name in (
        "actual_sequence_completed",
        "erase_confirmed_by_full_read",
        "target_full_readback_matches",
        "protected_peers_full_readback_match",
        "original_inputs_unchanged",
        "outside_scope_review_passed",
    ):
        _require(model.get(name) is True, f"Model qualification is incomplete: {name}")
    for name in (
        "source_rewrite_sha256",
        "updater_sha256",
        "decoded_seed_sha256",
        "model_run_sha256",
        "readback_receipt_sha256",
        "baseline_receipt_sha256",
        "scope_evidence_sha256",
        "closed_nand_sha256",
    ):
        _require(digest_string(model.get(name)) != "0" * 64, f"Missing model evidence: {name}")
    limitations = list_value(model.get("model_limitations"))
    _require(
        bool(limitations)
        and all(isinstance(value, str) and value.strip() for value in limitations),
        "Actual model limitations must remain explicit",
    )


def _input_receipt(evidence: Evidence, plan: RecoveryPlan) -> None:
    value = decode_object(evidence.input_receipt)
    model = decode_object(evidence.model_qualification)
    record = decode_object(plan.raw)
    replica = object_value(object_value(record["replicas"])["70"])
    _require(
        value.get("schema") == "aspex.windows.original-system-replica-input.v1"
        and value.get("selected_tag") == 0x70
        and value.get("original_raw_sha256") == model["original_raw_sha256"]
        and value.get("decoded_seed_sha256") == model["decoded_seed_sha256"]
        and value.get("original_sb_sha256") == model["original_sb_sha256"]
        and type(value.get("original_sb_bytes")) is int
        and value.get("original_sb_bytes") == replica.get("image_bytes")
        and value.get("target_full_sha256") == sha(plan.target)
        and value.get("capacity_bytes") == CAPACITY
        and value.get("known_prefix_sha256") == sha(plan.target[:PREFIX])
        and value.get("known_prefix_bytes") == PREFIX
        and value.get("baseline_receipt_sha256") == model["baseline_receipt_sha256"]
        and value.get("capacity_result_sha256") == sha(evidence.capacity_result)
        and value.get("peer_full_sha256") == {f"{tag:02x}": sha(data) for tag, data in plan.peers}
        and value.get("tail_has_prior_physical_baseline") is False,
        "Original full-capacity input source or its known prefix differs",
    )


def inspect(raw: bytes, expected_sha256: str, evidence: Evidence, plan: RecoveryPlan) -> Admission:
    """Bind a separately selected permit. This function never enables native I/O."""
    permit = _document(raw, expected_sha256, "Recovery permit")
    record = decode_object(plan.raw)
    _require(
        permit.get("schema") == SCHEMA
        and permit.get("operation") == "restore-original-system-replica"
        and permit.get("recovery_authorized") is True
        and permit.get("revision") == 17818
        and permit.get("selected_tag") == 0x70
        and permit.get("protected_tags") == [0x50, 0x60]
        and type(permit.get("capacity_bytes")) is int
        and permit.get("capacity_bytes") == CAPACITY
        and permit.get("return_command_permitted") is False
        and permit.get("v1_write_permission_reused") is False
        and permit.get("source_sha256") == source_identity()
        and permit.get("plan_sha256") == plan.digest
        and permit.get("target_full_sha256") == sha(plan.target)
        and permit.get("peer_full_sha256") == {f"{tag:02x}": sha(data) for tag, data in plan.peers},
        "Only the independent single-replica recovery permission is accepted",
    )
    for field, value in (
        ("config_sha256", evidence.config),
        ("owner_exit_review_sha256", evidence.owner_review),
        ("loader_receipt_sha256", evidence.loader_receipt),
        ("loader_log_sha256", evidence.loader_log),
        ("previous_diagnostic_sha256", evidence.previous_diagnostic),
        ("full_capacity_input_receipt_sha256", evidence.input_receipt),
    ):
        _require(
            sha(value) == digest_string(permit.get(field)), f"Recovery binding differs: {field}"
        )
    _document(evidence.diagnostic_permit, permit.get("diagnostic_permit_sha256"), "Capacity permit")
    _document(evidence.capacity_result, permit.get("capacity_result_sha256"), "Capacity result")
    _document(
        evidence.model_qualification,
        permit.get("model_qualification_sha256"),
        "Model qualification",
    )
    selected = validate_completed_capacity_permission(
        evidence.diagnostic_permit,
        sha(evidence.diagnostic_permit),
        evidence.config,
        evidence.owner_review,
        evidence.loader_receipt,
        evidence.loader_log,
        evidence.previous_diagnostic,
        historical_source_sha256=digest_string(permit.get("historical_diagnostic_source_sha256")),
    )
    _require(selected.document["operation"] == CAPACITY_OPERATION, "Full-capacity scope required")
    _require(
        permit.get("job_sha256") == selected.job_sha256 == record.get("old_job_sha256")
        and permit.get("state_sha256") == selected.state_sha256 == record.get("old_state_sha256")
        and permit.get("endpoint") == asdict(selected.endpoint)
        and permit.get("storage_identity_sha256") == selected.bindings["storage_identity_sha256"]
        and object_value(record["input_bindings"])["original_raw_sha256"]
        == selected.bindings["backup_raw_sha256"]
        and object_value(record["input_bindings"])["full_capacity_input_receipt_sha256"]
        == sha(evidence.input_receipt),
        "Recovery job, state, original backup or current connection differs",
    )
    _require(
        {drive.tag for drive in plan.drives} == {0x50, 0x60, 0x70}
        and all(drive.capacity == CAPACITY and drive.number == drive.tag for drive in plan.drives),
        "Actual full-capacity system geometry is outside the recovery scope",
    )
    for replica in object_value(record["replicas"]).values():
        _require(
            object_value(replica).get("old_preimage_bytes") == PREFIX, "Known prefix scope differs"
        )
    _capacity(evidence.capacity_result, selected, plan, evidence)
    _model(evidence.model_qualification, plan)
    _input_receipt(evidence, plan)
    attempt = str_value(permit.get("attempt"))
    _require(
        len(attempt) == 32 and bytes.fromhex(attempt).hex() == attempt,
        "Exact attempt UUID required",
    )
    output = str_value(permit.get("output_directory"))
    _require(bool(output) and "\0" not in output, "One explicit new output directory required")
    return Admission(
        raw,
        expected_sha256,
        evidence,
        plan,
        selected.endpoint,
        selected.bindings["storage_identity_sha256"],
        attempt,
        output,
    )
