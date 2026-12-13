"""Independent phase admission for V2 complete system-replica transactions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from aspex_manager.inspection import CURRENT_CONNECTION, Selection, validate_loader
from firmware.compatibility import check
from tools.json_data import decode_object, list_value, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, TargetProof, canonical, sha, validate_target_proof
from tools.windows_backup import digest_string
from tools.windows_replica_rewrite import RecoveryPlan
from tools.windows_replica_rewrite_admission import SOURCE_FILES as RECOVERY_SOURCES
from tools.windows_replica_rewrite_admission import _document, _require
from tools.windows_system_replicas import ORDER, State, SystemPlan, Transaction
from tools.windows_updater import Endpoint

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "aspex.windows.full-system-replicas-admission.v2"
MODEL_SCHEMA = "aspex.model.full-system-replicas-qualification.v2"
CAPACITY = 7471104
SOURCE_FILES = tuple(
    sorted(
        {
            *RECOVERY_SOURCES,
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


def _hashes(items: tuple[tuple[int, bytes], ...]) -> dict[str, str]:
    return {f"{tag:02x}": sha(data) for tag, data in items}


def _nonzero(value: object) -> str:
    result = digest_string(value)
    _require(result != "0" * 64, "Placeholder evidence identity")
    return result


@dataclass(frozen=True)
class Evidence:
    model_qualification: bytes
    current_image_receipt: bytes
    original_replica_receipt: bytes
    image_receipt: bytes
    bootstrap_receipt: bytes
    loader_receipt: bytes
    loader_log: bytes
    backup_contract: bytes
    restart_review: bytes | None = None


def _history(plan: SystemPlan, history: tuple[bytes, ...]) -> State:
    _require(
        0 < len(history) <= 128 and sum(map(len, history)) <= 1048576,
        "Bounded complete V2 state history required",
    )
    previous: State | None = None
    used: set[str] = set()
    for generation, raw in enumerate(history):
        _require(0 < len(raw) <= 8192, "Oversized state")
        fields = decode_object(raw)
        _require(canonical(fields) == raw, "Noncanonical state")
        Transaction._validate_state(fields, generation, plan, previous)
        cursor, pending, attempt = fields["cursor"], fields["pending"], fields["attempt"]
        assert type(cursor) is int and type(pending) is bool
        assert attempt is None or isinstance(attempt, str)
        if fields["kind"] == "begin":
            assert isinstance(attempt, str)
            _require(attempt not in used, "Reused attempt in saved history")
            used.add(attempt)
        previous = State(raw, generation, cursor, pending, attempt)
    assert previous is not None
    _require(previous.cursor < 3, "Transaction already complete")
    return previous


def _pending(
    plan: SystemPlan,
    history: tuple[bytes, ...],
    attempt: str,
    restart_review: bytes | None,
) -> tuple[State, bytes]:
    state = _history(plan, history)
    _require(
        len(attempt) == 32 and bytes.fromhex(attempt).hex() == attempt,
        "One fresh attempt UUID required",
    )
    _require(
        all(decode_object(raw).get("attempt") != attempt for raw in history),
        "Attempt identifier was already used",
    )
    review_sha = exit_sha = None
    if state.pending:
        _require(restart_review is not None, "Interrupted replica needs independent restart review")
        assert restart_review is not None
        _require(0 < len(restart_review) <= 65536, "Invalid restart review size")
        review = decode_object(restart_review)
        _require(
            review.get("schema") == "aspex.windows.v2-restart-review.v1"
            and review.get("transaction_sha256") == plan.digest
            and review.get("state_sha256") == state.digest
            and review.get("previous_attempt") == state.attempt
            and review.get("worker_exit_confirmed") is True
            and review.get("restart_authorized") is True
            and review.get("return_command_sent") is False,
            "Previous owner exit and new erase attempt must be independently reviewed",
        )
        review_sha, exit_sha = sha(restart_review), _nonzero(review.get("evidence_sha256"))
    else:
        _require(restart_review is None, "Unexpected restart scope for a ready replica")
    fields: dict[str, object] = {
        "schema": "aspex.windows.system-replicas-state.v2",
        "plan_sha256": plan.digest,
        "generation": state.generation + 1,
        "previous_sha256": state.digest,
        "kind": "begin",
        "cursor": state.cursor,
        "pending": True,
        "attempt": attempt,
        "restart_admission_sha256": review_sha,
        "previous_worker_exit_sha256": exit_sha,
    }
    Transaction._validate_state(fields, state.generation + 1, plan, state)
    return state, canonical(fields)


def _model(raw: bytes, plan: SystemPlan) -> None:
    model, record = decode_object(raw), decode_object(plan.raw)
    bindings = object_value(record["input_bindings"])
    _require(
        model.get("schema") == MODEL_SCHEMA
        and model.get("operation") == record["operation"]
        and model.get("base_sb_sha256") == sha(plan.base)
        and model.get("target_sb_sha256") == sha(plan.target)
        and model.get("original_raw_sha256") == bindings["backup_raw_sha256"]
        and model.get("logical_table_sha256") == sha(plan.table)
        and type(model.get("capacity_bytes")) is int
        and model.get("capacity_bytes") == CAPACITY
        and model.get("order") == list(ORDER)
        and model.get("before_full_sha256") == _hashes(plan.before)
        and model.get("after_full_sha256") == _hashes(plan.after)
        and model.get("original_full_sha256") == _hashes(plan.originals)
        and model.get("growth_replacements") == record["growth_replacements"]
        and model.get("growth_review_sha256") == bindings.get("growth_review_sha256")
        and model.get("physical_acceptance_proven") is False
        and model.get("physical_write_authorized") is False,
        "Three-replica model qualification does not bind these complete images",
    )
    for name in (
        "model_binary_sha256",
        "model_source_lock_sha256",
        "source_rewrite_sha256",
        "updater_sha256",
        "decoded_seed_sha256",
    ):
        _nonzero(model.get(name))
    stages = [object_value(item) for item in list_value(model.get("stages"))]
    _require(len(stages) == 3, "All three actual model stages required")
    for cursor, (tag, stage) in enumerate(zip(ORDER, stages, strict=True)):
        phase = plan.phase(cursor, "1" * 64, pending=True)
        _require(
            type(stage.get("selected_tag")) is int
            and stage.get("selected_tag") == tag
            and stage.get("target_full_sha256") == sha(phase.target)
            and stage.get("protected_peer_full_sha256") == _hashes(phase.peers)
            and type(stage.get("programmed_sectors")) is int
            and stage.get("programmed_sectors") == CAPACITY // 2048
            and type(stage.get("model_exit_code")) is int
            and stage.get("model_exit_code") == 0
            and stage.get("unexplained_outside_changed_pages") == [],
            "Model stage scope, order or closure differs",
        )
        for name in (
            "actual_sequence_completed",
            "erase_confirmed_by_full_read",
            "target_full_readback_matches",
            "protected_peers_full_readback_match",
            "original_inputs_unchanged",
            "outside_scope_review_passed",
        ):
            _require(stage.get(name) is True, f"Incomplete model stage: {name}")
        for name in (
            "model_run_sha256",
            "readback_receipt_sha256",
            "scope_evidence_sha256",
            "closed_nand_sha256",
        ):
            _nonzero(stage.get(name))
    limitations = list_value(model.get("model_limitations"))
    _require(
        bool(limitations) and all(isinstance(x, str) and x.strip() for x in limitations),
        "Physical ECC/ROM limitations must remain explicit",
    )


def _images(evidence: Evidence, plan: SystemPlan) -> None:
    current = decode_object(evidence.current_image_receipt)
    before = _hashes(plan.before)
    if current.get("schema") == "aspex.windows.single-replica-stock-recovery-result.v1":
        _require(
            current.get("worker_closed_successfully") is True
            and current.get("selected_tag") == 0x70
            and current.get("protected_tags") == [0x50, 0x60]
            and current.get("capacity_bytes") == CAPACITY
            and current.get("target_full_sha256") == before["70"]
            and current.get("peer_full_sha256") == {key: before[key] for key in ("50", "60")}
            and current.get("old_journal_changed") is False
            and current.get("return_command_sent") is False
            and object_value(current.get("sequence")).get("sequence_complete") is True,
            "Current full images lack the actual closed recovery readback",
        )
        for name in (
            "permit_sha256",
            "model_qualification_sha256",
            "capacity_result_sha256",
            "old_job_sha256",
            "old_state_sha256",
            "plan_sha256",
        ):
            _nonzero(current.get(name))
    elif current.get("schema") == "aspex.windows.system-replicas-capacity-capture.v2":
        _require(
            current.get("success") is True
            and current.get("worker_closed_successfully") is True
            and current.get("complete_capacities_captured") is True
            and current.get("tags") == list(ORDER)
            and type(current.get("capacity_bytes")) is int
            and current.get("capacity_bytes") == CAPACITY
            and current.get("replica_sha256") == before
            and current.get("logical_table_sha256") == sha(plan.table)
            and current.get("base_sha256") == sha(plan.base)
            and current.get("backup_raw_sha256")
            == object_value(decode_object(plan.raw)["input_bindings"])["backup_raw_sha256"]
            and current.get("actual_device_writes") is False
            and current.get("return_command_sent") is False,
            "Healthy current images require complete closed three-capacity capture",
        )
        for name in (
            "read_admission_sha256",
            "source_sha256",
            "loader_receipt_sha256",
            "loader_log_sha256",
            "storage_identity_sha256",
        ):
            _nonzero(current.get(name))
    else:
        _require(
            current.get("schema") == "aspex.manager.system-replicas-complete.v2"
            and current.get("all_three_replicas_verified") is True
            and current.get("worker_closed_successfully") is True
            and current.get("target_sha256") == before
            and current.get("return_command_issued") is False,
            "Current full images require a completed three-replica readback",
        )
        for name in ("transaction_sha256", "state_sha256", "permit_sha256"):
            _nonzero(current.get(name))
    original = decode_object(evidence.original_replica_receipt)
    bindings = object_value(decode_object(plan.raw)["input_bindings"])
    _require(
        original.get("schema") == "aspex.windows.system-replicas-originals.v2"
        and original.get("original_sb_sha256") == sha(plan.original_sb)
        and original.get("original_raw_sha256") == bindings["backup_raw_sha256"]
        and original.get("logical_table_sha256") == sha(plan.table)
        and original.get("capacity_bytes") == CAPACITY
        and original.get("replica_sha256") == _hashes(plan.originals)
        and original.get("complete_capacities_preserved") is True
        and sha(evidence.original_replica_receipt) == bindings["original_replica_receipt_sha256"]
        and sha(evidence.current_image_receipt) == bindings["full_capture_sha256"],
        "Current image or first-install original archive binding differs",
    )
    _nonzero(original.get("source_result_sha256"))


@dataclass(frozen=True)
class Admission:
    raw: bytes
    digest: str
    evidence: Evidence
    transaction: SystemPlan
    history: tuple[bytes, ...]
    before_state: State
    pending_raw: bytes
    plan: RecoveryPlan
    endpoint: Endpoint
    storage_identity_sha256: str
    attempt: str
    output_directory: str
    backup_contract: dict[str, object]
    backup_bindings: dict[str, str]

    def validate_bound(
        self,
        plan: RecoveryPlan,
        endpoint: Endpoint,
        storage_identity: str,
        attempt: str,
    ) -> None:
        current = inspect(self.raw, self.digest, self.evidence, self.transaction, self.history)
        _require(current == self, "V2 admission was substituted")
        _require(
            (plan, endpoint, storage_identity, attempt)
            == (self.plan, self.endpoint, self.storage_identity_sha256, self.attempt),
            "V2 native inputs differ from the admitted phase",
        )

    def check_source(self, transaction: Transaction, *, require_pending: bool = False) -> None:
        transaction.check()
        _require(transaction.plan == self.transaction, "Different retained V2 transaction")
        permitted = (
            (self.pending_raw,) if require_pending else (self.before_state.raw, self.pending_raw)
        )
        _require(transaction.state.raw in permitted, "Retained phase state differs")
        _require(
            transaction.directory.read(f"state-{transaction.state.generation:08d}.json")
            == transaction.state.raw,
            "Durable phase state differs",
        )


def inspect(
    raw: bytes,
    expected_sha256: str,
    evidence: Evidence,
    transaction: SystemPlan,
    history: tuple[bytes, ...],
) -> Admission:
    permit = _document(raw, expected_sha256, "V2 phase permission")
    transaction.validate()
    record = decode_object(transaction.raw)
    before, pending = _pending(
        transaction, history, str_value(permit.get("attempt")), evidence.restart_review
    )
    phase = transaction.phase(before.cursor, sha(pending), pending=before.pending)
    _require(
        permit.get("schema") == SCHEMA
        and permit.get("operation") == record["operation"]
        and permit.get("system_write_authorized") is True
        and permit.get("source_sha256") == source_identity()
        and permit.get("transaction_sha256") == transaction.digest
        and permit.get("state_sha256") == before.digest
        and permit.get("pending_state_sha256") == sha(pending)
        and type(permit.get("cursor")) is int
        and permit.get("cursor") == before.cursor
        and type(permit.get("selected_tag")) is int
        and permit.get("selected_tag") == phase.selected_tag
        and permit.get("target_full_sha256") == sha(phase.target)
        and permit.get("peer_full_sha256") == _hashes(phase.peers)
        and permit.get("restart") is before.pending
        and permit.get("v1_permission_reused") is False
        and permit.get("return_command_permitted") is False
        and permit.get("connection_binding") == CURRENT_CONNECTION,
        "Only the exact independently reviewed V2 phase is accepted",
    )
    for field, value in (
        ("model_qualification_sha256", evidence.model_qualification),
        ("current_image_receipt_sha256", evidence.current_image_receipt),
        ("original_replica_receipt_sha256", evidence.original_replica_receipt),
        ("image_receipt_sha256", evidence.image_receipt),
        ("bootstrap_receipt_sha256", evidence.bootstrap_receipt),
        ("backup_contract_sha256", evidence.backup_contract),
    ):
        if field in {"image_receipt_sha256", "bootstrap_receipt_sha256"}:
            _require(
                0 < len(value) <= MAX_SPAN and sha(value) == _nonzero(permit.get(field)),
                "Complete target proof identity or bound differs",
            )
            decode_object(value)
        else:
            _document(value, permit.get(field), field)
    for field, value in (
        ("loader_receipt_sha256", evidence.loader_receipt),
        ("loader_log_sha256", evidence.loader_log),
    ):
        _require(sha(value) == _nonzero(permit.get(field)), f"Changed {field}")
    _require(
        permit.get("restart_review_sha256")
        == (sha(evidence.restart_review) if evidence.restart_review is not None else None),
        "Restart review differs",
    )
    fields = object_value(permit.get("endpoint"))
    _require(
        set(fields) == {"path", "instance_sha256", "port_sha256"}, "Exact current endpoint required"
    )
    endpoint = Endpoint(
        str_value(fields["path"]),
        _nonzero(fields["instance_sha256"]),
        _nonzero(fields["port_sha256"]),
    )
    endpoint.validate()
    storage = _nonzero(permit.get("storage_identity_sha256"))
    identity = check(transaction.target)
    _require(
        identity["revision"] == 17818 and permit.get("revision") == 17818,
        "The currently qualified fixed Loader scope is Rev17818",
    )
    _require(
        all(d.capacity == CAPACITY and d.number == d.tag for d in phase.drives),
        "Unknown physical system geometry",
    )
    bindings = object_value(record["input_bindings"])
    _require(
        bindings["target_proof_sha256"] == sha(evidence.image_receipt),
        "Target receipt differs from the complete plan",
    )
    validate_target_proof(
        transaction.target,
        identity,
        TargetProof(evidence.image_receipt, evidence.bootstrap_receipt),
        base=transaction.base,
        context="windows",
        predeployment_review_sha256=_nonzero(permit.get("predeployment_review_sha256")),
    )
    loaded = validate_loader(
        Selection(
            Path("v2-permission"),
            expected_sha256,
            17818,
            None,
            str_value(bindings["backup_raw_sha256"]),
            sha(transaction.base),
            loader_sha256=_nonzero(permit.get("fixed_updater_loader_sha256")),
            connection_binding=CURRENT_CONNECTION,
        ),
        evidence.loader_receipt,
        evidence.loader_log,
    )
    _require(
        loaded is not None and loaded["usb_port_sha256"] == endpoint.port_sha256,
        "Current endpoint differs from the fully verified Loader results",
    )
    _model(evidence.model_qualification, transaction)
    _images(evidence, transaction)
    backup = decode_object(evidence.backup_contract)
    backup_bindings = {
        name: _nonzero(value) for name, value in object_value(permit.get("backup_bindings")).items()
    }
    _require(
        backup.get("revision") == 17818
        and backup.get("connection_binding") == CURRENT_CONNECTION
        and backup_bindings.get("backup_raw_sha256") == bindings["backup_raw_sha256"]
        and backup_bindings.get("device_instance_sha256") == endpoint.instance_sha256
        and backup_bindings.get("physical_port_sha256") == endpoint.port_sha256
        and backup_bindings.get("storage_identity_sha256") == storage
        and backup_bindings.get("base_sha256") == sha(transaction.base)
        and backup_bindings.get("target_sha256") == sha(transaction.target)
        and backup_bindings.get("predeployment_review_sha256")
        == permit.get("predeployment_review_sha256"),
        "Backup provenance and current connection contract differ",
    )
    _nonzero(backup_bindings.get("backup_receipt_sha256"))
    output = str_value(permit.get("output_directory"))
    _require(bool(output) and "\0" not in output, "One explicit new attempt directory required")
    return Admission(
        raw,
        expected_sha256,
        evidence,
        transaction,
        history,
        before,
        pending,
        phase,
        endpoint,
        storage,
        str_value(permit["attempt"]),
        output,
        backup,
        backup_bindings,
    )


@dataclass(frozen=True)
class Bundle:
    raw: bytes
    digest: str
    phase_permits: tuple[tuple[bytes, str], ...]
    output_directory: str


def inspect_bundle(
    raw: bytes,
    expected_sha256: str,
    transaction: SystemPlan,
    history: tuple[bytes, ...],
) -> Bundle:
    """One independent authorization carries every remaining strict phase."""
    record = _document(raw, expected_sha256, "V2 transaction permission")
    state = _history(transaction, history)
    _require(
        record.get("schema") == "aspex.windows.system-replicas-transaction-admission.v2"
        and record.get("source_sha256") == source_identity()
        and record.get("transaction_sha256") == transaction.digest
        and record.get("initial_state_sha256") == state.digest
        and record.get("operation") == decode_object(transaction.raw)["operation"]
        and record.get("system_write_authorized") is True
        and record.get("v1_permission_reused") is False
        and record.get("return_command_permitted") is False,
        "One independently bound V2 transaction permission is required",
    )
    records = [object_value(x) for x in list_value(record.get("phases"))]
    _require(len(records) == 3 - state.cursor, "Every remaining phase must be present")
    phases: list[tuple[bytes, str]] = []
    attempts: set[str] = set()
    shared: tuple[object, ...] | None = None
    for cursor, item in enumerate(records, state.cursor):
        data = bytes.fromhex(str_value(item.get("permit_hex")))
        digest = _nonzero(item.get("sha256"))
        phase = _document(data, digest, "Embedded V2 phase")
        _require(
            phase.get("schema") == SCHEMA
            and phase.get("cursor") == cursor
            and phase.get("selected_tag") == ORDER[cursor]
            and phase.get("transaction_sha256") == transaction.digest
            and phase.get("source_sha256") == record["source_sha256"],
            "Phase permission order or transaction differs",
        )
        attempt = str_value(phase.get("attempt"))
        _require(attempt not in attempts, "Each phase needs a different attempt")
        attempts.add(attempt)
        values = tuple(
            phase.get(key)
            for key in (
                "endpoint",
                "storage_identity_sha256",
                "model_qualification_sha256",
                "current_image_receipt_sha256",
                "original_replica_receipt_sha256",
                "loader_receipt_sha256",
                "loader_log_sha256",
                "backup_contract_sha256",
                "image_receipt_sha256",
                "bootstrap_receipt_sha256",
            )
        )
        _require(
            shared is None or values == shared,
            "Normal phases must retain one connection and input set",
        )
        shared = values
        if cursor != state.cursor:
            _require(
                phase.get("restart") is False and phase.get("restart_review_sha256") is None,
                "Future successful phases cannot preauthorize interrupted-state recovery",
            )
        phases.append((data, digest))
    output = str_value(record.get("output_directory"))
    _require(bool(output) and "\0" not in output, "Unique transaction output root required")
    return Bundle(raw, expected_sha256, tuple(phases), output)
